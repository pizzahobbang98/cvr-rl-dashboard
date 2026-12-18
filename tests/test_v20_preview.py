import time
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.core import digest
from backend.live import LiveManager
from backend.live_preview import catalog,PreviewData,sensor_coordinates
from collector.live_pose import matrix
from test_v4_analysis import fixture_session
from test_v17_live_figures import live_config


def preview_fixture(tmp_path):
    store,run=fixture_session(tmp_path)
    raw=store.table(run['id']).to_pydict();n=len(raw['_step'])
    for name,value in [('base/x',1.),('base/y',2.),('base/qx',0.),('base/qy',0.),('base/qz',0.),('base/qw',1.)]:
        raw[name]=[value]*n;run['signals'].append({'name':name,'unit':'m' if name in ['base/x','base/y'] else ''})
    run['robot']['base_pose']={'position':['base/x','base/y','base/z'],'quaternion_xyzw':['base/qx','base/qy','base/qz','base/qw']}
    store.save_run(run,raw)
    return store,run


def test_sensor_roundtrip_uses_matching_pose_and_mount_without_changing_source():
    world=np.array([[1,2,3],[2,-1,.5]],dtype=float);before=world.copy()
    pose={'position':[.3,.4,.5],'quaternion_xyzw':[.2,.1,.3,.9]};t=np.array([.28,0,-.02]);q=[0,.99,0,.13]
    local=sensor_coordinates(world,pose,t,q)
    recovered=(local@matrix(q).T+t)@matrix(pose['quaternion_xyzw']).T+pose['position']
    assert recovered==pytest.approx(world,abs=1e-6)
    assert np.array_equal(world,before)


def test_preview_reuses_original_values_times_and_canonical_joint_fields(tmp_path):
    store,run=preview_fixture(tmp_path);entry=catalog(store,'p')[0];data=PreviewData(store,entry,{})
    events=[e for e in data.events if e[1]=='state']
    assert [e[0] for e in events]==pytest.approx([0,.02,.04])
    assert [e[2]['source_time'] for e in events]==pytest.approx([0,.02,.04])
    assert [e[2]['signals']['joint/hinge/position'] for e in events]==pytest.approx([.1,.2,.3])
    assert 'joint/hinge/torque' not in events[0][2]['signals']
    assert all(e[2]['base_pose']['position'][:2]==[1,2] for e in events)
    assert data.config['preview']['no_robot_connection']


def test_preview_lifecycle_is_ephemeral_and_preserves_real_configuration(tmp_path):
    store,run=preview_fixture(tmp_path);before=digest(__import__('pathlib').Path(run['data_file']))
    app=create_app(store.root)
    with TestClient(app) as client:
        real=client.post('/api/live-sources',json=live_config(run)|{'source_type':'real_robot'}).json()
        db_before=app.state.live_manager.config(real['id'])
        response=client.post('/api/live-preview/start',json={'policy_id':'p'});assert response.status_code==200,response.text
        config=response.json();sid=config['id'];runtime=app.state.live_manager.session(sid)
        assert not runtime.samples  # The beginning is held until the 3D channel is ready.
        runtime.viewer_count=1
        deadline=time.monotonic()+1
        while len(runtime.samples)<4 and time.monotonic()<deadline:time.sleep(.005)
        assert len(runtime.samples)>=4
        assert runtime.status()['preview']['loop']>=2
        assert all(f['producer_id']=='saved-preview' for f in runtime.samples)
        assert client.post('/api/live-preview/start',json={'policy_id':'p'}).json()['id']==sid
        assert client.post('/api/live-preview/start',json={'policy_id':'p','dataset_id':'run:unknown'}).status_code==400
        with store.connect() as c:assert c.execute('SELECT count(*) FROM live_sources').fetchone()[0]==1
        assert client.post('/api/live-sources/'+sid+'/stop').status_code==200
        assert not runtime.active and not app.state.live_manager.previews
        assert app.state.live_manager.config(real['id'])==db_before
    assert digest(__import__('pathlib').Path(run['data_file']))==before


def test_preview_stops_when_unobserved_and_restart_replaces_old_worker(tmp_path):
    store,run=preview_fixture(tmp_path);manager=LiveManager(store);first=manager.start_preview('p');sid=first['id']
    old=manager.sessions[sid];driver=manager.previews[sid]
    replacement=manager.start_preview('p',restart=True)
    assert replacement['id']!=sid and not old.active and not driver.thread.is_alive()
    sid=replacement['id'];s=manager.sessions[sid];s.last_viewer_seen-=121
    deadline=time.monotonic()+1
    while s.active and time.monotonic()<deadline:time.sleep(.005)
    assert not s.active
    manager.stop_preview(sid)


def test_registered_points_are_frozen_at_capture_pose_and_raw_points_remain_available(tmp_path):
    from backend.rerun_compat import RrdReader
    store,run=fixture_session(tmp_path);manager=LiveManager(store)
    config=live_config(run)|{'points_transform_confirmed':True,'points_frame':'lidar','points_to_base_translation':[.2,0,0],'points_to_base_quaternion_xyzw':[0,0,0,1]}
    session=manager.start(manager.save(config)['id'])
    try:
        session.ingest({'source_time':1.,'clock_id':'shared_header','base_pose':{'position':[1,2,3],'quaternion_xyzw':[0,0,0,1],'frame_id':'odom'}})
        session.sensor('points',np.array([[1,0,0]],dtype='<f4').tobytes(),'lidar',1.,'shared_header')
        assert session.status()['streams']['points']['alignment']=='world_at_capture_time'
        path=tmp_path/'points.rrd';path.write_bytes(session.latest_sensors['points'])
        chunks={c.entity_path.lstrip('/'):c.to_record_batch() for c in RrdReader(path).stream().to_chunks()}
        assert chunks['sensors/points']['Points3D:positions'].to_pylist()[-1][0]==pytest.approx([2.2,2,3])
        assert chunks['sensors/points']['CoordinateFrame:frame'].to_pylist()[-1]==['odom']
        assert chunks['sensors/raw_points']['Points3D:positions'].to_pylist()[-1][0]==pytest.approx([1,0,0])
        # A new body pose changes the robot tree, not the previous world's point frame.
        session.ingest({'sequence':2,'source_time':1.1,'clock_id':'shared_header','base_pose':{'position':[2,2,3],'quaternion_xyzw':[0,0,0,1],'frame_id':'odom'}})
        assert session.latest_sensors['points']==path.read_bytes()
        session.last_sensor_publish.clear()
        session.sensor('points',np.array([[1,0,0]],dtype='<f4').tobytes(),'lidar',5.,'shared_header')
        assert session.status()['streams']['points']['alignment']=='awaiting_matching_pose'
    finally:session.close()
