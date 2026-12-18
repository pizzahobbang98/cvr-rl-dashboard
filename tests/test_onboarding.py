import json
import subprocess
import pytest

from backend.core import Store
from backend.sharing import SceneChoice, ShareRequest, export_snapshot, settings
from examples.arm.create import create
from tools import prepare_share_viewer as viewer
from tools.prepare_share_viewer import prepare


def test_example_tracks_target_and_previews_offline(tmp_path, monkeypatch):
    for name in ('ENDPOINT', 'BUCKET', 'ACCESS_KEY_ID', 'SECRET_ACCESS_KEY'):
        monkeypatch.delenv('CVR_R2_' + name, raising=False)
    store = Store(tmp_path / 'workspace')
    run = create(store)
    raw = store.table(run['id'], '0', '0').to_pydict()
    assert run['rows'] == 201 and len(run['sensor_frames']) == 21
    assert raw['_time'][50] == 1 and raw['q'][50] == 0
    assert raw['target'][50] == raw['error'][50] == 0.8
    assert raw['error'][51] == pytest.approx(0.72)
    assert raw['reward_total'][50] == pytest.approx(0.36)
    assert not settings(store)['publish_ready']
    snapshot = export_snapshot(store, ShareRequest(
        policy_id=run['policy_id'], title='합성 예제',
        scenes=[SceneChoice(run_id=run['id'], step=50)], include_video=False))
    scene = json.loads((store.root / 'shares' / snapshot['scenes'][0]['data']).read_text())
    assert scene['recording'] and scene['signals'] and scene['initial_step'] == 50
    assert scene['bookmarks'][0]['label'] == '목표 변경'
    with pytest.raises(FileExistsError):
        create(store)


def test_missing_viewer_does_not_write_partial_output(tmp_path, monkeypatch):
    monkeypatch.setattr(viewer, 'ROOT', tmp_path)
    with pytest.raises(SystemExit, match='git submodule'):
        prepare(tmp_path/'share')
    assert not (tmp_path/'share').exists()


def test_personal_viewer_from_synthetic_checkout(tmp_path, monkeypatch):
    # A real gitlink and throwaway source objects exercise export on a basic clone.
    root = tmp_path/'checkout'
    src = root/'share-viewer'
    src.mkdir(parents=True)
    def git(path, *args):
        return subprocess.check_output(['git', '-C', str(path), '-c', 'user.name=Test',
            '-c', 'user.email=test.invalid', '-c', 'commit.gpgsign=false', *args], text=True).strip()
    for path in (root, src):
        git(path, 'init', '-q')
    for rel in (*viewer.VIEWER_FILES, 'storage-worker/worker.mjs'):
        file = src/rel
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text('synthetic')
    git(src, 'add', '-f', '.')
    git(src, 'commit', '-qm', 'fixture')
    git(root, 'update-index', '--add', '--cacheinfo', '160000', git(src, 'rev-parse', 'HEAD'), 'share-viewer')
    git(root, 'commit', '-qm', 'pin')
    (src/'index.html').write_text('uncommitted')
    (src/'.env').touch()
    monkeypatch.setattr(viewer, 'ROOT', root)
    check_viewer_export(tmp_path)
    assert (tmp_path/'share/viewer/index.html').read_text() == 'synthetic'


def test_personal_viewer_is_unlinked_and_never_overwritten(tmp_path):
    if not (viewer.ROOT/'share-viewer/.git').exists():
        pytest.skip('Optional share-viewer checkout is unavailable')
    check_viewer_export(tmp_path)


def check_viewer_export(tmp_path):
    output = tmp_path / 'share'
    prepare(output)
    config = output / 'viewer/public/config.json'
    assert json.loads(config.read_text()) == {'dataBase': ''}
    worker = json.loads((output / 'worker/wrangler.jsonc').read_text())
    assert worker['vars']['VIEWER_ORIGIN'].endswith('.invalid')
    assert 'account_id' not in worker
    assert not any(p.name in {'.git', '.vercel', '.wrangler', '.env', 'data'} for p in output.rglob('*'))
    config.write_text('local edit')
    with pytest.raises(FileExistsError):
        prepare(output)
    assert config.read_text() == 'local edit'


def test_example_uses_dashboard_port(tmp_path, monkeypatch):
    from examples.arm import create as arm
    monkeypatch.setattr(arm, 'ROOT', tmp_path)
    state = tmp_path/'data'/'server.json'
    state.parent.mkdir()
    assert arm.dashboard_port() == 18766
    state.write_text('{"port":8877}')
    assert arm.dashboard_port() == 8877
    state.write_text('{"port":')
    assert arm.dashboard_port() == 18766
