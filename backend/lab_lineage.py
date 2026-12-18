"""Build a redacted, read-only view of the R1 continuation experiments.

Only trusted local roots supply filenames. A manifest is evidence, never an
instruction to open a path. No pickle, tensor loading, simulator or training.
"""
from __future__ import annotations

import csv
import json
import math
import re
import time
from pathlib import Path

from .core import digest
from .lab_paths import LOCAL
from .research import PROJECTS

SEEDS = (42, 43)
GROUPS = {'C6': (6, 'legacy', 'C'), 'C12': (12, 'legacy', 'C'),
          'C': (12, 'grace', 'C'), 'E': (12, 'grace', 'E'), 'F': (12, 'grace', 'F')}
ARMS = ('C0', *GROUPS)
CLIPS = {'dev': ('anti', 'bad'), 'deep': ('super', 'wannabe')}
METRICS = ('path_cm', 'joint_deg', 'joint_speed_rad_s', 'key_cm', 'slip_cm_s',
           'wrist_cm', 'ankle_cm', 'pelvis_speed_m_s')
BASE = 40_001_536
INVALID = (OSError, KeyError, TypeError, ValueError, AttributeError, OverflowError, csv.Error)


def require(ok, message):
    if not ok:
        raise ValueError(message)


def manifest(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size < 2_000_000, 'manifest')
    return json.loads(path.read_text(encoding='utf-8'))


def roots(store, source):
    with store.connect() as db:
        records = db.execute("""SELECT e.doc,t.seed,t.meta FROM research_experiments e
            JOIN research_trials t ON t.experiment=e.id
            WHERE e.project='r1-motion' AND t.state='done'""").fetchall()
    result = {}
    for row in records:
        e, m = json.loads(row['doc']), json.loads(row['meta'])
        seed = row['seed']
        if e.get('mode')!='archive' or e.get('arm')!='C' or m.get('steps')!=BASE or seed not in SEEDS:
            continue
        parent = source / 'models' / f'C-seed{seed}'
        cp, actor = digest(parent/'last.pt'), digest(parent/f'actor-{BASE:010d}.npz')
        if cp == m.get('checkpoint',{}).get('sha256') and actor == m.get('actor',{}).get('sha256'):
            result[seed] = {'seed':seed, 'checkpoint':cp, 'actor':actor}
    return result


def branch(folder, group, seed, root):
    directory = folder/f'{group}_{seed}'
    doc = manifest(directory/'manifest.json')
    require((doc['group'],doc['seed'])==(group,seed), 'identity')
    inputs = doc['input_sha']
    parent = [v for k,v in inputs.items() if Path(k).name=='last.pt']
    require(parent==[root['checkpoint']], 'parent')
    cfg = doc['cfg']
    require((len(cfg['training']),cfg['termination'],cfg['arm'])==GROUPS[group], 'settings')
    require(cfg==manifest(directory/'config.json') and cfg['envs']*cfg['horizon']==4096, 'config')
    checkpoints = sorted(int(f.stem[6:]) for f in directory.glob('actor-*.npz')
                         if re.fullmatch(r'actor-\d{4}',f.stem) and f.is_file()
                         and not f.is_symlink() and f.stat().st_size>0 and int(f.stem[6:])>0)
    return dict(group=group, seed=seed, checkpoints=checkpoints, parent=root['checkpoint'],
                actions=len(cfg['training']), termination=cfg['termination'], reward=cfg['arm'])


def records(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size<8_000_000,'csv')
    rows = {}
    with path.open(newline='', encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            key = (int(row['seed']),row['clip'],int(row['start']),row['arm'])
            require(key not in rows, 'duplicate')
            rows[key] = row
    return rows


def session(path, suite, update, starts, roots_by_seed, branches):
    info = manifest(path/'manifest.json')
    require(1<=starts<=17 and info['starts']==starts and update>0,'round')
    require(set(info['config']['evaluation'])==set(CLIPS[suite]),'clips')
    require(info['config']['limits']==dict(joint_rmse_deg=10.,root_xy_rmse_m=.15,keypoint_mean_m=.10),'limits')
    actors = {}
    for seed in SEEDS:
        for arm in ARMS:
            if arm=='C0':
                sha=roots_by_seed[seed]['actor']
                where=f'C-seed{seed}/actor-{BASE:010d}.npz'
            else:
                require(update in branches[arm,seed]['checkpoints'],'unverified branch')
                where=f'{arm}_{seed}/actor-{update:04d}.npz'
                sha=digest(path.parent/where)
            matching=[v for k,v in info['actors'].items() if Path(k).as_posix().split('/')[-2:]==where.split('/')]
            require(matching==[sha], 'actor')
            actors[arm,seed]=sha
    runs, shared = records(path/'runs.csv'),records(path/'common.csv')
    expected={(s,c,i,a) for s in SEEDS for c in CLIPS[suite] for i in range(starts) for a in ARMS}
    require(set(runs)==set(shared)==expected,'missing trials')
    pairs=[]
    for seed in SEEDS:
        for clip in CLIPS[suite]:
            for start in range(starts):
                def row(a):
                    return runs[seed,clip,start,a]
                initial={row(arm)['initial_sha256'] for arm in ARMS}
                require(len(initial)==1 and re.fullmatch(r'[0-9a-f]{64}',next(iter(initial))), 'initial state')
                length=min(int(row(a)['steps']) for a in ARMS)
                require(length>=0, 'length')
                case={}
                for arm in ARMS:
                    r=row(arm)
                    q=shared[seed,clip,start,arm]
                    require(r['actor_sha256']==actors[arm,seed], 'actor mismatch')
                    require(int(q['n'])==length and int(q['excluded'])==int(r['steps'])-length,'interval')
                    require(r['finished'] in ('0','1') and r['passed'] in ('0','1'),'flags')
                    steps=int(r['steps'])
                    require(steps>0 or r['finished']=='0','completed without observations')
                    scores=[float(r[k]) for k in ('path_cm','joint_deg','key_cm')] if steps else []
                    require(all(math.isfinite(v) and v>=0 for v in scores),'invalid full trial metric')
                    ok=r['finished']=='1' and all(v<=cap for v,cap in zip(scores,(15,10,10)))
                    require(int(r['passed'])==int(ok),'pass rule')
                    values={k:float(q[k]) for k in METRICS} if length else {}
                    seconds=float(r['seconds'])
                    require(all(math.isfinite(v) and v>=0 for v in (*values.values(),seconds)), 'metric')
                    case[arm]=dict(**values, complete=100*int(r['finished']),passed=100*int(ok),
                                   seconds=seconds, excluded=int(q['excluded']))
                pairs.append(dict(seed=seed,clip=clip,start=start,n=length,results=case))
    return dict(suite=suite, update=update, starts=starts, cases=pairs,
                actors={f'{a}_{s}':sha for (a,s),sha in actors.items()})


def lineage(store, *, folder=None, source=None):
    with store.connect() as db:
        if not db.execute(PROJECTS+" WHERE p.id='r1-motion' AND s.removed IS NULL").fetchone():
            return {}
    folder=LOCAL['r1_progress'] if folder is None else folder
    source=LOCAL['r1'] if source is None else source
    if not folder.is_dir() or not any((folder/f'{a}_{s}/manifest.json').is_file() for a in GROUPS for s in SEEDS):
        return {}
    try:
        confirmed=roots(store,source)
    except INVALID:
        confirmed={}
    branches={}
    for group in GROUPS:
        for seed in SEEDS:
            try:
                branches[group,seed]=branch(folder,group,seed,confirmed[seed])
            except INVALID:
                continue
    rounds=[]
    skipped=0
    for path in sorted(folder.glob('eval_*')):
        match=re.fullmatch(r'eval_(dev|deep)_(\d{4})_(\d{1,2})',path.name)
        if not match or path.is_symlink() or not path.is_dir():
            continue
        try:
            rounds.append(session(path,match[1],int(match[2]),int(match[3]),confirmed,branches))
        except INVALID:
            skipped+=1
    rounds.sort(key=lambda d:(-d['update'],-d['starts'],d['suite']!='dev'))
    return dict(at=time.time(), steps=BASE, roots=list(confirmed.values()), branches=list(branches.values()),
                missing=len(SEEDS)*len(GROUPS)-len(branches), skipped=skipped, rounds=rounds)
