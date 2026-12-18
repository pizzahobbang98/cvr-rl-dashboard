"""Read-only progress for dashboard jobs and the local R1 reward comparison."""
from __future__ import annotations

import csv
import json
import math
import re
import subprocess
import threading
import time
from pathlib import Path

from .lab_paths import LOCAL
from .research import PROJECTS

GROUPS = ('C', 'E', 'F', 'C12', 'C6')
SEEDS = (42, 43)
STALE = 180
LINE = re.compile(r'^(\w+_\d+) (\d+)/(\d+) \| (\d+) 전이/초 \| 남은 시간 약 ([\d.]+)분$')
_GPU_LOCK = threading.Lock()
_GPU_CACHE = (float('-inf'), [])


def gpu_status():
    """Read aggregate device counters only, never process names or user IDs."""
    global _GPU_CACHE
    with _GPU_LOCK:
        if time.monotonic() - _GPU_CACHE[0] < 10:
            return _GPU_CACHE[1]
        try:
            proc = subprocess.run(
                ['nvidia-smi', '--query-gpu=index,utilization.gpu,memory.used,memory.total',
                 '--format=csv,noheader,nounits'],
                capture_output=True, text=True, check=True, timeout=2,
            )
            devices = []
            for row in csv.reader(proc.stdout.splitlines()):
                idx, load, used, total = map(int, row)
                if idx >= 0 and 0 <= load <= 100 and 0 <= used <= total and total > 0:
                    devices.append(dict(index=idx, load=load, used=used, total=total))
        except (OSError, ValueError, subprocess.SubprocessError):
            devices = []
        _GPU_CACHE = (time.monotonic(), devices)
        return devices


def tail(path: Path):
    """Bound work on each poll. Ignore in-progress records without a newline."""
    try:
        if path.is_symlink() or not path.is_file():
            return [], 0
        with path.open('rb') as f:
            size = f.seek(0, 2)
            f.seek(max(0, size - 65536))
            lines = f.read(65536).split(b'\n')[:-1]
        if size > 65536:
            lines = lines[1:]
        return [line.decode('utf-8', 'replace').strip() for line in lines[-96:]], path.stat().st_mtime
    except OSError:
        return [], 0


def model_progress(path: Path, now: float, budget: int):
    lines, stamp = tail(path)
    points = []
    invalid = False
    for line in lines:
        try:
            obj = json.loads(line)
            if any(isinstance(v, float) and not math.isfinite(v) for v in obj.values()):
                points.clear()
                invalid = True
                continue
            step, elapsed = int(obj['steps']), float(obj['seconds'])
            if step < 0 or not math.isfinite(elapsed) or elapsed < 0:
                continue
            if points and (step <= points[-1][0] or elapsed <= points[-1][1]):
                points.clear()
            points.append((step, elapsed))
            invalid = False
        except (ValueError, KeyError, AttributeError, TypeError, OverflowError):
            continue
    if invalid:
        return dict(invalid=True)
    if not points:
        return {}
    step, elapsed = points[-1]
    first, started = points[-10:][0]
    fresh = 0 <= now - stamp < STALE
    speed = (step - first) / (elapsed - started) if fresh and elapsed > started else None
    if speed and (not math.isfinite(speed) or speed < .001):
        speed = None
    return dict(step=step, target=budget, updated=stamp, stale=not fresh,
                speed=round(speed) if speed else None,
                minutes=round((budget-step)/speed/60, 1) if speed and budget>step else None)


def reward_progress(folder: Path, now: float):
    latest = {}
    for group in GROUPS:
        for seed in SEEDS:
            key = f'{group}_{seed}'
            lines, stamp = tail(folder / (key + '.txt'))
            for line in reversed(lines):
                match = LINE.fullmatch(line)
                if not match or match[1] != key:
                    continue
                step, target, speed = map(int, match.group(2, 3, 4))
                if not 0 < step <= target <= 10**7:
                    continue
                try:
                    eta = float(match[5])
                except ValueError:
                    continue
                if not math.isfinite(eta):
                    continue
                latest[key] = (step, target, speed, eta, stamp)
                break
    if not latest:
        return None
    # Appended console logs may include a shorter pilot run for every seed.
    target = max(v[1] for v in latest.values())
    jobs = []
    for group in GROUPS:
        for seed in SEEDS:
            key = f'{group}_{seed}'
            step, goal, speed, eta, stamp = latest.get(key, (0, 0, 0, 0, 0))
            current = target == goal
            if not current:
                step, stamp = 0, 0
            actor = folder / key / f'actor-{target:04d}.npz'
            saved = step == target and actor.is_file() and actor.stat().st_size > 0
            state = ('saved' if saved else 'waiting' if not current else 'stale'
                     if not 0 <= now-stamp < STALE else 'saving' if step == goal else 'recent')
            jobs.append(dict(group=group, seed=seed, step=step, state=state, updated=stamp,
                             speed=speed if state=='recent' else None,
                             minutes=eta if state=='recent' else None))
    evaluations = []
    for suite, clips in [('dev', ('anti','bad')), ('deep', ('super','wannabe'))]:
        for path in sorted(folder.glob(f'eval_{suite}_{target:04d}_*')):
            if not path.is_dir() or path.is_symlink() or not (path/'manifest.json').is_file():
                continue
            suffix = path.name.rsplit('_',1)[1]
            if not re.fullmatch(r'(?:[1-9]|1[0-7])', suffix):
                continue
            names = {f'{g}_{s}_{clip}_{i:02d}.npz' for g in ('C0',*GROUPS)
                     for s in SEEDS for clip in clips for i in range(int(suffix))}
            count = sum(1 for f in path.iterdir() if f.name in names and f.is_file() and f.stat().st_size)
            evaluations.append(dict(suite=suite, starts=int(suffix), count=count, total=len(names),
                                    summary=(path/'summary.csv').is_file() and count==len(names)))
    return dict(target=target, jobs=jobs, evaluations=evaluations)


def activity(store, *, folder=None, clock=time.time):
    now = clock()
    with store.connect() as db:
        db.execute('BEGIN')
        has_r1 = db.execute(PROJECTS+" WHERE p.id='r1-motion' AND s.removed IS NULL").fetchone()
        trials = db.execute("""SELECT t.id,t.seed,t.state,t.updated,e.project,e.doc,p.doc AS spec
            FROM research_trials t JOIN research_experiments e ON e.id=t.experiment
            JOIN research_projects p ON p.id=e.project
            LEFT JOIN research_project_state s ON s.project=e.project
            WHERE s.removed IS NULL AND t.state IN ('training','evaluating','queued')
            ORDER BY t.state='queued', e.added,t.seed""").fetchall()
    jobs = []
    for trial in trials:
        cfg, project = json.loads(trial['doc']), json.loads(trial['spec'])
        job = dict(project=trial['project'], projectName=project['name'], name=cfg['name'],
                   state=trial['state'], seed=trial['seed'], updated=trial['updated'])
        if trial['state']=='training' and re.fullmatch(r'[a-f0-9]+',trial['id']):
            work = store.root / 'research' / trial['id']
            if project.get('adapter')=='r1':
                try:
                    config = json.loads((work/'config.json').read_text())
                    unit = int(config['envs'])*int(config['horizon'])
                    target = math.ceil(cfg['steps']/unit)*unit
                except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError):
                    target = cfg['steps']
                log = work/'model/log.jsonl'
            else:
                target, log = cfg['steps'], work/'progress.jsonl'
            job.update(model_progress(log, now, target))
        jobs.append(job)
    try:
        external = reward_progress(folder if folder is not None else LOCAL['r1_progress'], now) if has_r1 else None
    except OSError:
        external = None
    return dict(at=now, devices=gpu_status(), jobs=jobs, external=external)
