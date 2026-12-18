import hashlib
import io
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest

from backend.cloudflare_storage import OAuthR2
from backend.core import digest


def test_oauth_uploads_stream_exact_bytes_and_skip_existing_objects(tmp_path, monkeypatch):
    data = b'actual recorded bytes'
    sha = hashlib.sha256(data).hexdigest()
    key = 'assets/'+sha+'.rrd'
    source = tmp_path/key
    source.parent.mkdir()
    source.write_bytes(data)
    config = {'account_id': 'a'*32, 'bucket': 'shares'}
    client = OAuthR2(config, 'https://files.example')
    monkeypatch.setattr(client, '_auth', lambda: 'test-token')
    uploaded, objects = [], {}
    class Response:
        def __init__(self, headers=None): self.headers = headers or {}
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self): return b''
    def request(r):
        if r.method == 'HEAD':
            if key not in objects:
                raise HTTPError(r.full_url, 404, 'missing', Message(), None)
            return Response({'Content-Length': str(len(objects[key])), 'X-Object-MD5': hashlib.md5(objects[key]).hexdigest()})
        assert r.method == 'PUT' and r.get_header('Authorization') == 'Bearer test-token'
        assert hasattr(r.data, 'read')  # no whole-file buffering
        objects[key] = r.data.read()
        uploaded.append(key)
        return Response()
    monkeypatch.setattr(client, '_open', request)
    entries = {key: {'size': len(data), 'sha256': sha}}
    client.publish_assets(entries, tmp_path)
    assert objects[key] == data and digest(source) == sha
    client.publish_assets(entries, tmp_path)
    assert uploaded == [key]
    # A modified local copy cannot overwrite an immutable published asset.
    source.write_bytes(b'changed')
    with pytest.raises(ValueError, match='무결성'):
        client.publish_assets(entries, tmp_path)


def test_upload_verification_detects_remote_corruption_and_deletion_is_scoped(tmp_path, monkeypatch):
    data = b'valid'
    sha = hashlib.sha256(data).hexdigest()
    key = 'assets/'+sha+'.json'
    p = tmp_path/key
    p.parent.mkdir()
    p.write_bytes(data)
    client = OAuthR2({'account_id': 'a'*32, 'bucket': 'shares'}, 'https://files.example')
    monkeypatch.setattr(client, '_auth', lambda: 'test-token')
    monkeypatch.setattr(client, '_head', lambda _: (len(data), 'wrong checksum'))
    monkeypatch.setattr(client, '_request', lambda *args, **kwargs: None)
    with pytest.raises(ValueError, match='체크섬'):
        client.publish_assets({key: {'size': len(data), 'sha256': sha}}, tmp_path)
    with pytest.raises(ValueError, match='공개 목록'):
        client.delete_object(Bucket='shares', Key=key)
    with pytest.raises(ValueError, match='공개 목록'):
        client.delete_object(Bucket='other', Key='shares/'+'b'*32+'/manifest.json')


def test_transient_connection_retry_rewinds_the_stream(monkeypatch):
    import backend.cloudflare_storage as module
    body = io.BytesIO(b'complete recorded bytes')
    attempts = []
    def open_request(request, **kwargs):
        attempts.append(request.data.read())
        if len(attempts) == 1:
            raise URLError('temporary disconnect after sending data')
        return 'ok'
    monkeypatch.setattr(module, 'urlopen', open_request)
    monkeypatch.setattr(module.time, 'sleep', lambda _: None)
    client = OAuthR2({}, 'https://files.example')
    assert client._open(Request('https://api.example/object', data=body)) == 'ok'
    assert attempts == [b'complete recorded bytes'] * 2
