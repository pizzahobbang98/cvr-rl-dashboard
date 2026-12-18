import asyncio
import json
import os
import sys
from pathlib import Path

import httpx
import pytest

from backend.core import Store, ROOT, digest
from backend.research import (init,queue,Plan,Project,add_project,catalogue,compare,validate_episodes,
                              one,add_experiment)
from backend.lab_worker import execute
from backend.lab_paths import paths
from backend.workspace_backup import create_backup,restore_backup


def test_research_paths_are_local(tmp_path):
    defaults = paths(tmp_path)
    assert defaults['r1'] == tmp_path / 'local-inputs/r1'
    config = tmp_path / 'research.local.json'
    absolute = tmp_path / 'virtual-env/bin/python'
    config.write_text(json.dumps({'train_python':str(absolute), 'media':'clips'}))
    configured = paths(tmp_path)
    assert configured['train_python'] == absolute
    assert configured['media'] == tmp_path / 'clips'
    assert configured['r1'] == defaults['r1']
    config.write_text('{"r1": ""}')
    with pytest.raises(ValueError):
        paths(tmp_path)

PROFILE={'project':'toy','protocol':'v1','script':str(ROOT/'examples/research/adapter.py'),
         'defaults':{'rate':.25},'parameters':['rate'],'gpu':False}
DRAFT={'name':'기본','question':'오차가 줄어드는가?','seeds':[42,43],'mode':'train','steps':4,'eval_seeds':[0,1,2]}
PROJ=dict(name='예제',task='합성 검증',metrics=[dict(name='오차',key='error')],protocol='v1')


@pytest.fixture
def store(tmp_path):
    s=Store(tmp_path/'catalog')
    init(s)
    with s.connect() as db:add_project(db,Project(**PROJ),'toy')
    return s


def submit(s,**overrides):
    return queue(s,'toy',Plan(**{**DRAFT,**overrides}))


def test_grid_and_parent(store):
    a=submit(store,parameter='rate',values=[.1,.3])
    assert a['count']==4
    assert execute(store,a['batch'],PROFILE)==0
    assert not (store.root/'research').exists()
    assert execute(store,a['batch'],PROFILE,execute=True)==0
    assert execute(store,a['batch'],PROFILE,execute=True)==0
    left,right=a['experiments']
    outcome=compare(store,left,right,'합성 검증')
    assert outcome['n']==6 and outcome['unique']==[6,6]
    assert outcome['rows'][0]['better']==6 and outcome['rows'][0]['sd'] is not None
    assert outcome['diff']['changes']==[{'rate':.1},{'rate':.3}]
    with store.connect() as db:
        parents=[json.loads(t[0])['checkpoint'] for t in db.execute('SELECT meta FROM research_trials WHERE experiment=?',(left,))]
    ft=submit(store,mode='finetune',parent=left,steps=2)
    assert execute(store,ft['batch'],PROFILE,execute=True)==0
    assert all(digest(Path(p['path']))==p['sha256'] for p in parents)
    assert compare(store,left,ft['experiments'][0],'합성 검증')['rows'][0]['delta']<0
    rerun=submit(store,mode='evaluate',parent=left,steps=0)
    assert execute(store,rerun['batch'],PROFILE,execute=True)==0
    assert compare(store,left,rerun['experiments'][0],'합성 검증')['rows'][0]['delta']==0
    with pytest.raises(ValueError):submit(store,mode='finetune',parent=left,seeds=[77])
    bad=submit(store,mode='finetune',parent=left)
    Path(parents[0]['path']).write_text('changed fixture')
    with pytest.raises(ValueError,match='부모 체크포인트'):execute(store,bad['batch'],PROFILE,execute=True)


def test_no_missing_duplicates(store):
    spec=Project(**PROJ).model_dump()
    e={'condition':'k','case':1,'metrics':{'error':2}}
    for invalid in [[e,e],[e],[],[{**e,'metrics':{'error':float('nan')}}]]:
        with pytest.raises(ValueError):validate_episodes(invalid,spec,[1,2])
    for args in [dict(mode='evaluate'),dict(seeds=[42,42]),dict(values=[1]),dict(parameter='..'),dict(steps=-1)]:
        with pytest.raises(ValueError):submit(store,**args)
    a=submit(store,parameter='rate',values=[.2,9.5])
    assert execute(store,a['batch'],PROFILE,execute=True)==2
    assert catalogue(store)[0]['states']=={'done':2,'failed':2}
    with pytest.raises(ValueError):compare(store,*a['experiments'],'합성 검증')


def test_paired_unequal_sets(store):
    def entries(s,n,v):
        return (s,'done',{},[{'condition':'track','case':i,'metrics':{'error':v}} for i in range(n)])
    with store.connect() as db:
        a=add_experiment(db,'toy',{'protocol':'v1'},[entries(None,4,2)])
        b=add_experiment(db,'toy',{'protocol':'v1'},[entries(1,3,1),entries(2,1,4)])
        other=add_experiment(db,'toy',{'protocol':'v2'},[entries(1,2,3)])
    out=compare(store,a,b,'track')
    assert out['unique']==[3,4] and out['excluded']==[1,0]
    assert out['rows'][0]['delta']==.5
    with pytest.raises(ValueError):compare(store,b,other,'track')


def test_backup(store,tmp_path):
    a=submit(store)
    execute(store,a['batch'],PROFILE,execute=True)
    archive=tmp_path/'b.zip'
    create_backup(store,archive)
    other=restore_backup(archive,tmp_path/'new')
    assert catalogue(other)[0]['states']=={'done':2}
    with other.connect() as db:
        for r in db.execute('select meta from research_trials'):
            cp=json.loads(r[0])['checkpoint']
            assert Path(cp['path']).is_relative_to(other.root)
            assert digest(Path(cp['path']))==cp['sha256']


def test_http(tmp_path):
    from backend.app import create_app
    async def suite():
        loop=asyncio.get_running_loop()
        def pulse():loop.call_later(.015,pulse)
        pulse()
        app=create_app(tmp_path/'srv')
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://testserver') as c:
            assert (await c.get('/api/research')).json()==[]
            p=(await c.post('/api/research',json=PROJ)).json()['id']
            path='/api/research/'+p
            assert (await c.post(path+'/plans',json={**DRAFT,'script':'x'})).status_code==422
            assert (await c.post(path+'/plans',json=DRAFT,headers={'origin':'https://invalid.example'})).status_code==403
            assert (await c.post(path+'/plans',json=DRAFT)).json()['count']==2
            monitor=(await c.get('/api/research-activity')).json()
            assert [t['state'] for t in monitor['jobs']]==['queued','queued']
            data=(await c.get(path)).json()
            trial=data['experiments'][0]['jobs'][0]
            url='/api/research-trials/'+trial['id']
            scope={'project_id':p}
            assert (await c.get(url,params=scope)).json()['state']=='queued'
            assert (await c.post(url+'/cancel')).status_code==422
            assert (await c.post(url+'/cancel',params=scope)).json()['state']=='cancelled'
            assert (await c.post(url+'/cancel',params=scope)).status_code==409
            assert not (tmp_path/'srv/research').exists()
    asyncio.run(asyncio.wait_for(suite(),10))


def test_inbox(store,tmp_path):
    from backend.lab_inbox import ingest
    file=tmp_path/'new.json'
    run={'seed':42,'episodes':[{'condition':'x','case':0,'metrics':{'error':1.}}]}
    record=dict(project='toy',name='외부 실행',question='확인',version='2',protocol='v1',config={'rate':.1},eval_seeds=[0],runs=[run])
    file.write_text(json.dumps(record))
    assert ingest(store,file)==1 and ingest(store,file)==0
    file.write_text(json.dumps({**record,'runs':[run,run]}))
    with pytest.raises(ValueError):ingest(store,file)
    file.write_text(json.dumps({**record,'protocol':'v2'}))
    with pytest.raises(ValueError):ingest(store,file)
    assert catalogue(store)[0]['states']=={'done':1}

def test_active_grid_conflict_is_atomic(store):
    submit(store,seeds=[42],parameter='rate',values=[.25])
    with pytest.raises(ValueError,match='시드 42'):
        submit(store,name='다른 제목',parameter='rate',values=[.1,.25])
    assert catalogue(store)[0]['states']=={'queued':1}
    submit(store,seeds=[43],parameter='rate',values=[.25])
    assert catalogue(store)[0]['states']=={'queued':2}


def test_gpu_wait_is_explicit_and_cancelable(store,monkeypatch):
    from backend import lab_worker as worker
    result=submit(store)
    with store.connect() as db:
        task=dict(db.execute("SELECT * FROM research_trials WHERE experiment=?",(result['experiments'][0],)).fetchone())
    monkeypatch.setattr(worker,'gpu_busy',lambda:True)
    with pytest.raises(RuntimeError,match='GPU'):
        worker.wait_until_ready(store,task,False)
    status=iter([True,False])
    monkeypatch.setattr(worker,'gpu_busy',lambda:next(status))
    waits=[]
    monkeypatch.setattr(worker.time,'sleep',waits.append)
    assert worker.wait_until_ready(store,task,True)
    assert waits==[15]
    def cancel(_):
        with store.connect() as db:
            db.execute("UPDATE research_trials SET state='cancelled' WHERE id=?",(task['id'],))
    monkeypatch.setattr(worker,'gpu_busy',lambda:True)
    monkeypatch.setattr(worker.time,'sleep',cancel)
    assert not worker.wait_until_ready(store,task,True)
    assert not (store.root/'research').exists()


def test_seed_order_does_not_bypass_active_guard(store):
    submit(store)
    with pytest.raises(ValueError,match='실행 중'):
        submit(store,seeds=[50,43],eval_seeds=[2,0,1])
    assert catalogue(store)[0]['states']=={'queued':2}


def test_requeue_only_failed_trial_and_pin_inputs(store,monkeypatch):
    import backend.lab_worker as worker
    from backend.research import retry
    base=submit(store)
    execute(store,base['batch'],PROFILE,execute=True)
    child=submit(store,mode='finetune',parent=base['experiments'][0])
    original=worker.generic

    def flaky(req,*args):
        if req['seed']==42:
            raise RuntimeError('synthetic failure')
        return original(req,*args)

    monkeypatch.setattr(worker,'generic',flaky)
    assert execute(store,child['batch'],PROFILE,execute=True)==1
    monkeypatch.setattr(worker,'generic',original)
    failed,done=catalogue(store,'toy')['experiments'][0]['jobs']
    assert failed['state']=='failed' and done['state']=='done'
    with pytest.raises(ValueError):
        retry(store,done['id'])
    attempt=retry(store,failed['id'])
    with pytest.raises(ValueError,match='이미'):
        retry(store,failed['id'])
    with pytest.raises(ValueError,match='실행 설정'):
        execute(store,attempt['batch'],dict(PROFILE,defaults={'rate':.1}))
    assert catalogue(store)[0]['states']=={'queued':1,'done':3,'failed':1}
    assert execute(store,attempt['batch'],PROFILE,execute=True)==0
    again,first,_=catalogue(store,'toy')['experiments']
    assert first['jobs']==[failed,done]
    assert again['retry_of']==failed['id'] and again['attempt']==2
    assert len(again['jobs'])==1
    job=again['jobs'][0]
    assert job['seed']==42 and job['parent_sha']==failed['parent_sha'] and job['state']=='done'
    with pytest.raises(ValueError,match='이미'):
        retry(store,failed['id'])


def test_reject_mutation_during_synthetic_evaluation(store,monkeypatch):
    import backend.lab_worker as worker
    call=worker.run_process

    def mutate(command,work,log,gpu=False):
        call(command,work,log,gpu)
        if log=='evaluate.log':
            (work/'model.bin').write_text('modified')

    monkeypatch.setattr(worker,'run_process',mutate)
    plan=submit(store,seeds=[42])
    assert execute(store,plan['batch'],PROFILE,execute=True)==1
    job=catalogue(store,'toy')['experiments'][0]['jobs'][0]
    assert '모델이 변경' in job['error'] and not job['summary']


def test_interrupted_trial_leaves_remaining_queue_intact(store,monkeypatch):
    import backend.lab_worker as worker
    from backend.research import retry

    def interrupt(*args):
        raise KeyboardInterrupt

    monkeypatch.setattr(worker,'generic',interrupt)
    plan=submit(store)
    with pytest.raises(KeyboardInterrupt):
        execute(store,plan['batch'],PROFILE,execute=True)
    assert catalogue(store)[0]['states']=={'failed':1,'queued':1}
    failed,queued=catalogue(store,'toy')['experiments'][0]['jobs']
    with pytest.raises(ValueError):
        retry(store,queued['id'])
    retry(store,failed['id'])
    assert catalogue(store)[0]['states']=={'failed':1,'queued':2}


def test_manual_recovery_requires_free_lock_and_absent_worker(store,monkeypatch):
    import backend.lab_worker as worker
    from backend.research import retry
    plan=submit(store)
    batch=plan['batch']
    original=worker.generic

    class SimulatedCrash(BaseException):
        pass

    def crash(*args):
        raise SimulatedCrash

    monkeypatch.setattr(worker,'generic',crash)
    with pytest.raises(SimulatedCrash):
        execute(store,batch,PROFILE,execute=True)
    tid=catalogue(store,'toy')['experiments'][0]['jobs'][0]['id']
    with pytest.raises(ValueError,match='PID'):
        worker.recover_interrupted(store,batch,tid)
    with store.connect() as db:
        old=json.loads(one(db,'trials',tid)['meta'])
        old['worker_pid']=2**31
        db.execute('UPDATE research_trials SET meta=? WHERE id=?',(json.dumps(old),tid))
    with worker.worker_guard(store.root/'research'):
        with pytest.raises(BlockingIOError):
            worker.recover_interrupted(store,batch,tid)
    assert catalogue(store)[0]['states']=={'training':1,'queued':1}
    with pytest.raises(ValueError):
        worker.recover_interrupted(store,'wrong',tid)
    worker.recover_interrupted(store,batch,tid)
    with pytest.raises(ValueError):
        worker.recover_interrupted(store,batch,tid)
    with store.connect() as db:
        meta=json.loads(one(db,'trials',tid)['meta'])
        assert meta['recovered_from']=='training' and meta['recovered_at']>=meta['started']
    attempt=retry(store,tid)
    monkeypatch.setattr(worker,'generic',original)
    assert execute(store,attempt['batch'],PROFILE,execute=True)==0
    assert catalogue(store)[0]['states']=={'done':1,'queued':1,'failed':1}


def test_retries_are_serialized_and_can_be_retried_again(store,tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from backend.research import retry
    extra=tmp_path/'fixture.txt'
    extra.write_text('version1')
    profile=dict(PROFILE,sources=[str(extra)])
    plan=submit(store,seeds=[42],parameter='rate',values=[2])
    assert execute(store,plan['batch'],profile,execute=True)==1
    failed=catalogue(store,'toy')['experiments'][0]['jobs'][0]

    def submit_retry(_):
        try:
            return retry(store,failed['id'])
        except ValueError as exc:
            assert '이미' in str(exc)
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts=[v for v in pool.map(submit_retry,range(2)) if v]
    assert len(attempts)==1
    extra.write_text('version2')
    with pytest.raises(ValueError,match='실행 설정'):
        execute(store,attempts[0]['batch'],profile)
    extra.write_text('version1')
    assert execute(store,attempts[0]['batch'],profile,execute=True)==1
    second=catalogue(store,'toy')['experiments'][0]['jobs'][0]
    retry(store,second['id'])
    third=catalogue(store,'toy')['experiments'][0]
    assert third['attempt']==3 and third['retry_of']==second['id']
    assert catalogue(store)[0]['states']=={'queued':1,'failed':2}
