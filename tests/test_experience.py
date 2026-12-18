import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.core import Store,digest
from backend.sessions import import_session
from backend.robot import build_robot_rrd
from backend.semantics import enrich_policy,meaning
from collector.recorder import Recorder
from backend.recordings import import_recording


def make_video(path):
    import imageio_ffmpeg
    writer=imageio_ffmpeg.write_frames(str(path),(16,16),fps=50,codec='libvpx-vp9',macro_block_size=1,ffmpeg_log_level='error');writer.send(None)
    for _ in range(2):writer.send(bytes(16*16*3))
    writer.close()


def session(tmp_path):
    store=Store(tmp_path/'data');root=store.root/'sessions'/'one';root.mkdir(parents=True)
    model=root/'policy.onnx';model.write_bytes(b'inert model digest fixture, never executed')
    store.save_policy({'id':'p','root':str(root),'name':'Generic arm','model_source':{'sha256':digest(model)},'config':{}})
    (root/'trace.csv').write_text('env_id,episode_id,step,time_s,arm_position,arm_target\n0,0,0,0,.1,.2\n0,0,1,.02,.3,.4\n0,1,0,0,.5,.6\n')
    (root/'arm.urdf').write_text('<robot name="arm"><link name="base"/><link name="arm"><visual><geometry><box size=".1 .1 .5"/></geometry></visual></link><joint name="hinge" type="revolute"><parent link="base"/><child link="arm"/><axis xyz="0 1 0"/><limit lower="-1" upper="1" effort="5" velocity="2"/></joint></robot>')
    make_video(root/'clip.webm')
    document={'schema_version':1,'policy_id':'p','model_sha256':digest(model),'trace':'trace.csv','robot':{'urdf':'arm.urdf','joints':[{'name':'hinge','position':'arm_position','target':'arm_target'}]},'signal_specs':{'arm_position':{'display_name':'팔 실제 각도','unit':'rad'}},'media':[{'path':'clip.webm','fps':50,'duration':.04,'start_time':0,'env':'0','episode':'0','source':'MuJoCo'}]}
    (root/'session.json').write_text(json.dumps(document));return store,root,document


def test_session_hash_scope_and_idempotent_import(tmp_path):
    store,root,doc=session(tmp_path);run=import_session(store,root)
    assert run['robot']['base_pose']=={} and run['signals'][1]['unit']=='rad'
    assert len(run['episodes'])==2
    store.add_media(run['id'],{'id':'manual','source':'Isaac Sim'})
    again=import_session(store,root)
    assert run['id']==again['id'] and len(again['media'])==2 and again['rows']==3
    doc['model_sha256']='wrong';(root/'session.json').write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='SHA256'):import_session(store,root)
    assert len(store.runs('p'))==1


def test_invalid_media_episode_rejected_before_run_mutation(tmp_path):
    store,root,doc=session(tmp_path);doc['media'][0]['episode']='999';(root/'session.json').write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='에피소드'):import_session(store,root)
    assert not store.runs('p')
    doc['media'][0]['episode']='0';doc['trace']='../../../../outside.csv';(root/'session.json').write_text(json.dumps(doc))
    with pytest.raises(ValueError):import_session(store,root)


def test_generic_urdf_generates_rrd_without_base_or_torque(tmp_path):
    store,root,doc=session(tmp_path);run=import_session(store,root)
    output=build_robot_rrd(store,run['id'],'0','0')
    assert output.stat().st_size>100
    assert run['robot']['joints'][0]['fields']=={'position':'arm_position','target':'arm_target'}
    assert output==build_robot_rrd(store,run['id'],'0','0')
    assert (root/'trace.csv').read_text().endswith('.5,.6\n')


def test_marks_media_range_and_origin_isolation(tmp_path):
    store,root,doc=session(tmp_path);run=import_session(store,root);client=TestClient(create_app(store.root));url=f'/api/runs/{run["id"]}'
    response=client.post(url+'/marks',json={'step':0,'end_step':1,'label':'값 변화'})
    assert response.status_code==200
    assert len(client.get(url+'/marks?env=0&episode=0').json())==1
    assert client.get(url+'/marks?env=0&episode=1').json()==[]
    assert client.post(url+'/marks',json={'step':2,'label':'outside'}).status_code==400
    assert client.post(url+'/marks',json={'step':0,'label':'bad'},headers={'Origin':'https://external.invalid'}).status_code==403
    media_id=run['media'][0]['id']
    assert client.get(url+'/media?env=0&episode=1').json()==[]
    response=client.get(url+'/media/'+media_id,headers={'Range':'bytes=0-5'})
    assert response.status_code==206 and len(response.content)==6
    (root/'clip.webm').write_bytes(b'changed')
    assert client.get(url+'/media/'+media_id).status_code==409
    assert client.post(url+'/render',json={'start_step':0,'end_step':1}).status_code==400


def test_observation_history_and_unknown_semantics():
    p={'config':{'environment':{'observations':{'policy':{'history_length':5}}}},'observation_specs':[{'group':'policy','name':'base_ang_vel','history_length':0}]}
    enriched=enrich_policy(p)
    assert enriched['observation_specs'][0]['effective_history']==5
    assert meaning('my_unknown_observation')['meaning_status']=='unregistered'
    assert meaning('my_unknown_observation')['display_name']=='my_unknown_observation'


def test_recorder_actual_media_and_hash_contract(tmp_path):
    store,root,doc=session(tmp_path)
    with Recorder(root/'new',policy_id='p',model_sha256=doc['model_sha256'],signal_specs={'signals/arm':{'display_name':'팔'}}) as recorder:
        recorder.record(step=0,time_s=0,signals={'arm':1})
        recorder.record(step=1,time_s=.02,signals={'arm':2})
        recorder.add_media(root/'clip.webm',source='Isaac Sim',duration=.04,fps=50)
    run=import_recording(store,root/'new')
    assert run['media'][0]['source']=='Isaac Sim'
    assert next(s for s in run['signals'] if s['name']=='signals/arm')['display_name']=='팔'
    manifest=json.loads((root/'new'/'recording.json').read_text());manifest['model_sha256']='wrong';(root/'new'/'recording.json').write_text(json.dumps(manifest))
    with pytest.raises(ValueError,match='SHA256'):import_recording(store,root/'new')


def test_opt_in_rgb_capture_encodes_and_keeps_actual_frame_times(tmp_path):
    import numpy as np
    from collector.video import VideoCapture
    store,root,doc=session(tmp_path)
    with Recorder(root/'capture',policy_id='p',model_sha256=doc['model_sha256']) as recorder:
        recorder.record(step=0,time_s=0)
        with VideoCapture(recorder,source='MuJoCo',fps=25,interval_steps=10,clip_frames=2,capacity=4) as capture:
            assert not capture.capture(step=1,time_s=.04,rgb=np.zeros((16,16,3),dtype=np.uint8))
            assert capture.capture(step=10,time_s=.4,rgb=np.zeros((16,16,3),dtype=np.uint8))
            assert capture.capture(step=11,time_s=.47,rgb=np.full((16,16,3),255,dtype=np.uint8))
            recorder.record(step=10,time_s=.4)
            recorder.record(step=11,time_s=.47)
        assert not capture.errors
    run=import_recording(store,root/'capture')
    media=run['media'][0]
    assert media['frame_times']==[.4,.47]
    assert Path(media['file']['path']).stat().st_size>100


def test_opt_in_inbox_connects_only_digest_matched_session(tmp_path):
    import shutil,time
    store,root,doc=session(tmp_path)
    inbox=store.root/'inbox';inbox.mkdir();target=inbox/'valid';shutil.copytree(root,target)
    app=create_app(store.root)
    with TestClient(app) as client:
        assert not client.get('/api/inbox').json()['enabled']
        assert not store.runs('p')
        client.post('/api/inbox',json={'enabled':True})
        deadline=time.monotonic()+5
        while not store.runs('p') and time.monotonic()<deadline:time.sleep(.1)
        assert len(store.runs('p'))==1
        bad=inbox/'wrong';shutil.copytree(root,bad);doc['model_sha256']='mismatch';(bad/'session.json').write_text(json.dumps(doc))
        deadline=time.monotonic()+5
        while not client.get('/api/inbox').json()['last_error'] and time.monotonic()<deadline:time.sleep(.1)
        assert 'SHA256' in client.get('/api/inbox').json()['last_error']
        assert len(store.runs('p'))==1


def test_signal_metadata_cannot_rename_original_storage_field(tmp_path):
    store,root,doc=session(tmp_path);doc['signal_specs']['arm_position']['name']='unrecorded_field';(root/'session.json').write_text(json.dumps(doc))
    with pytest.raises(ValueError,match='원본 이름'):import_session(store,root)
    assert not store.runs('p')
