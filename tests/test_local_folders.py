"""Exercise both import paths using real temporary directories with no desktop."""
import pytest
from fastapi.testclient import TestClient

from backend import local_folders
from backend.app import create_app
from test_desktop_picker import HEADERS, local, PICK
from test_model_inspector import example
from test_project_folders import create

URL = '/api/local-folders'


def browse(client, path='~', purpose='project', **extra):
    return client.post(URL, headers=HEADERS, json=dict(path=str(path), purpose=purpose, **extra))


def test_choose_without_desktop(tmp_path, monkeypatch):
    home = tmp_path/'local'
    monkeypatch.setenv('HOME', str(home))
    for var in ('DISPLAY', 'WAYLAND_DISPLAY'):
        monkeypatch.delenv(var, raising=False)
    project = home/'Documents'/'실험 폴더'
    project.mkdir(parents=True)
    (project/'train.py').write_text('raise AssertionError')
    (home/'Downloads').mkdir()
    (home/'.hidden').mkdir()
    (home/'ignore.txt').touch()
    model = tmp_path/'external'/'정책'
    example(model)
    (home/'link').symlink_to(model, target_is_directory=True)
    with local(create_app(tmp_path/'db')) as c:
        assert c.get('/api/health').json()['local_folders']
        assert c.post(PICK, headers=HEADERS).status_code == 503
        roots = c.get('/api/allowed-roots').json()
        response = browse(c)
        assert response.headers['cache-control'] == 'no-store'
        first = response.json()
        assert first['path'] == str(home) and not first['stamp']
        assert first['folders'] == ['Documents','Downloads']
        assert '.hidden' in browse(c, hidden=True).json()['folders']
        docs = browse(c, first['places']['문서']).json()
        assert docs['parent'] == str(home) and docs['folders'] == [project.name]
        assert browse(c, '/').json()['parent'] is None
        assert not browse(c, tmp_path/'db').json()['stamp']

        def choose(path, purpose='project'):
            page = browse(c, path, purpose).json()
            assert 'selection' not in page and page['stamp']
            return browse(c, page['path'], purpose, confirm=page['stamp']).json()

        assert create(c, choose, project, False)
        assert browse(c, home/'link').json()['path'] == str(model)
        selected = choose(model, 'bundle')
        assert c.post('/api/research-folders/preview', json=selected).status_code == 403
        assert c.post('/api/import/preview', json={'path':str(model)}).status_code == 403
        preview = c.post('/api/import/preview', json=selected).json()
        assert len(preview['models']) == 2
        payload = dict(selected, model='exported/actor.onnx', revision=preview['revision'])
        assert c.post('/api/import', json=payload).json()['model']['nodes']
        assert c.post('/api/import', json=payload).status_code == 403
        assert c.get('/api/allowed-roots').json() == roots


def test_browse_rejects_other_origins_and_hosts(tmp_path):
    app = create_app(tmp_path/'db')
    body = dict(purpose='bundle', path=str(tmp_path))
    with local(app) as c:
        for headers in ({}, {'Origin': HEADERS['Origin']}, dict(HEADERS, Origin='https://example.invalid'),
                        {**HEADERS, 'Sec-Fetch-Site':'cross-site'}):
            assert c.post(URL, headers=headers, json=body).status_code == 403
        assert c.post('http://example.invalid'+URL, headers=dict(HEADERS, Origin='http://example.invalid'),
                      json=body).status_code == 403
    with TestClient(create_app(tmp_path/'other'), base_url=HEADERS['Origin'], client=('192.0.2.1', 50001)) as other:
        assert other.post(URL, headers=HEADERS, json=body).status_code == 403


def test_stale_or_mismatched_selection(tmp_path, monkeypatch):
    folder = tmp_path/'project'
    folder.mkdir()
    with local(create_app(tmp_path/'db')) as c:
        for path in ('relative', tmp_path/'missing', 'bad\npath'):
            assert browse(c, path).status_code == 400
        assert browse(c, '/proc').status_code == 403
        stamp = browse(c, folder).json()['stamp']
        assert browse(c, folder, 'bundle', confirm=stamp).status_code == 409
        assert browse(c, tmp_path, confirm=stamp).status_code == 409
        assert browse(c, folder, confirm='0.일치하지 않음').status_code == 409
        assert browse(c, folder, confirm='0.'+stamp.split('.')[1]).status_code == 409
        folder.rename(tmp_path/'old')
        folder.mkdir()
        assert browse(c, folder, confirm=stamp).status_code == 409
        monkeypatch.setattr(local_folders, 'LIFETIME', 0)
        assert browse(c, folder, confirm=browse(c, folder).json()['stamp']).status_code == 409


def test_partial_listing_still_allows_direct_navigation(tmp_path, monkeypatch):
    monkeypatch.setattr(local_folders, 'LIMIT', 1)
    for name in ('alpha', 'beta'):
        (tmp_path/name).mkdir()
    with local(create_app(tmp_path/'db')) as c:
        view = browse(c, tmp_path).json()
        assert len(view['folders']) == 1 and view['partial']
        for name in ('alpha', 'beta'):
            assert browse(c, tmp_path/name).json()['folders'] == []


def model_payload(c, path):
    stamp = browse(c, path, 'bundle').json()['stamp']
    selected = browse(c, path, 'bundle', confirm=stamp).json()
    preview = c.post('/api/import/preview', json=selected).json()
    return dict(selected, model='exported/actor.onnx', revision=preview['revision'])


def test_replaced_after_preview_invalidates_selection(tmp_path, monkeypatch):
    path = tmp_path/'policy'
    example(path)
    app = create_app(tmp_path/'db')
    with local(app) as c:
        body = model_payload(c, path)
        moved = path.rename(tmp_path/'original')
        example(path)
        def unexpected(*args, **kwargs):
            pytest.fail('attempted to import the replacement')
        monkeypatch.setattr('backend.app.import_bundle', unexpected)
        assert c.post('/api/import', json=body).status_code == 409
        path.rename(tmp_path/'other')
        moved.rename(path)
        assert c.post('/api/import', json=body).status_code == 403
        assert not app.state.store.policies()


def test_same_selection_simultaneous_import(tmp_path,monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from backend.app import import_bundle

    path = tmp_path/'policy'
    example(path)
    app = create_app(tmp_path/'db')
    entered, release = Event(), Event()

    def paused(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return import_bundle(*args, **kwargs)

    monkeypatch.setattr('backend.app.import_bundle', paused)
    with local(app) as c, ThreadPoolExecutor(max_workers=1) as pool:
        body = model_payload(c, path)
        first = pool.submit(c.post, '/api/import', json=body)
        try:
            assert entered.wait(5)
            assert c.post('/api/import', json=body).status_code == 409
        finally:
            release.set()
        assert first.result().status_code == 200
        assert c.post('/api/import', json=body).status_code == 403
        assert len(app.state.store.policies()) == 1


@pytest.mark.parametrize('host', ['localhost:8765', '127.0.0.1:8765', '[::1]:8765'])
def test_same_origin_local_hosts(tmp_path,host):
    origin = 'http://'+host
    with local(create_app(tmp_path/'db')) as c:
        headers = {**HEADERS, 'Host':host, 'Origin':origin, 'Sec-Fetch-Site':'same-origin'}
        assert c.post(URL, headers=headers, json=dict(purpose='project',path=str(tmp_path))).status_code == 200
