"""A project owns a directory reference, never an executable from that directory."""
import json
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Literal

from fastapi import HTTPException, Request
from pydantic import BaseModel, Field, ValidationError

from .core import dumps
from .desktop_picker import check_folder, folder_identity, open_desktop_file
from .lab_inbox import ingest_bytes
from .model_bundle import WEIGHTS
from .research import PROJECTS, Project, add_project, fingerprint, project_card, project_row

LIMIT = 6000
MAX_RESULT = 32 * 1024**2
MAX_FILES = 64
MAX_TOTAL = 64 * 1024**2
SCAN_SECONDS = 3.0
OUTPUT_DIRS = {'results', 'result', 'eval', 'evaluation', 'research-inbox'}
SKIP = {'node_modules', 'venv', '__pycache__', 'build', 'dist'}


class Folder(BaseModel):
    kind: Literal['project'] = 'project'
    path: str = Field(min_length=1, max_length=4096)
    selection: str | None = Field(default=None, max_length=64)


class Confirmed(Folder):
    signature: str
    auto: bool = False


class Create(BaseModel):
    project: Project
    folder: Confirmed


class Attach(BaseModel):
    revision: str
    folder: Confirmed


class Scan(BaseModel):
    version: str
    mode: Literal['list', 'manual', 'auto'] = 'list'


class Toggle(BaseModel):
    version: str
    auto: bool


class OpenModel(BaseModel):
    key: str
    version: str


def discover(root, identity, deadline=None):
    """Bounded metadata scan. Never parse Python, model weights or settings."""
    deadline = deadline if deadline is not None else time.monotonic()+SCAN_SECONDS
    check_folder(root, identity)
    counts = dict(models=0, weights=0, logs=0, configs=0, code=0)
    candidates, results = {}, []
    budget, partial = LIMIT, False

    def visit(parent, parts):
        nonlocal budget, partial
        with os.scandir(parent) as entries:
            for entry in entries:
                if budget <= 0 or time.monotonic() >= deadline:
                    partial = True
                    return
                budget -= 1
                name = entry.name
                if name.startswith('.') or name in SKIP or entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if len(parts) >= 5:
                        partial = True
                        continue
                    try:
                        child = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
                        try:
                            visit(child, (*parts, name))
                        finally:
                            os.close(child)
                    except OSError:
                        partial = True
                    continue
                if not entry.is_file(follow_symlinks=False):
                    continue
                rel = Path(*parts, name).as_posix()
                suffix = Path(name).suffix.lower()
                is_result = suffix == '.json' and (
                    (not parts and name not in ('config.json','model_io.json','manifest.json','metadata.json','package.json','package-lock.json','PROVENANCE.json'))
                    or name.endswith('.experiment.json') or name in ('experiment.json','result.json','results.json')
                    or any(p in OUTPUT_DIRS for p in parts))
                if is_result:
                    results.append(rel)
                if suffix == '.onnx':
                    group = 'models'
                elif suffix in WEIGHTS:
                    group = 'weights'
                elif suffix in ('.csv', '.jsonl') or name.startswith('events.out.tfevents.'):
                    group = 'logs'
                elif suffix == '.py':
                    group = 'code'
                elif suffix in ('.yaml', '.yml', '.toml') or name in ('config.json','model_io.json'):
                    group = 'configs'
                else:
                    continue
                counts[group] += 1
                if group in ('models','weights','logs'):
                    # The bundle importer also understands these conventional children.
                    nested = {'models':('exported',),'weights':('exported','checkpoint','checkpoints'),
                              'logs':('logs','training_logs','tensorboard')}[group]
                    base = parts[:-1] if parts and parts[-1] in nested else parts
                    path = Path(*base).as_posix()
                    candidates[path] = candidates.get(path, 0) + 1

    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if [info.st_dev,info.st_ino] != identity:
            raise HTTPException(409, '프로젝트 폴더가 바뀌었습니다.')
        visit(fd, ())
    finally:
        os.close(fd)
    folders = [dict(relative=name, count=n, key=fingerprint([str(root),identity,name]))
               for name,n in sorted(candidates.items())]
    return dict(name=root.name, path=str(root), counts=counts, partial=partial,
                folders=folders, results=sorted(results), signature=fingerprint([str(root),identity]))


def linked(db, pid, version):
    row = project_row(db, pid)
    link = json.loads(row['doc']).get('_local_folder')
    if not link or link['version'] != version:
        raise HTTPException(409, '프로젝트 폴더 연결이 바뀌었습니다. 다시 열어 주세요.')
    return link


def owner(db, root, identity, exclude=None):
    for row in db.execute(PROJECTS):
        if row['id'] == exclude:
            continue
        doc = json.loads(row['doc'])
        other = doc.get('_local_folder')
        if not other:
            continue
        path = Path(other['path'])
        if identity == other['identity'] or root == path:
            if row['removed'] is not None:
                raise HTTPException(409, '휴지통에 있는 프로젝트입니다. 기존 프로젝트를 복원하세요.')
            return dict(id=row['id'], name=doc['name'])
        if path.is_relative_to(root) or root.is_relative_to(path):
            raise HTTPException(409, '다른 프로젝트와 폴더가 겹칩니다. 프로젝트별로 구분된 폴더를 선택하세요.')


def collect_folder(store, pid, link, summary, seen, *, automatic=False, deadline=None):
    """Only completed evaluation manifests can create experiments."""
    root = Path(link['path'])
    added, errors, ignored = 0, [], 0
    deadline = deadline if deadline is not None else time.monotonic()+SCAN_SECONDS
    processed = total = 0
    pending = False
    for rel in summary['results']:
        stamp = None
        if time.monotonic() >= deadline:
            pending = True
            break
        try:
            with open_desktop_file(root,link['identity'],rel) as stream:
                st = os.fstat(stream.fileno())
                stamp = (link['version'], rel, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
                if stamp in seen:
                    skipped, error = seen[stamp]
                    ignored += skipped
                    if error:
                        errors.append(error)
                    continue
                if processed >= MAX_FILES:
                    pending = True
                    break
                processed += 1
                if st.st_size > MAX_RESULT:
                    raise ValueError('32 MiB를 넘는 파일입니다.')
                if total + st.st_size > MAX_TOTAL:
                    pending = True
                    break
                raw = stream.read(st.st_size)
                total += len(raw)
                end = os.fstat(stream.fileno())
                if len(raw)!=st.st_size or (st.st_size,st.st_mtime_ns,st.st_ctime_ns)!=(end.st_size,end.st_mtime_ns,end.st_ctime_ns):
                    errors.append(f'{rel} · 기록 중인 파일입니다.')
                    continue
            data = json.loads(raw)
            if not isinstance(data,dict) or not {'runs','eval_seeds','protocol'} <= data.keys():
                ignored += 1
                seen[stamp] = (1, None)
                continue
            added += ingest_bytes(store, raw, pid=pid, folder_version=link['version'], automatic=automatic)
            seen[stamp] = (0, None)
        except (ValidationError, json.JSONDecodeError, UnicodeError, RecursionError, OverflowError, TypeError):
            errors.append(f'{rel} · 평가 JSON 형식을 확인하세요.')
            if stamp:
                seen[stamp] = (0, errors[-1])
        except (ValueError, OSError, KeyError) as exc:
            errors.append(f'{rel} · '+(str(exc) if isinstance(exc,ValueError) else '결과를 읽을 수 없습니다.'))
            if stamp and isinstance(exc,ValueError):
                seen[stamp] = (0, errors[-1])
    if len(seen)>2*LIMIT:
        seen.clear()
    return dict(added=added, errors=errors, ignored=ignored, pending=pending)


def install(app, store, desktop, allowed_path, import_lock):
    seen, active, guard = {}, set(), threading.Lock()

    def selected(body):
        if body.selection:
            root, identity = desktop.resolve(body, 'project')
        else:
            root = allowed_path(body.path)
            identity = folder_identity(root)
        if root in (Path(root.anchor), Path.home(), store.root):
            raise HTTPException(400, '전체 저장소 대신 한 프로젝트의 폴더를 선택하세요.')
        return root, identity

    def confirm(db, body, exclude=None):
        root, identity = selected(body)
        if body.signature != fingerprint([str(root),identity]):
            raise HTTPException(409, '선택한 폴더가 바뀌었습니다. 다시 선택하세요.')
        if owner(db, root, identity, exclude):
            raise HTTPException(409, '이미 등록된 프로젝트입니다. 폴더를 다시 열어 주세요.')
        return dict(path=str(root),identity=identity,desktop=bool(body.selection),auto=body.auto,
                    version=uuid.uuid4().hex)

    def inspect(pid, version, deadline=None):
        with store.connect() as db:
            link = linked(db,pid,version)
        root = Path(link['path'])
        if not link['desktop']:
            allowed_path(str(root))
        try:
            return link, discover(root,link['identity'],deadline)
        except OSError as exc:
            raise HTTPException(400, '프로젝트 폴더를 읽을 수 없습니다.') from exc

    @app.post('/api/research-folders/pick')
    def pick(request: Request):
        return desktop.pick(request, 'project')

    @app.post('/api/research-folders/preview')
    def preview(body: Folder):
        root, identity = selected(body)
        with store.connect() as db:
            existing = owner(db,root,identity)
        try:
            return dict(**discover(root,identity),existing=existing)
        except OSError as exc:
            raise HTTPException(400, '폴더 읽기 권한을 확인하세요.') from exc

    @app.post('/api/research-folders/create')
    def create(body: Create):
        if body.project.policy_id:
            raise HTTPException(400, '폴더를 연결한 뒤 프로젝트의 모델을 선택하세요.')
        with import_lock:
            with store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                folder = confirm(db,body.folder)
                pid = add_project(db,body.project,_local_folder=folder)
            desktop.complete(body.folder.selection)
        return {'id':pid}

    @app.post('/api/research-folders/{pid}/attach')
    def attach(pid:str, body:Attach):
        with import_lock:
            with store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                row = project_row(db,pid)
                if project_card(db,row)['revision'] != body.revision:
                    raise HTTPException(409,'프로젝트가 바뀌었습니다. 다시 확인하세요.')
                doc = json.loads(row['doc'])
                doc['_local_folder'] = confirm(db,body.folder,pid)
                db.execute('UPDATE research_projects SET doc=? WHERE id=?',(dumps(doc),pid))
            desktop.complete(body.folder.selection)
        return {'id':pid}

    @app.post('/api/research-folders/{pid}/auto')
    def toggle(pid:str, body:Toggle):
        with store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            link = linked(db,pid,body.version)
            doc = json.loads(project_row(db,pid)['doc'])
            link.update(auto=body.auto,version=uuid.uuid4().hex)
            doc['_local_folder'] = link
            db.execute('UPDATE research_projects SET doc=? WHERE id=?',(dumps(doc),pid))
        return {'auto':body.auto}

    @app.post('/api/research-folders/{pid}/scan')
    def scan(pid:str,body:Scan):
        with guard:
            if pid in active:
                return {'scanning':True}
            active.add(pid)
        try:
            deadline = time.monotonic()+SCAN_SECONDS
            link, summary = inspect(pid,body.version,deadline)
            if body.mode != 'list':
                if body.mode=='auto' and not link['auto']:
                    raise HTTPException(409, '자동 수집이 꺼졌습니다.')
                cache = seen.setdefault(pid,{})
                summary.update(collect_folder(store,pid,link,summary,cache,automatic=body.mode=='auto',deadline=deadline))
            return summary
        finally:
            with guard:
                active.discard(pid)

    @app.post('/api/research-folders/{pid}/open')
    def open_model(pid:str,body:OpenModel):
        link, summary = inspect(pid,body.version)
        match = next((item for item in summary['folders'] if item['key']==body.key),None)
        if not match:
            raise HTTPException(409,'모델 폴더를 다시 확인하세요.')
        path = Path(link['path'])/match['relative']
        folder_identity(path)
        if link['desktop']:
            return desktop.grant(path)
        return {'path':str(allowed_path(str(path)))}
