import json
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.training_logs import analyze, Selection, MAX_POINTS


def test_columns_seeds_resets_and_missing_values(tmp_path):
    p=tmp_path/'log.csv'
    p.write_text('step,seed,loss,reward\n1,2,5,8\n1,3,9,7\n2,2,4,9\n1,2,5,7\n2,2,,7\n3,2,3,8\n')
    d=analyze(p,Selection(file=p.name,y='loss'))
    assert d['x']=='step' and d['invalid']==1
    assert [v['seed'] for v in d['series']]==[2,3,2,2]
    assert d['series'][0]['points']==[[1.,5.],[2.,4.]]
    assert d['series'][-1]['segment']==3


def test_nested_metrics_and_peak_sampling(tmp_path):
    path=tmp_path/'check.jsonl'
    path.write_text(''.join(json.dumps(dict(steps=i,stats=dict(success=100 if i==115 else 5)))+'\n'
                            for i in range(2055))+'{')
    d=analyze(path,Selection(file=path.name))
    v=d['series'][0]
    assert d['invalid']==1 and d['y']=='stats.success'
    assert len(v['points'])<=MAX_POINTS and d['omitted']==2055-len(v['points'])
    assert v['points'][0][0]==0 and v['points'][-1][0]==2054 and [115,100] in v['points']


def test_log_only_and_path_boundaries(tmp_path):
    app=create_app(tmp_path/'store')
    root=app.state.store.root/'files'
    root.mkdir()
    p=root/'train.csv'
    p.write_text('iteration_id,reward\n1,23\n2,47\n')
    with TestClient(app) as c:
        a=c.post('/api/import',json={'path':str(root)}).json()
        url='/api/policies/'+a['id']+'/training-log'
        payload=dict(file=p.name)
        assert not c.post(url,json=payload).json()['x']
        q=dict(payload,x='iteration_id')
        assert c.post(url,json=q).json()['series'][0]['points'][1]==[2.,47.]
        assert c.post(url,json=dict(file='../train.csv')).status_code==400
        assert c.post(url,json=dict(q,y='unknown')).status_code==400
        old=p.rename(root/'other.csv')
        p.symlink_to(old)
        assert c.post(url,json=q).status_code==400


def test_duplicate_fields_and_unknown_axes(tmp_path):
    p=tmp_path/'table.csv'
    p.write_text('step,loss,loss\n3,2,2')
    with pytest.raises(ValueError):analyze(p,Selection(file=p.name))
    p.write_text('episode,return\n3,4')
    assert not analyze(p,Selection(file=p.name))['series']
