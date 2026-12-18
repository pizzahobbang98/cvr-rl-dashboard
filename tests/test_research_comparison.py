import math

import pytest

from backend.core import Store
from backend.research import Project, add_experiment, add_project, compare, init, validate_episodes

SPEC = Project(name='균형', task='복귀', protocol='v1', metrics=[
    dict(name='거리', key='distance', unit='cm'),
    dict(name='완주율', key='complete', unit='%', goal='max'),
    dict(name='시간', key='seconds', unit='s', goal='max'),
    dict(name='점수', key='score', goal='max', scope='all'),
])


def run(seed, *values, hashes=None, condition='기본'):
    episodes = []
    for i, value in enumerate(values):
        done = value is not None
        ep = dict(condition=condition, case=i, metrics=dict(
            distance=value if done else 0, complete=100 if done else 0,
            seconds=8 if done else 1, score=12 if done else -10))
        if hashes:
            ep['initial_sha256'] = hashes[i]
        episodes.append(ep)
    return seed, 'done', {}, episodes


def result(path, a, b):
    store = Store(path/'db')
    init(store)
    with store.connect() as db:
        pid = add_project(db, SPEC)
        left = add_experiment(db,pid,dict(protocol='v1',eval_seeds=[0,1]),a)
        right = add_experiment(db,pid,dict(protocol='v1',eval_seeds=[1,0]),b)
    return compare(store, left, right, '기본')


def test_completed_subset_keeps_equal_seed_weights_and_full_outcomes(tmp_path):
    d = result(tmp_path, [run(None,10,10,10)], [run(0,14,None,None),run(1,8,8,8),
        (2,'failed',{},[]),run(3,11,condition='다른 조건')])
    row, completion, seconds, score = d['rows']
    assert d['n']==6 and d['unique']==[3,6] and d['early']==2
    assert d['shared']==[True,False] and d['trial_states'][1]=={'done':3,'failed':1}
    assert d['absent']==[0,1] and d['diff']=={}
    assert row['completed']==[10,11] and row['delta']<0
    v=row['selected']
    assert v['delta']==1 and v['n']==4 and v['sd']==pytest.approx(math.sqrt(18))
    assert (v['better'],v['worse'])==(3,1)
    assert [s['n'] for s in v['by_seed']]==[1,3]
    for r in (completion,seconds,score):
        assert r['selected']['n']==6 and r['scope']=='all'
    assert completion['selected']['right']==pytest.approx(100*4/6)


def test_no_completions_is_not_zero_error(tmp_path):
    d=result(tmp_path,[run(1,10)],[run(1,None)])
    row=d['rows'][0]
    assert d['early']==1 and not d['cases'][0]['both_done']
    assert row['selected']['delta'] is None and not row['selected']['by_seed']
    assert row['completed'] is None and row['selected']['n']==0
    assert d['rows'][1]['selected']['delta']==-100


def test_hash_matching_fails_closed_and_reports_exclusions(tmp_path):
    a,b='a'*64,'b'*64
    d=result(tmp_path,[run(3,1,2,hashes=[a,a])],[run(3,2,3,hashes=[a,b])])
    assert d['verified']==d['mismatches']==1 and d['excluded']==[1,1]
    assert d['rows'][0]['selected']['sd'] is None
    with pytest.raises(ValueError,match='해시'):
        result(tmp_path/'other',[run(3,1)],[run(3,1,hashes=[a])])
    with pytest.raises(ValueError,match='해시'):
        validate_episodes(run(0,1,hashes=['wrong'])[3],SPEC.model_dump())


def test_complete_is_binary_and_scope_requires_signal():
    with pytest.raises(ValueError,match='완주율'):
        Project(name='test',task='t',protocol='v',metrics=[
            dict(key='complete',name='완주율',unit='%',goal='min')])
    ep=run(0,1)[3]
    ep[0]['metrics']['complete']=50
    with pytest.raises(ValueError,match='완주'):
        validate_episodes(ep,SPEC.model_dump())
    with pytest.raises(ValueError,match='완주'):
        Project(name='test',task='t',protocol='v',metrics=[
            dict(key='x',name='X',scope='completed')])


def test_missing_cases_and_unverified_pairing_are_explicit(tmp_path):
    a=run(0,4,6)
    a[-1].reverse()
    d=result(tmp_path,[a],[run(0,4,6),(1,'failed',{},[])])
    assert d['verified']==0 and d['n']==2
    assert d['rows'][0]['selected']['delta']==0
    assert d['coverage']==[{'planned':2,'recorded':2,'missing':0},{'planned':4,'recorded':2,'missing':2}]


def test_required_conditions_are_checked_per_run():
    spec=SPEC.model_copy(update=dict(conditions=['기본','경사로'])).model_dump()
    with pytest.raises(ValueError,match='평가 조건'):
        validate_episodes(run(0,1)[-1],spec,[0])
    validate_episodes(run(0,1)[-1]+run(0,1,condition='경사로')[-1],spec,[0])
    with pytest.raises(ValueError,match='중복'):
        Project(**{**spec,'conditions':['기본','기본']})


def test_demo_snapshot_has_no_live_resources(tmp_path):
    from backend.lab_preview import snapshot
    from examples.research.demo import populate
    store=Store(tmp_path/'example')
    populate(store)
    data=snapshot(store,local=False)
    assert not any(data[k] for k in ('/research-activity','/research-lineage','/lab-evidence'))
    comparisons=[d for k,d in data.items() if k.startswith('/research-compare?')]
    assert len(comparisons)==2
    d=next(v for v in comparisons if v['rows'][0]['selected']['delta']==1)
    assert d['n']==6 and d['rows'][0]['selected']['n']==4
    assert d['coverage'][1]==dict(planned=9,recorded=6,missing=3)
