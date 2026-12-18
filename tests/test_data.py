import csv
import json
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.core import Store, read_config
from backend.importer import import_csv, import_tensorboard
from backend.recordings import import_recording, sensor_frames, build_rrd
from collector.recorder import Recorder


def policy(store,root):
    store.save_policy({'id':'p','root':str(root),'name':'test','config':{}})


def test_inert_yaml_does_not_construct_python(tmp_path):
    path=tmp_path/'env.yaml'
    marker=tmp_path/'executed'
    path.write_text(f'values: !!python/tuple [1, 2]\nobject: !!python/object/apply:os.system ["touch {marker}"]\n')
    parsed=read_config(path)
    assert parsed['values']==[1,2]
    assert not marker.exists()


def test_interleaved_envs_reward_values_and_missing(tmp_path):
    store=Store(tmp_path/'data');policy(store,tmp_path)
    path=tmp_path/'trace.csv'
    path.write_text('env,time_s,reward_a,reward_b,reward_total,age_s,transition_done\n1,0,1,-.2,.8,inf,False\n2,0,2,-.3,1.7,0,False\n1,.02,3,-.1,2.9,0,True\n2,.02,4,-.4,3.6,0,True\n')
    run=import_csv(store,'p',path,{'reward_semantics':'recorded_contribution'})
    assert run['episodes']==[{'env':'1','episode':'0','count':2},{'env':'2','episode':'0','count':2}]
    assert run['reward_residual_max']<1e-12
    rows=store.table(run['id'],'1','0').to_pylist()
    assert rows[0]['age_s'] is None
    assert [r['_step'] for r in rows]==[0,1]
    assert rows[1]['reward_a']==3
    assert path.read_text().startswith('env,time_s,')


def test_tensorboard_time_axes_are_separate(tmp_path):
    from tensorboard.summary.writer.event_file_writer import EventFileWriter
    from tensorboard.compat.proto.event_pb2 import Event
    from tensorboard.compat.proto.summary_pb2 import Summary
    logs=tmp_path/'tb';writer=EventFileWriter(str(logs))
    writer.add_event(Event(wall_time=1,step=100,summary=Summary(value=[Summary.Value(tag='Train/mean_reward',simple_value=5)])))
    writer.add_event(Event(wall_time=1,step=2,summary=Summary(value=[Summary.Value(tag='Train/mean_reward/time',simple_value=5)])))
    writer.close();store=Store(tmp_path/'data');policy(store,tmp_path)
    runs=import_tensorboard(store,'p',next(logs.glob('events.*')))
    assert {r['axis'] for r in runs}=={'update','elapsed_seconds'}
    for r in runs:
        assert store.table(r['id']).num_rows==1
        assert store.table(r['id'])['_step'][0].as_py()==(100 if r['axis']=='update' else 2)


def test_recorder_snapshot_chunks_and_readonly_inputs(tmp_path):
    obs=np.array([1.,2.]);actions=np.array([.1]);root=tmp_path/'recording'
    with Recorder(root,policy_name='Real API fixture',chunk_size=1) as recorder:
        assert recorder.record(step=0,observations=obs,action=actions,reward=.8,reward_terms={'a':1,'b':-.2})
        obs[:]=99;actions[:]=99
    store=Store(tmp_path/'data');run=import_recording(store,root)
    row=store.table(run['id']).to_pylist()[0]
    assert row['observations[0]']==1
    assert row['action[0]']==.1
    assert run['metadata']['closed'] is True
    assert run['reward_fields']==['reward_a','reward_b']


def test_api_isolation_snapshot_and_export(tmp_path):
    app=create_app(tmp_path/'data');store=app.state.store;policy(store,tmp_path)
    path=tmp_path/'trace.csv';path.write_text('env,time_s,signal,reward_a,reward_total\n0,0,1,2,2\n0,.02,4,3,3\n')
    run=import_csv(store,'p',path)
    client=TestClient(app)
    result=client.get(f'/api/runs/{run["id"]}/snapshot?step=1&env=0&episode=0')
    assert result.status_code==200 and result.json()['signals']['signal']==4
    assert client.get(f'/api/runs/{run["id"]}/signals?fields=missing').status_code==400
    assert client.post('/api/import',json={'path':'/etc/passwd'}).status_code==403
    assert client.post('/api/import',json={'path':str(path)},headers={'Origin':'http://evil.invalid'}).status_code==403
    response=client.get(f'/api/runs/{run["id"]}/export?fields=signal&format=csv&env=0&episode=0')
    assert response.status_code==200
    assert 'signal' in response.text and '4' in response.text
    svg=client.get(f'/api/runs/{run["id"]}/export?fields=signal&format=svg&env=0&episode=0')
    assert svg.status_code==200 and '<svg' in svg.text
    assert client.get(f'/api/runs/{run["id"]}/snapshot?env=does-not-exist').json()['step'] is None


def test_sensor_boundary_and_real_rerun_output(tmp_path):
    root=tmp_path/'recording'
    with Recorder(root,policy_name='Sensor integration fixture') as recorder:
        cloud=recorder.save_array('cloud',np.array([[1.,2.,3.],[2.,1.,0.]]))
        recorder.record(step=0,episode_id='0',sensors=[{'id':'lidar','kind':'pointcloud','role':'reference','path':cloud,'frame_id':'laser'}])
        recorder.record(step=0,episode_id='1',signals={'status':1})
    store=Store(tmp_path/'data');run=import_recording(store,root)
    assert sensor_frames(store,run['id'],'0','1',0)['frames']==[]
    assert sensor_frames(store,run['id'],'0','0',5)['frames'][0]['stale']
    output=build_rrd(store,run['id'],'0','0')
    assert output.exists() and output.stat().st_size>100


def test_sensor_path_traversal_rejected(tmp_path):
    root=tmp_path/'recording';outside=tmp_path/'secret.npy';np.save(outside,np.array([1]),allow_pickle=False)
    with Recorder(root,policy_name='Boundary fixture') as recorder:
        recorder.record(step=0,sensors=[{'id':'bad','kind':'image','path':'../secret.npy'}])
    with pytest.raises(ValueError,match='밖'):
        import_recording(Store(tmp_path/'data'),root)


def test_missing_reward_term_is_not_zero(tmp_path):
    store=Store(tmp_path/'data');policy(store,tmp_path)
    path=tmp_path/'trace.csv';path.write_text('reward_a,reward_b,reward_total\n1,,1\n2,-1,1\n')
    run=import_csv(store,'p',path)
    assert run['reward_validated_rows']==1
    assert store.table(run['id'])['reward_b'][0].as_py() is None


def test_updates_never_merge_with_transitions(tmp_path):
    root=tmp_path/'recording'
    with Recorder(root,policy_name='Mixed scopes') as rec:
        rec.record(step=100,observations=[1],reward=2)
        rec.record_update(update=5,metrics={'loss':.5})
    store=Store(tmp_path/'data');run=import_recording(store,root)
    runs=store.runs(run['policy_id'])
    assert {r['axis'] for r in runs}=={'episode_step','update'}
    assert all(r['rows']==1 for r in runs)
    updates=next(r for r in runs if r['axis']=='update')
    assert store.table(updates['id'])['_step'][0].as_py()==5


def test_recording_refreshes_when_writer_appends(tmp_path):
    import time
    root=tmp_path/'recording';rec=Recorder(root,policy_name='Live writer',chunk_size=1)
    try:
        rec.record(step=0,observations=[1])
        deadline=time.monotonic()+3
        while rec.written<1 and time.monotonic()<deadline:time.sleep(.01)
        app=create_app(tmp_path/'data');store=app.state.store
        run=import_recording(store,root)
        rec.record(step=1,observations=[2])
        deadline=time.monotonic()+3
        while rec.written<2 and time.monotonic()<deadline:time.sleep(.01)
        client=TestClient(app)
        response=client.get(f'/api/runs/{run["id"]}')
        assert response.json()['rows']==2
        assert store.table(run['id']).num_rows==2
    finally:rec.close()


def test_evaluation_conditions_and_checkpoint_attribution(tmp_path):
    from backend.importer import import_evaluations
    root=tmp_path/'bundle';(root/'evaluation').mkdir(parents=True);(root/'checkpoint').mkdir()
    (root/'checkpoint'/'model_10.pt').write_bytes(b'not loaded')
    for i,(checkpoint,friction) in enumerate([('model_10.pt',1.),('model_10.pt',.7),('model_5.pt',1.)]):
        (root/'evaluation'/f'{i}.json').write_text(json.dumps({'seed':43,'envs':256,'task':'same','checkpoint':'/original/'+checkpoint,'success':.5,'physics_probe':{'static_friction':friction}}))
    store=Store(tmp_path/'data');policy(store,root);import_evaluations(store,'p',root)
    records=store.evaluations('p')
    assert len({r['protocol']['condition_id'] for r in records})==3
    assert sum(r['protocol']['checkpoint_matches_selected'] for r in records)==2


def test_live_schema_evolution_is_idempotent(tmp_path):
    import time
    root=tmp_path/'recording';rec=Recorder(root,chunk_size=1)
    store=Store(tmp_path/'data')
    def wait_written(count):
        deadline=time.monotonic()+3
        while rec.written<count and time.monotonic()<deadline:time.sleep(.01)
        assert rec.written==count
    try:
        rec.record(step=0,signals={'first':1},reward=2,reward_terms={'a':2});wait_written(1)
        run=import_recording(store,root)
        parts=list(Path(run['data_file']).glob('*.parquet'));before=parts[0].read_bytes()
        rec.record(step=1,signals={'second':2},reward=3,reward_terms={'a':3});wait_written(2)
        run=import_recording(store,root);again=import_recording(store,root)
        rows=store.table(run['id']).to_pylist()
        assert len(rows)==again['rows']==2
        assert rows[0]['signals/second'] is None and rows[1]['signals/second']==2
        assert rows[0]['signals/first']==1 and rows[1]['signals/first'] is None
        assert parts[0].read_bytes()==before
        assert run['reward_residual_max']==0 and run['reward_validated_rows']==2
    finally:rec.close()


def test_camera_depth_scan_encodings_and_timeline(tmp_path):
    root=tmp_path/'recording'
    with Recorder(root,policy_name='Isolated sensor integration fixture') as rec:
        rgb=rec.save_array('rgb',np.zeros((4,5,3),dtype=np.uint8))
        depth=rec.save_array('depth',np.full((4,5),1000,dtype=np.uint16))
        scan=rec.save_array('scan',np.array([1.,np.nan,np.inf,.1,4.]))
        rec.record(step=0,sensors=[
            {'id':'rgb','kind':'image','path':rgb,'camera_matrix':[[2,0,2],[0,2,2],[0,0,1]],'resolution':[5,4]},
            {'id':'depth','kind':'depth','path':depth,'depth_units_per_meter':1000},
            {'id':'scan','kind':'scan','path':scan,'angle_min':-1,'angle_increment':.2,'range_min':.2,'range_max':5},
        ])
        rec.record(step=10,sensors=[{'id':'rgb','kind':'image','path':rgb}])
    assert np.load(root/rgb,allow_pickle=False).dtype==np.uint8
    assert np.load(root/depth,allow_pickle=False).dtype==np.uint16
    store=Store(tmp_path/'data');run=import_recording(store,root)
    assert next(f for f in sensor_frames(store,run['id'],'0','0',10)['frames'] if f['id']=='rgb')['step']==10
    assert build_rrd(store,run['id'],'0','0').stat().st_size>100


def test_recorder_bounds_and_failed_telemetry(tmp_path):
    with pytest.raises(ValueError):Recorder(tmp_path/'invalid',capacity=0)
    class Unreadable:
        def tolist(self):raise RuntimeError('unavailable tensor')
    with Recorder(tmp_path/'quota',max_bytes=10,chunk_size=1) as rec:
        assert rec.record(step=0,observations=Unreadable()) is False
        rec.record(step=1,signals={'value':1})
    manifest=json.loads((rec.root/'recording.json').read_text())
    assert manifest['written']==0 and manifest['dropped']==2
    assert manifest['closed'] and manifest['errors']


def test_config_diff_preserves_function_and_string_changes(tmp_path):
    app=create_app(tmp_path/'data');store=app.state.store
    for name,func in [('a','reward.original'),('b','reward.replaced')]:
        store.save_policy({'id':name,'name':name,'root':str(tmp_path/name),'config':{'reward':{'func':func,'weight':1}}})
    response=TestClient(app).get('/api/policies/a/diff/b')
    assert response.status_code==200
    assert response.json()==[{'key':'reward/func','a':'reward.original','b':'reward.replaced'}]
