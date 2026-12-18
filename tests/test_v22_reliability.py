import json,os,time,threading,queue
from pathlib import Path
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend.rerun_compat import RrdReader
from backend.app import create_app
from backend.core import digest,Store
from backend.live import LiveManager
from backend.live_capture import LiveCapture
from backend.robot import build_robot_rrd
from backend.recordings import sensor_frames
from backend.sensor_quality import sensor_quality
from backend.workspace_backup import create_backup,restore_backup
from backend.workspace_tree import get_workspace
from backend.sessions import save_annotation,annotations
from test_v17_live_figures import live_config
from test_v21_replay_scene import spatial_fixture


def test_sensor_clock_never_uses_future_and_quality_matches(tmp_path):
    store,run=spatial_fixture(tmp_path)
    assert not sensor_frames(store,run['id'],'0','0',0)['frames']
    assert sensor_quality(store,run['id'],kind='pointcloud',sensor_id='cloud',step=0)['available'] is False
    assert sensor_frames(store,run['id'],'0','0',2)['frames'][0]['step']==1
    assert sensor_quality(store,run['id'],kind='pointcloud',sensor_id='cloud',step=2)['frame_step']==1


def test_frozen_scene_contains_measured_joint_pose_and_expires_explicitly(tmp_path):
    store,run=spatial_fixture(tmp_path);m=LiveManager(store);s=m.start(m.save(live_config(run))['id'])
    try:
        s.ingest({'joints':{'hinge':.37},'base_pose':{'position':[1,2,.4],'quaternion_xyzw':[.1,0,0,.995]}})
        s.publish_latest(force=True);at=s.tick;frozen=s.frozen_scene(at)
        s.ingest({'joints':{'hinge':.8},'sequence':2,'base_pose':{'position':[3,4,.4],'quaternion_xyzw':[0,0,0,1]}});s.publish_latest(force=True)
        assert s.frozen_scene(at)[0]==frozen[0] and frozen[0]!=s.latest_pose
        path=tmp_path/'frozen.rrd';path.write_bytes(frozen[0]);chunks=list(RrdReader(path).stream().to_chunks())
        body=next(c.to_record_batch() for c in chunks if c.entity_path.lstrip('/')=='robot/base_pose')
        assert np.allclose(body['Transform3D:translation'].to_pylist()[-1],[[1,2,.4]])
        with pytest.raises(ValueError,match='보존 범위'):s.frozen_scene(0)
        assert s.pose_history_bytes<=16*1024**2 and s.sensor_history_bytes<=16*1024**2
    finally:s.close()


def test_per_stream_freshness_detects_partial_stall_and_null_is_preserved(tmp_path):
    store,run=spatial_fixture(tmp_path);m=LiveManager(store);s=m.start(m.save(live_config(run))['id'])
    try:
        s.ingest({'stream':'lowstate','joints':{'hinge':.2},'signals':{'joint/hinge/torque':None}})
        s.joint_received['hinge']-=10
        s.ingest({'stream':'odom','base_pose':{'position':[1,2,.4],'quaternion_xyzw':[0,0,0,1]}})
        f=s.status()['freshness'];assert f['joints']['state']=='stale' and f['joints']['fresh_count']==0 and f['pose']['state']=='fresh'
        assert f['points']['state']=='missing' and s.samples[0]['signals']['joint/hinge/torque'] is None
    finally:s.close()


def test_restored_sensor_can_be_retried_without_changing_sources(tmp_path):
    store,run=spatial_fixture(tmp_path);source=Path(run['sensor_frames'][0]['file']['path']);original=source.read_bytes();source.unlink()
    output=build_robot_rrd(store,run['id'],'0','0');source.write_bytes(original)
    assert json.loads(output.with_suffix('.metrics.json').read_text())['sensor_errors']
    with pytest.raises(ValueError,match='2초'):build_robot_rrd(store,run['id'],'0','0',retry=True)
    os.utime(output,(time.time()-3,time.time()-3))
    build_robot_rrd(store,run['id'],'0','0',retry=True)
    assert not json.loads(output.with_suffix('.metrics.json').read_text())['sensor_errors'] and source.read_bytes()==original


def test_selected_capture_saves_original_values_clocks_and_registered_points(tmp_path):
    store,run=spatial_fixture(tmp_path);m=LiveManager(store);cfg=live_config(run)|{'points_transform_confirmed':True,'points_frame':'lidar','points_to_base_translation':[.2,0,0],'points_to_base_quaternion_xyzw':[0,0,0,1]};s=m.start(m.save(cfg)['id'])
    try:
        s.capture=LiveCapture(s,'선택한 연구 기록')
        s.ingest({'stream':'odom','source_time':12.,'clock_id':'same','sequence':1,'base_pose':{'position':[1,2,.4],'quaternion_xyzw':[0,0,0,1]}})
        s.ingest({'stream':'lowstate','source_time':12.,'clock_id':'same','sequence':1,'joints':{'hinge':.25},'signals':{'joint/hinge/torque':3.}})
        raw=np.array([[1,0,0]],dtype='<f4');s.sensor('points',raw.tobytes(),'lidar',12.,'same')
        s.ingest({'stream':'lowstate','source_time':12.02,'clock_id':'same','sequence':2,'joints':{'hinge':.3}})
        s.capture.stop();assert s.capture.done.wait(5);assert not s.capture.error,s.capture.error
        saved=store.run(s.capture.run_id);table=store.table(saved['id']).to_pydict()
        assert saved['name']=='선택한 연구 기록' and table['joint/hinge/position'][1:]==[.25,.3]
        assert saved['metadata']['policy_association'].startswith('user_selected')
        assert saved['robot']['base_pose'] and saved['sensor_frames'][0]['clock_id']=='same'
        frame=saved['sensor_frames'][0]
        assert np.load(frame['original_file']['path'])==pytest.approx(raw)
        assert np.allclose(np.load(frame['file']['path']),[[2.2,2,.4]])
        assert frame['step']<table['_step'][-1]
        assert build_robot_rrd(store,saved['id'],'0','0').exists()
    finally:s.close()


def test_sensor_sender_cannot_block_joint_delivery(monkeypatch):
    from collector.ros2_live import Sender
    from types import SimpleNamespace as NS
    entered=threading.Event();release=threading.Event();state=threading.Event()
    def send(self,path,body,query=None):
        if path.startswith('/sensors'):entered.set();release.wait(2)
        else:state.set()
        return {}
    monkeypatch.setattr(Sender,'request',send);monkeypatch.setattr(Sender,'sensor_blob',lambda self,kind,msg:(b'points','lidar',1.,'same'))
    monkeypatch.setattr('collector.ros2_live.mapping.policy',lambda *args:{'stream':'policy','signals':{}})
    sender=Sender('http://localhost','isolated',{'sensor_hz':10,'state_hz':50})
    try:
        sender.offer('points',NS(data=b'p'),1);assert entered.wait(1)
        sender.offer('policy',NS(),1);assert state.wait(.5),'State was blocked behind a sensor request'
        for i in range(100):sender.offer('points',NS(data=b'p'),i+2)
        assert sender.sensor_queues['points'].qsize()<=1
    finally:release.set();sender.close()


def test_portable_backup_restores_trace_assets_bookmarks_and_folders(tmp_path):
    store,run=spatial_fixture(tmp_path/'original');before=store.table(run['id']).to_pydict()
    save_annotation(store,run['id'],{'step':1,'label':'관심 위치','focus':{'joint':'hinge','fields':['p'],'smoothing':0,'columns':'2'}})
    workspace=get_workspace(store);originals={f['path']:digest(Path(f['path'])) for f in [run['source'],run['robot']['source'],* [f['file'] for f in run['sensor_frames']]]}
    archive=create_backup(store,tmp_path/'workspace.cvr.zip');restored=restore_backup(archive,tmp_path/'restored')
    assert restored.table(run['id']).to_pydict()==before
    assert annotations(restored,run['id'],'0','0')[0]['label']=='관심 위치'
    assert get_workspace(restored)['nodes']==workspace['nodes']
    for f in restored.run(run['id'])['sensor_frames']:assert Path(f['file']['path']).exists()
    assert str(restored.root) in restored.run(run['id'])['robot']['urdf']
    assert all(digest(Path(p))==sha for p,sha in originals.items())
    # Prove the restored workspace is not silently using paths on the old PC.
    (tmp_path/'original').rename(tmp_path/'original-unavailable')
    assert restored.table(run['id']).to_pydict()==before
    assert build_robot_rrd(restored,run['id'],'0','0').exists()
    with pytest.raises(ValueError,match='새 폴더'):restore_backup(archive,restored.root)


def test_capture_api_saves_camera_and_shutdown_finishes_opted_in_recording(tmp_path):
    import io
    from PIL import Image
    store,run=spatial_fixture(tmp_path);app=create_app(store.root)
    with TestClient(app) as c:
        config=c.post('/api/live-sources',json=live_config(run)).json();url='/api/live-sources/'+config['id'];c.post(url+'/start')
        assert c.post(url+'/capture/start',json={'label':'카메라 포함 기록'}).status_code==200
        assert c.post(url+'/capture/start',json={}).status_code==400
        c.post(url+'/samples',json={'joints':{'hinge':.4},'sequence':1})
        png=io.BytesIO();Image.new('RGB',(4,4),(50,100,150)).save(png,format='PNG')
        assert c.post(url+'/sensors/image?frame_id=camera',content=png.getvalue()).status_code==200
        c.post(url+'/samples',json={'joints':{'hinge':.5},'sequence':2})
        c.post(url+'/stop')
        capture=c.get(url+'/capture').json();assert capture['state']=='saved',capture
        r=store.run(capture['run_id']);assert r['sensor_frames'][0]['kind']=='image'
        assert Path(r['sensor_frames'][0]['file']['path']).read_bytes()==png.getvalue()


def test_cache_cleanup_preserves_registered_originals_and_recent_files(tmp_path):
    from backend.cache_management import prune_cache
    store,run=spatial_fixture(tmp_path);root=store.root/'rrd';old=root/'old.rrd';old.write_bytes(b'cached'*100);protected=root/'original.rrd';protected.write_bytes(b'original'*100);store.register_file('p',protected)
    recent=root/'recent.rrd';recent.write_bytes(b'recent')
    for path in [old,protected]:os.utime(path,(0,0))
    result=prune_cache(store,budget=0,min_age=60)
    assert result['removed']==1 and not old.exists() and protected.exists() and recent.exists()
