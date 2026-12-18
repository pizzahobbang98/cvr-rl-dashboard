import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.controllers import import_controller
from backend.core import Store,digest
from backend.identity import execution_identity
from backend.robot import build_robot_rrd,selection_parts
from backend.sessions import import_session
from backend.workspace_tree import get_workspace
from test_experience import make_video


def fixture(tmp_path):
    store=Store(tmp_path/'data');root=store.root/'gazebo';root.mkdir()
    (root/'flight.py').write_text('# actual conventional controller source\n')
    (root/'stack.json').write_text('{"firmware":"PX4"}')
    controller={'schema_version':1,'kind':'controller','name':'PX4','code':'flight.py',
        'execution_stack':[{'name':'firmware','path':'stack.json'}],'config':{}}
    (root/'controller.json').write_text(json.dumps(controller))
    p=import_controller(store,root)
    (root/'trace.csv').write_text('env_id,episode_id,step,time_s,x,y,z,qx,qy,qz,qw\n0,0,0,0,0,0,0,0,0,0,1\n0,0,1,.12,0,0,1,0,0,0,1\n')
    (root/'drone.urdf').write_text('<robot name="drone"><link name="base"><visual><geometry><box size=".3 .3 .1"/></geometry></visual></link></robot>')
    make_video(root/'camera.webm')
    doc={'schema_version':1,'policy_id':p['id'],'controller_sha256':p['controller_source']['sha256'],
        'execution_identity':execution_identity(p),'trace':'trace.csv','robot':{'urdf':'drone.urdf',
        'base_pose':{'position':['x','y','z'],'quaternion_xyzw':['qx','qy','qz','qw']}},
        'media':[{'path':'camera.webm','source':'Gazebo','fps':50,'duration':.04,'start_time':0,
            'frame_times':[0,.12],'time_mapping':'per_frame_sensor_header'}]}
    (root/'session.json').write_text(json.dumps(doc));return store,root,p,doc


def test_controller_identity_does_not_accept_learned_model_digest(tmp_path):
    store,root,p,doc=fixture(tmp_path)
    assert 'model_source' not in p and p['controller_source']['sha256']==digest(root/'flight.py')
    assert 'model_sha256' not in execution_identity(p)
    doc['model_sha256']=doc.pop('controller_sha256');(root/'session.json').write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='제어 코드 SHA256'):import_session(store,root)
    assert not store.runs(p['id'])
    doc['controller_sha256']=doc.pop('model_sha256');p['config']={'deployment':{'side_m':3}};store.save_policy(p)
    (root/'session.json').write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='execution_identity'):import_session(store,root)
    assert not store.runs(p['id'])


def test_rl_identity_fingerprint_is_backward_compatible():
    p={'model_source':{'sha256':'abc'},'config':{}}
    original={'version':1,'model_sha256':'abc','components':[],'deployment':{},
        'runtime_contract':{},'control_dt':None,'source_hashes':{}}
    expected=hashlib.sha256(json.dumps(original,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
    assert execution_identity(p)['fingerprint']==expected


def test_gazebo_timed_video_body_replay_and_saved_source_use_common_routes(tmp_path):
    store,root,p,doc=fixture(tmp_path);run=import_session(store,root)
    assert run['identity_validation']['status']=='full_stack_verified'
    assert run['media'][0]['frame_times']==[0,.12]
    assert run['media'][0]['validation']['status']=='decoded_and_time_range_verified'
    assert selection_parts(run)[0]['name']=='__body__'
    assert build_robot_rrd(store,run['id'],'0','0').stat().st_size>100
    client=TestClient(create_app(store.root));target={'policy_id':p['id'],'view':'signals','run_id':run['id'],
        'state':{'mediaSource':'Gazebo','replayOpen':True,'analysis':{'custom':['z'],'columns':'2'}}}
    response=client.post('/api/workspace/actions',json={'op':'add_page','name':'Gazebo flight','target':target})
    assert response.status_code==200
    assert get_workspace(store)['nodes'][-1]['target']==target
    url=f'/api/runs/{run["id"]}'
    assert client.get(url+'/media').json()[0]['source']=='Gazebo'
    assert client.get(url+'/robot?env=0&episode=0').json()['available']
    mark=client.post(url+'/marks',json={'step':1,'label':'hover','focus':{'joint':'__body__','fields':['z']}})
    assert mark.status_code==200 and client.get(url+'/marks').json()[0]['step']==1
    for source in ['MuJoCo','Isaac Sim']:
        target['state']['mediaSource']=source
        assert client.post('/api/workspace/actions',json={'op':'add_page','name':source,'target':target}).status_code==200
    target['state']['mediaSource']='unknown'
    assert client.post('/api/workspace/actions',json={'op':'add_page','name':'bad','target':target}).status_code==400


def test_controller_paths_are_confined_and_api_registration_is_idempotent(tmp_path):
    store,root,p,doc=fixture(tmp_path);client=TestClient(create_app(store.root))
    for _ in range(2):
        response=client.post('/api/import',json={'kind':'controller','path':str(root)})
        assert response.status_code==200 and response.json()['id']==p['id']
    assert len(store.policies())==1
    config=json.loads((root/'controller.json').read_text());config['code']='../outside.py'
    (root.parent/'outside.py').write_text('# outside')
    (root/'controller.json').write_text(json.dumps(config))
    assert client.post('/api/import',json={'kind':'controller','path':str(root)}).status_code==400
    assert len(store.policies())==1
