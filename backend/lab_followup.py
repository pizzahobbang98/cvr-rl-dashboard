"""Project-specific comparison defaults and non-executing evaluation planning."""
from __future__ import annotations
import json
from pathlib import Path
from collections import defaultdict

from fastapi import HTTPException
from pydantic import Field, StrictInt, model_validator

from .core import digest, dumps
from .research import Strict, one, project_card, project_row, trials, trial_context


class Pin(Strict):
    revision: str
    experiment: str | None


class Coverage(Strict):
    experiment: str
    target: list[StrictInt] = Field(min_length=1,max_length=1000)

    @model_validator(mode='after')
    def valid(self):
        check_indices(self.target)
        return self


def check_indices(indices):
    if not indices or len(set(indices))!=len(indices) or any(not 0<=i<2**31 for i in indices):
        raise ValueError('평가 번호는 0 이상의 서로 다른 정수로 입력하세요.')


def set_baseline(store,pid,body):
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row=project_row(db,pid)
        if project_card(db,row)['revision']!=body.revision:
            raise HTTPException(409,'프로젝트가 변경됐습니다. 새로고침 후 다시 선택하세요.')
        spec=json.loads(row['doc'])
        if body.experiment is None:
            spec.pop('pinned_baseline',None)
        else:
            exp=one(db,'experiments',body.experiment)
            jobs=trials(db,exp['id'])
            if exp['project']!=pid or not jobs or any(
                    j['state']!='done' or not json.loads(j['episodes']) for j in jobs):
                raise ValueError('이 프로젝트에서 모든 실행의 평가가 끝난 실험을 선택하세요.')
            spec['pinned_baseline']=exp['id']
        db.execute('UPDATE research_projects SET doc=? WHERE id=?',(dumps(spec),pid))
    return {'pinned_baseline':body.experiment}


def coverage(db,pid,spec,eid,target):
    """Count by training seed and condition, without pooling scores across reruns."""
    check_indices(target)
    exp=one(db,'experiments',eid)
    if exp['project']!=pid:
        raise KeyError('이 프로젝트의 실험을 선택하세요.')
    doc=json.loads(exp['doc'])
    source=trials(db,eid)
    if not source:
        raise ValueError('실행 기록이 없습니다.')
    target=sorted(target)
    prefix=spec.get('adapter')=='r1'
    if prefix and target!=list(range(len(target))):
        raise ValueError('R1은 0번부터 연속된 번호를 입력하세요.')
    same=doc['protocol']==spec['protocol']
    runs={t['id']:json.loads(t['episodes']) if t['state']=='done' else [] for t in source}
    observed={e['condition'] for episodes in runs.values() for e in episodes}
    if any('lane' in e or ('eval_seed' in e and e['eval_seed']!=e['case'])
           for episodes in runs.values() for e in episodes):
        raise ValueError('평가 시드와 레인을 함께 쓰는 실험입니다. 초기조건 번호만으로 누락을 판정할 수 없습니다.')
    conditions=sorted(observed | (set(spec.get('conditions',[])) if same else set()))
    if not conditions:
        raise ValueError('평가 조건을 확인할 수 없습니다.')
    # Only re-evaluations of this exact parent checkpoint may suppress repeat work.
    previous=defaultdict(list)
    for row in db.execute("""SELECT e.doc,t.seed,t.state,t.meta,t.episodes FROM research_experiments e
        JOIN research_trials t ON t.experiment=e.id WHERE e.project=? AND t.state IN
        ('done','queued','training','evaluating') AND json_extract(e.doc,'$.parent')=?
        AND json_extract(e.doc,'$.mode')='evaluate'""",(pid,eid)):
        other=json.loads(row['doc'])
        if other['protocol']==doc['protocol']:
            parent=(json.loads(row['meta']).get('parent') or {}).get('sha256')
            if parent:
                previous[(row['seed'],parent)].append((row,other))
    rows=[]
    for j in source:
        seed=j['seed']
        checkpoint=(json.loads(j['meta']).get('checkpoint') or {}).get('sha256')
        seen=defaultdict(set)
        extra=defaultdict(set)
        pending=set()
        for e in runs[j['id']]:
            seen[e['condition']].add(e['case'])
        for row,other in previous[(seed,checkpoint)]:
            if row['state']=='done':
                for e in json.loads(row['episodes']):
                    extra[e['condition']].add(e['case'])
            else:
                pending.update(other['eval_seeds'])
        missing=set()
        status=[]
        for condition in conditions:
            actual=set(target)&seen[condition]
            done=(set(target)&extra[condition])-actual
            busy=(set(target)&pending)-actual-done
            absent=set(target)-actual-done-busy
            missing.update(absent)
            status.append(dict(condition=condition,recorded=sorted(actual),extra=sorted(done),
                               pending=sorted(busy),missing=sorted(absent)))
        schedule=target if prefix and missing else sorted(missing)
        reason=''
        if j['state']!='done':
            reason='아직 완료되지 않은 실행입니다.'
        elif not same:
            reason='현재 프로젝트의 실행 기준과 다릅니다.'
        elif seed is None or not checkpoint:
            reason='학습 시드 또는 실행용 체크포인트가 없습니다.'
        elif set(schedule)&pending:
            reason='같은 번호의 작업이 진행 중입니다.'
        elif not schedule:
            reason='추가할 번호가 없습니다.'
        repeated=sum(len(set(schedule)-set(s['missing'])) for s in status)
        rows.append(dict(trial=j['id'],seed=seed,checkpoint=checkpoint,conditions=status,
                         schedule=[] if reason else schedule,reason=reason,repeated=repeated))
    return dict(target=target,prefix=prefix,rows=rows)


def check_file(source,expected):
    item=json.loads(source['meta']).get('checkpoint') or {}
    if source['state']!='done' or not item.get('path') or item.get('sha256')!=expected:
        raise ValueError('사용 가능한 시작 모델이 없습니다.')
    path=Path(item['path'])
    try:
        if not path.is_symlink() and path.is_file() and digest(path)==expected:
            return
    except OSError:
        pass
    raise ValueError('시작 모델 파일이 변경됐거나 읽을 수 없습니다.')


def validate_origin(db,pid,spec,plan):
    origin=plan.origin
    trial,exp=trial_context(db,origin.trial,pid)
    sha=(json.loads(trial['meta']).get('checkpoint') or {}).get('sha256')
    if (exp['id']!=plan.parent or trial['state']!='done' or not sha or sha!=origin.checkpoint
            or trial['seed'] not in plan.seeds):
        raise ValueError('시작 모델, 체크포인트와 학습 시드를 다시 확인하세요.')
    if origin.policy_id:
        link=next((l for l in spec.get('model_links',[]) if l['policy_id']==origin.policy_id),None)
        if (not link or link['trial']!=trial['id'] or link['experiment']!=plan.parent or
                link.get('checkpoint_sha256') not in (None,sha)):
            raise ValueError('모델 연결이 바뀌었습니다. 모델에서 다시 열어 주세요.')
    if origin.target is not None:
        report=coverage(db,pid,spec,plan.parent,origin.target)
        current=next(r for r in report['rows'] if r['trial']==origin.trial)
        if plan.mode!='evaluate' or plan.seeds!=[trial['seed']] or plan.eval_seeds!=current['schedule']:
            raise ValueError('이미 등록했거나 평가 범위가 바뀌었습니다. 누락 목록을 다시 확인하세요.')


def install(app,store):
    @app.post('/api/research/{pid}/baseline')
    def pin(pid:str,body:Pin):
        try:return set_baseline(store,pid,body)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc

    @app.post('/api/research/{pid}/coverage')
    def inspect(pid:str,body:Coverage):
        with store.connect() as db:
            db.execute('BEGIN')
            spec=json.loads(project_row(db,pid)['doc'])
            try:return coverage(db,pid,spec,body.experiment,body.target)
            except ValueError as exc:raise HTTPException(400,str(exc)) from exc
