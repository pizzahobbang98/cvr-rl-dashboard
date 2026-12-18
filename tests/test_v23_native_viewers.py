import json,threading,time
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.native_viewers import NativeViewers,pose_snapshot
from collector.native_viewer import quality,Reader
from collector.twin_model import prepare,apply_mujoco,local_transforms,transform
from test_v4_analysis import fixture_session
from test_v17_live_figures import live_config


def wait_for(condition):
    until=time.monotonic()+5
    while not condition():
        if time.monotonic()>until:raise AssertionError('Timed out waiting for owned launcher')
        time.sleep(.01)


def test_compiled_urdf_matches_analytic_kinematics_and_preserves_unclipped_measurements(tmp_path):
    import mujoco
    root=tmp_path/'model.urdf'
    root.write_text('''<robot name="test"><link name="base"><visual><geometry><box size=".2 .3 .1"/></geometry></visual></link>
    <link name="arm"><visual><origin xyz=".2 0 0"/><geometry><cylinder radius=".03" length=".4"/></geometry></visual></link>
    <link name="slider"><visual><geometry><sphere radius=".05"/></geometry></visual></link>
    <joint name="turn" type="revolute"><parent link="base"/><child link="arm"/><origin xyz=".3 .1 .2" rpy=".2 -.1 .3"/><axis xyz="0 1 0"/><limit lower="-.2" upper=".2" effort="1" velocity="1"/></joint>
    <joint name="slide" type="prismatic"><parent link="arm"/><child link="slider"/><origin xyz=".1 .2 .3"/><axis xyz="1 0 0"/><limit lower="0" upper="1" effort="1" velocity="1"/></joint></robot>''')
    original=root.read_bytes();model,scene_file=prepare(root,tmp_path/'cache',['turn','slide']);scene=json.loads(scene_file.read_text())
    m=mujoco.MjModel.from_xml_path(str(model));d=mujoco.MjData(m)
    for angle in [-2.4,0.,1.7]:
        q=np.array([.2,-.3,.4,.8]);q/=np.linalg.norm(q)
        frame={'joints':{'turn':angle,'slide':.45},'base_pose':{'position':[1.,-2.,.8],'quaternion_xyzw':q.tolist()}}
        apply_mujoco(m,d,scene,frame);local=local_transforms(scene,frame);world={0:np.eye(4)}
        for body in scene['bodies']:
            bid=body['id'];world[bid]=world[body['parent']]@local[bid]
            np.testing.assert_allclose(world[bid][:3,3],d.xpos[bid],atol=1e-9)
            np.testing.assert_allclose(world[bid][:3,:3],d.xmat[bid].reshape(3,3),atol=1e-9)
        jid=mujoco.mj_name2id(m,mujoco.mjtObj.mjOBJ_JOINT,'turn');assert d.qpos[m.jnt_qposadr[jid]]==angle
    assert root.read_bytes()==original
    assert m.nu==0 and np.all(m.opt.gravity==0) and m.njnt==3


def test_mimic_and_missing_mapping_fail_explicitly(tmp_path):
    root=tmp_path/'robot.urdf';root.write_text('''<robot name="m"><link name="a"/><link name="b"/><link name="c"/>
    <joint name="driver" type="continuous"><parent link="a"/><child link="b"/><axis xyz="0 0 1"/></joint>
    <joint name="follower" type="continuous"><parent link="b"/><child link="c"/><mimic joint="driver" multiplier="-1" offset=".2"/></joint></robot>''')
    _,path=prepare(root,tmp_path/'cache',['driver']);scene=json.loads(path.read_text());assert scene['joint_specs']['follower']=={'source':'driver','multiplier':-1.,'offset':.2}
    _,measured=prepare(root,tmp_path/'cache',['driver','follower']);assert json.loads(measured.read_text())['joint_specs']['follower']=={'source':'follower','multiplier':1.,'offset':0.}
    with pytest.raises(ValueError,match='mapping'):prepare(root,tmp_path/'other',['unknown'])


def test_latest_pose_export_preserves_component_freshness_and_keeps_large_payloads_out(tmp_path):
    from backend.live import LiveManager
    store,run=fixture_session(tmp_path);manager=LiveManager(store);cfg=manager.save(live_config(run));session=manager.start(cfg['id'])
    try:
        session.ingest({'joints':{'hinge':.42}})
        session.ingest({'stream':'imu','base_pose':{'quaternion_xyzw':[0,0,0,1]}})
        pose=pose_snapshot(manager,cfg['id']);assert pose['joints']=={'hinge':.42} and 'position' not in pose['base_pose']
        assert quality(pose,['hinge'])=='receiving'
        session.joint_received['hinge']-=2
        pose=pose_snapshot(manager,cfg['id']);assert quality(pose,['hinge'])=='stale' and pose['pose_age_s']<1
        assert quality(pose,['missing'])=='waiting'
        assert not {'signals','frames','image','points','rrd'}&set(pose)
        assert len(json.dumps(pose))<4096
        session.close();assert pose_snapshot(manager,cfg['id'])['state']=='stopped'
    finally:session.close()


def test_reader_refuses_remote_endpoints():
    for url in ['https://127.0.0.1:8765/x','http://example.com:8765/x','file:///tmp/state','http://127.0.0.1/x']:
        with pytest.raises(ValueError):Reader(url)


class FakeProcess:
    def __init__(self,args,**kwargs):self.args=args;self.kwargs=kwargs;self.code=None;self.terminations=0;self.kills=0
    def poll(self):return self.code
    def terminate(self):self.terminations+=1;self.code=0
    def kill(self):self.kills+=1;self.code=-9
    def wait(self,timeout=None):return self.code


def test_two_native_buttons_use_owned_processes_and_stop_independently(tmp_path,monkeypatch):
    from backend import native_viewers
    store,run=fixture_session(tmp_path);before=Path(run['data_file']).read_bytes();app=create_app(store.root);processes=[]
    monkeypatch.setattr(NativeViewers,'capability',lambda self,engine:{'engine':engine,'label':native_viewers.ENGINES[engine],'available':True,'reason':''})
    monkeypatch.setattr(native_viewers,'interpreter',lambda engine:Path('/fake/native/python'))
    def launch(args,**kwargs):
        proc=FakeProcess(args,**kwargs);processes.append(proc);return proc
    monkeypatch.setattr(native_viewers.subprocess,'Popen',launch)
    with TestClient(app) as client:
        cfg=client.post('/api/live-sources',json=live_config(run)).json();url='/api/live-sources/'+cfg['id']
        assert client.post(url+'/native-viewers/mujoco/start').status_code==400
        assert client.post(url+'/start').status_code==200
        assert client.post(url+'/native-viewers/mujoco/start').status_code==200
        wait_for(lambda:len(processes)==1)
        assert client.post(url+'/native-viewers/mujoco/start').status_code==200;assert len(processes)==1
        assert client.post(url+'/native-viewers/isaac/start').status_code==200
        wait_for(lambda:len(processes)==2)
        assert all(e['running'] for e in client.get(url+'/native-viewers').json())
        assert all(p.args[1:3]==['-m','collector.native_viewer'] for p in processes)
        assert all('shell' not in p.kwargs for p in processes)
        descriptors=[json.loads(Path(p.args[-1]).read_text()) for p in processes]
        assert descriptors[0]['scene']==descriptors[1]['scene'] and all(d['pose_url'].endswith('/native-pose') for d in descriptors)
        assert client.post(url+'/native-viewers/mujoco/stop').status_code==200
        assert processes[0].terminations==1 and processes[1].terminations==0
        assert app.state.live_manager.session(cfg['id']).active
        assert client.post(url+'/samples',json={'joints':{'hinge':.2},'base_pose':{'quaternion_xyzw':[0,0,0,1]}}).status_code==200
        assert client.get(url+'/native-pose').json()['joints']['hinge']==.2
        assert client.post(url+'/stop').status_code==200 and processes[1].terminations==1
        assert client.get(url+'/native-pose').json()['state']=='stopped'
        assert client.post(url+'/native-viewers/bad/start').status_code==400
    assert Path(run['data_file']).read_bytes()==before


def test_mapping_and_missing_desktop_prevent_launch(tmp_path,monkeypatch):
    from backend.live import LiveManager
    store,run=fixture_session(tmp_path);live=LiveManager(store);native=NativeViewers(store,live)
    cfg=live.save(live_config(run));session=live.start(cfg['id'])
    try:
        monkeypatch.delenv('DISPLAY',raising=False)
        with pytest.raises(ValueError,match='데스크톱'):native.start(cfg['id'],'mujoco',8765)
        assert native.jobs=={}
        monkeypatch.setattr(native,'capability',lambda engine:{'available':True})
        cfg['topics']={'lowstate':'/lowstate'};cfg['mapping_confirmed']=False
        monkeypatch.setattr(live,'config',lambda sid:cfg)
        with pytest.raises(ValueError,match='매핑'):native.start(cfg['id'],'mujoco',8765)
    finally:native.close();session.close()


def test_failed_asset_preparation_is_reported_without_starting_a_process(tmp_path,monkeypatch):
    from backend.live import LiveManager
    from collector import twin_model
    store,run=fixture_session(tmp_path);live=LiveManager(store);native=NativeViewers(store,live);cfg=live.save(live_config(run));session=live.start(cfg['id'])
    monkeypatch.setattr(native,'capability',lambda engine:{'engine':engine,'label':engine,'available':True})
    def fail(*args):raise ValueError('unmapped model')
    monkeypatch.setattr(twin_model,'prepare',fail)
    try:
        native.start(cfg['id'],'mujoco',8765);wait_for(lambda:native.jobs['mujoco']['state']=='failed')
        status=next(e for e in native.status(cfg['id']) if e['engine']=='mujoco')
        assert status['state']=='failed' and status['error']=='unmapped model' and not status['running']
        assert 'process' not in native.jobs['mujoco']
    finally:native.close();session.close()


def test_stop_during_preparation_cannot_spawn_after_stop(tmp_path,monkeypatch):
    from backend.live import LiveManager
    from collector import twin_model
    store,run=fixture_session(tmp_path);live=LiveManager(store);native=NativeViewers(store,live);cfg=live.save(live_config(run));session=live.start(cfg['id']);started=threading.Event();release=threading.Event()
    model,scene=twin_model.prepare(run['robot']['urdf'],tmp_path/'models',['hinge'])
    def slow(*args):started.set();assert release.wait(3);return model,scene
    monkeypatch.setattr(twin_model,'prepare',slow);monkeypatch.setattr(native,'capability',lambda engine:{'engine':engine,'label':engine,'available':True})
    try:
        native.start(cfg['id'],'mujoco',8765);assert started.wait(2);native.stop(cfg['id'],'mujoco');release.set();native.jobs['mujoco']['thread'].join(3)
        assert 'process' not in native.jobs['mujoco'] and not next(e for e in native.status(cfg['id']) if e['engine']=='mujoco')['running']
    finally:release.set();native.close();session.close()


def test_fast_sdk_exit_cannot_hide_failure_and_old_render_heartbeat_is_stale(tmp_path,monkeypatch):
    from backend.live import LiveManager
    store,run=fixture_session(tmp_path);live=LiveManager(store);native=NativeViewers(store,live);cfg=live.save(live_config(run))
    status_file=tmp_path/'status.json';proc=FakeProcess([])
    native.jobs['isaac']={'sid':cfg['id'],'state':'running','stop':threading.Event(),'process':proc,'status_file':status_file,'log':tmp_path/'log'}
    monkeypatch.setattr(native,'capability',lambda engine:{'engine':engine,'label':engine,'available':True})
    status_file.write_text(json.dumps({'state':'receiving','updated_at':time.time()-5}))
    assert next(e for e in native.status(cfg['id']) if e['engine']=='isaac')['state']=='stale'
    status_file.write_text(json.dumps({'state':'failed','error':'SDK camera error'}));proc.code=0
    value=next(e for e in native.status(cfg['id']) if e['engine']=='isaac')
    assert value['state']=='failed' and value['error']=='SDK camera error' and not value['running']


def test_high_frequency_pose_access_log_is_quiet_but_errors_remain_visible():
    import logging
    from backend.native_viewers import PoseAccessFilter
    def record(path,status):return logging.LogRecord('uvicorn.access',20,'',1,'%s %s %s %s %s',('local','GET',path,'1.1',status),None)
    filter=PoseAccessFilter()
    assert not filter.filter(record('/api/live-sources/test/native-pose',200))
    assert filter.filter(record('/api/live-sources/test/native-pose',404))
    assert filter.filter(record('/api/live-sources/test/native-viewers',200))


def test_slow_sdk_start_gets_reconnect_grace_without_freshening_old_data():
    reader=Reader.__new__(Reader);reader.started=time.monotonic()-100;reader.received=reader.started;reader.display_started=time.monotonic()
    assert not reader.disconnected()
    pose={'state':'receiving','joints':{'j':.5},'base_pose':{'quaternion_xyzw':[0,0,0,1]},'joint_age_s':{'j':0},'pose_age_s':0}
    assert quality(pose,['j'],100)=='stale'
    reader.display_started-=16;assert reader.disconnected()


def test_obj_material_groups_keep_every_triangle_and_body_part(tmp_path):
    import mujoco
    mesh=tmp_path/'parts.obj';mesh.write_text('''v 0 0 0
v 1 0 0
v 0 1 0
v 0 0 1
v 2 0 0
v 3 0 0
v 2 1 0
v 2 0 1
g first
usemtl one
f 1 3 2
f 1 2 4
f 1 4 3
f 2 3 4
g second
usemtl two
f 5 7 6
f 5 6 8
f 5 8 7
f 6 7 8
''')
    urdf=tmp_path/'robot.urdf';urdf.write_text('<robot name="parts"><link name="base"><visual><geometry><mesh filename="parts.obj"/></geometry></visual></link></robot>')
    before=mesh.read_bytes();path,_=prepare(urdf,tmp_path/'cache',[]);m=mujoco.MjModel.from_xml_path(str(path))
    assert m.mesh_facenum[0]==8 and len(np.unique(m.mesh_face))==8
    assert mesh.read_bytes()==before
