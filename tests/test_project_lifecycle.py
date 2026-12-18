"""Reversible deletion and project boundaries using only disposable synthetic data."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier

import httpx
import pytest
from fastapi import HTTPException

from backend.core import Store, digest
from backend.lab_import import import_mapush, import_r1
from backend.lab_inbox import ingest
from backend.lab_preview import snapshot
from backend.lab_worker import execute
from backend.research import (Plan, Project, ProjectChange, add_experiment, add_project,
                              catalogue, change_project, compare, init, queue, retry)
from backend.workspace_backup import create_backup, restore_backup

SPEC = Project(name='같은 이름', task='같은 과업', protocol='v1',
               metrics=[dict(name='거리', key='d', unit='cm')])
PLAN = Plan(name='같은 실험', question='거리가 줄었나?', mode='train', seeds=[7],
            eval_seeds=[0], steps=10)


def pair(store):
    checkpoint = store.root/'common.bin'
    checkpoint.write_bytes(b'synthetic')
    meta = dict(checkpoint=dict(path=str(checkpoint), sha256=digest(checkpoint)))
    with store.connect() as db:
        for pid in ('first','second'):
            add_project(db,SPEC,pid)
            for value in (1,2):
                doc = dict(name='실험', mode='archive', protocol='v1', eval_seeds=[0], changes={})
                sample = dict(condition='평지', case=0, metrics={'d':value})
                add_experiment(db,pid,doc,[(7,'done',meta,[sample])],eid=pid+str(value))


@pytest.fixture
def store(tmp_path):
    result = Store(tmp_path/'data')
    init(result)
    pair(result)
    return result


def confirm(card):
    return ProjectChange(name=card['name'],revision=card['revision'])


def test_scoped_api_and_stale_tabs(tmp_path,monkeypatch):
    from backend.app import create_app
    from backend import lab_activity
    monkeypatch.setattr(lab_activity,'gpu_status',lambda: [])
    app = create_app(tmp_path/'api')
    store = app.state.store
    pair(store)

    async def suite():
        # Wake the event loop also on runners with restricted socketpair support.
        loop = asyncio.get_running_loop()
        def pulse():
            loop.call_later(.01,pulse)
        pulse()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport,base_url='http://testserver') as c:
            base = '/api/research/'
            a,b = base+'first',base+'second'
            card = (await c.get(a)).json()
            unchanged = (await c.get(b)).json()
            payload = confirm(card).model_dump()
            async def remove(url, data=payload, **kw):
                return (await c.request('DELETE',url,json=data,**kw)).status_code
            assert await remove(b)==409  # identical names, distinct identity
            assert await remove(a,dict(payload,name='wrong'))==409
            assert await remove(a,headers={'origin':'https://invalid.example'})==403
            assert await remove(a,{})==422
            assert (await c.post(b+'/plans',json=PLAN.model_dump())).status_code==200
            job = (await c.get(b)).json()['experiments'][0]['jobs'][0]
            trial = '/api/research-trials/'+job['id']
            for action in ('','/cancel','/retry'):
                reply = await c.request('POST' if action else 'GET',trial+action,params={'project_id':'first'})
                assert reply.status_code==404
            assert (await c.get(trial,params={'project_id':'second'})).json()['state']=='queued'
            args = dict(project_id='second',left='first1',right='first2',condition='평지')
            assert (await c.get('/api/research-compare',params=args)).status_code==404
            args['project_id']='first'
            assert (await c.get('/api/research-compare',params=args)).json()['n']==1
            assert await remove(a)==200
            assert await remove(a)==404
            assert (await c.get(a)).status_code==404
            assert (await c.get('/api/research-compare',params=args)).status_code==404
            tid = card['experiments'][0]['jobs'][0]['id']
            assert (await c.get('/api/research-trials/'+tid,params={'project_id':'first'})).status_code==404
            assert (await c.post(a+'/plans',json=PLAN.model_dump())).status_code==404
            assert [p['id'] for p in (await c.get('/api/research')).json()]==['second']
            assert [j['project'] for j in (await c.get('/api/research-activity')).json()['jobs']]==['second']
            assert (await c.get(b)).json()['experiments'][1:]==unchanged['experiments']
            deleted, = (await c.get('/api/research-trash')).json()
            assert deleted['id']=='first' and 'experiments' not in deleted
            restore = confirm(deleted).model_dump()
            assert (await c.post(b+'/restore',json=restore)).status_code==404
            assert (await c.post(a+'/restore',json=payload)).status_code==409
            assert (await c.post(a+'/restore',json=restore)).status_code==200
            fresh = (await c.get(a)).json()
            assert fresh['experiments']==card['experiments']
            assert await remove(a)==409
            assert (await c.post(a+'/plans',json=PLAN.model_dump())).status_code==409
            assert (await c.post(a+'/plans',json=PLAN.model_dump(),
                                 params=dict(generation=fresh['generation']))).status_code==200
            assert digest(store.root/'common.bin')==card['experiments'][0]['jobs'][0]['checkpoint']
    asyncio.run(asyncio.wait_for(suite(),15))


@pytest.mark.parametrize('state',['queued','training','evaluating','unknown'])
def test_active_or_unknown_blocks_only_its_project(store,state):
    result = queue(store,'first',PLAN)
    with store.connect() as db:
        db.execute('UPDATE research_trials SET state=? WHERE experiment=?',(state,result['experiments'][0]))
    a = catalogue(store,'first')
    with pytest.raises(HTTPException,match='대기'):
        change_project(store,'first',confirm(a))
    change_project(store,'second',confirm(catalogue(store,'second')))
    assert catalogue(store,'first')==a


def test_concurrent_queue_and_trash_never_orphan_jobs(store):
    ready = Barrier(2)
    request = confirm(catalogue(store,'first'))
    def run(action):
        ready.wait(timeout=5)
        try:
            action()
            return True
        except (KeyError,HTTPException):
            return False
    with ThreadPoolExecutor(max_workers=2) as pool:
        queued,deleted = pool.map(run, [lambda:queue(store,'first',PLAN),
                                        lambda:change_project(store,'first',request)])
    assert queued != deleted
    assert bool(catalogue(store,trash=True))==deleted
    if queued:
        assert catalogue(store,'first')['states']['queued']==1


def test_backup_preserves_trash_and_disallows_stale_restores(store,tmp_path):
    before = catalogue(store,'second')
    old = confirm(catalogue(store,'first'))
    change_project(store,'first',old)
    saved, = catalogue(store,trash=True)
    backup = tmp_path/'catalog.zip'
    create_backup(store,backup)
    other = restore_backup(backup,tmp_path/'restored')
    deleted, = catalogue(other,trash=True)
    assert deleted['id']==saved['id']
    assert catalogue(other,'second')['revision']!=before['revision']
    with pytest.raises(HTTPException):
        change_project(other,'first',confirm(saved),restore=True)
    change_project(other,'first',confirm(deleted),restore=True)
    assert len(catalogue(other))==2
    assert compare(other,'first1','first2','평지')['n']==1
    assert catalogue(store,'second')==before
    assert catalogue(store,trash=True)==[saved]


def test_deleted_projects_skip_imports_and_snapshots(store,tmp_path,monkeypatch):
    from backend import lab_activity, lab_evidence, lab_preview
    with store.connect() as db:
        add_project(db,SPEC,'r1-motion')
        add_project(db,SPEC,'mapush')
    for pid in ('first','r1-motion','mapush'):
        change_project(store,pid,confirm(catalogue(store,pid)))
    file = tmp_path/'record.json'
    file.write_text(json.dumps(dict(project='first',name='외부',question='질문',protocol='v1',
        version='v1',config={},eval_seeds=[0],runs=[dict(seed=7,episodes=[
            dict(case=0,condition='평지',metrics={'d':1})])])))
    with pytest.raises(KeyError):
        ingest(store,file)
    with store.connect() as db:
        assert import_r1(db,tmp_path/'absent')==0
        assert import_mapush(db,tmp_path/'absent')==0
        with pytest.raises(KeyError):
            add_experiment(db,'first',{},[])
    with pytest.raises(KeyError):
        retry(store,catalogue(store,'second')['experiments'][0]['jobs'][0]['id'],'first')
    with pytest.raises(KeyError):
        execute(store,'first1')
    monkeypatch.setattr(lab_activity,'gpu_status',lambda: [])
    monkeypatch.setattr(lab_activity,'reward_progress',lambda *_:pytest.fail('hidden project'))
    monkeypatch.setattr(lab_preview,'ROOT',tmp_path)
    monkeypatch.setattr(lab_evidence,'DATA',store.root)
    assets = tmp_path/'frontend/public/research-local'
    assets.mkdir(parents=True)
    raw = {'first':{'private':1},'second':{'private':2}}
    (assets/'index.json').write_text(json.dumps(raw))
    lab_evidence.build(assets,tmp_path,tmp_path,tmp_path)
    assert json.loads((assets/'index.json').read_text())==raw
    data = snapshot(store)
    assert list(data['/lab-evidence'])==['second']
    assert not data['/research-activity']['external']
    assert 'first' not in json.dumps(data)
    assert len([k for k in data if k.startswith('/research-trials/')])==2


def test_stale_modal_and_mixed_worker_batch(store):
    old = confirm(catalogue(store,'first'))
    with store.connect() as db:
        add_experiment(db,'first',{'mode':'train'},[(7,'failed',{},[])],batch='mixed')
        add_experiment(db,'second',{'mode':'train'},[(7,'failed',{},[])],batch='mixed')
    with pytest.raises(HTTPException,match='기록이 바뀌'):
        change_project(store,'first',old)
    with pytest.raises(ValueError,match='다른 프로젝트'):
        execute(store,'mixed')
    with pytest.raises(ValueError,match='다른 프로젝트'):
        queue(store,'second',PLAN.model_copy(update=dict(mode='finetune',parent='first1')))


def test_media_publish_keeps_other_projects(tmp_path):
    from backend.lab_evidence import publish
    out = tmp_path/'assets'
    out.mkdir()
    (out/'index.json').write_text(json.dumps({'old':{'keep':True}}))
    ready = Barrier(2)
    def write(key):
        folder = out/key
        folder.mkdir()
        (folder/(key+'.txt')).write_text(key)
        ready.wait(timeout=5)
        publish(out,folder,{key:{'label':key}})
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(write,['left','right']))
    assert json.loads((out/'index.json').read_text())=={
        'old':{'keep':True}, 'left':{'label':'left'}, 'right':{'label':'right'}}
    assert (out/'left.txt').read_text()=='left'
    assert (out/'right.txt').read_text()=='right'


def test_retry_and_worker_cannot_cross_lifetimes(store):
    from backend.lab_worker import save
    first = catalogue(store,'first')
    with store.connect() as db:
        doc = {**PLAN.model_dump(),'protocol':'v1','code':'v1','profile':'local','base_config':'base'}
        add_experiment(db,'first',doc,[(7,'failed',{},[])])
    failed = catalogue(store,'first')
    job = failed['experiments'][0]['jobs'][0]
    previous = dict(job,project='first',generation=first['generation'],experiment=failed['experiments'][0]['id'])
    with pytest.raises(KeyError):
        retry(store,job['id'],'second')
    change_project(store,'first',confirm(failed))
    with pytest.raises(KeyError):
        retry(store,job['id'],'first')
    change_project(store,'first',confirm(catalogue(store,trash=True)[0]),restore=True)
    with pytest.raises(HTTPException,match='상태가 바뀌'):
        retry(store,job['id'],'first',previous['generation'])
    with pytest.raises(HTTPException,match='상태가 바뀌'):
        save(store,previous,'done',{})
    current = catalogue(store,'first')
    assert current['experiments']==failed['experiments']
    assert retry(store,job['id'],'first',current['generation'])['count']==1
    assert catalogue(store,'second')['states']=={'done':2}


def test_saved_view_refuses_project_switch_mid_build(store,monkeypatch,tmp_path):
    from backend import lab_activity,lab_preview
    original = lab_preview.compare
    monkeypatch.setattr(lab_preview,'ROOT',tmp_path)
    monkeypatch.setattr(lab_activity,'gpu_status',lambda: [])
    changed = False
    def change_once(*args):
        nonlocal changed
        result = original(*args)
        if args[-1]=='first' and not changed:
            changed = True
            change_project(store,'first',confirm(catalogue(store,'first')))
            change_project(store,'first',confirm(catalogue(store,trash=True)[0]),restore=True)
        return result
    monkeypatch.setattr(lab_preview,'compare',change_once)
    with pytest.raises(ValueError,match='프로젝트 목록이 바뀌'):
        snapshot(store)
