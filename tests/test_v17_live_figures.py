from types import SimpleNamespace as NS
from pathlib import Path
import json,time
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.live import LiveManager,LiveConfig
from backend.figures import create_figure,list_figures
from collector import live_mapping
from test_v4_analysis import fixture_session


def live_config(run):
    return {'policy_id':run['policy_id'],'reference_run_id':run['id'],'motor_order':['hinge'],'mapping_confirmed':True,
            'source_type':'recorded_transport_test','topics':{'joint_states':'/joint_states','image':'/camera','points':'/points'},'pose_hz':60,'sensor_hz':30,'max_samples':100}


def test_live_buffers_original_values_order_and_no_robot_commands(tmp_path):
    store,run=fixture_session(tmp_path);before=Path(run['data_file']).read_bytes();manager=LiveManager(store);config=manager.save(live_config(run));s=manager.start(config['id'])
    try:
        assert s.status()['state']=='waiting'
        for i in range(115):s.ingest({'stream':'joint_states','sequence':i,'clock_id':'test_clock','source_time':i*.02,'joints':{'hinge':i*.001},'signals':{'joint/hinge/velocity':.05}})
        assert len(s.samples)==100 and s.counts['buffer_evicted']==15 and s.status()['state']=='receiving'
        assert s.samples[-1]['signals']['joint/hinge/position']==.114
        assert s.samples[-1]['source_time']==pytest.approx(2.28) and s.samples[-1]['clock_id']=='test_clock'
        with pytest.raises(ValueError,match='sequence'):s.ingest({'stream':'joint_states','sequence':1})
        with pytest.raises(ValueError,match='관절'):s.ingest({'joints':{'not_a_joint':1}})
        assert s.counts['rejected']==2
        s.ingest({'stream':'joint_states','producer_id':'restarted-adapter','sequence':1,'joints':{'hinge':.2}})
        with pytest.raises(ValueError,match='sequence'):s.ingest({'stream':'joint_states','producer_id':'restarted-adapter','sequence':1})
        assert s.packet_bytes<=s.packet_limit and s.sample_bytes<=16*1024**2
        s.last_received-=2;assert s.status()['state']=='stale'
        assert Path(run['data_file']).read_bytes()==before
    finally:s.close()
    assert s.status()['state']=='stopped'


def test_live_rerun_sensor_and_websocket(tmp_path):
    from PIL import Image
    from io import BytesIO
    from backend.rerun_compat import RrdReader
    store,run=fixture_session(tmp_path);app=create_app(store.root)
    with TestClient(app) as client:
        config=client.post('/api/live-sources',json=live_config(run)).json();sid=config['id'];root=f'/api/live-sources/{sid}'
        assert client.post(root+'/start').status_code==200
        assert client.post(root+'/samples',json={'sequence':1,'joints':{'hinge':.37},'base_pose':{'quaternion_xyzw':[0,0,0,1]}}).status_code==200
        image=BytesIO();Image.new('RGB',(16,16),(50,80,100)).save(image,format='PNG')
        assert client.post(root+'/sensors/image?frame_id=camera',content=image.getvalue()).status_code==200
        points=np.array([[0,0,1],[1,0,1]],dtype='<f4').tobytes()
        assert client.post(root+'/sensors/points?frame_id=lidar',content=points).status_code==200
        runtime=app.state.live_manager.session(sid)
        chunks=[]
        for i,blob in enumerate([runtime.initial,runtime.latest_pose,*runtime.latest_sensors.values()]):
            path=tmp_path/f'live-{i}.rrd';path.write_bytes(blob);chunks.extend(RrdReader(path).stream().to_chunks())
        assert any(c.entity_path.lstrip('/')=='robot/joints/hinge' for c in chunks)
        assert any(c.entity_path.lstrip('/')=='sensors/points' for c in chunks) and any(c.entity_path.lstrip('/')=='sensors/camera' for c in chunks)
        with client.websocket_connect(root+'/stream') as ws:
            assert ws.receive_bytes()
            assert ws.receive_bytes()
            assert ws.receive_bytes()
            assert ws.receive_bytes()
            assert ws.receive_bytes()
            snapshot=ws.receive_json();assert snapshot['frames'][0]['joints']['hinge']==.37
        assert client.post(root+'/selection',json={'joint':'hinge'}).status_code==200
        assert client.post(root+'/view?step=1').status_code==200
        assert client.get(root+'/buffer').json()['snapshot']['frames'][0]['joints']['hinge']==.37
        assert client.post(root+'/samples',json={'base_pose':{'quaternion_xyzw':[0,0,0,0]}}).status_code==400
        assert client.post(root+'/stop').status_code==200
        assert client.post(root+'/samples',json={}).status_code==400


def test_go2_and_standard_message_mapping_preserves_source_semantics():
    config={'motor_order':['FR_hip_joint','FL_hip_joint'],'mapping_confirmed':True,'pose_source':'imu_relative','world_frame':'odom'}
    msg=NS(tick=1200,motor_state=[NS(q=.1,dq=.2,tau_est=3),NS(q=.4,dq=.5,tau_est=6)],imu_state=NS(quaternion=[1,0,0,0],gyroscope=[1,2,3],accelerometer=[4,5,6]),foot_force=[7,8,9,10])
    value=live_mapping.lowstate(msg,config,1)
    assert value['joints']=={'FR_hip_joint':.1,'FL_hip_joint':.4} and value['clock_id']=='unitree_tick_ms'
    assert value['base_pose']['quaternion_xyzw']==[0,0,0,1]
    assert 'joint/FR_hip_joint/target' not in value['signals']
    with pytest.raises(ValueError,match='순서'):live_mapping.lowstate(msg,config|{'mapping_confirmed':False},1)
    named=NS(name=['FL_hip_joint','FR_hip_joint'],position=[.7,.8],velocity=[],effort=[])
    assert live_mapping.joint_state(named,config,1)['joints']=={'FL_hip_joint':.7,'FR_hip_joint':.8}
    with pytest.raises(ValueError):live_mapping.joint_state(NS(name=['missing'],position=[1]),config,1)


def test_monitor_overflow_keeps_newest_instead_of_old_backlog():
    import queue
    from collector.ros2_live import Sender
    sender=Sender.__new__(Sender);sender.queue=queue.Queue(maxsize=2);sender.dropped=0
    for sequence in range(4):sender.offer('policy',NS(),sequence)
    assert sender.dropped==2
    assert [sender.queue.get_nowait()[2],sender.queue.get_nowait()[2]]==[2,3]


def test_odometry_child_to_body_pose_preserves_source_and_composes_offset():
    from math import sqrt
    pose=NS(position=NS(x=1.,y=2.,z=3.),orientation=NS(x=0.,y=0.,z=sqrt(.5),w=sqrt(.5)))
    message=NS(header=NS(frame_id='map',stamp=NS(sec=1,nanosec=0)),child_frame_id='lidar_imu',pose=NS(pose=pose),twist=NS(twist=NS(linear=NS(x=1.,y=0.,z=0.))))
    config={'pose_source':'odometry','world_frame':'map','odom_child_frame':'lidar_imu','odom_to_base_translation':[.2,0.,0.],'odom_to_base_quaternion_xyzw':[0.,0.,0.,1.]}
    value=live_mapping.odometry(message,config,1)
    assert value['base_pose']['position']==pytest.approx([1.,2.2,3.])
    assert value['base_pose']['quaternion_xyzw']==pytest.approx([0.,0.,sqrt(.5),sqrt(.5)])
    assert value['signals']['odom/source_position_y']==2. and value['signals']['odom/source_vx']==1.
    assert 'odom/body_vx' not in value['signals']
    with pytest.raises(ValueError,match='child_frame'):live_mapping.odometry(message,config|{'odom_child_frame':'wrong'},1)


def test_figures_use_exact_samples_and_explicit_rate_counts(tmp_path):
    store,run=fixture_session(tmp_path)
    spec={'title':'관절 기록','kind':'signals','curves':[{'run_id':run['id'],'field':'p','start_step':1,'end_step':2,'anchor_step':1}]}
    f=create_figure(store,'p',spec,[store.root]);folder=store.root/'figures'/f['id'];data=json.loads((folder/'data.json').read_text())
    assert data['curves'][0]['y']==[.2,.3] and data['curves'][0]['x']==[0,.02]
    assert all((folder/f'figure.{fmt}').stat().st_size>100 for fmt in ['png','svg','pdf'])
    with pytest.raises(ValueError):create_figure(store,'p',{'title':'bad','kind':'success_rate','groups':[{'label':'case','successes':1,'trials':0}]},[store.root])
    rate=create_figure(store,'p',{'title':'제공 평가','kind':'success_rate','groups':[{'label':'조건A','successes':7,'trials':10}],'condition':'같은 조건','success_definition':'원본 판정','source_note':'외부 검증 제공 횟수'},[store.root])
    assert rate['provenance']=='provided_counts' and len(list_figures(store,'p'))==2
    client=TestClient(create_app(store.root));url=f'/api/policies/p/figures/{f["id"]}'
    assert client.get(url+'/json').json()['raw_unsmoothed']
    assert client.delete(url).status_code==200 and folder.is_dir()
