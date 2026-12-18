"""No actual desktop, research workspace, command or robot is used."""
import json
import pytest
from fastapi.testclient import TestClient

from backend import desktop_picker
from backend.app import create_app
from backend.lab_inbox import ingest
from backend.lab_preview import snapshot

API = '/api/research-folders'
BASE = 'http://127.0.0.1:18766'
HEADERS = {'Origin': BASE, 'X-Model-Picker': '1'}
SPEC = dict(name='연구',task='걷기',protocol='v1',metrics=[dict(key='distance',name='거리',unit='m')])


def result(value=1, **extra):
    record = dict(name='실험',question='거리',protocol='v1',version='A',config={},eval_seeds=[0],
                  runs=[dict(seed=42,episodes=[dict(case=0,condition='flat',metrics=dict(distance=value))])])
    return json.dumps({**record,**extra})


@pytest.fixture
def fixture(tmp_path,monkeypatch):
    app = create_app(tmp_path/'store')
    current = []
    monkeypatch.setattr(desktop_picker,'choose_directory',lambda:current.pop())
    with TestClient(app,base_url=BASE,client=('127.0.0.1',50001)) as c:
        def pick(root):
            current.append(root)
            return c.post(API+'/pick',headers=HEADERS).json()
        yield c,pick,app.state.store


def create(c, pick, root, auto=True):
    selected = pick(root)
    preview = c.post(API+'/preview',json=selected).json()
    assert preview['name']==root.name and not preview['existing']
    payload = dict(folder=dict(selected,signature=preview['signature'],auto=auto), project=dict(SPEC,name=root.name))
    resp = c.post(API+'/create',json=payload)
    assert resp.status_code==200, resp.text
    assert c.post(API+'/create',json=payload).status_code==403
    return resp.json()['id']


def test_switch_isolated_folders_and_results(fixture,tmp_path):
    c,pick,store = fixture
    a,b = tmp_path/'계획 A',tmp_path/'계획 B'
    for i,root in enumerate([a,b],1):
        (root/'results').mkdir(parents=True)
        (root/'results'/'one.json').write_text(result(i))
        (root/'results'/'scores.json').write_text('{"score":1}')
        (root/'models'/'seed1').mkdir(parents=True)
        (root/'models'/'seed1'/f'model{i}.pt').write_bytes(b'fake')
        (root/'train.py').write_text('raise AssertionError')
        (root/'log.jsonl').write_text('{"step":1,"distance":4}')
    (a/'external').symlink_to(b,target_is_directory=True)
    (a/'results'/'other.json').symlink_to(b/'results'/'one.json')
    assert c.get('/api/health').json()['project_folders']
    x,y = create(c,pick,a), create(c,pick,b,False)
    def detail(pid):
        return c.get('/api/research/'+pid).json()
    def call(pid,action='scan',**kwargs):
        return c.post(API+'/'+pid+'/'+action,json=dict(version=detail(pid)['folder_version'],**kwargs))
    assert not detail(x)['experiments'] and not detail(y)['experiments']
    assert c.post(API+'/preview',json=pick(a)).json()['existing']['id']==x
    assert c.post(API+'/preview',json=pick(a/'models')).status_code==409
    assert str(tmp_path) not in json.dumps(snapshot(store,local=False))
    assert call(y,mode='auto').status_code==409
    xa = call(x,mode='auto').json()
    assert xa['added']==1 and xa['ignored']==1 and xa['counts']['weights']==1
    assert call(x,mode='auto').json()['added']==0
    assert not detail(y)['experiments']
    assert call(y,mode='manual').json()['added']==1
    for pid,i in [(x,1),(y,2)]:
        assert detail(pid)['experiments'][0]['jobs'][0]['summary']['flat']['metrics']['distance']==i
    key=next(v['key'] for v in xa['folders'] if v['relative']=='models/seed1')
    assert call(y,'open',key=key).status_code==409
    source=call(x,'open',key=key).json()
    assert c.post('/api/import/preview',json=source).json()['checkpoints'][0]['name']=='model1.pt'
    assert c.post(API+'/preview',json=source).status_code==403
    (a/'results'/'wrong.json').write_text(result(7,project=y))
    (a/'results'/'different.json').write_text(result(8,protocol='other'))
    (a/'results'/'broken.json').write_text('{')
    s=call(x,mode='manual').json()
    assert len(s['errors'])==3 and not s['added']
    (a/'results'/'broken.json').write_text(result(3))
    assert call(x,mode='manual').json()['added']==1
    shared=tmp_path/'shared.json'
    shared.write_text(result(17,project=x))
    with pytest.raises(ValueError):ingest(store,shared)
    assert detail(x)['count']==2 and detail(y)['count']==1
    version=detail(x)['folder_version']
    assert call(x,'auto',auto=False).status_code==200
    assert c.post(API+'/'+x+'/scan',json=dict(version=version,mode='auto')).status_code==409
    assert call(x,mode='auto').status_code==409
    assert not detail(x)['auto_collect']
    before=detail(y)
    a.rename(tmp_path/'moved')
    a.mkdir()
    assert call(x,mode='manual').status_code==409
    assert detail(y)==before


def test_existing_project_server_path_and_lifecycle(fixture,tmp_path):
    c,pick,store=fixture
    root=store.root/'folder'
    root.mkdir()
    (root/'experiment.json').write_text(result())
    plain=c.post('/api/research',json=SPEC).json()['id']
    selected=pick(root)
    assert c.post('/api/import/preview',json=selected).status_code==403
    assert c.post(API+'/preview',json={'path':str(tmp_path)}).status_code==403
    info=c.post(API+'/preview',json={'path':str(root)}).json()
    folder=dict(path=str(root),signature=info['signature'],auto=True)
    def card():
        return c.get('/api/research/'+plain).json()
    url=API+'/'+plain
    body=dict(folder=folder,revision=card()['revision'])
    assert c.post(url+'/attach',json=body).status_code==200
    assert c.post(url+'/attach',json=body).status_code==409
    assert c.post(API+'/create',json=dict(folder=folder,project=SPEC)).status_code==409
    assert c.post(API+'/create',json=dict(folder=dict(folder,path=str(tmp_path)),project=SPEC)).status_code==403
    after=card()
    assert after['has_folder'] and not after['experiments']
    with TestClient(create_app(store.root)) as again:
        res=again.post(url+'/scan',json=dict(version=after['folder_version'],mode='manual'))
        assert res.json()['added']==1
    r=c.request('DELETE','/api/research/'+plain,json=dict(name=SPEC['name'],revision=card()['revision']))
    assert r.status_code==200
    assert c.post(url+'/scan',json=dict(version=after['folder_version'],mode='manual')).status_code==404
    assert c.post(API+'/preview',json=pick(root)).status_code==409
    assert (root/'experiment.json').read_text()==result()


def test_scan_limits_and_model_scope(fixture,tmp_path,monkeypatch):
    from backend import project_folders as folders
    c,pick,store=fixture
    one,two=tmp_path/'one',tmp_path/'two'
    one.mkdir()
    two.mkdir()
    for root in (one,two):
        (root/'run.pt').write_bytes(b'example')
    (one/'one.json').write_text(result(9))
    (one/'two.json').write_text(result(10))
    x,y=[create(c,pick,path) for path in (one,two)]
    monkeypatch.setattr(folders,'MAX_FILES',1)
    def scan(pid,mode='manual'):
        version=c.get('/api/research/'+pid).json()['folder_version']
        return c.post(API+'/'+pid+'/scan',json=dict(version=version,mode=mode)).json()
    first=scan(x)
    assert first['pending'] and first['added']==1
    second=scan(x)
    assert not second['pending'] and second['added']==1
    with monkeypatch.context() as scope:
        scope.setattr(folders,'SCAN_SECONDS',0)
        assert scan(x)['partial']
    version=c.get('/api/research/'+x).json()['folder_version']
    selected=c.post(API+'/'+x+'/open',json=dict(version=version,key=first['folders'][0]['key'])).json()
    preview=c.post('/api/import/preview',json=selected).json()
    model=c.post('/api/import',json=dict(selected,revision=preview['revision'])).json()
    assert c.get('/api/policies',params={'project_id':x}).json()[0]['id']==model['id']
    assert c.get('/api/policies',params={'project_id':y}).json()==[]
    assert len(c.get('/api/policies').json())==1
    assert c.get('/api/policies',params={'project_id':'missing'}).status_code==404


def test_parallel_scans_and_byte_budget(fixture,tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from backend import project_folders as folders
    c,pick,store=fixture
    root=tmp_path/'project'
    root.mkdir()
    for n in (1,2):
        (root/f'{n}.json').write_text(result(n))
    pid=create(c,pick,root)
    url=API+'/'+pid+'/scan'
    body=dict(version=c.get('/api/research/'+pid).json()['folder_version'],mode='auto')
    original=folders.discover
    entered,release=Event(),Event()
    def pause(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)
    monkeypatch.setattr(folders,'discover',pause)
    monkeypatch.setattr(folders,'MAX_TOTAL',len(result().encode())+1)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first=pool.submit(c.post,url,json=body)
        try:
            assert entered.wait(5)
            assert c.post(url,json=body).json()=={'scanning':True}
        finally:
            release.set()
        reply=first.result(timeout=5).json()
    assert reply['added']==1 and reply['pending']
    assert c.post(url,json=body).json()['added']==1


def test_readme_quickstart_import_comparison_and_log(fixture,tmp_path):
    from pathlib import Path
    from shutil import copytree
    from backend.research import compare
    c,pick,store = fixture
    root = copytree(Path(__file__).parents[1]/'examples'/'quickstart', tmp_path/'quickstart')
    selected = pick(root)
    preview = c.post(API+'/preview',json=selected).json()
    assert len(preview['results'])==2 and preview['counts']['logs']==1
    project = dict(name='quickstart',task='일어나기',protocol='stand-v1',
                   metrics=[dict(key='success_rate',name='성공률',unit='%',goal='max')])
    payload = dict(folder=dict(selected,signature=preview['signature'],auto=True), project=project)
    pid = c.post(API+'/create',json=payload).json()['id']
    detail = '/api/research/'+pid
    version = c.get(detail).json()['folder_version']
    def scan():
        return c.post(API+'/'+pid+'/scan',json=dict(version=version,mode='auto')).json()
    summary = scan()
    assert summary['added']==16 and not summary['errors'] and scan()['added']==0
    ids = {e['name']:e['id'] for e in c.get(detail).json()['experiments']}
    report = compare(store,ids['기본 설정'],ids['학습률 절반'],'평지',pid)
    row = report['rows'][0]['selected']
    assert (report['n'],row['left'],row['right'],row['delta']) == (8,50,75,25)
    assert report['verified']==0
    folder = summary['folders'][0]
    choice = c.post(API+'/'+pid+'/open',json=dict(version=version,key=folder['key'])).json()
    view = c.post('/api/import/preview',json=choice).json()
    assert view['other_logs'][0]['name']=='logs/train.csv'
    policy = c.post('/api/import',json=dict(choice,revision=view['revision'])).json()
    series = c.post('/api/policies/'+policy['id']+'/training-log',json={'file':'logs/train.csv'}).json()['series']
    assert any(s['points'][-1]==[600,0.91] for s in series)
