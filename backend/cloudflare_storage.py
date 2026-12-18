"""R2 transport using the existing official Wrangler OAuth login.

Uses the same streaming object API as pinned Wrangler 4.168.0. Credentials are
retrieved in memory by the official CLI, including refresh; never copied into
the dashboard catalogue, exported scenes, browser, or Git repository.
S3 remains available for large files and installations using bucket-scoped keys.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

USER_AGENT = 'CVRLab-RLShare/1.0'
ASSET = re.compile(r'^assets/[a-f0-9]{64}\.(json|rrd|mp4|webm|jpg|png|webp)$')
MANIFEST = re.compile(r'^shares/[a-f0-9]{32}/manifest\.json$')
MAX_UPLOAD = 300 * 1024 * 1024  # Official Wrangler object-upload limit.
_auth_lock = threading.Lock()


def connection(store):
    path = store.root/'shares/cloudflare-account.json'
    if not path.is_file():
        return None
    try:
        config = json.loads(path.read_text())
    except (ValueError, OSError):
        return None
    if not config.get('account_id') or not config.get('bucket'):
        return None
    return config


def available(config):
    return bool(config and shutil.which('node') and Path(config.get('wrangler_cli', '')).is_file())


def md5_file(path):
    checksum = hashlib.md5(usedforsecurity=False)
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            checksum.update(chunk)
    return checksum.hexdigest()


class OAuthR2:
    def __init__(self, config, public_url):
        self.config = config
        self.public_url = public_url.rstrip('/')
        self.token = None

    def _auth(self):
        if self.token:
            return self.token
        env = {**os.environ, 'WRANGLER_SEND_METRICS': 'false', 'CLOUDFLARE_ACCOUNT_ID': self.config['account_id']}
        with _auth_lock:
            result = subprocess.run([shutil.which('node') or 'node', self.config['wrangler_cli'], 'auth', 'token', '--json'],
                                    capture_output=True, text=True, timeout=50, env=env)
        try:
            value = json.loads(result.stdout) if result.returncode == 0 else {}
            token = value.get('token')
        except ValueError:
            token = None
        if not token:
            raise ValueError('Cloudflare 로그인이 만료됐습니다. Wrangler에서 다시 로그인한 뒤 업로드하세요.')
        self.token = token
        return token

    def _open(self, request):
        for attempt in range(4):
            try:
                if hasattr(request.data, 'seek'):
                    request.data.seek(0)
                return urlopen(request, timeout=120)
            except HTTPError as exc:
                if exc.code not in (408, 429, 500, 502, 503, 504) or attempt == 3:
                    raise
                delay = exc.headers.get('Retry-After', '')
                time.sleep(min(60, max(1, int(delay))) if delay.isdecimal() else 2**attempt)
            except (URLError, TimeoutError, ConnectionError) as exc:
                if attempt == 3:
                    raise ValueError('저장소 연결이 일시적으로 끊겼습니다. 업로드를 다시 시도하세요. 이미 확인한 파일은 재사용합니다.') from None
                time.sleep(2**attempt)

    def _request(self, key, method='GET', data=None, headers=None):
        if not ASSET.fullmatch(key) and not MANIFEST.fullmatch(key):
            raise ValueError('공유용 자료 경로만 사용할 수 있습니다.')
        endpoint = 'https://api.cloudflare.com/client/v4/accounts/'+self.config['account_id']+'/r2/buckets/'+quote(self.config['bucket'], safe='')+'/objects/'+quote(key, safe='/')
        request = Request(endpoint, data=data, method=method,
                          headers={'Authorization': 'Bearer '+self._auth(), 'User-Agent': USER_AGENT,
                                   'cf-r2-data-catalog-check': 'true', **(headers or {})})
        try:
            with self._open(request) as response:
                response.read()
        except HTTPError as exc:
            raise ValueError(f'Cloudflare 저장소 요청에 실패했습니다 (HTTP {exc.code}). 로그인·R2 활성화 상태를 확인하세요.') from None

    def _head(self, key):
        request = Request(self.public_url+'/'+key, method='HEAD', headers={'User-Agent': USER_AGENT})
        try:
            with self._open(request) as response:
                return int(response.headers.get('Content-Length', -1)), response.headers.get('X-Object-MD5')
        except HTTPError as exc:
            if exc.code == 404:
                return None
            raise ValueError(f'공개 파일 주소를 읽지 못했습니다 (HTTP {exc.code}).') from None

    def publish_assets(self, entries, root):
        import mimetypes
        from .core import digest
        self._auth()
        def publish(item):
            key, meta = item
            path = root/key
            if not ASSET.fullmatch(key) or not path.is_file() or digest(path) != meta['sha256']:
                raise ValueError('공유 파일의 무결성 검사에 실패했습니다.')
            if path.stat().st_size > MAX_UPLOAD:
                raise ValueError('300 MiB를 넘는 파일은 S3 업로드 연결이 필요합니다. 더 짧은 장면을 공유하거나 S3 연결을 설정하세요.')
            expected = (meta['size'], md5_file(path))
            if self._head(key) == expected:
                return
            with path.open('rb') as stream:
                self._request(key, 'PUT', data=stream, headers={'Content-Type': mimetypes.guess_type(key)[0] or 'application/octet-stream',
                              'Content-Length': str(meta['size']), 'Cache-Control': 'public,max-age=31536000,immutable'})
            if self._head(key) != expected:
                raise ValueError('업로드한 자료의 크기·체크섬이 원본과 다릅니다.')
        # Bound CPU, sockets and memory while training may be active locally.
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(publish, entries.items()))

    def put_object(self, *, Bucket, Key, Body, ContentType, CacheControl):
        if Bucket != self.config['bucket']:
            raise ValueError('연결된 공유 버킷과 다릅니다.')
        self._request(Key, 'PUT', data=Body, headers={'Content-Type': ContentType, 'Content-Length': str(len(Body)), 'Cache-Control': CacheControl})

    def delete_object(self, *, Bucket, Key):
        if Bucket != self.config['bucket'] or not MANIFEST.fullmatch(Key):
            raise ValueError('현재 공유본의 공개 목록만 삭제할 수 있습니다.')
        self._request(Key, 'DELETE')
