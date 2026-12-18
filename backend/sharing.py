"""Selected, immutable, read-only snapshots. Never export a workspace backup.

The public manifest is an allowlist, not a scrubbed copy of a policy/run. Source
paths, policy weights, credentials and unrelated scenes never enter it.
"""
from __future__ import annotations

import copy
import json
import logging
import math
import mimetypes
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from fastapi import HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .core import ROOT, digest, dumps, uid

_lock = threading.RLock()
_export_lock = threading.Lock()
ID = re.compile(r'^[a-f0-9]{32}$')


class SceneChoice(BaseModel):
    run_id: str
    env: str = '0'
    episode: str = '0'
    step: float | None = None


class ShareRequest(BaseModel):
    policy_id: str
    title: str = Field(min_length=1, max_length=120)
    scenes: list[SceneChoice] = Field(default_factory=list, max_length=24)
    include_3d: bool = True
    include_video: bool = True
    include_signals: bool = True
    fields: list[str] | None = None
    selected_joint: str = ''
    mode: str = 'robot'
    follow: bool = True


def _root(store):
    root = store.root / 'shares'
    for child in ('assets', 'shares'):
        (root / child).mkdir(parents=True, exist_ok=True)
    with store.connect() as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS share_exports(id TEXT PRIMARY KEY, document TEXT NOT NULL)')
    return root


def _save(store, doc):
    with store.connect() as conn:
        conn.execute('INSERT OR REPLACE INTO share_exports VALUES(?,?)', (doc['id'], dumps(doc)))


def shares(store):
    _root(store)
    with store.connect() as conn:
        items = [json.loads(row[0]) for row in conn.execute('SELECT document FROM share_exports ORDER BY rowid DESC')]
    for doc in items:
        if doc.get('status') in ('preparing', 'uploading') and doc.get('owner_pid'):
            try:
                os.kill(doc['owner_pid'], 0)
            except ProcessLookupError:
                doc.update(status='ready' if doc.get('size') else 'failed', error='서버 종료로 작업이 중단됐습니다. 공유본을 다시 만들거나 업로드를 다시 시도하세요.')
                _save(store, doc)
    return items


def get_share(store, share_id):
    if not ID.fullmatch(share_id):
        raise ValueError('공유 ID가 올바르지 않습니다.')
    return next((s for s in shares(store) if s['id'] == share_id), None)


class Assets:
    def __init__(self, root):
        self.root = root
        self.files = {}

    def file(self, path, expected=None):
        path = Path(path)
        if not path.is_file():
            raise ValueError('선택한 장면의 원본 자료가 없습니다. 다시 연결해 주세요.')
        sha = digest(path)
        if expected and sha != expected:
            raise ValueError('등록 후 원본이 변경됐습니다. 다시 가져온 후 공유하세요.')
        suffix = path.suffix.lower()
        if suffix not in {'.json', '.rrd', '.mp4', '.webm', '.png', '.jpg', '.webp'}:
            raise ValueError('공유할 수 없는 파일 형식입니다.')
        key = f'assets/{sha}{suffix}'
        target = self.root / key
        if not target.exists():
            temporary = target.with_suffix(f'.{uuid.uuid4().hex}.part')
            try:
                shutil.copyfile(path, temporary)  # no hardlinks into research data
                if digest(temporary) != sha:
                    raise ValueError('복사 중 원본이 변경됐습니다. 기록을 마친 후 다시 공유하세요.')
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
        elif digest(target) != sha:
            raise ValueError('공유 자료의 무결성 검사에 실패했습니다.')
        self.files[key] = {'sha256': sha, 'size': target.stat().st_size}
        return key

    def json(self, value):
        temporary = self.root / f'{uuid.uuid4().hex}.json'
        try:
            temporary.write_text(dumps(value), encoding='utf-8')
            return self.file(temporary)
        finally:
            temporary.unlink(missing_ok=True)

    def binary(self, value):
        temporary = self.root / f'{uuid.uuid4().hex}.rrd'
        try:
            temporary.write_bytes(value)
            return self.file(temporary)
        finally:
            temporary.unlink(missing_ok=True)


def _selected_media(run, choice):
    return [m for m in run.get('media', []) if str(m.get('env', '0')) == choice.env and str(m.get('episode', '0')) == choice.episode]


def _poster(assets, path):
    if not shutil.which('ffmpeg'):
        return None
    output = assets.root / f'{uuid.uuid4().hex}.jpg'
    try:
        result = subprocess.run(['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', str(path), '-frames:v', '1', '-vf', 'scale=960:-2', str(output)], capture_output=True, timeout=45)
        return assets.file(output) if result.returncode == 0 and output.is_file() else None
    finally:
        output.unlink(missing_ok=True)


def export_snapshot(store, request: ShareRequest, share_id=None):
    """Export full selected scenes with their exact original sample clocks."""
    from .semantics import enrich_run
    from .sessions import annotations
    from .robot import build_robot_rrd, robot_info, robot_selection_patch
    from .replay_scene import view_patch

    root = _root(store)
    share_id = share_id or uuid.uuid4().hex
    if not ID.fullmatch(share_id):
        raise ValueError('공유 ID가 올바르지 않습니다.')
    policy = store.policy(request.policy_id)
    assets = Assets(root)
    scenes = []
    seen = set()
    if policy.get('kind') == 'environment':
        if not request.include_3d:
            raise ValueError('정적 코스 공유에는 3D 자료가 필요합니다.')
        course = policy.get('course_scene', {})
        file = course.get('recording', {})
        if not file.get('path'):
            raise ValueError('공유할 3D 코스가 없습니다.')
        scene = {'id': 'course', 'label': policy['name'], 'kind': 'environment',
                 'recording': assets.file(file['path'], file.get('sha256')), 'note': course.get('note', ''),
                 'signals': [], 'media': [], 'parts': [], 'bookmarks': []}
        # SVG is intentionally excluded: no scripts/external references in posters.
        plan = course.get('plan', {})
        if plan.get('path') and Path(plan['path']).suffix.lower() in {'.png', '.jpg', '.webp'}:
            scene['poster'] = assets.file(plan['path'], plan.get('sha256'))
        scenes.append(scene)
    elif not request.scenes:
        raise ValueError('공유할 장면을 하나 이상 선택하세요.')

    for choice in request.scenes if policy.get('kind') != 'environment' else []:
        key = (choice.run_id, choice.env, choice.episode)
        if key in seen:
            continue
        seen.add(key)
        run = enrich_run(store.run(choice.run_id))
        if run['policy_id'] != policy['id']:
            raise ValueError('현재 페이지에 속하지 않은 장면입니다.')
        ep = next((e for e in run.get('episodes', []) if str(e['env']) == choice.env and str(e['episode']) == choice.episode), None)
        if not ep:
            raise ValueError('선택한 장면을 찾을 수 없습니다.')
        raw = store.table(run['id'], choice.env, choice.episode).to_pydict()
        steps, times = raw.get('_step', []), raw.get('_time', [])
        if not steps or len(set(steps)) != len(steps) or any(b <= a for a, b in zip(steps, steps[1:])):
            raise ValueError('장면의 step 시간축이 비어 있거나 증가하지 않습니다.')
        valid_time = len(times) == len(steps) and all(t is not None and math.isfinite(t) for t in times) and all(b > a for a, b in zip(times, times[1:]))
        initial = min(steps, key=lambda s: abs(s - (choice.step if choice.step is not None else steps[0])))
        scene = {'id': str(len(scenes)), 'kind': 'recording', 'label': ep.get('label') or f"{run.get('name', '')} · 장면 {choice.episode}",
                 'version': run.get('name', ''), 'initial_step': initial,
                 'clock': assets.json({'steps': steps, 'times': times if valid_time else steps, 'time_valid': valid_time}),
                 'signals': [], 'media': [], 'parts': [], 'bookmarks': [], 'views': {},
                 'note': '기록된 상태 재생 · 물리 시뮬레이션이나 실시간 연결이 아닙니다.'}
        marks = [e for e in run.get('named_events', []) if str(e.get('env', '0')) == choice.env and str(e.get('episode', '0')) == choice.episode]
        marks += annotations(store, run['id'], choice.env, choice.episode)
        scene['bookmarks'] = [{'step': m['step'], 'label': str(m.get('label', '북마크'))[:160],
                               **({'focus': {'joint': m['focus'].get('joint', ''),
                                             'fields': [n for n in m['focus'].get('fields', []) if n in raw and (request.fields is None or n in request.fields)]}}
                                  if m.get('focus') and request.include_signals else {})} for m in marks if m.get('step') in steps]
        if request.include_signals:
            specs = [s for s in run['signals'] if s['name'] in raw and (request.fields is None or s['name'] in request.fields)]
            if request.fields is not None and set(request.fields) - {s['name'] for s in specs}:
                raise ValueError('선택한 장면에서 수집되지 않은 신호가 있습니다.')
            # Small, lazy-loaded groups. No display reduction: preserve peaks,
            # null gaps and every original timestamp for exact cursor values.
            for offset in range(0, len(specs), 24):
                group = specs[offset:offset + 24]
                url = assets.json({s['name']: raw[s['name']] for s in group})
                for spec in group:
                    scene['signals'].append({k: spec[k] for k in ('name', 'display_name', 'unit', 'description', 'category', 'joint', 'quantity', 'provenance') if k in spec} | {'data': url})
        if request.include_video:
            for media in _selected_media(run, choice):
                file = media['file']
                url = assets.file(file['path'], file.get('sha256'))
                scene['media'].append({k: media[k] for k in ('source', 'label', 'fps', 'duration', 'start_time', 'playback_rate', 'frame_times', 'source_steps', 'time_mapping', 'alignment') if k in media} | {'url': url})
                if not scene.get('poster'):
                    scene['poster'] = _poster(assets, file['path'])
        if request.include_3d and run.get('robot'):
            recording = build_robot_rrd(store, run['id'], choice.env, choice.episode)
            scene['recording'] = assets.file(recording)
            info = robot_info(run, choice.env, choice.episode)
            status = json.loads(recording.with_suffix('.metrics.json').read_text())
            if status.get('sensor_errors'):
                raise ValueError('센서 원본을 읽지 못한 프레임이 있습니다. 로컬 장면에서 자료를 복구한 후 공유하세요.')
            scene['sensors'] = [{k: s[k] for k in ('key', 'label', 'combined', 'reference', 'native_label') if k in s} for s in info['scene']['sensors']]
            scene['scene_info'] = {k: info['scene'][k] for k in ('world_pose', 'coordinates_note', 'points_reason')}
            for part in info['parts']:
                patch = robot_selection_patch(store, run['id'], choice.env, choice.episode, part['name'])
                scene['parts'].append({k: part[k] for k in ('name', 'label', 'kind', 'entity_paths', 'signals', 'fields', 'signal_names') if k in part} | {'patch': assets.binary(patch)})
            scene['reset_materials'] = assets.binary(robot_selection_patch(store, run['id'], choice.env, choice.episode))
            for follow in (True, False):
                for mode, enabled in info['scene']['views'].items():
                    if not enabled:
                        continue
                    sensors = info['scene']['sensors'] if mode in ('points', 'combined') else [None]
                    for sensor in sensors:
                        if mode == 'combined' and not sensor['combined']:
                            continue
                        sensor_key = sensor['key'] if sensor else ''
                        view_key = f'{mode}:{int(follow)}:{sensor_key}'
                        scene['views'][view_key] = assets.binary(view_patch(store, run['id'], choice.env, choice.episode, mode, follow, initial, sensor_key or None))
            scene['initial_joint'] = request.selected_joint if any(p['name'] == request.selected_joint for p in scene['parts']) else ''
            scene['initial_mode'] = request.mode if info['scene']['views'].get(request.mode) else 'robot'
            scene['initial_follow'] = request.follow
        if not scene['media'] and not scene.get('recording') and not scene['signals']:
            raise ValueError('이 장면에서 공유할 자료가 없습니다.')
        scenes.append(scene)

    entries = [{k: s[k] for k in ('id', 'kind', 'label', 'version', 'poster') if k in s} |
               {'has_3d': bool(s.get('recording')), 'has_video': bool(s['media']), 'data': assets.json(s)} for s in scenes]
    manifest = {'schema': 'cvr-share-v1', 'id': share_id, 'title': request.title.strip(),
                'created_at': time.time(), 'viewer_version': '0.39.0', 'scenes': entries,
                'assets': assets.files, 'total_bytes': sum(a['size'] for a in assets.files.values())}
    target = root / 'shares' / share_id
    target.mkdir(exist_ok=True)
    temporary = target / 'manifest.part'
    temporary.write_text(dumps(manifest), encoding='utf-8')
    temporary.replace(target / 'manifest.json')  # publish only after all dependencies exist
    return manifest


def settings(store):
    path = _root(store) / 'settings.json'
    public = json.loads(path.read_text()) if path.exists() else {}
    keys = ('CVR_R2_ENDPOINT', 'CVR_R2_BUCKET', 'CVR_R2_ACCESS_KEY_ID', 'CVR_R2_SECRET_ACCESS_KEY')
    missing = [k for k in keys if not os.environ.get(k)]
    from .cloudflare_storage import connection, available
    oauth = connection(store)
    if oauth and missing:
        ready = available(oauth)
        return {'viewer_url': public.get('viewer_url', ''), 'data_url': public.get('data_url', ''),
                'storage_ready': ready, 'transport': 'cloudflare_oauth', 'storage_account_id': oauth['account_id'],
                'missing_settings': [] if ready else ['Cloudflare 로그인 도구'],
                'publish_ready': ready and bool(public.get('viewer_url') and public.get('data_url'))}
    return {'viewer_url': public.get('viewer_url', ''), 'data_url': public.get('data_url', ''),
            'storage_ready': not missing, 'missing_settings': missing,
            'publish_ready': not missing and bool(public.get('viewer_url') and public.get('data_url'))}


def _remote_config(store):
    config = settings(store)
    if not config['publish_ready']:
        raise ValueError('Vercel 뷰어 주소와 R2 저장소를 먼저 연결해야 합니다. 로컬 공유본과 미리보기는 사용할 수 있습니다.')
    if config.get('transport') == 'cloudflare_oauth':
        from .cloudflare_storage import connection, OAuthR2
        info = connection(store)
        return config, OAuthR2(info, config['data_url']), info['bucket']
    try:
        import boto3
    except ImportError as exc:
        raise ValueError('공유 업로드 의존성이 없습니다. 대시보드 전용 환경에 sharing 패키지를 설치하세요.') from exc
    client = boto3.client('s3', endpoint_url=os.environ['CVR_R2_ENDPOINT'], region_name='auto',
                          aws_access_key_id=os.environ['CVR_R2_ACCESS_KEY_ID'], aws_secret_access_key=os.environ['CVR_R2_SECRET_ACCESS_KEY'])
    return config, client, os.environ['CVR_R2_BUCKET']


def _destination(config, bucket):
    return uid(config.get('storage_account_id') or os.environ.get('CVR_R2_ENDPOINT', ''), bucket, config['data_url'])


def publish_snapshot(store, share_id, remote=None):
    config, client, bucket = remote or _remote_config(store)
    headers = {'User-Agent': 'CVRLab-RLShare/1.0'}
    with urlopen(Request(config['viewer_url'].rstrip('/') + '/share-viewer/config.json', headers=headers), timeout=30) as response:
        if json.load(response).get('dataBase', '').rstrip('/') != config['data_url'].rstrip('/'):
            raise ValueError('배포된 뷰어의 파일 저장소 연결이 다릅니다. 배포 연결을 완료한 후 다시 시도하세요.')
    root = _root(store)
    path = root / 'shares' / share_id / 'manifest.json'
    manifest = json.loads(path.read_text())
    if hasattr(client, 'publish_assets'):
        client.publish_assets(manifest['assets'], root)
    for key, meta in (() if hasattr(client, 'publish_assets') else manifest['assets'].items()):
        try:
            remote = client.head_object(Bucket=bucket, Key=key)
        except client.exceptions.ClientError as exc:
            if str(exc.response.get('Error', {}).get('Code')) not in ('404', 'NoSuchKey', 'NotFound'):
                raise
            remote = {}
        if remote.get('Metadata', {}).get('sha256') != meta['sha256'] or remote.get('ContentLength') != meta['size']:
            source = root / key
            if digest(source) != meta['sha256']:
                raise ValueError('공유 파일의 무결성 검사에 실패했습니다.')
            client.upload_file(str(source), bucket, key, ExtraArgs={'ContentType': mimetypes.guess_type(key)[0] or 'application/octet-stream', 'CacheControl': 'public,max-age=31536000,immutable', 'Metadata': {'sha256': meta['sha256']}})
        verified = client.head_object(Bucket=bucket, Key=key)
        if verified['ContentLength'] != meta['size'] or verified.get('Metadata', {}).get('sha256') != meta['sha256']:
            raise ValueError('업로드 자료의 크기·해시 확인에 실패했습니다.')
    key = f'shares/{share_id}/manifest.json'
    client.put_object(Bucket=bucket, Key=key, Body=path.read_bytes(), ContentType='application/json', CacheControl='no-cache')
    # The durable, anonymous public URL must work before offering a Notion link.
    origin = urlparse(config['viewer_url'])
    origin = origin.scheme + '://' + origin.netloc
    with urlopen(Request(config['data_url'].rstrip('/') + '/' + key, headers={'Origin': origin, **headers}), timeout=30) as response:
        if response.headers.get('Access-Control-Allow-Origin') not in ('*', origin):
            raise ValueError('저장소의 CORS 공개 읽기 설정이 없습니다.')
        if json.load(response).get('id') != share_id:
            raise ValueError('공개 저장소에서 공유본을 확인하지 못했습니다.')
    # Video cursor seeking needs byte-range responses. A 200-only file server
    # can play from the beginning but silently fails when seeking later frames.
    video = next((k for k in manifest['assets'] if k.endswith(('.mp4', '.webm'))), None)
    if video:
        probe = Request(config['data_url'].rstrip('/') + '/' + video, headers={'Origin': origin, 'Range': 'bytes=0-1', **headers})
        with urlopen(probe, timeout=30) as response:
            if response.status != 206 or response.headers.get('Access-Control-Allow-Origin') not in ('*', origin):
                raise ValueError('영상의 공개 읽기·구간 탐색 설정을 확인하세요.')
            response.read(2)
    return config['viewer_url'].rstrip('/') + '/s/' + share_id


def delete_snapshot(store, share_id):
    with _lock:
        doc = get_share(store, share_id)
        if not doc:
            raise KeyError('공유본을 찾을 수 없습니다.')
        if doc['status'] in ('preparing', 'uploading'):
            raise ValueError('진행 중인 작업을 마친 후 삭제하세요.')
        if doc.get('published') or doc.get('remote_attempted'):
            config, client, bucket = _remote_config(store)
            if doc.get('remote_destination') and _destination(config, bucket) != doc['remote_destination']:
                raise ValueError('공유본을 올린 저장소와 현재 연결이 다릅니다. 기존 저장소 연결을 복구한 후 삭제하세요.')
            client.delete_object(Bucket=bucket, Key=f'shares/{share_id}/manifest.json')
            # Content addressed assets may belong to another share; never delete
            # them blindly, nor source files. Remote GC is an explicit operation.
        shutil.rmtree(_root(store) / 'shares' / share_id, ignore_errors=True)
        with store.connect() as conn:
            conn.execute('DELETE FROM share_exports WHERE id=?', (share_id,))
        # Serialise with export: never collect an in-progress scene's assets.
        if _export_lock.acquire(blocking=False):
            try:
                referenced = set()
                for path in (_root(store) / 'shares').glob('*/manifest.json'):
                    referenced.update(json.loads(path.read_text()).get('assets', {}))
                for path in (_root(store) / 'assets').iterdir():
                    if f'assets/{path.name}' not in referenced:
                        path.unlink()
            finally:
                _export_lock.release()


def install(app, store):
    root = _root(store)

    @app.get('/api/shares')
    def listing():
        return {'items': shares(store), 'settings': settings(store)}

    @app.put('/api/shares/settings')
    def configure(body: dict):
        public = {}
        for key in ('viewer_url', 'data_url'):
            value = str(body.get(key, '')).strip().rstrip('/')
            if value:
                parsed = urlparse(value)
                if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
                    raise HTTPException(400, '주소는 사용자 정보·쿼리가 없는 HTTPS 주소여야 합니다.')
            public[key] = value
        (root / 'settings.json').write_text(dumps(public))
        return settings(store)

    @app.post('/api/shares')
    def create(body: ShareRequest):
        policy = store.policy(body.policy_id)
        share_id = uuid.uuid4().hex
        doc = {'id': share_id, 'policy_id': policy['id'], 'title': body.title.strip(), 'created_at': time.time(), 'status': 'preparing', 'owner_pid': os.getpid(), 'published': False, 'preview_url': f'/share-viewer/index.html?share={share_id}&local=1'}
        if not doc['title']:
            raise HTTPException(400, '이름을 입력하세요.')
        with _lock:
            _save(store, doc)
        def work():
            try:
                with _export_lock:
                    manifest = export_snapshot(store, body, share_id)
                with _lock:
                    doc.update(status='ready', size=manifest['total_bytes'], scene_count=len(manifest['scenes']))
                    _save(store, doc)
            except Exception as exc:
                with _lock:
                    # No OS exceptions containing absolute paths in UI/public output.
                    doc.update(status='failed', error=str(exc) if isinstance(exc, ValueError) else f'자료 준비에 실패했습니다 ({type(exc).__name__}).')
                    _save(store, doc)
        threading.Thread(target=work, daemon=True, name=f'share-export-{share_id[:6]}').start()
        return doc

    @app.post('/api/shares/{share_id}/publish')
    def publish(share_id: str):
        with _lock:
            doc = get_share(store, share_id)
            if not doc:
                raise HTTPException(404, '공유본을 찾을 수 없습니다.')
            if doc['status'] != 'ready' and not (doc['status'] == 'failed' and doc.get('size')):
                raise HTTPException(400, '공유 자료 준비가 완료되지 않았습니다.')
            if not settings(store)['publish_ready']:
                raise HTTPException(400, 'Vercel 뷰어와 R2 저장소 연결이 필요합니다.')
            doc.update(status='uploading', error=None, owner_pid=os.getpid())
            _save(store, doc)
        def work():
            try:
                remote = _remote_config(store)
                with _lock:
                    doc.update(remote_attempted=True, remote_destination=_destination(remote[0], remote[2]))
                    _save(store, doc)
                url = publish_snapshot(store, share_id, remote)
                with _lock:
                    doc.update(status='published', published=True, url=url)
                    _save(store, doc)
            except Exception as exc:
                with _lock:
                    doc.update(status='ready', error=str(exc) if isinstance(exc, ValueError) else '업로드를 완료하지 못했습니다. 저장소 연결·공개 읽기·CORS 설정을 확인한 뒤 다시 시도하세요.')
                    _save(store, doc)
                logging.getLogger(__name__).exception('Share upload failed: %s', share_id)
        threading.Thread(target=work, daemon=True, name=f'share-upload-{share_id[:6]}').start()
        return doc

    @app.delete('/api/shares/{share_id}')
    def remove(share_id: str):
        try:
            delete_snapshot(store, share_id)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        except KeyError:
            raise
        except Exception as exc:
            raise HTTPException(502, '공개 공유본을 삭제하지 못했습니다. 저장소 연결 후 다시 시도하세요.') from exc
        return {'deleted': True, 'source_data_unchanged': True}

    # Expose only generated assets/manifests, never settings.json or catalogue.
    app.mount('/share-data/assets', StaticFiles(directory=root / 'assets'), name='share-assets')
    app.mount('/share-data/shares', StaticFiles(directory=root / 'shares'), name='share-manifests')
    viewer = ROOT / 'share-viewer' / 'dist'
    if viewer.is_dir():
        app.mount('/share-viewer', StaticFiles(directory=viewer, html=True), name='share-viewer')
