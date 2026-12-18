from copy import deepcopy
import numpy as np
import pytest
from fastapi.testclient import TestClient
from backend.rerun_compat import RrdReader
from backend.app import create_app
from backend.core import digest
from backend.robot import build_robot_rrd,robot_selection_patch
from backend.replay_scene import scene_info,view_patch
from test_v20_preview import preview_fixture


def spatial_fixture(tmp_path):
    store,run=preview_fixture(tmp_path)
    point=tmp_path/'cloud.npy';np.save(point,np.array([[1,2,0],[2,3,0]],dtype=np.float32))
    grid=tmp_path/'height.npz';np.savez(grid,x=[0.],y=[0.,.1],elevation_m=[[0.,-.07]],world_xyz=[[[1.,2.,0.],[1.,2.1,-.07]]],reference_height_m=0.)
    run['metadata']={'sensor_world_overlay':{'verified':True},'time_alignment':'recorded_step'}
    run['sensor_frames']=[{'id':name,'kind':kind,'env':'0','episode':ep,'step':step,'role':'policy_input' if kind=='elevation' else 'simulation_sensor','frame_id':'world','file':store.register_file('p',path)} for name,kind,ep,step,path in [('cloud','pointcloud','0',1,point),('height','elevation','0',1,grid),('other','pointcloud','1',0,point)]]
    store.save_run(run)
    return store,run


def chunks(path):return list(RrdReader(path).stream().to_chunks())


def test_recorded_views_keep_one_recording_and_patches_do_not_resend_geometry(tmp_path):
    store,run=spatial_fixture(tmp_path);before=digest(__import__('pathlib').Path(run['data_file']))
    base=build_robot_rrd(store,run['id'],'0','0');stamp=base.stat().st_mtime_ns;entry=RrdReader(base).recordings()[0]
    info=scene_info(run,'0','0');assert len(info['sensors'])==2
    sizes=[]
    for mode in ['robot','points','coordinates','combined']:
        payload=view_patch(store,run['id'],'0','0',mode,False,step=1,sensor=info['sensors'][0]['key']);sizes.append(len(payload))
        path=tmp_path/f'{mode}.rrd';path.write_bytes(payload);reader=RrdReader(path)
        assert not reader.recordings()  # Only a blueprint; never creates a second data recording.
        blueprint=reader.blueprints()[0];assert blueprint.application_id==entry.application_id
        patch_chunks=list(reader.stream(store=blueprint).to_chunks())
        assert all(not any('blob' in n or 'Points3D:' in n or 'Mesh3D:' in n or 'Asset3D:' in n for n in c.to_record_batch().schema.names) for c in patch_chunks)
    assert max(sizes)<64000
    assert build_robot_rrd(store,run['id'],'0','0')==base and base.stat().st_mtime_ns==stamp
    assert digest(__import__('pathlib').Path(run['data_file']))==before
    # A color patch still targets this same combined recording, not a second scene.
    color=tmp_path/'color.rrd';color.write_bytes(robot_selection_patch(store,run['id'],'0','0','hinge',incremental=True))
    assert RrdReader(color).recordings()[0].recording_id==entry.recording_id


def test_raw_grid_and_aligned_points_remain_different_and_never_log_future_data_as_static(tmp_path):
    store,run=spatial_fixture(tmp_path);info=scene_info(run,'0','0')
    output=build_robot_rrd(store,run['id'],'0','0');logged=chunks(output)
    height=next(s for s in info['sensors'] if s['kind']=='elevation');root='replay_sensors/'+height['key']
    native=next(c.to_record_batch() for c in logged if c.entity_path.lstrip('/')==root+'/raw/points')
    world=next(c.to_record_batch() for c in logged if c.entity_path.lstrip('/')==root+'/world/points')
    assert np.allclose(native['Points3D:positions'].to_pylist()[-1],[[0,0,0],[0,.1,-.07]])
    assert np.allclose(world['Points3D:positions'].to_pylist()[-1],[[1,2,0],[1,2.1,-.07]])
    assert native['step'].to_pylist()==[1] and world['step'].to_pylist()==[1]
    assert native['CoordinateFrame:frame'].to_pylist()[-1]!=world['CoordinateFrame:frame'].to_pylist()[-1]
    assert not any(scene_info(run,'0','1')['sensors'][0]['key'] in c.entity_path for c in logged)
    follow=next(c.to_record_batch() for c in logged if c.entity_path.lstrip('/')=='tf/replay_view_origin')
    assert 'Transform3D:quaternion' not in follow.schema.names
    assert np.allclose(follow['Transform3D:translation'].to_pylist()[0],[[1,2,.32]])


def test_missing_sensor_reference_and_wrong_episode_are_explained_and_rejected(tmp_path):
    store,run=spatial_fixture(tmp_path)
    info=scene_info(run,'0','2');assert not info['views']['points'] and not info['views']['combined']
    assert '기록' in info['points_reason']
    for changes in [{'time_alignment':'not_aligned'},{'sensor_world_overlay':{'verified':False}}]:
        changed=deepcopy(run);changed['metadata'].update(changes);store.save_run(changed)
        assert all(not s['combined'] for s in scene_info(changed,'0','0')['sensors'])
        with pytest.raises(ValueError,match='정합'):view_patch(store,run['id'],'0','0','combined')
    store.save_run(run)
    with pytest.raises(ValueError,match='없는 센서'):view_patch(store,run['id'],'0','0','points',sensor='other-episode')
    with pytest.raises(ValueError,match='3D 보기'):view_patch(store,run['id'],'0','0','unknown')
    raw=store.table(run['id']).to_pydict();run['robot']['base_pose']={};store.save_run(run,raw)
    assert not scene_info(run,'0','0')['views']['combined']


def test_display_endpoints_enforce_environment_and_allow_only_verified_overlay(tmp_path):
    store,run=spatial_fixture(tmp_path)
    with TestClient(create_app(store.root)) as client:
        prefix=f'/api/runs/{run["id"]}/robot'
        info=client.get(prefix+'?env=0&episode=0').json();assert info['scene']['views']['combined']
        assert client.post(prefix+'/view?env=0&episode=0&mode=combined&step=1').status_code==200
        assert client.post(prefix+'/view?env=0&episode=0&mode=points&sensor=invalid').status_code==400
        assert client.post(prefix+'/view?env=0&episode=0&mode=robot',headers={'Origin':'https://elsewhere.invalid'}).status_code==403
        assert client.post(prefix+'/view?env=0&mode=robot').status_code==400


def test_missing_sensor_file_keeps_valid_robot_pose_and_explicitly_clears_bad_frame(tmp_path):
    store,run=spatial_fixture(tmp_path)
    path=__import__('pathlib').Path(run['sensor_frames'][0]['file']['path']);path.unlink()
    output=build_robot_rrd(store,run['id'],'0','0');logged=chunks(output)
    assert any(c.entity_path.lstrip('/')=='robot/base_pose' for c in logged)
    info=scene_info(run,'0','0');key=next(s['key'] for s in info['sensors'] if s['kind']=='pointcloud')
    assert any(c.entity_path.lstrip('/')=='replay_sensors/'+key and any('Clear:' in n for n in c.to_record_batch().schema.names) for c in logged)
    with TestClient(create_app(store.root)) as client:
        data=client.get(f'/api/runs/{run["id"]}/robot/scene-status?env=0&episode=0').json()
        assert data['sensor_loaded'][key]==0 and data['sensor_errors'][0]['step']==1
