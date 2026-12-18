import json
import math
from copy import deepcopy

import numpy as np
import pytest
from backend.rerun_compat import RrdReader

from backend.robot import build_robot_rrd
from backend.sessions import import_session
from test_gazebo import fixture


def chunks(path):return list(RrdReader(path).stream().to_chunks())


def test_gray_scene_preserves_source_colors_and_invalidates_cached_render(tmp_path):
    store,root,p,doc=fixture(tmp_path)
    doc['robot']['scene_boxes']=[{'name':'wall','center':[0,0,1],'half_size':[2,.1,1],'color':[200,30,70]}]
    (root/'session.json').write_text(json.dumps(doc));run=import_session(store,root)
    before=deepcopy(run['robot']['scene_boxes']);colored=build_robot_rrd(store,run['id'],'0','0')
    run['robot']['scene_color_mode']='gray';store.save_run(run)
    gray=build_robot_rrd(store,run['id'],'0','0')
    assert gray!=colored and colored.exists()
    logged=next(c.to_record_batch() for c in chunks(gray) if c.entity_path.lstrip('/')=='environment/wall')
    # Rerun stores packed RGBA; compare the actual rendered color component.
    import rerun as rr
    expected=rr.Boxes3D(half_sizes=[[1,1,1]],colors=[[185,185,185]]).colors.as_arrow_array().to_pylist()
    assert logged['Boxes3D:colors'].to_pylist()[0]==expected
    assert store.run(run['id'])['robot']['scene_boxes']==before
    doc['robot']['scene_color_mode']='invalid';(root/'session.json').write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='색상'):import_session(store,root)


def test_recorded_continuous_rotor_angles_drive_four_distinct_joint_transforms(tmp_path):
    store,root,p,doc=fixture(tmp_path)
    links=['<link name="base"/>'];joints=[];names=[]
    for i in range(4):
        links.append(f'<link name="rotor_{i}"><visual><geometry><box size=".3 .02 .01"/></geometry></visual></link>')
        joints.append(f'<joint name="rotor_{i}_joint" type="continuous"><parent link="base"/><child link="rotor_{i}"/><origin xyz="{i*.1} 0 0"/><axis xyz="0 0 1"/></joint>')
        names.append(f'rotor/{i}/angle')
    (root/'drone.urdf').write_text('<robot name="quad">'+''.join(links+joints)+'</robot>')
    with (root/'trace.csv').open('w') as f:
        f.write('env_id,episode_id,step,time_s,x,y,z,qx,qy,qz,qw,'+','.join(names)+'\n')
        for step,t in enumerate([0,.06,.12]):
            angles=[(1 if i<2 else -1)*step*.7 for i in range(4)]
            f.write(f'0,0,{step},{t},0,0,1,0,0,0,1,'+','.join(map(str,angles))+'\n')
    doc['robot']['joints']=[{'name':f'rotor_{i}_joint','label':f'프로펠러 {i+1}','position':n} for i,n in enumerate(names)]
    doc['robot']['scene_color_mode']='gray';(root/'session.json').write_text(json.dumps(doc))
    run=import_session(store,root);logged=chunks(build_robot_rrd(store,run['id'],'0','0'))
    for i in range(4):
        batch=next(c.to_record_batch() for c in logged if c.entity_path.lstrip('/')==f'robot/joints/rotor_{i}_joint')
        rotations=np.asarray(batch['Transform3D:quaternion'].to_pylist()).reshape(-1,4)
        angle=(1 if i<2 else -1)*1.4
        assert batch['step'].to_pylist()==[0,1,2]
        assert np.allclose(rotations[-1],[0,0,math.sin(angle/2),math.cos(angle/2)],atol=1e-6)
        assert not np.allclose(rotations[0],rotations[-1])
