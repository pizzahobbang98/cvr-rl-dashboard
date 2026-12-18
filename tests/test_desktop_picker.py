"""Only synthetic local folders and a stand-in dialog, including in desktop sessions."""
import json
import subprocess

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from backend import desktop_picker as picker
from backend.app import create_app
from backend.core import digest
from backend.research import catalogue
from test_model_inspector import example
from test_project_lifecycle import pair

BASE = 'http://127.0.0.1:8765'
HEADERS = {'Origin': BASE, 'X-Model-Picker': '1'}
API = '/api/import'
PICK = API + '/pick-folder'


def local(app):
    return TestClient(app, base_url=BASE, client=('127.0.0.1', 50001))


def test_desktop_selection_scope_and_registered_files(tmp_path, monkeypatch):
    root = tmp_path / '실험 결과 (1)'
    model = example(root)
    (root / 'log.jsonl').write_text('{"step":1,"reward":2}\n{"step":2,"reward":5}\n')
    monkeypatch.setenv('DISPLAY', ':test')

    def dialog(args, **options):
        assert args[0] == str(picker.ZENITY) and '--directory' in args and '--file-selection' in args
        assert '--timeout=300' in args and not options.get('shell')
        return subprocess.CompletedProcess(args, 0, (str(root)+'\n').encode(), b'')

    app = create_app(tmp_path/'db')
    pair(app.state.store)
    with local(app) as client:
        roots = client.get('/api/allowed-roots').json()
        with monkeypatch.context() as scoped:
            scoped.setattr(subprocess, 'run', dialog)
            choice = client.post(PICK, headers=HEADERS).json()
        assert choice['path'] == str(root) and choice['selection']
        assert client.get('/api/allowed-roots').json() == roots
        preview = API + '/preview'
        assert client.post(API+'/folders', json=choice).status_code == 403
        assert client.post(preview, json={'path': str(root)}).status_code == 403
        for other in (tmp_path, root/'exported', tmp_path/'db'):
            assert client.post(preview, json=dict(choice, path=str(other))).status_code == 403
        assert client.post(API, json=dict(choice, kind='controller')).status_code == 403
        assert client.post(API, json=choice).status_code == 400
        view = client.post(preview, json=choice).json()
        assert len(view['models']) == 2 and not app.state.store.policies()
        body = dict(choice, revision=view['revision'], model='exported/actor.onnx')
        assert client.post(API, json=dict(body, revision='stale')).status_code == 400
        doc = client.post(API, json=body).json()
        assert doc['model']['nodes'] and doc['root'] == str(root)
        assert choice['selection'] not in json.dumps(doc)
        assert client.post(API, json=body).status_code == 403
        assert client.post(preview, json=choice).status_code == 403

    again = create_app(tmp_path/'db')
    with local(again) as client:
        log = '/api/policies/'+doc['id']+'/training-log'
        payload = {'file': 'log.jsonl'}
        assert client.post(log, json=payload).json()['series'][0]['points'][-1] == [2., 5.]
        (root/'unlisted.csv').write_text('step,reward\n1,2\n')
        assert client.post(log, json={'file': 'unlisted.csv'}).status_code == 400
        first = catalogue(again.state.store, 'first')
        trial = next(e for e in first['experiments'] if e['id']=='first1')['jobs'][0]
        link = dict(policy_id=doc['id'], model_sha256=digest(model), revision=first['revision'],
                    experiment='first1', trial=trial['id'], checkpoint='model.pt')
        linked = client.post('/api/research/first/models', json=link).json()
        assert linked['model_links'][0]['matched_to'] == 'checkpoint'
        old = root.rename(tmp_path/'old')
        root.mkdir()
        (root/'log.jsonl').write_text((old/'log.jsonl').read_text())
        assert client.post(log, json=payload).status_code == 409
        root.rename(tmp_path/'other')
        root.symlink_to(old, target_is_directory=True)
        assert client.post(log, json=payload).status_code == 409


def test_dialog_local_only_cancel_expiry_and_replacement(tmp_path, monkeypatch):
    app = create_app(tmp_path/'store')
    root = tmp_path/'folder'
    root.mkdir()
    answers = iter([None, root, root])
    monkeypatch.setattr(picker, 'choose_directory', lambda: next(answers))
    with local(app) as client:
        for headers in ({}, {'Origin': BASE}, {'X-Model-Picker':'1'}, dict(HEADERS, Origin='http://localhost:8765')):
            assert client.post(PICK, headers=headers).status_code == 403
        with TestClient(create_app(tmp_path/'remote'), base_url=BASE, client=('192.0.2.1', 4567)) as remote:
            assert remote.post(PICK, headers=HEADERS).status_code == 403
        assert client.post(PICK, headers=HEADERS).json() == {'path': None}
        with monkeypatch.context() as scoped:
            scoped.setattr(picker, 'LIFETIME', -1)
            expired = client.post(PICK, headers=HEADERS).json()
        assert client.post(API+'/preview', json=expired).status_code == 403
        choice = client.post(PICK, headers=HEADERS).json()
        root.rename(tmp_path/'moved')
        root.mkdir()
        assert client.post(API+'/preview', json=choice).status_code == 409
        assert not app.state.store.policies()


def test_dialog_unavailable_cancel_timeout_and_invalid_output(monkeypatch):
    monkeypatch.delenv('DISPLAY', raising=False)
    monkeypatch.delenv('WAYLAND_DISPLAY', raising=False)
    with pytest.raises(HTTPException) as error:
        picker.choose_directory()
    assert error.value.status_code == 503 and '서버 폴더' in error.value.detail
    monkeypatch.setenv('WAYLAND_DISPLAY', 'test')
    for code, out, err, expected in [(1,b'',b'',None), (1,b'',b'cannot open display',503),
                                     (5,b'',b'',408), (0,b'not absolute\n',b'',400)]:
        monkeypatch.setattr(subprocess, 'run', lambda *a, **kw: subprocess.CompletedProcess([], code, out, err))
        if expected is None:
            assert picker.choose_directory() is None
        else:
            with pytest.raises(HTTPException) as error:
                picker.choose_directory()
            assert error.value.status_code == expected


def test_one_dialog_and_one_import_per_selection(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from backend import app as routes

    app = create_app(tmp_path/'db')
    root = tmp_path/'logs'
    root.mkdir()
    (root/'values.csv').write_text('step,reward\n1,2\n')
    entered, release = Event(), Event()

    def pause(value):
        entered.set()
        assert release.wait(5)
        return value

    monkeypatch.setattr(picker, 'choose_directory', lambda: pause(root))
    original = routes.import_bundle
    monkeypatch.setattr(routes, 'import_bundle', lambda *a, **kw: original(*pause(a), **kw))

    with local(app) as client, ThreadPoolExecutor(max_workers=1) as pool:
        def overlap(url, **kwargs):
            entered.clear()
            release.clear()
            pending = pool.submit(client.post, url, **kwargs)
            try:
                assert entered.wait(5)
                assert client.post(url, **kwargs).status_code == 409
            finally:
                release.set()
            return pending.result(timeout=5)

        choice = overlap(PICK, headers=HEADERS).json()
        preview = client.post(API+'/preview', json=choice).json()
        body = dict(choice, revision=preview['revision'])
        assert overlap(API, json=body).status_code == 200
        assert client.post(API, json=body).status_code == 403
        assert len(app.state.store.policies()) == 1


def test_registered_file_rejects_nested_links_and_pins_open_file(tmp_path):
    root = tmp_path/'selected'
    logs = root/'logs'
    logs.mkdir(parents=True)
    data = logs/'test.csv'
    data.write_bytes(b'original')
    identity = picker.folder_identity(root)
    with picker.open_desktop_file(root, identity, 'logs/test.csv') as stream:
        previous = data.rename(tmp_path/'previous')
        data.symlink_to(previous)
        assert stream.read() == b'original'
    with pytest.raises(OSError):
        with picker.open_desktop_file(root, identity, 'logs/test.csv'):
            pytest.fail('followed file link')
    other = logs.rename(tmp_path/'renamed')
    (other/'plain.csv').write_bytes(b'outside')
    logs.symlink_to(other, target_is_directory=True)
    with pytest.raises(OSError):
        with picker.open_desktop_file(root, identity, 'logs/plain.csv'):
            pytest.fail('followed folder link')


@pytest.mark.parametrize('place,endpoint,preview', [
    ('Documents', '/api/research-folders/pick', '/api/research-folders/preview'),
    ('Downloads', PICK, API+'/preview'),
    ('external', PICK, API+'/preview'),
])
def test_native_selection_is_independent_of_server_roots(tmp_path,monkeypatch,place,endpoint,preview):
    home = tmp_path/'local home'
    home.mkdir()
    root = (tmp_path if place=='external' else home)/place/'학습 결과'
    root.mkdir(parents=True)
    (root/'model.pt').write_bytes(b'synthetic')
    monkeypatch.setenv('HOME',str(home))
    monkeypatch.setenv('DISPLAY',':test')
    app = create_app(tmp_path/'data')

    def dialog(argv, **kwargs):
        assert '--directory' in argv and '--filename='+str(home)+'/' in argv
        assert all(str(app.state.store.root) not in arg for arg in argv)
        return subprocess.CompletedProcess(argv,0,(str(root)+'\n').encode(),b'')

    with local(app) as c:
        with monkeypatch.context() as patch:
            patch.setattr(subprocess,'run',dialog)
            selected = c.post(endpoint,headers=HEADERS).json()
        assert selected['path']==str(root) and selected['selection']
        assert c.post(preview,json=selected).status_code==200
        assert c.post(preview,json={'path':str(root)}).status_code==403
        assert c.post(API+'/folders',json={'path':str(home)}).status_code==403
