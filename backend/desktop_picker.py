"""Ubuntu desktop folder selection for one local model import."""
import os
import stat
import subprocess
import threading
import time
import uuid
from contextlib import ExitStack, contextmanager
from pathlib import Path

from fastapi import HTTPException, Request

ZENITY = Path('/usr/bin/zenity')
LIFETIME = 15 * 60


def choose_directory():
    unavailable = 'Ubuntu 폴더 선택 창을 열 수 없습니다. 서버 폴더를 이용하거나 Ubuntu 바탕 화면에서 대시보드를 시작하세요.'
    timeout = '폴더 선택 시간이 지났습니다. 폴더 찾기를 다시 눌러 주세요.'
    if not (os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY')):
        raise HTTPException(503, unavailable)
    try:
        result = subprocess.run(
            [str(ZENITY), '--file-selection', '--directory', '--title=폴더 선택',
             '--ok-label=이 폴더 선택', '--filename=' + str(Path.home()) + '/', '--timeout=300'],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=310, check=False,
            env={**os.environ, 'CUDA_VISIBLE_DEVICES': ''},
        )
    except FileNotFoundError as exc:
        raise HTTPException(503, 'Ubuntu에 Zenity가 없습니다. 서버 폴더를 이용하세요.') from exc
    except subprocess.TimeoutExpired as exc:
        raise HTTPException(408, timeout) from exc
    except OSError as exc:
        raise HTTPException(503, unavailable) from exc
    if result.returncode == 5:
        raise HTTPException(408, timeout)
    if result.returncode == 1 and b'cannot open display' not in result.stderr.lower() and b'Gtk-WARNING' not in result.stderr:
        return None
    if result.returncode:
        raise HTTPException(503, unavailable)
    try:
        raw = result.stdout.decode('utf-8').removesuffix('\n')
        if not raw.startswith('/') or '\n' in raw or '\r' in raw:
            raise ValueError
        return Path(raw).resolve(strict=True)
    except (ValueError, RuntimeError, OSError) as exc:
        raise HTTPException(400, '선택한 폴더의 경로를 확인할 수 없습니다.') from exc


def folder_identity(path):
    try:
        if path.resolve(strict=True) == path and path.is_dir():
            stat = path.stat()
            return [stat.st_dev, stat.st_ino]
    except (OSError, RuntimeError, ValueError):
        pass
    raise HTTPException(409, '선택한 폴더를 찾을 수 없습니다. 폴더를 다시 선택하세요.')


def check_folder(path, identity):
    if folder_identity(path) != identity:
        raise HTTPException(409, '선택한 폴더가 바뀌었습니다. 폴더를 다시 선택하세요.')
    return path


@contextmanager
def open_desktop_file(path, identity, relative):
    """Reopen a registered file below the original directory, without following links."""
    parts = Path(relative).parts
    if not parts or Path(relative).is_absolute() or '..' in parts:
        raise ValueError('등록된 파일을 선택하세요.')
    check_folder(path, identity)
    flags = os.O_RDONLY | os.O_NOFOLLOW
    with ExitStack() as stack:
        parent = os.open(path, flags | os.O_DIRECTORY)
        stack.callback(os.close, parent)
        info = os.fstat(parent)
        if [info.st_dev, info.st_ino] != identity:
            raise HTTPException(409, '선택한 폴더가 바뀌었습니다. 폴더를 다시 선택하세요.')
        for folder in parts[:-1]:
            parent = os.open(folder, flags | os.O_DIRECTORY, dir_fd=parent)
            stack.callback(os.close, parent)
        fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=parent)
        stack.callback(os.close, fd)
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError('일반 파일을 선택하세요.')
            yield stream


def require_local_picker(request: Request):
    origin = request.headers.get('origin')
    if (not request.client or request.client.host not in ('127.0.0.1', '::1')
            or request.url.hostname not in ('localhost', '127.0.0.1', '::1')
            or request.headers.get('sec-fetch-site', 'same-origin') != 'same-origin'
            or origin != f"{request.url.scheme}://{request.headers.get('host')}"
            or request.headers.get('x-model-picker') != '1'):
        raise HTTPException(403, '같은 PC의 대시보드에서 폴더 찾기를 이용하세요.')


class DesktopPicker:
    def __init__(self):
        self.dialog = threading.Lock()
        self.lock = threading.Lock()
        self.pending = {}

    def pick(self, request: Request, purpose='bundle'):
        require_local_picker(request)
        if not self.dialog.acquire(blocking=False):
            raise HTTPException(409, '이미 열려 있는 Ubuntu 폴더 선택 창을 확인하세요.')
        try:
            path = choose_directory()
            if path is None:
                return {'path': None}
            return self.grant(path, purpose)
        finally:
            self.dialog.release()

    def grant(self, path, purpose='bundle', *, expected=None):
        identity = folder_identity(path)
        if expected is not None and identity != expected:
            raise HTTPException(409, '폴더가 바뀌었습니다. 다시 열어 주세요.')
        key = uuid.uuid4().hex
        now = time.monotonic()
        with self.lock:
            self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
            if len(self.pending) >= 32:
                self.pending.pop(next(iter(self.pending)))
            self.pending[key] = (now + LIFETIME, path, identity, purpose)
        return {'path': str(path), 'selection': key}

    def resolve(self, body, purpose='bundle'):
        with self.lock:
            entry = self.pending.get(body.selection)
        if (body.kind != purpose or not entry or entry[3] != purpose or entry[0] <= time.monotonic()
                or str(entry[1]) != body.path):
            raise HTTPException(403, '폴더 선택이 유효하지 않습니다. 폴더 찾기에서 다시 선택하세요.')
        try:
            return check_folder(entry[1], entry[2]), entry[2]
        except HTTPException:
            self.complete(body.selection)
            raise

    def complete(self, key):
        with self.lock:
            self.pending.pop(key, None)
