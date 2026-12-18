from __future__ import annotations

import hashlib
import json
import math
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.environ.get('POLICY_INSPECTOR_DATA', ROOT / 'data')).expanduser().resolve()


def clean(value: Any) -> Any:
    if isinstance(value, dict): return {str(k): clean(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)): return [clean(v) for v in value]
    if isinstance(value, np.ndarray): return clean(value.tolist())
    if isinstance(value, np.generic): return clean(value.item())
    if isinstance(value, float) and not math.isfinite(value): return None
    if value is None or isinstance(value, (str, int, float, bool)): return value
    return str(value)


def dumps(value): return json.dumps(clean(value), ensure_ascii=False, allow_nan=False)
def digest_stream(stream):
    h = hashlib.sha256()
    for chunk in iter(lambda: stream.read(1024 * 1024), b''): h.update(chunk)
    return h.hexdigest()


def digest(path: Path):
    with path.open('rb') as stream:
        return digest_stream(stream)


def uid(*values): return hashlib.sha256('|'.join(map(str, values)).encode()).hexdigest()[:20]


class InertLoader(yaml.SafeLoader):
    """Preserve Python-tagged training config as data. Never import or construct code."""


def inert(loader, tag, node):
    if isinstance(node, yaml.MappingNode): return loader.construct_mapping(node, deep=True)
    if isinstance(node, yaml.SequenceNode): return loader.construct_sequence(node, deep=True)
    return loader.construct_scalar(node)


InertLoader.add_multi_constructor('', inert)


def read_config(path: Path):
    if path.stat().st_size > 16 * 1024 * 1024: raise ValueError('설정 파일이 16 MiB를 초과합니다.')
    with path.open(encoding='utf-8') as stream:
        return clean(json.load(stream) if path.suffix == '.json' else yaml.load(stream, Loader=InertLoader))


def flatten(value, prefix='', limit=4096, include_strings=False):
    out = {}
    def walk(obj, key):
        if len(out) >= limit: return
        if isinstance(obj, dict):
            for k, v in obj.items(): walk(v, f'{key}/{k}' if key else str(k))
        elif isinstance(obj, (list, tuple, np.ndarray)):
            for i, v in enumerate(obj): walk(v, f'{key}[{i}]')
        elif isinstance(obj, (int, float, bool, np.number)) or obj is None or (include_strings and isinstance(obj,str)):
            out[key] = clean(obj)
    walk(value, prefix)
    return out


class Store:
    def __init__(self, root: Path = DATA):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        for name in ['runs', 'exports', 'blobs', 'rrd']: (self.root / name).mkdir(exist_ok=True)
        self.db = self.root / 'catalog.sqlite3'
        with self.connect() as conn:
            conn.executescript('''
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS policies(id TEXT PRIMARY KEY, root TEXT UNIQUE, document TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, policy_id TEXT NOT NULL, document TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS runs_policy ON runs(policy_id);
                CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY, policy_id TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS evaluations(id TEXT PRIMARY KEY, policy_id TEXT NOT NULL, document TEXT NOT NULL);
            ''')
        self.lock = threading.RLock()

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.db, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally: conn.close()

    def save_policy(self, policy):
        with self.connect() as conn:
            conn.execute('INSERT INTO policies VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET document=excluded.document',
                         (policy['id'], policy.get('catalog_key',policy['root']), dumps(policy)))

    def policies(self):
        with self.connect() as conn:
            return [json.loads(row[0]) for row in conn.execute('SELECT document FROM policies ORDER BY rowid DESC')]

    def policy(self, policy_id):
        with self.connect() as conn:
            row = conn.execute('SELECT document FROM policies WHERE id=?', (policy_id,)).fetchone()
        if row is None: raise KeyError('정책을 찾을 수 없습니다.')
        return json.loads(row[0])

    def register_file(self, policy_id, path):
        path = Path(path).resolve()
        sha = digest(path)
        file_id = uid(policy_id, path, sha)
        with self.connect() as conn:
            conn.execute('INSERT OR REPLACE INTO files VALUES(?,?,?,?)', (file_id, policy_id, str(path), sha))
        return {'id': file_id, 'path': str(path), 'sha256': sha, 'size': path.stat().st_size}

    def file(self, file_id):
        with self.connect() as conn:
            row = conn.execute('SELECT * FROM files WHERE id=?', (file_id,)).fetchone()
        if row is None: raise KeyError('등록된 파일이 아닙니다.')
        return dict(row)

    def save_run(self, run, columns=None):
        if columns is not None:
            path = self.root / 'runs' / f'{run["id"]}.parquet'
            tmp = path.with_suffix('.tmp')
            pq.write_table(pa.table(columns), tmp, compression='zstd')
            tmp.replace(path)
            run['data_file'] = str(path)
        with self.connect() as conn:
            conn.execute('INSERT OR REPLACE INTO runs VALUES(?,?,?)', (run['id'], run['policy_id'], dumps(run)))

    def add_media(self,run_id,entry):
        """Serialize worker/UI updates across processes so a finished clip is retained."""
        with self.connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            row=conn.execute('SELECT document FROM runs WHERE id=?',(run_id,)).fetchone()
            if row is None:raise KeyError('실행 기록을 찾을 수 없습니다.')
            run=json.loads(row[0]);run['media']=list({m['id']:m for m in run.get('media',[])+[entry]}.values())
            conn.execute('UPDATE runs SET document=? WHERE id=?',(dumps(run),run_id))
        return run

    def append_run(self,run,rows):
        """Append an immutable part; live refresh never rewrites old telemetry."""
        path=self.root/'runs'/run['id'];path.mkdir(exist_ok=True)
        names=[s['name'] for s in run['signals']]
        schema=pa.schema([('_step',pa.int64()),('_time',pa.float64()),('_env',pa.string()),('_episode',pa.string()),*[(n,pa.float64()) for n in names]])
        part=path/f'part-{run["revision"]:012d}.parquet';tmp=part.with_suffix('.tmp')
        pq.write_table(pa.Table.from_pylist(rows,schema=schema),tmp,compression='zstd');tmp.replace(part)
        run['data_file']=str(path);run['storage']='partitioned_recording'
        self.save_run(run)

    def runs(self, policy_id):
        with self.connect() as conn:
            return [json.loads(row[0]) for row in conn.execute('SELECT document FROM runs WHERE policy_id=? ORDER BY rowid DESC', (policy_id,))]

    def run(self, run_id):
        with self.connect() as conn:
            row = conn.execute('SELECT document FROM runs WHERE id=?', (run_id,)).fetchone()
        if row is None: raise KeyError('실행 기록을 찾을 수 없습니다.')
        return json.loads(row[0])

    def table(self, run_id, env=None, episode=None, fields=None):
        run = self.run(run_id)
        columns = None if fields is None else list(dict.fromkeys(['_step','_time','_env','_episode', *fields]))
        if not run.get('data_file'): return pa.table({})
        filters = []
        if env is not None: filters.append(('_env', '=', str(env)))
        if episode is not None: filters.append(('_episode', '=', str(episode)))
        schema=None
        if run.get('storage')=='partitioned_recording':
            schema=pa.schema([('_step',pa.int64()),('_time',pa.float64()),('_env',pa.string()),('_episode',pa.string()),*[(s['name'],pa.float64()) for s in run['signals']]])
        from .analysis_signals import augment
        derived=fields is None or any(name.startswith('analysis/') for name in fields)
        table=pq.read_table(run['data_file'], columns=None if derived else columns, filters=filters or None,schema=schema)
        if derived:table=augment(table,run['signals'])
        return table.select(columns) if derived and columns is not None else table

    def save_evaluation(self, policy_id, path, document):
        record = {'id': uid(policy_id, path), 'policy_id': policy_id, 'source': str(path), **document}
        with self.connect() as conn:
            conn.execute('INSERT OR REPLACE INTO evaluations VALUES(?,?,?)', (record['id'], policy_id, dumps(record)))

    def evaluations(self, policy_id):
        with self.connect() as conn:
            return [json.loads(row[0]) for row in conn.execute('SELECT document FROM evaluations WHERE policy_id=?', (policy_id,))]
