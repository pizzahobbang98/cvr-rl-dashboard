import json
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.core import digest
from backend.identity import execution_identity
from backend.sessions import import_session,save_annotation
from test_v4_analysis import fixture_session
from test_experience import session,make_video


def test_composite_identity_covers_components_and_runtime_before_import(tmp_path):
    store,root,doc=session(tmp_path);p=store.policy('p')
    p.update(execution_stack=[{'name':'base','sha256':doc['model_sha256']},{'name':'residual','sha256':'a'*64}],control_dt=.02)
    p['config']={'deployment':{'scale':.25}};store.save_policy(p)
    with pytest.raises(ValueError,match='execution_identity'):import_session(store,root)
    assert not store.runs('p')
    doc['execution_identity']=execution_identity(p);(root/'session.json').write_text(json.dumps(doc))
    run=import_session(store,root);assert run['identity_validation']['status']=='full_stack_verified'
    before=digest(__import__('pathlib').Path(run['data_file']))
    p['config']['deployment']['scale']=.5;store.save_policy(p)
    with pytest.raises(ValueError,match='execution_identity'):import_session(store,root)
    assert digest(__import__('pathlib').Path(run['data_file']))==before


def test_media_decode_frames_and_source_range_fail_before_catalog_mutation(tmp_path):
    store,root,doc=session(tmp_path)
    for patch in [{'fps':30},{'duration':2},{'start_time':7},{'frame_times':[0]},{'playback_rate':0}]:
        original=dict(doc['media'][0]);doc['media'][0].update(patch);(root/'session.json').write_text(json.dumps(doc))
        with pytest.raises(ValueError):import_session(store,root)
        assert store.runs('p')==[];doc['media'][0]=original
    (root/'clip.webm').write_bytes(b'corrupt')
    (root/'session.json').write_text(json.dumps(doc))
    with pytest.raises((ValueError,OSError)):import_session(store,root)
    assert not store.runs('p')


def test_original_clock_retains_every_sample_over_plot_limit(tmp_path):
    store,run=fixture_session(tmp_path);n=12037
    run['episodes']=[{'env':'0','episode':'0','count':n}]
    store.save_run(run,{'_step':[400+i*2 for i in range(n)],'_time':[i*.02 for i in range(n)],'_env':['0']*n,'_episode':['0']*n,'p':list(range(n)),'t':list(range(n)),'e':[0]*n,'base/z':[.3]*n,'time_s':[i*.02 for i in range(n)]})
    c=TestClient(create_app(store.root));clock=c.get(f'/api/runs/{run["id"]}/clock').json()
    assert clock['count']==n and clock['reduction']=='none' and clock['points'][11111][0]==22622
    plot=c.get(f'/api/runs/{run["id"]}/signals?fields=p&limit=10000').json()
    assert plot['count']<n and plot['source_count']==n
    assert c.post(f'/api/runs/{run["id"]}/marks',json={'step':401,'label':'missing step'}).status_code==400


def test_bookmark_range_includes_point_and_reference_is_actual_sample(tmp_path):
    store,run=fixture_session(tmp_path)
    mark=save_annotation(store,run['id'],{'step':2,'label':'end','focus':{'fields':['p'],'range':[0,.01],'axis':'time'}})
    assert mark['focus']['range']==[0,.04]
    one=save_annotation(store,run['id'],{'episode':'1','step':0,'label':'single','focus':{'range':[0,1],'axis':'time'}})
    assert 'range' not in one['focus']


def test_page_retains_analysis_and_rejects_other_policy_sensor(tmp_path):
    store,run=fixture_session(tmp_path);c=TestClient(create_app(store.root))
    state={'analysis':{'custom':['p'],'smoothing':.25,'columns':'1','questionId':'tracking'},'sensorDisplay':'points','trainingRun':'','evalMetric':'reward'}
    target={'policy_id':'p','view':'signals','run_id':run['id'],'env':'0','episode':'0','step':1,'state':state}
    response=c.post('/api/workspace/actions',json={'op':'add_page','name':'context','target':target})
    assert response.status_code==200,response.text
    assert response.json()['nodes'][-1]['target']['state']==state
    target['state']={'analysis':{'smoothing':99}}
    assert c.post('/api/workspace/actions',json={'op':'add_page','name':'bad','target':target}).status_code==400
    target['state']={'sensor':{'key':run['id'],'kind':'image','sensor':'absent','context':'0|0'}}
    assert c.post('/api/workspace/actions',json={'op':'add_page','name':'bad','target':target}).status_code==400


def test_session_nonmonotonic_clock_is_rejected(tmp_path):
    store,root,doc=session(tmp_path)
    text=(root/'trace.csv').read_text().replace('0,0,1,.02','0,0,1,0')
    (root/'trace.csv').write_text(text)
    with pytest.raises(ValueError,match='시각'):import_session(store,root)
    assert not store.runs('p')
