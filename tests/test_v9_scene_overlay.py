import numpy as np
import pyarrow as pa
import pytest
from backend.scene_logging import aligned_height_points,log_recorded_scene


def test_world_grid_references_the_exact_relative_input_and_preserves_negative_values():
    relative=np.array([[0.,-.07],[0.,-.07]])
    xyz=np.array([[[.4,-.2,0.],[.6,-.2,-.07]],[[.4,.2,0.],[.6,.2,-.07]]])
    values={'elevation_m':relative,'world_xyz':xyz,'reference_height_m':np.array(0.)}
    assert np.array_equal(aligned_height_points(values),xyz.reshape(-1,3))
    shifted=xyz.copy();shifted[:,:,2]-=.07
    values.update(world_xyz=shifted,reference_height_m=np.array(-.07))
    assert np.array_equal(aligned_height_points(values),shifted.reshape(-1,3))
    with pytest.raises(ValueError):aligned_height_points(values|{'reference_height_m':np.array(0.)})
    with pytest.raises(ValueError):aligned_height_points(values|{'world_xyz':xyz[:1]})
    bad=shifted.copy();bad[0,0,0]=np.nan
    with pytest.raises(ValueError):aligned_height_points(values|{'world_xyz':bad})


def test_sensor_recording_contains_the_same_urdf_pose_terrain_and_aligned_grid(tmp_path):
    import rerun as rr
    from backend.core import Store
    from backend.recordings import build_rrd
    store=Store(tmp_path/'data');urdf=tmp_path/'robot.urdf'
    urdf.write_text('<robot name="test"><link name="base"><visual><geometry><box size=".2 .1 .1"/></geometry></visual></link></robot>')
    run={'id':'r','policy_id':'p','rows':2,'signals':[{'name':'px'},{'name':'py'},{'name':'pz'},{'name':'qx'},{'name':'qy'},{'name':'qz'},{'name':'qw'}],
         'robot':{'urdf':str(urdf),'model_signature':'test','root_link':'base','joints':[],
                  'base_pose':{'position':['px','py','pz'],'quaternion_xyzw':['qx','qy','qz','qw']},
                  'scene_boxes':[{'name':'one_step','center':[0,0,-.1],'half_size':[.5,.5,.1]}]},
         'metadata':{'sensor_world_overlay':{'verified':True}}}
    store.save_run(run,{'_step':[0,1],'_time':[0.,.02],'_env':['0','0'],'_episode':['0','0'],
                        'px':[0.,.1],'py':[0.,0.],'pz':[.4,.4],'qx':[0.,0.],'qy':[0.,0.],'qz':[0.,0.],'qw':[1.,1.]})
    path=tmp_path/'grid.npz';np.savez(path,elevation_m=np.array([[0.,-.07]]),world_xyz=np.array([[[.4,0,0],[.6,0,-.07]]]),reference_height_m=0.,x=[0.],y=[0.,.1])
    file=store.register_file('p',path)
    run['sensor_frames']=[{'id':'height','kind':'elevation','role':'policy_input','frame_id':'world','file':file,'env':'0','episode':'0','step':0}];store.save_run(run)
    output=build_rrd(store,'r','0','0','elevation','height')
    from backend.rerun_compat import RrdReader
    reader=RrdReader(output)
    paths={str(chunk.entity_path).lstrip('/') for chunk in reader.stream().to_chunks()}
    assert 'robot/base_pose' in paths and 'environment/one_step' in paths and 'sensors/height/points' in paths
    # Restore the original relative grid as a separate view, never a scene
    # with a hidden mesh but still-world coordinates.
    points_output=build_rrd(store,'r','0','0','elevation','height',view='points')
    assert points_output!=output
    chunks=list(RrdReader(points_output).stream().to_chunks())
    point_paths={str(chunk.entity_path).lstrip('/') for chunk in chunks}
    assert 'sensors/height/points' in point_paths
    assert not any(path.startswith(('robot','environment')) for path in point_paths)
    positions=[]
    for chunk in chunks:
        if str(chunk.entity_path).lstrip('/')!='sensors/height/points':continue
        batch=chunk.to_record_batch()
        for name in batch.schema.names:
            if name=='Points3D:positions':
                for row in batch.column(name).to_pylist():positions.extend(row or [])
    assert np.allclose(positions,[[0.,0.,0.],[0.,.1,-.07]])
    assert build_rrd(store,'r','0','0','elevation','height')==output
    with pytest.raises(ValueError,match='표시 방식'):build_rrd(store,'r','0','0',view='unknown')
    from fastapi.testclient import TestClient
    from backend.app import create_app
    client=TestClient(create_app(store.root))
    assert client.get('/api/runs/r/recording.rrd?view=points').status_code==200
    assert client.get('/api/runs/r/recording.rrd?view=unknown').status_code==400
    run['sensor_frames'][0]['frame_id']='relative';store.save_run(run)
    with pytest.raises(ValueError,match='세계 좌표'):build_rrd(store,'r','0','0','elevation','height')
