"""Directory navigation on a loopback dashboard, independent of the desktop session."""
import hashlib
import hmac
import json
import os
import time
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, Field

from .desktop_picker import LIFETIME, folder_identity, require_local_picker

LIMIT = 2000
VIRTUAL = {'/dev', '/proc', '/sys'}


class Browse(BaseModel):
    purpose: Literal['project', 'bundle']
    path: str = Field(default='~', min_length=1, max_length=4096)
    hidden: bool = False
    confirm: str | None = Field(default=None, max_length=100)


def directory(raw):
    if raw == '~' or raw.startswith('~' + os.sep):
        raw = str(Path.home()) + raw[1:]
    if not raw.startswith('/') or any(ord(c) < 32 for c in raw):
        raise HTTPException(400, '홈(~) 또는 /로 시작하는 폴더 경로를 입력하세요.')
    try:
        path = Path(raw).resolve(strict=True)
        str(path).encode('utf-8')
        if len(path.parts) > 1 and '/' + path.parts[1] in VIRTUAL:
            raise HTTPException(403, '시스템 장치 폴더는 열 수 없습니다.')
        if path.is_dir() and os.access(path, os.R_OK | os.X_OK):
            return path
    except (ValueError, RuntimeError, OSError):
        pass
    raise HTTPException(400, '폴더를 열 수 없습니다. 경로와 읽기 권한을 확인하세요.')


def places():
    home = Path.home()
    result = {'홈': str(home)}
    for label, options in [('문서', ('Documents', '문서')), ('다운로드', ('Downloads', '다운로드')),
                           ('바탕화면', ('Desktop', '바탕화면')), ('외장 드라이브', ('/media',))]:
        for name in options:
            if (home / name).is_dir():
                result[label] = str(home / name)
                break
    result['컴퓨터'] = '/'
    return result


def children(path, identity, hidden):
    # Pin the directory while listing. No recursive scan or file content access.
    names = []
    try:
        fd = os.open(path, os.O_DIRECTORY | os.O_NOFOLLOW | os.O_RDONLY)
        try:
            info = os.fstat(fd)
            if [info.st_dev, info.st_ino] != identity:
                raise HTTPException(409, '폴더가 바뀌었습니다. 다시 열어 주세요.')
            with os.scandir(fd) as entries:
                for entry in entries:
                    name = entry.name
                    if (not hidden and name.startswith('.')) or not name.isprintable():
                        continue
                    if str(path / name) in VIRTUAL:
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            names.append(name)
                            if len(names) > LIMIT:
                                break
                    except OSError:
                        continue
        finally:
            os.close(fd)
    except OSError as exc:
        raise HTTPException(403, '폴더 목록을 읽을 수 없습니다. 읽기 권한을 확인하세요.') from exc
    return sorted(names[:LIMIT], key=str.casefold), len(names) > LIMIT


def install(app, desktop, data_root):
    key = os.urandom(32)

    def stamp(at, purpose, path, identity):
        payload = json.dumps([at, purpose, str(path), identity]).encode()
        return str(at) + '.' + hmac.new(key, payload, hashlib.sha256).hexdigest()

    @app.post('/api/local-folders')
    def browse(body: Browse, request: Request, response: Response):
        require_local_picker(request)
        response.headers['Cache-Control'] = 'no-store'
        path = directory(body.path)
        identity = folder_identity(path)
        now = int(time.monotonic())
        # Browsing does not authorize import or expand the remote allowlist.
        selectable = path not in (Path('/'), Path.home(), data_root)
        if body.confirm is not None:
            first = body.confirm.partition('.')[0]
            at = int(first) if first.isascii() and first.isdigit() else -1
            if (not selectable or body.path != str(path) or not 0 <= now - at < LIFETIME
                    or not hmac.compare_digest(body.confirm.encode(), stamp(at, body.purpose, path, identity).encode())):
                raise HTTPException(409, '폴더가 바뀌었거나 선택 시간이 지났습니다. 폴더를 다시 열어 주세요.')
            return desktop.grant(path, body.purpose, expected=identity)
        folders, partial = children(path, identity, body.hidden)
        return dict(path=str(path), parent=str(path.parent) if path != path.parent else None,
                    folders=folders, partial=partial, places=places(),
                    stamp=stamp(now, body.purpose, path, identity) if selectable else None)
