"""Synthetic decision, execution environment and clip integration checks."""
import json
from pathlib import Path
import sys

from fastapi import HTTPException
import pytest

from backend import lab_environment as env
from backend.core import Store, ROOT, digest
from backend.lab_replay import attach, entries, read
from backend.lab_worker import execute
from backend.research import (Project, Plan, ProjectChange, add_project, add_experiment, catalogue,
                              change_project, compare, fingerprint, init, queue)
from backend.workspace_backup import create_backup,restore_backup

TASK=Project(name='비교',task='합성',protocol='v1',metrics=[
    dict(name='거리',key='error',unit='cm'),
    dict(name='완주율',key='complete',unit='%',goal='max'),
    dict(name='성공률',key='success',unit='%',goal='max')])
BASE=dict(name='기준',question='거리가 줄었는가?',mode='archive',protocol='v1',eval_seeds=[0])
PLAN=dict(name='후보',question='거리가 줄었는가?',mode='train',seeds=[3,4],eval_seeds=[0],steps=5)
RULE=dict(baseline='base',metric='error',condition='기본',gain=1,guard='success',loss=2)


def episode(value,success=90,complete=100):
    return dict(condition='기본',case=0,initial_sha256=fingerprint([0,0,1]),
                metrics=dict(error=value,complete=complete,success=success))


def populate(store):
    init(store)
    with store.connect() as db:
        for pid in ('one','two'):
            add_project(db,TASK,pid)
            add_experiment(db,pid,BASE,[(s,'done',{},[episode(5)]) for s in (3,4)],
                           eid='base' if pid=='one' else 'other')


@pytest.fixture
def store(tmp_path,monkeypatch):
    monkeypatch.setattr(env,'RUNNERS',tmp_path/'private')
    store=Store(tmp_path/'db')
    populate(store)
    return store


def candidate(store,episodes,criterion=RULE):
    result=queue(store,'one',Plan(**PLAN,criterion=criterion))
    eid=result['experiments'][0]
    with store.connect() as db:
        for seed,ep in enumerate(episodes,3):
            db.execute("""UPDATE research_trials SET state='done',episodes=?
                          WHERE experiment=? AND seed=?""",(json.dumps([ep]),eid,seed))
    return eid


@pytest.mark.parametrize('values,expected',[
    ([episode(4),episode(4,88)],'met'),
    ([episode(3,87),episode(4,100)],'miss'),  # one guard failure despite a better mean
    ([episode(5),episode(4)],'miss'),
    ([episode(5.5),episode(2)],'hold'),
    ([episode(2),episode(2,complete=0)],'hold'),
    ([episode(1)],'hold'),
    ([episode(3),dict(episode(4),initial_sha256='d'*64)],'hold'),
])
def test_predeclared_decision(store,values,expected):
    eid=candidate(store,values)
    outcome=compare(store,'base',eid,'기본')['decision']
    assert outcome['status']==expected
    assert compare(store,eid,'base','기본')['decision']['status']=='explore'
    assert catalogue(store,'one')['experiments'][0]['criterion']==RULE


def test_prospective_only(store):
    with pytest.raises(ValueError):
        queue(store,'one',Plan(**PLAN,criterion=dict(RULE,baseline='other')))
    for change in (dict(gain=0),dict(guard='error'),dict(metric='unknown'),dict(guard=None),
                   dict(condition='다른 조건'),dict(loss=101),dict(gain=True)):
        with pytest.raises(ValueError):
            queue(store,'one',Plan(**PLAN,criterion={**RULE,**change}))
    new=candidate(store,[episode(2),episode(2)])
    alt=candidate(store,[episode(3),episode(3)],None)
    assert compare(store,alt,new,'기본')['decision']['status']=='explore'
    assert compare(store,'base',alt,'기본')['decision']['status']=='explore'


def runtime(store,tmp_path):
    spec=Project(name='합성',task='환경 확인',protocol='v1',metrics=[dict(name='오차',key='error')])
    with store.connect() as db:
        add_project(db,spec,'toy')
    extra=tmp_path/'config.txt'
    extra.write_text('v1')
    # Keep distinct interpreter paths, both CPU only.
    py=tmp_path/'python-eval'
    py.symlink_to(sys.executable)
    profile=dict(project='toy',protocol='v1',script=str(ROOT/'examples/research/adapter.py'),
                 python=sys.executable,eval_python=str(py),sources=[str(extra)],defaults={'rate':.2})
    env.register(store,'toy',profile)
    return spec.model_dump(),profile,extra


def test_runner_visibility_pinning_and_isolation(store,tmp_path):
    spec,profile,extra=runtime(store,tmp_path)
    info=env.status('toy',spec)
    assert info['state']=='ready' and info['separate']
    assert str(tmp_path) not in json.dumps(info) and 'python' not in info
    assert env.load('toy',spec)['eval_python']==profile['eval_python']
    assert env.status('two',TASK.model_dump())['state']=='unset'
    with pytest.raises(ValueError):
        env.register(store,'two',profile)
    with pytest.raises(ValueError):
        queue(store,'toy',Plan(**PLAN,expected_runner='f'*64))
    job=queue(store,'toy',Plan(**PLAN,expected_runner=info['revision']))
    with pytest.raises(ValueError):
        env.register(store,'toy',profile,True)
    with pytest.raises(ValueError):
        execute(store,job['batch'],dict(profile,gpu=True))
    extra.write_text('v2')
    with pytest.raises(ValueError,match='실행 환경'):
        execute(store,job['batch'],execute=True)
    assert catalogue(store,'toy')['states']=={'queued':2}
    assert not (store.root/'research').exists()
    extra.write_text('v1')
    assert execute(store,job['batch'],execute=True)==0
    assert catalogue(store,'toy')['states']=={'done':2}
    env.location('toy').write_text('{invalid')
    assert env.status('toy',spec)=={'state':'invalid','builtin':False}


def make_clip(folder):
    ffmpeg=pytest.importorskip('imageio_ffmpeg')
    path=folder/'clip.mp4'
    writer=ffmpeg.write_frames(str(path),(64,48),fps=10,codec='libx264',output_params=['-threads','1'])
    writer.send(None)
    for k in range(10):
        writer.send(bytes((20*k,60,100))*64*48)
    writer.close()
    return dict(file=path.name,sha256=digest(path),fps=10,duration=1,start_time=.1,
                times=[0.,.5,1.],signals=[dict(name='거리',unit='cm',values=[4.,2.,1.])])


def bind(store,eid,folder,media,**changes):
    with store.connect() as db:
        row=next(entries(db,'one',eid))
    f=folder/'replays.json'
    f.write_text(json.dumps([{**row,**media,**changes}]))
    return attach(store,'one',eid,f)


def test_verified_replays_backup_and_tampering(store,tmp_path):
    other=candidate(store,[episode(4),episode(3)])
    clip=make_clip(tmp_path)
    for eid in ['base',other]:
        assert bind(store,eid,tmp_path,clip)==1
    rows=compare(store,'base',other,'기본')['cases']
    left,right=rows[0]['replays']
    assert left and right and left!=right and rows[0]['verified']
    assert rows[1]['replays']==[None,None]
    path,m=read(store,'one',left)
    assert m['end']==pytest.approx(1) and 'path' not in m and 'file' not in m
    with pytest.raises(KeyError):
        read(store,'two',left)
    backup=tmp_path/'test.zip'
    create_backup(store,backup)
    copy=restore_backup(backup,tmp_path/'fresh')
    assert digest(read(copy,'one',right)[0])==clip['sha256']
    path.write_bytes(b'changed')
    with pytest.raises(HTTPException):
        read(store,'one',right)
    assert digest(tmp_path/'clip.mp4')==clip['sha256']
    p=catalogue(copy,'one')
    change_project(copy,'one',ProjectChange(name=p['name'],revision=p['revision']))
    with pytest.raises(KeyError):
        read(copy,'one',right)


def test_bad_evidence_never_links(store,tmp_path):
    media=make_clip(tmp_path)
    for change in [dict(case=1),dict(seed=4),dict(episode_sha256='a'*64),dict(sha256='0'*64),
                   dict(file='../clip.mp4'),dict(start_time=2),dict(times=[1,1,2]),
                   dict(times=[0,.5]),dict(duration=4),dict(condition='다른 조건')]:
        with pytest.raises(ValueError):
            bind(store,'base',tmp_path,media,**change)
    with store.connect() as db:
        assert db.execute('SELECT count(*) FROM research_replays').fetchone()[0]==0
    assert not list((store.root/'research-media').rglob('*.mp4'))


def test_optional_worker_attachment_and_corrupt_sidecar(store,monkeypatch,tmp_path):
    from backend import lab_worker
    runtime(store,tmp_path)
    original=lab_worker.generic
    def record(req,work,profile,meta,stage):
        episodes=original(req,work,profile,meta,stage)
        ep=episodes[0]
        clip=make_clip(work)
        item=dict(clip,trial=req['id'],condition=ep['condition'],case=ep['case'],
                  seed=req['seed'],episode_sha256=fingerprint(ep))
        if req['seed']==4:
            item['seed']=3
        (work/'replays.json').write_text(json.dumps([item]))
        return episodes
    monkeypatch.setattr(lab_worker,'generic',record)
    job=queue(store,'toy',Plan(**PLAN))
    assert execute(store,job['batch'],execute=True)==0
    assert catalogue(store,'toy')['states']=={'done':2}
    with store.connect() as db:
        rows=db.execute('SELECT t.seed FROM research_replays r JOIN research_trials t ON t.id=r.trial')
        assert [row[0] for row in rows]==[3]


def test_replay_range_requires_correct_project(tmp_path):
    import asyncio
    import httpx
    from backend.app import create_app
    app=create_app(tmp_path/'app')
    store=app.state.store
    populate(store)
    bind(store,'base',tmp_path,make_clip(tmp_path))
    with store.connect() as db:
        rid=db.execute('SELECT id FROM research_replays').fetchone()[0]
    async def suite():
        loop=asyncio.get_running_loop()
        def pulse():
            loop.call_later(.01,pulse)
        pulse()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://testserver') as client:
            url='/api/research/one/replay/'+rid
            assert (await client.get(url.replace('/one/','/two/')+'/video')).status_code==404
            assert (await client.get(url)).json()['signals'][0]['unit']=='cm'
            response=await client.get(url+'/video',headers={'Range':'bytes=0-30'})
            assert response.status_code==206
            assert response.content==(tmp_path/'clip.mp4').read_bytes()[:31]
    asyncio.run(asyncio.wait_for(suite(),10))


def test_environment_revision_is_reported_without_local_paths(store,tmp_path):
    _,profile,extra=runtime(store,tmp_path)
    left=queue(store,'toy',Plan(**PLAN))
    assert execute(store,left['batch'],execute=True)==0
    extra.write_text('new-version')
    env.register(store,'toy',profile,True)
    right=queue(store,'toy',Plan(**PLAN))
    assert execute(store,right['batch'],execute=True)==0
    diff=compare(store,left['experiments'][0],right['experiments'][0],'합성 검증')['diff']
    assert len(set(diff['runner_revision']))==2
    assert str(tmp_path) not in json.dumps(diff)
