import json
import numpy as np
import pytest
from backend.rerun_compat import RrdReader
from backend.sessions import import_session
from backend.robot import build_robot_rrd
from backend.recordings import build_rrd
from test_gazebo import fixture

def test_session_sensor_frames_share_execution_clock_and_cannot_escape_root(tmp_path):
    store,root,policy,doc=fixture(tmp_path)
    np.save(root/'depth.npy',np.ones((3,4),np.float32))
    doc['sensor_frames']=[{'kind':'depth','id':'rear','path':'depth.npy','step':1,'time_s':.12,
        'env':'0','episode':'0','depth_units_per_meter':1.,'meter':1.,'frame_id':'camera'}]
    (root/'session.json').write_text(json.dumps(doc));run=import_session(store,root)
    assert run['sensor_frames'][0]['step']==1
    assert run['sensor_frames'][0]['file']['sha256']
    assert build_rrd(store,run['id'],'0','0','depth','rear').stat().st_size>100
    before=len(store.runs(policy['id']))
    doc['sensor_frames'][0]['step']=99;(root/'session.json').write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='센서 시점'):import_session(store,root)
    assert len(store.runs(policy['id']))==before
    doc['sensor_frames'][0].update(step=1,path='../outside.npy');np.save(root.parent/'outside.npy',np.ones((2,2)))
    (root/'session.json').write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='범위'):import_session(store,root)

def test_recorded_person_mesh_is_created_only_after_pose_exists(tmp_path):
    store,root,policy,doc=fixture(tmp_path)
    np.savez(root/'person.npz',vertices=np.array([[0,0,0],[1,0,0],[0,0,1.8]],np.float32),triangles=np.array([[0,1,2]],np.uint32))
    names=['person/'+s for s in ['x','y','z','qx','qy','qz','qw']]
    with (root/'trace.csv').open('w') as f:
        f.write('env_id,episode_id,step,time_s,x,y,z,qx,qy,qz,qw,'+','.join(names)+'\n')
        f.write('0,0,0,0,0,0,0,0,0,0,1,'+','.join(['']*7)+'\n')
        f.write('0,0,1,.12,0,0,1,0,0,0,1,3,0,0,0,0,0,1\n')
    doc['robot']['scene_meshes']=[{'name':'person','file':'person.npz','pose':{
        'position':names[:3],'quaternion_xyzw':names[3:]}}]
    (root/'session.json').write_text(json.dumps(doc));run=import_session(store,root)
    chunks=list(RrdReader(build_robot_rrd(store,run['id'],'0','0')).stream().to_chunks())
    transform=next(c.to_record_batch() for c in chunks if c.entity_path.lstrip('/')=='environment/person_pose')
    assert transform['step'].to_pylist()==[1]
    assert np.allclose(np.array(transform['Transform3D:translation'].to_pylist()).reshape(-1,3),[[3,0,0]])
    doc['robot']['scene_meshes'][0]['pose']['position'][0]='unknown'
    (root/'session.json').write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='자세 신호'):import_session(store,root)
