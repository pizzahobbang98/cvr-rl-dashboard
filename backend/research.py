"""Project catalogue and experiment ledger. HTTP only queues jobs, never executes code."""
from __future__ import annotations
import hashlib
import json
import math
import re
import statistics
import time
import uuid
from collections import Counter, defaultdict
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from .core import dumps
from .lab_decision import assess, check_rule
from .lab_environment import status as environment_status

KEY = r'^[a-zA-Z][a-zA-Z0-9_.-]{0,63}$'
STATES = ('queued', 'training', 'evaluating', 'done', 'failed', 'cancelled')


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True, allow_inf_nan=False)


class ProjectChange(Strict):
    name: str = Field(min_length=1, max_length=80)
    revision: str = Field(pattern='^[a-f0-9]{64}$')


class Metric(Strict):
    key: str = Field(pattern=KEY)
    name: str = Field(min_length=1, max_length=60)
    unit: str = Field(default='', max_length=20)
    goal: Literal['min','max'] = 'min'
    # Outcomes and duration use all attempts. A time-averaged error can explicitly
    # request matched completions when the adapter has no aligned trajectories.
    scope: Literal['all', 'completed'] | None = None


class Project(Strict):
    name: str = Field(min_length=1,max_length=80)
    task: str = Field(min_length=1,max_length=100)
    conditions: list[Annotated[str, Field(min_length=1,max_length=120)]] = Field(default_factory=list,max_length=64)
    metrics: list[Metric] = Field(min_length=1,max_length=32)
    protocol: str = Field(min_length=1,max_length=120)
    description: str = Field(default='',max_length=300)
    policy_id: str | None = Field(default=None,max_length=120)

    @model_validator(mode='after')
    def unique(self):
        if len(set(self.conditions))!=len(self.conditions):
            raise ValueError('평가 조건 이름이 중복됩니다.')
        if len({m.key for m in self.metrics}) != len(self.metrics):
            raise ValueError('지표 이름이 중복됩니다.')
        if any(m.scope == 'completed' for m in self.metrics) and not any(
            m.key == 'complete' and m.unit == '%' for m in self.metrics
        ):
            raise ValueError('완주한 시행을 구분하려면 complete 지표(%)가 필요합니다.')
        if any(m.key=='complete' and m.unit=='%' and m.goal!='max' for m in self.metrics):
            raise ValueError('완주율(%)은 클수록 좋은 지표로 지정하세요.')
        if any(m.key == 'complete' and m.scope == 'completed' for m in self.metrics):
            raise ValueError('완주율은 전체 시행에서 계산합니다.')
        return self


class Criterion(Strict):
    baseline: str = Field(min_length=1,max_length=90)
    condition: str = Field(min_length=1,max_length=120)
    metric: str = Field(pattern=KEY)
    gain: float = Field(gt=0,strict=True)
    guard: str | None = Field(default=None,pattern=KEY)
    loss: float = Field(default=0,ge=0,strict=True)


class PlanOrigin(Strict):
    trial: str = Field(min_length=1,max_length=90)
    checkpoint: str = Field(pattern='^[0-9a-f]{64}$')
    policy_id: str | None = Field(default=None,min_length=1,max_length=120)
    target: list[StrictInt] | None = Field(default=None,min_length=1,max_length=1000)


class Plan(Strict):
    origin: PlanOrigin | None = None
    criterion: Criterion | None = None
    expected_runner: str | None = Field(default=None,pattern='^[a-f0-9]{64}$')
    name: str = Field(min_length=1,max_length=70)
    question: str = Field(min_length=1,max_length=350)
    mode: Literal['train','finetune','evaluate']
    parent: str | None = Field(default=None,max_length=90)
    seeds: list[StrictInt] = Field(min_length=1,max_length=64,strict=True)
    eval_seeds: list[StrictInt] = Field(min_length=1,max_length=1000,strict=True)
    steps: int = Field(ge=0,le=10**12,strict=True)
    parameter: str | None = Field(default=None,pattern=KEY)
    values: list[float] = Field(default_factory=list,max_length=12)

    @model_validator(mode='after')
    def consistent(self):
        for values in [self.seeds,self.eval_seeds,self.values]:
            if len(set(values))!=len(values):
                raise ValueError('시드나 변경 값이 중복됩니다.')
        if not all(0<=s<2**31 for s in self.seeds+self.eval_seeds):
            raise ValueError('유효하지 않은 시드입니다.')
        if (self.mode!='train')!=bool(self.parent):
            raise ValueError('파인튜닝과 재평가에는 부모 실험이 필요합니다.')
        if bool(self.parameter)!=bool(self.values) or (self.mode=='evaluate' and (self.values or self.steps)):
            raise ValueError('변경할 변수, 값 또는 재평가 스텝을 확인해 주세요.')
        if self.mode!='evaluate' and self.steps<1:
            raise ValueError('학습 스텝을 지정해 주세요.')
        if len(self.seeds)*max(1,len(self.values))>128:
            raise ValueError('한 번에 최대 128개 작업까지 등록 가능합니다.')
        return self


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def init(store):
    with store.connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS research_projects(
          id TEXT PRIMARY KEY, doc TEXT NOT NULL, added REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS research_project_state(
          project TEXT PRIMARY KEY, removed REAL, generation TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS research_experiments(
          id TEXT PRIMARY KEY, project TEXT NOT NULL, batch TEXT NOT NULL, doc TEXT NOT NULL, added REAL NOT NULL);
        CREATE INDEX IF NOT EXISTS research_project_index ON research_experiments(project,added);
        CREATE TABLE IF NOT EXISTS research_trials(
          id TEXT PRIMARY KEY, experiment TEXT NOT NULL, seed INTEGER, state TEXT NOT NULL,
          meta TEXT NOT NULL, episodes TEXT NOT NULL, updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS research_replays(
          id TEXT PRIMARY KEY, trial TEXT NOT NULL, condition TEXT NOT NULL, case_id INTEGER NOT NULL,
          doc TEXT NOT NULL, path TEXT NOT NULL, sha256 TEXT NOT NULL, UNIQUE(trial,condition,case_id));
        CREATE UNIQUE INDEX IF NOT EXISTS research_trial_index ON research_trials(experiment,ifnull(seed,-1));
        """)


def one(db, table, rid):
    row=db.execute('SELECT * FROM research_'+table+' WHERE id=?',(rid,)).fetchone()
    if row is None:
        raise KeyError('기록을 찾을 수 없습니다.')
    return dict(row)


PROJECTS = """SELECT p.*,s.removed,coalesce(s.generation,'') AS generation
              FROM research_projects p LEFT JOIN research_project_state s ON s.project=p.id"""


def project_row(db, pid, *, trash=False, generation=None):
    row = db.execute(PROJECTS+' WHERE p.id=?', (pid,)).fetchone()
    if row is None or (row['removed'] is not None) != trash:
        raise KeyError('프로젝트를 찾을 수 없습니다. 목록과 휴지통을 확인하세요.')
    if generation is not None and generation != row['generation']:
        raise HTTPException(409, '프로젝트 상태가 바뀌었습니다. 새로고침 후 다시 시도하세요.')
    return row


def project(db, pid, *, generation=None):
    return json.loads(project_row(db, pid, generation=generation)['doc'])


def trial_context(db, tid, pid=None, generation=None):
    trial = one(db, 'trials', tid)
    exp = one(db, 'experiments', trial['experiment'])
    if pid is not None and pid != exp['project']:
        raise KeyError('이 프로젝트의 작업을 찾을 수 없습니다.')
    project_row(db, exp['project'], generation=generation)
    return trial, exp


def add_project(db, spec, pid=None, **extra):
    pid=pid or uuid.uuid4().hex[:16]
    doc={**spec.model_dump(),**extra}
    db.execute('INSERT INTO research_projects VALUES(?,?,?)',(pid,dumps(doc),time.time()))
    return pid


def trials(db,eid):
    return [dict(r) for r in db.execute('SELECT * FROM research_trials WHERE experiment=? ORDER BY seed',(eid,))]


def add_experiment(db,pid,doc,rows,batch=None,eid=None):
    project_row(db, pid)
    eid=eid or uuid.uuid4().hex[:16]
    db.execute('INSERT INTO research_experiments VALUES(?,?,?,?,?)',(eid,pid,batch or eid,dumps(doc),time.time()))
    for seed,state,meta,episodes in rows:
        db.execute('INSERT INTO research_trials VALUES(?,?,?,?,?,?,?)',
            (uuid.uuid4().hex[:16],eid,seed,state,dumps(meta),dumps(episodes),time.time()))
    return eid


R1_LIMITS={'learning_rate':(1e-8,.01),'reward_weights.pose':(0,10),'reward_weights.path':(0,10),
           'reward_weights.velocity':(0,10),'clip':(.01,.5),'gamma':(.5,1),'gae':(0,1)}


def active_trials(db, pid):
    return [(json.loads(r['doc']),r['seed']) for r in db.execute("""
        SELECT e.doc,t.seed FROM research_trials t JOIN research_experiments e ON t.experiment=e.id
        WHERE e.project=? AND t.state IN ('queued','training','evaluating')""", (pid,))]


def check_duplicate(pending, doc, seeds):
    for other,seed in pending:
        if (seed in seeds and (sorted(doc['eval_seeds']) == sorted(other['eval_seeds'])
                or doc['mode']=='evaluate' and set(doc['eval_seeds']).intersection(other['eval_seeds']))
                and all(doc.get(k)==other.get(k) for k in ('protocol','mode','parent','steps','changes'))):
            raise ValueError(f'시드 {seed}에 같은 조건으로 대기 또는 실행 중인 작업이 있습니다. 이번 묶음은 등록하지 않았어요.')


def retry(store, tid, pid=None, generation=None):
    """An explicit retry is a new attempt. Never reclaim an active worker's trial."""
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        t,e=trial_context(db,tid,pid,generation)
        pid=e['project']
        doc=json.loads(e['doc'])
        if t['state']!='failed' or doc['mode'] not in ('train','finetune','evaluate') or t['seed'] is None:
            raise ValueError('실행 오류로 끝난 작업만 다시 등록할 수 있습니다.')
        if doc['protocol']!=project(db,pid)['protocol'] or not all(doc.get(k) for k in ('code','profile','base_config')):
            raise ValueError('기존 평가 기준이나 실행 버전을 확인할 수 없습니다. 새 실험을 만드세요.')
        # Concurrent requests serialize here. A cancelled retry can be replaced.
        previous=db.execute("""SELECT e.doc FROM research_experiments e
            JOIN research_trials t ON e.id=t.experiment
            WHERE e.project=? AND t.seed=? AND t.state!='cancelled'""",(pid,t['seed']))
        if any(json.loads(row['doc']).get('retry_of')==tid for row in previous):
            raise ValueError('이미 다시 등록했습니다. 새 작업의 상태를 확인하세요.')
        check_duplicate(active_trials(db,pid), doc, [t['seed']])
        parent=json.loads(t['meta']).get('parent')
        if doc.get('parent'):
            src=one(db,'experiments',doc['parent'])
            match=next((j for j in trials(db,src['id']) if j['seed']==t['seed'] and j['state']=='done'),None)
            if (src['project']!=pid or not parent or not match
                    or json.loads(match['meta']).get('checkpoint')!=parent):
                raise ValueError('기존 시작 모델을 확인할 수 없습니다.')
        attempt=doc.get('attempt',1)+1
        base=doc.get('original_name',doc['name'])
        doc.update(retry_of=tid,attempt=attempt,original_name=base,name=f'{base} · {attempt}차 시도')
        eid=add_experiment(db,pid,doc,[(t['seed'],'queued',{'parent':parent},[])])
        return dict(batch=eid,experiments=[eid],count=1)


def queue(store,pid,plan,generation=None):
    if plan.origin:
        from .lab_followup import check_file, validate_origin
        # Do the potentially large file read outside the writer transaction.
        with store.connect() as db:
            source,_=trial_context(db,plan.origin.trial,pid,generation)
        check_file(source,plan.origin.checkpoint)
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        spec=project(db,pid,generation=generation)
        if spec.get('adapter')=='r1':
            if plan.eval_seeds!=list(range(len(plan.eval_seeds))):
                raise ValueError('R1 초기조건은 0부터 연속으로 입력하세요.')
            if plan.parameter:
                limits=R1_LIMITS.get(plan.parameter)
                if not limits or not all(limits[0]<=v<=limits[1] for v in plan.values):
                    raise ValueError('R1에서 허용한 변수와 범위를 확인하세요.')
        if plan.origin:
            validate_origin(db,pid,spec,plan)
        environment=environment_status(pid,spec)
        if plan.expected_runner and environment.get('revision')!=plan.expected_runner:
            raise ValueError('계획 확인 중 실행 환경이 바뀌었습니다. 다시 확인하세요.')
        if plan.criterion:
            base=one(db,'experiments',plan.criterion.baseline)
            if base['project']!=pid:
                raise ValueError('다른 프로젝트의 기준 실험입니다.')
            check_rule(plan.criterion,spec,json.loads(base['doc']),[
                (t['state']=='done',{ep['condition'] for ep in json.loads(t['episodes'])})
                for t in trials(db,base['id'])])
        parents={}
        if plan.parent:
            src=one(db,'experiments',plan.parent)
            if src['project']!=pid:
                raise ValueError('다른 프로젝트의 체크포인트입니다.')
            parents={r['seed']:json.loads(r['meta'])['checkpoint'] for r in trials(db,plan.parent)
                     if r['state']=='done' and json.loads(r['meta']).get('checkpoint')}
            if not set(plan.seeds)<=parents.keys():
                raise ValueError('요청한 각 학습 시드에 대응하는 완료 체크포인트가 필요합니다.')
        batch=uuid.uuid4().hex[:16]
        out=[]
        # Test and insert in the same transaction. Never silently submit a partial grid.
        pending = active_trials(db,pid)
        for value in plan.values or [None]:
            change={plan.parameter:value} if plan.parameter else {}
            doc={**plan.model_dump(exclude={'parameter','values','seeds','expected_runner','origin'}),'changes':change,
                 'protocol':spec['protocol'],'name':plan.name+(f' · {plan.parameter}={value:g}' if change else '')}
            if plan.criterion:
                doc['planned_seeds']=plan.seeds
            if environment['state']=='ready':
                doc['runner_revision']=environment['revision']
            check_duplicate(pending, doc, plan.seeds)
            rows=[(s,'queued',{'parent':parents.get(s)},[]) for s in plan.seeds]
            out.append(add_experiment(db,pid,doc,rows,batch))
        return {'batch':batch,'experiments':out,'count':len(plan.seeds)*len(out)}


def validate_episodes(episodes,spec,eval_seeds=None,*,check_conditions=True):
    keys={m['key'] for m in spec['metrics']}
    groups=defaultdict(set)
    if not isinstance(episodes,list) or not episodes:
        raise ValueError('평가 기록이 없습니다.')
    for e in episodes:
        if not isinstance(e,dict) or not isinstance(e.get('condition'),str) or not e['condition'].strip():
            raise ValueError('평가 조건이 없습니다.')
        condition,idx=e['condition'],e.get('case')
        if type(idx) is not int or idx<0 or idx in groups[condition]:
            raise ValueError('평가 초기조건 중복 또는 형식 오류')
        groups[condition].add(idx)
        if 'initial_sha256' in e and (not isinstance(e['initial_sha256'], str)
                or not re.fullmatch('[0-9a-f]{64}', e['initial_sha256'])):
            raise ValueError('초기 상태 해시 형식이 올바르지 않습니다.')
        if not isinstance(e.get('metrics'),dict) or set(e['metrics'])!=keys:
            raise ValueError('평가 지표가 프로젝트 정의와 다릅니다.')
        for m in spec['metrics']:
            v=e['metrics'][m['key']]
            if m['key']=='complete' and m['unit']=='%' and v not in (0,100):
                raise ValueError('개별 시행의 완주 여부는 0 또는 100으로 기록하세요.')
            if type(v) not in (int,float) or not math.isfinite(v) or (m['unit']=='%' and not 0<=v<=100):
                raise ValueError('평가 값의 단위와 유효 범위를 확인하세요.')
    if eval_seeds is not None and any(indices!=set(eval_seeds) for indices in groups.values()):
        raise ValueError('빠지거나 추가된 평가 초기조건이 있습니다.')
    if check_conditions and spec.get('conditions') and set(groups)!=set(spec['conditions']):
        raise ValueError('등록한 평가 조건이 누락되거나 다릅니다.')
    return episodes


def summary(episodes):
    grouped=defaultdict(list)
    for e in episodes: grouped[e['condition']].append(e['metrics'])
    return {key:dict(n=len(items),metrics={m:statistics.fmean(r[m] for r in items) for m in items[0]})
            for key,items in grouped.items()}


def describe(db,row):
    jobs=[]
    for j in trials(db,row['id']):
        meta=json.loads(j['meta'])
        jobs.append({**{k:j[k] for k in ('id','seed','state','updated')},
            'reported_checkpoint':meta.get('reported_checkpoint_sha256'),
            'checkpoint':(meta.get('checkpoint') or {}).get('sha256'),'error':meta.get('error'),
            'parent_sha':(meta.get('parent') or {}).get('sha256'),'steps':meta.get('steps'),
            'summary':summary(json.loads(j['episodes']))})
    clip_ids=[r[0] for r in db.execute('''SELECT r.id FROM research_replays r
        JOIN research_trials t ON t.id=r.trial WHERE t.experiment=? ORDER BY r.id''',(row['id'],))]
    return {**json.loads(row['doc']),'replay_version':fingerprint(clip_ids) if clip_ids else None,'id':row['id'],'batch':row['batch'],'added':row['added'],'jobs':jobs}


def project_card(db, row):
    pid = row['id']
    stats = db.execute("""SELECT state,count(*) n,max(updated) recent FROM research_trials t
        JOIN research_experiments e ON t.experiment=e.id WHERE e.project=? GROUP BY state""",(pid,)).fetchall()
    count = db.execute('SELECT count(*) FROM research_experiments WHERE project=?',(pid,)).fetchone()[0]
    updated = max([a['recent'] for a in stats] or [row['added']])
    states = {a['state']:a['n'] for a in stats}
    revision = fingerprint([pid, row['doc'], row['added'], row['generation'], count, states, updated])
    spec = json.loads(row['doc'])
    folder=spec.pop('_local_folder',None)
    if folder:
        spec['has_folder']=True
        spec['auto_collect']=folder['auto']
        spec['folder_version']=folder['version']
    if row['removed'] is not None:
        return dict(id=pid, name=spec['name'], task=spec['task'], count=count,
                    removed=row['removed'], revision=revision)
    return dict(**spec, id=pid, count=count, states=states, updated=updated,
                revision=revision, generation=row['generation'])


def catalogue(store, pid=None, *, trash=False):
    with store.connect() as db:
        db.execute('BEGIN')
        if pid is not None:
            card = project_card(db, project_row(db,pid))
            rows = db.execute('SELECT * FROM research_experiments WHERE project=? ORDER BY added DESC',(pid,))
            return dict(**card, experiments=[describe(db,r) for r in rows])
        where = ' WHERE s.removed IS NOT NULL ORDER BY s.removed DESC' if trash else ' WHERE s.removed IS NULL ORDER BY p.added DESC'
        return [project_card(db, row) for row in db.execute(PROJECTS+where)]


def change_project(store, pid, change, *, restore=False):
    """Queue, import, claim and lifecycle transitions share the SQLite writer lock."""
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = project_row(db, pid, trash=restore)
        card = project_card(db, row)
        if not restore and any(state not in ('done','failed','cancelled') for state in card['states']):
            raise HTTPException(409, '대기 또는 실행 중인 작업이 있습니다. 실험 기록을 확인하세요.')
        if change.name != card['name'] or change.revision != card['revision']:
            raise HTTPException(409, '프로젝트 기록이 바뀌었습니다. 새로고침 후 다시 확인하세요.')
        db.execute("""INSERT INTO research_project_state(project,removed,generation) VALUES(?,?,?)
            ON CONFLICT(project) DO UPDATE SET removed=excluded.removed,generation=excluded.generation""",
            (pid, None if restore else time.time(), uuid.uuid4().hex))
        return dict(id=pid, trashed=not restore)


def paired_estimate(pairs, metric):
    """Give each represented training seed one vote, also for restricted subsets."""
    key = metric['key']
    groups = defaultdict(list)
    for seed, _, left, right in pairs:
        groups[seed].append((left[key], right[key]))
    by_seed = []
    for seed, values in groups.items():
        lo, hi = (statistics.fmean(side) for side in zip(*values))
        by_seed.append(dict(seed=seed, left=lo, right=hi, delta=hi-lo, n=len(values)))
    changes = [r['delta'] for r in by_seed]
    orientation = 1 if metric['goal']=='max' else -1
    scores = [orientation*(b[key]-a[key]) for _, _, a, b in pairs]
    return dict(
        n=len(pairs), by_seed=by_seed,
        **{k:statistics.fmean(v[k] for v in by_seed) if by_seed else None
           for k in ('left', 'right', 'delta')},
        sd=statistics.stdev(changes) if len(changes)>1 else None,
        better=sum(score>0 for score in scores), worse=sum(score<0 for score in scores),
    )


def compare(store,left,right,condition,pid=None):
    with store.connect() as db:
        db.execute('BEGIN')
        a,b=[one(db,'experiments',i) for i in [left,right]]
        x,y=[json.loads(r['doc']) for r in (a,b)]
        if pid is not None and any(e['project']!=pid for e in (a,b)):
            raise KeyError('이 프로젝트의 실험을 찾을 수 없습니다.')
        if left==right or a['project']!=b['project'] or x['protocol']!=y['protocol']:
            raise ValueError('같은 프로젝트와 평가 기준을 사용하는 서로 다른 실험을 선택하세요.')
        spec=project(db,a['project'])
        def collect(eid):
            out, states, absent = {}, Counter(), 0
            for trial in trials(db, eid):
                states[trial['state']] += 1
                if trial['state'] != 'done':
                    continue
                # Archived protocols can use different conditions in the same project.
                episodes = validate_episodes(json.loads(trial['episodes']), spec, check_conditions=False)
                entries = {e['case']:e for e in episodes if e['condition']==condition}
                if entries:
                    out[trial['seed']] = entries
                else:
                    absent += 1
            if None in out and len(out)>1:
                raise ValueError('공통 기준과 학습 시드가 섞인 실험입니다.')
            return out, dict(states), absent
        (l, states_l, absent_l), (r, states_r, absent_r) = collect(left), collect(right)
        from .lab_replay import lookup
        clips=[lookup(db,eid) for eid in (left,right)]
    def coverage(doc, collected, states):
        count=sum(map(len,collected.values()))
        indices=set(doc.get('eval_seeds') or [])
        # Some archived tasks use a composite key (evaluation seed, lane).
        # Never infer their planned denominator from the seed count alone.
        planned=(len(indices)*sum(states.values()) if indices and
                 all(set(entries)<=indices for entries in collected.values()) else None)
        return dict(planned=planned,recorded=count,missing=None if planned is None else planned-count)
    if not l or not r: raise ValueError('선택한 평가 조건에 해당하는 완료 기록이 없습니다.')
    keys=set(l)&set(r)
    if set(l)=={None}:keys=set(r)
    if set(r)=={None}:keys=set(l)
    if not keys:raise ValueError('일치하는 학습 시드가 없습니다.')
    pairs=[];used=[set(),set()]
    verified = mismatches = 0
    confirmed=[]
    for s in sorted(keys):
        u=s if s in l else None
        v=s if s in r else None
        for i in sorted(l[u].keys() & r[v].keys()):
            left_episode, right_episode = l[u][i], r[v][i]
            hashes = [e.get('initial_sha256') for e in (left_episode, right_episode)]
            if any(hashes):
                if hashes[0] != hashes[1]:
                    mismatches += 1
                    continue
                verified += 1
            pairs.append((s,i,left_episode['metrics'],right_episode['metrics']))
            if all(hashes):confirmed.append(pairs[-1])
            used[0].add((u,i));used[1].add((v,i))
    if not pairs:
        if mismatches:
            raise ValueError('초기 상태 해시가 다르거나 한쪽에만 있어 비교할 수 없습니다.')
        raise ValueError('일치하는 평가 초기조건이 없습니다.')
    # A shared reference is paired separately per seed, but it remains one set of observations.
    rows=[]
    diagnostics=[]
    if spec.get('adapter')=='r1':
        for key,label,limit in [('path_cm','골반 오차 ≤ 15 cm',15),('joint_deg','관절 오차 ≤ 10°',10),
                                ('points_cm','손발 오차 ≤ 10 cm',10),('complete','완주',None),('passed','전체 통과',None)]:
            def meets(sample):
                return sample[key]<=limit if limit is not None else sample[key]==100
            diagnostics.append(dict(name=label,left=sum(meets(l[s][i]['metrics']) for s,i in used[0]),
                    right=sum(meets(r[s][i]['metrics']) for s,i in used[1])))
    has_completion = any(m['key']=='complete' and m['unit']=='%' for m in spec['metrics'])
    joint = [pair for pair in pairs if not has_completion or
             pair[2]['complete']==pair[3]['complete']==100]
    for m in spec['metrics']:
        scope = m.get('scope') or ('all' if m['key'] in ('complete','passed','seconds','success','success_rate','delivered') else 'completed')
        if not has_completion:
            scope = 'all'
        full = paired_estimate(pairs, m)
        restricted = paired_estimate(joint, m) if len(joint)!=len(pairs) else full
        # Keep the original API's all-attempt statistics for existing clients.
        verified_rows=confirmed if scope=='all' else [
            pair for pair in confirmed if pair[2]['complete']==pair[3]['complete']==100]
        rows.append({**m, **full, 'verified_only':paired_estimate(verified_rows,m), 'scope':scope, 'completed_n':len(joint),
                     'completed':[restricted['left'], restricted['right']] if joint else None,
                     'selected':restricted if scope=='completed' else full})
    fields=['mode','parent','steps','arm','changes','eval_seeds','code','profile','runner_revision','base_config']
    diff={key:[x.get(key),y.get(key)] for key in fields if x.get(key)!=y.get(key)}
    if sorted(x.get('eval_seeds') or []) == sorted(y.get('eval_seeds') or []):
        diff.pop('eval_seeds', None)
    # Keep raw pair differences for tracing improvements and regressions to a specific case.
    cases=[dict(seed=s,case=i,left=a,right=b,
                both_done=not has_completion or a['complete']==b['complete']==100) for s,i,a,b in pairs]
    if any(clips):
        for case in cases:
            seed=case['seed']
            case['replays']=[index.get((seed if seed in runs else None,condition,case['case']))
                             for index,runs in zip(clips,(l,r))]
            case['verified']=bool(l[seed if seed in l else None][case['case']].get('initial_sha256'))
    result = dict(rows=rows,diff=diff,diagnostics=diagnostics,cases=cases,n=len(pairs),unique=[len(v) for v in used],
                excluded=[sum(map(len,t.values()))-len(v) for t,v in zip((l,r),used)],
                early=len(pairs)-len(joint), has_completion=has_completion,
                coverage=[coverage(x,l,states_l),coverage(y,r,states_r)],
                trial_states=[states_l,states_r], absent=[absent_l,absent_r],
                verified=verified, mismatches=mismatches, shared=[None in l, None in r])
    result['decision']=assess(y.get('criterion'),left,condition,result,y.get('planned_seeds'))
    return result


def install(app,store):
    init(store)
    from .lab_replay import install as install_replay
    install_replay(app,store)
    from .lab_followup import install as install_followup
    install_followup(app,store)
    from .lab_activity import activity
    from .lab_lineage import lineage

    @app.get('/api/research-lineage')
    def research_lineage():
        return lineage(store)

    @app.get('/api/research-activity')
    def research_activity():
        return activity(store)

    def guarded(fn,*args):
        try:return fn(*args)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc

    @app.get('/api/research')
    def overview():return catalogue(store)

    @app.post('/api/research')
    def create(spec:Project):
        if spec.policy_id:store.policy(spec.policy_id)
        with store.connect() as db:return {'id':add_project(db,spec)}

    @app.get('/api/research/{pid}')
    def detail(pid:str):return catalogue(store,pid)

    @app.get('/api/research/{pid}/environment')
    def environment(pid:str):
        with store.connect() as db:
            return environment_status(pid,project(db,pid))

    @app.get('/api/research-trash')
    def trash():return catalogue(store,trash=True)

    @app.delete('/api/research/{pid}')
    def remove(pid:str,change:ProjectChange):
        return change_project(store,pid,change)

    @app.post('/api/research/{pid}/restore')
    def restore(pid:str,change:ProjectChange):
        return change_project(store,pid,change,restore=True)

    @app.post('/api/research/{pid}/plans')
    def schedule(pid:str,plan:Plan,generation:str=''):
        return guarded(queue,store,pid,plan,generation)

    @app.get('/api/research-compare')
    def compare_two(left:str,right:str,condition:str,project_id:str):
        return guarded(compare,store,left,right,condition,project_id)

    @app.get('/api/research-trials/{tid}')
    def inspect(tid:str,project_id:str):
        with store.connect() as db:
            db.execute('BEGIN')
            t,exp=trial_context(db,tid,project_id)
            return dict(**{k:t[k] for k in ('id','seed','state','updated')},plan=json.loads(exp['doc']),
                        metadata=json.loads(t['meta']),episodes=json.loads(t['episodes']))

    @app.post('/api/research-trials/{tid}/retry')
    def retry_failed(tid:str,project_id:str,generation:str=''):
        return guarded(retry,store,tid,project_id,generation)

    @app.post('/api/research-trials/{tid}/cancel')
    def cancel(tid:str,project_id:str,generation:str=''):
        with store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            trial_context(db,tid,project_id,generation)
            n=db.execute("UPDATE research_trials SET state='cancelled',updated=? WHERE id=? AND state='queued'",
                         (time.time(),tid)).rowcount
            if not n:raise HTTPException(409,'대기 중인 작업만 취소할 수 있습니다.')
        return {'state':'cancelled'}
