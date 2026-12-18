"""Disposable projects, no subprocesses, no training."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import pytest
from backend.core import Store, digest, dumps
from backend.research import (init, add_project, add_experiment, catalogue, compare, queue, Plan)
from backend.lab_followup import Pin, set_baseline, coverage
from fastapi import HTTPException


def sample(store,pid='demo',prefix=False):
    spec=dict(name='실험실',task='주행',conditions=['level','hill'],protocol='track',
              metrics=[dict(name='거리',key='d',unit='m')])
    from backend.research import Project
    path=store.root/'weights.bin'
    path.write_bytes(b'example only')
    meta=dict(checkpoint=dict(path=str(path),sha256=digest(path)),steps=500)
    with store.connect() as db:
        add_project(db,Project(**spec),pid,**({'adapter':'r1'} if prefix else {}))
        for idx,n in enumerate((4,2,3)):
            rows=[]
            for s in (7,8):
                records=[dict(condition=c,case=i,metrics={'d':float(i+s+idx)},**(
                    dict(initial_sha256=digest(path)) if i!=1 else {}))
                    for c in spec['conditions'] for i in range(n)]
                rows.append((s,'done',meta,records))
            add_experiment(db,pid,dict(name='model '+str(idx),mode='train',steps=500,changes={},
                           protocol='track',eval_seeds=list(range(n))),rows,eid=pid+str(idx))
    return catalogue(store,pid)


@pytest.fixture
def demo(tmp_path):
    store=Store(tmp_path/'data')
    init(store)
    p=sample(store)
    sample(store,'other')
    return store,p


def report(store,p,eid='demo1',target=(0,1,2,3)):
    with store.connect() as db:return coverage(db,p['id'],p,eid,list(target))


def draft(row,parent='demo1',target=(0,1,2,3)):
    return Plan(name='추가 평가',question='추가 평가',parent=parent,mode='evaluate',steps=0,
                seeds=[row['seed']],eval_seeds=row['schedule'],
                origin=dict(trial=row['trial'],checkpoint=row['checkpoint'],target=list(target)))


def test_pin_scope_revision_and_confirmed_estimate(demo):
    store,p=demo
    with pytest.raises(ValueError):
        set_baseline(store,'demo',Pin(experiment='other1',revision=p['revision']))
    pin=Pin(experiment='demo0',revision=p['revision'])
    set_baseline(store,'demo',pin)
    assert catalogue(store,'demo')['pinned_baseline']=='demo0'
    assert 'pinned_baseline' not in catalogue(store,'other')
    with pytest.raises(HTTPException):set_baseline(store,'demo',pin)
    d=compare(store,'demo0','demo1','level','demo')
    assert d['n']==4 and d['verified']==2 and d['rows'][0]['verified_only']['n']==2
    assert len(d['rows'][0]['verified_only']['by_seed'])==2
    set_baseline(store,'demo',Pin(experiment=None,revision=catalogue(store,'demo')['revision']))
    assert 'pinned_baseline' not in catalogue(store,'demo')


def test_coverage_concurrent_registration_and_separate_results(demo):
    store,p=demo
    row=report(store,p)['rows'][0]
    assert row['schedule']==[2,3] and row['repeated']==0
    plan=draft(row)
    barrier=Barrier(2)
    def post():
        barrier.wait()
        try:return queue(store,'demo',plan)
        except ValueError:return None
    with ThreadPoolExecutor(2) as pool:
        posted=[f.result() for f in [pool.submit(post),pool.submit(post)]]
    assert posted.count(None)==1
    eid=next(x for x in posted if x)['experiments'][0]
    current=report(store,p)
    assert current['rows'][0]['conditions'][0]['pending']==[2,3]
    assert not current['rows'][0]['schedule'] and current['rows'][1]['schedule']==[2,3]
    with store.connect() as db:
        eps=[dict(case=i,condition=c,metrics={'d':10}) for i in [2,3] for c in ['level','hill']]
        db.execute("UPDATE research_trials SET state='done',episodes=? WHERE experiment=?",(dumps(eps),eid))
    assert report(store,p)['rows'][0]['conditions'][0]['extra']==[2,3]
    with pytest.raises(ValueError):queue(store,'demo',plan)
    assert compare(store,'demo0','demo1','hill','demo')['n']==4
    assert catalogue(store,'other')['count']==3


def test_prefix_full_cost_and_composite(demo):
    store,_=demo
    p=sample(store,'prefix',True)
    r=report(store,p,'prefix1')['rows'][0]
    assert r['schedule']==[0,1,2,3] and r['repeated']==4
    with pytest.raises(ValueError):report(store,p,'prefix1',[2,3])
    with store.connect() as db:
        db.execute("UPDATE research_trials SET episodes=? WHERE id=?",
            (dumps([dict(condition='level',case=201,lane=1,eval_seed=2,metrics={'d':1})]),r['trial']))
    with pytest.raises(ValueError,match='레인'):report(store,p,'prefix1')


def test_model_plan_rechecks_link_seed_and_file(demo):
    store,p=demo
    r=report(store,p)['rows'][0]
    plan=draft(r)
    plan.origin.target=None
    plan.origin.policy_id='example'
    with pytest.raises(ValueError,match='연결'):queue(store,'demo',plan)
    with store.connect() as db:
        doc=json.loads(db.execute("SELECT doc FROM research_projects WHERE id='demo'").fetchone()[0])
        doc['model_links']=[dict(policy_id='example',trial=r['trial'],experiment='demo1')]
        db.execute("UPDATE research_projects SET doc=? WHERE id='demo'",(dumps(doc),))
    plan.seeds=[8]
    with pytest.raises(ValueError):queue(store,'demo',plan)
    plan.seeds=[7]
    assert queue(store,'demo',plan)['count']==1
    (store.root/'weights.bin').write_bytes(b'new version')
    with pytest.raises(ValueError,match='변경'):queue(store,'demo',plan)
    with pytest.raises(KeyError):report(store,p,'other1')


def test_three_to_seventeen_separates_new_and_repeated_attempts(demo):
    store,p=demo
    target=list(range(17))
    usual=report(store,p,'demo2',target)['rows'][0]
    assert usual['schedule']==target[3:] and usual['repeated']==0
    prefix=sample(store,'prefix',True)
    row=report(store,prefix,'prefix2',target)['rows'][0]
    assert row['schedule']==target and row['repeated']==6
    assert all(x['missing']==target[3:] and x['recorded']==target[:3] for x in row['conditions'])
    assert len(row['conditions'])*len(row['schedule'])==34


def test_case_set_recomputed_per_condition_and_guarded(demo):
    store,p=demo
    tid=report(store,p)['rows'][0]['trial']
    with store.connect() as db:
        episode=json.loads(db.execute('SELECT episodes FROM research_trials WHERE id=?',(tid,)).fetchone()[0])
        db.execute('UPDATE research_trials SET episodes=? WHERE id=?',(dumps(episode[:-1]),tid))
    r=report(store,p)['rows'][0]
    assert {x['condition']:x['missing'] for x in r['conditions']}=={'level':[2,3],'hill':[1,2,3]}
    assert r['repeated']==1
    plan=draft(r)
    plan.eval_seeds=[2,3]
    with pytest.raises(ValueError,match='범위'):queue(store,'demo',plan)
    assert catalogue(store,'demo')['count']==3
