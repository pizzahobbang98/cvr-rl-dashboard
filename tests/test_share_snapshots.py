import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from backend.rerun_compat import RrdReader

from backend.app import create_app
from backend.core import digest
from backend.sharing import Assets, SceneChoice, ShareRequest, _save, delete_snapshot, export_snapshot
from test_v21_replay_scene import spatial_fixture


def request(run):
    return ShareRequest(policy_id=run['policy_id'], title='공유 · 원본 샘플', scenes=[SceneChoice(run_id=run['id'], step=1)], include_video=False)


def detail(store, manifest):
    return json.loads((store.root/'shares'/manifest['scenes'][0]['data']).read_text())


def test_export_is_self_contained_exact_and_does_not_publish_private_fields(tmp_path):
    store, run = spatial_fixture(tmp_path)
    run['metadata']['private_password'] = 'never-publish-this'
    store.save_run(run)
    source = Path(run['data_file'])
    before = digest(source)
    result = export_snapshot(store, request(run))
    scene = detail(store, result)
    clock = json.loads((store.root/'shares'/scene['clock']).read_text())
    raw = store.table(run['id'], '0', '0').to_pydict()
    assert clock['steps'] == raw['_step'] and clock['times'] == raw['_time']
    assert scene['initial_step'] == 1
    assert scene['parts'][0]['name'] == '__body__'
    for spec in scene['signals']:
        assert json.loads((store.root/'shares'/spec['data']).read_text())[spec['name']] == raw[spec['name']]
    assert digest(source) == before
    for key, meta in result['assets'].items():
        path = store.root/'shares'/key
        assert path.is_file() and digest(path) == meta['sha256']
        if path.suffix == '.json':
            text = path.read_text()
            assert str(tmp_path) not in text and 'never-publish-this' not in text
    RrdReader(store.root/'shares'/scene['recording']).store()
    # Every interaction can use static RRDs without the original API or URDF.
    for part in scene['parts']:
        assert (store.root/'shares'/part['patch']).is_file()
    assert any(k.startswith('combined:') for k in scene['views'])
    source.unlink()
    RrdReader(store.root/'shares'/scene['recording']).store()


def test_deleting_one_share_preserves_shared_assets_and_all_originals(tmp_path):
    store, run = spatial_fixture(tmp_path)
    r = request(run)
    a, b = export_snapshot(store, r), export_snapshot(store, r)
    for m in (a, b):
        _save(store, {'id': m['id'], 'status': 'ready'})
    originals = {Path(run['data_file']): digest(Path(run['data_file'])), Path(run['robot']['urdf']): digest(Path(run['robot']['urdf']))}
    delete_snapshot(store, a['id'])
    assert not (store.root/'shares/shares'/a['id']).exists()
    assert all((store.root/'shares'/key).exists() for key in b['assets'])
    delete_snapshot(store, b['id'])
    assert not list((store.root/'shares/assets').iterdir())
    assert all(p.is_file() and digest(p) == sha for p, sha in originals.items())


def test_changed_media_and_cross_policy_scenes_are_rejected(tmp_path):
    store, run = spatial_fixture(tmp_path)
    fake = tmp_path/'movie.mp4'
    fake.write_bytes(b'initial')
    file = store.register_file(run['policy_id'], fake)
    fake.write_bytes(b'changed')
    with pytest.raises(ValueError, match='원본이 변경'):
        Assets(store.root/'shares').file(fake, file['sha256'])
    policy = store.policy(run['policy_id'])
    store.save_policy({**policy, 'id': 'other', 'root': str(tmp_path/'other')})
    with pytest.raises(ValueError, match='속하지 않은'):
        export_snapshot(store, ShareRequest(policy_id='other', title='잘못된 장면', scenes=[SceneChoice(run_id=run['id'])]))


def test_workspace_backup_remains_restorable_with_share_table_and_copies(tmp_path):
    from backend.workspace_backup import create_backup, restore_backup
    store, run = spatial_fixture(tmp_path)
    result = export_snapshot(store, request(run))
    _save(store, {'id': result['id'], 'status': 'ready'})
    archive = create_backup(store, tmp_path/'backup.zip')
    restored = restore_backup(archive, tmp_path/'restored')
    m = restored.root/'shares/shares'/result['id']/'manifest.json'
    assert m.is_file()
    assert all(digest(restored.root/'shares'/key) == meta['sha256'] for key, meta in result['assets'].items())


def test_public_mount_cannot_read_settings_catalogue_or_write_from_notion(tmp_path):
    store, run = spatial_fixture(tmp_path)
    client = TestClient(create_app(store.root))
    (store.root/'shares/settings.json').write_text('{"viewer_url":"https://example.com","data_url":"https://data.example.com"}')
    for path in ('/share-data/settings.json', '/share-data/catalog.sqlite3', '/share-data/assets/../settings.json'):
        r = client.get(path)
        assert r.status_code != 200 or 'viewer_url' not in r.text
    r = client.post('/api/shares', headers={'Origin': 'https://notion.so'}, json=request(run).model_dump())
    assert r.status_code == 403
    assert not client.get('/api/shares').json()['settings']['publish_ready']
    assert client.post('/api/shares/'+'a'*32+'/publish').status_code == 404


def test_remote_manifest_is_published_last_and_deleted_without_deleting_shared_objects(tmp_path, monkeypatch):
    import backend.sharing as sharing
    from botocore.exceptions import ClientError as S3Error
    store, run = spatial_fixture(tmp_path)
    result = export_snapshot(store, request(run))
    events, objects = [], {}
    class Client:
        class exceptions:
            ClientError = S3Error
        def head_object(self, Bucket, Key):
            if Key not in objects:
                raise S3Error({'Error': {'Code': '404'}}, 'HeadObject')
            return objects[Key]
        def upload_file(self, source, bucket, key, ExtraArgs):
            events.append(('asset', key))
            objects[key] = {'ContentLength': Path(source).stat().st_size, 'Metadata': ExtraArgs['Metadata']}
        def put_object(self, **kw):
            events.append(('manifest', kw['Key']))
        def delete_object(self, **kw):
            events.append(('delete', kw['Key']))
    client = Client()
    monkeypatch.setattr(sharing, '_remote_config', lambda store: ({'viewer_url': 'https://viewer.example', 'data_url': 'https://data.example'}, client, 'bucket'))
    class Public:
        headers = {'Access-Control-Allow-Origin': 'https://viewer.example'}
        def __init__(self, value): self.value = value
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return json.dumps(self.value).encode()
    monkeypatch.setattr(sharing, 'urlopen', lambda url, **kwargs: Public({'dataBase': 'https://data.example'} if url.full_url.endswith('/config.json') else result))
    assert sharing.publish_snapshot(store, result['id']) == 'https://viewer.example/s/'+result['id']
    assert events[-1][0] == 'manifest' and len(events) == len(result['assets'])+1
    _save(store, {'id': result['id'], 'status': 'published', 'published': True})
    delete_snapshot(store, result['id'])
    assert [e for e in events if e[0] == 'delete'] == [('delete', f'shares/{result["id"]}/manifest.json')]
