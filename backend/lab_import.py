"""Read-only adapters for the existing R1 and MAPush evaluation archives."""
import argparse
import csv
import json
from pathlib import Path
from collections import defaultdict

from .core import DATA, Store, digest
from .lab_paths import LOCAL
from .research import Project, add_project, add_experiment, init, validate_episodes, fingerprint

R1=LOCAL['r1']
MAP=LOCAL['mapush']/'data/pairs.csv'
FILES=('train.py','sim_worker.py','sonic_torch.py','evaluate.py','config.json')
METRICS=[dict(key=k,name=n,unit=u,goal=g) for k,n,u,g in [
    ('path_cm','골반 경로 오차','cm','min'),('joint_deg','관절 오차','°','min'),
    ('points_cm','손발 오차','cm','min'),('complete','완주율','%','max'),
    ('passed','전체 기준 통과율','%','max'),('seconds','실행 시간','s','max'),
    ('slip_cms','발 미끄러짐','cm/s','min')]]
ARMS={'A':'SONIC 단독','B':'위치·속도 오차 가림','C':'위치·속도 오차 제공'}
R1_PROTOCOL='개발곡 · 원래 자세 및 시작 관절 교란 · 15 cm / 10° / 10 cm'
UNSEEN='새 안무 · 원래 자세 및 시작 관절 교란 · 15 cm / 10° / 10 cm'


def checkpoint(path):
    return {'path':str(path.resolve(strict=True)),'sha256':digest(path)}


def r1_episode(r):
    metrics={}
    for m in METRICS:
        k=m['key']
        if k in ('complete','passed'):
            if r[k] not in ('True','False'):raise ValueError('완주·통과 형식 오류')
            metrics[k]=100*int(r[k]=='True')
        else:metrics[k]=float(r[k])
    episode=dict(condition=r['clip'],case=int(r['run']),metrics=metrics)
    if r.get('initial_sha256'):
        episode['initial_sha256']=r['initial_sha256']
    return episode


def read_rows(path):
    with path.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))


def insert_once(db,pid,doc,rows,token):
    # Identical input snapshots are idempotent. Changed snapshots never overwrite a parent.
    eid=fingerprint([pid,token,doc,rows])[:20]
    if db.execute('SELECT 1 FROM research_experiments WHERE id=?',(eid,)).fetchone():return 0
    add_experiment(db,pid,doc,rows,eid=eid)
    return sum(len(r[3]) for r in rows)


def in_trash(db, pid):
    return db.execute('SELECT 1 FROM research_project_state WHERE project=? AND removed IS NOT NULL',
                      (pid,)).fetchone() is not None


def import_r1(db,root,unseen=None):
    if in_trash(db,'r1-motion'):
        return 0
    root=root.resolve()
    cfg=json.loads((root/'config.json').read_text())
    versions={n:digest(root/n) for n in FILES}
    pid='r1-motion'
    spec=Project(name='R1 Motion Tracking',task='전신 동작 추종',protocol=R1_PROTOCOL,metrics=METRICS,
                 description='골반 위치·속도 오차를 보정기에 알려주면 경로 오차가 줄어드는가?')
    if not db.execute('SELECT 1 FROM research_projects WHERE id=?',(pid,)).fetchone():
        add_project(db,spec,pid,adapter='r1',conditions=list(cfg['evaluation']))
    n=0
    for protocol,path,clips in [(R1_PROTOCOL,root/'eval/long/runs.csv',list(cfg['evaluation'])),
                                (UNSEEN,unseen,['super-shy','whiplash','super'])]:
        if not path:continue
        groups=defaultdict(list)
        for r in read_rows(path):groups[r['policy']].append(r1_episode(r))
        if set(groups)!={'A','B42','B43','C42','C43'}:raise ValueError('예상한 정책 구성과 다릅니다.')
        source=checkpoint(path)
        for arm,label in ARMS.items():
            rows=[]
            for seed in ([None] if arm=='A' else [42,43]):
                key=arm+str(seed or '')
                eps=validate_episodes(groups[key],dict(adapter='r1',conditions=clips,metrics=METRICS),range(17))
                meta=dict(source=source,policy=key,version_note='가져올 때 확인한 코드와 설정. 평가 당시 버전은 별도 확인 필요.')
                if arm!='A' and protocol==R1_PROTOCOL:
                    model=root/'models'/f'{arm}-seed{seed}'
                    record=json.loads((model/'log.jsonl').read_text().splitlines()[-1])
                    steps=record['steps']
                    meta.update(steps=steps,checkpoint=checkpoint(model/'last.pt'),
                        actor=checkpoint(model/f'actor-{steps:010d}.npz'),config=cfg,files=versions)
                rows.append((seed,'done',meta,eps))
            doc=dict(name=f'{arm} · {label}',question=spec.description,protocol=protocol,arm=arm,
                     mode='archive',eval_seeds=list(range(17)),changes={},source=path.name,
                     base_config=versions['config.json'] if protocol==R1_PROTOCOL else None)
            n+=insert_once(db,pid,doc,rows,protocol)
    return n


def import_mapush(db,path):
    pid='mapush'
    if in_trash(db,pid):
        return 0
    spec=Project(name='MAPush',task='다중 로봇 물체 운반',protocol='배송 판정 · 동일 평가 시드와 레인',
                 description='진입 보정으로 배송 성공률이 올라가는가?',
                 metrics=[{'key':'delivered','name':'배송 성공률','unit':'%','goal':'max'}])
    if not db.execute('SELECT 1 FROM research_projects WHERE id=?',(pid,)).fetchone():
        add_project(db,spec,pid)
    rows=read_rows(path)
    if len(rows)!=96 or {(int(r['seed']),int(r['lane'])) for r in rows}!={(s,l) for s in (101,107) for l in range(48)}:
        raise ValueError('평가 시드 × 레인 96쌍이 일치하지 않습니다.')
    n=0
    for field,label in [('before','기존 방식'),('after','진입 보정')]:
        eps=[]
        for r in rows:
            if r[field] not in ('0','1'):raise ValueError('배송 판정 오류')
            seed,lane=int(r['seed']),int(r['lane'])
            eps.append(dict(condition='전체 레인',case=seed*1000+lane,eval_seed=seed,lane=lane,
                            metrics={'delivered':100*int(r[field])}))
        validate_episodes(eps,spec.model_dump())
        doc=dict(name=label,question=spec.description,mode='archive',protocol=spec.protocol,
                 changes={'correction':field=='after'},eval_seeds=[101,107])
        n+=insert_once(db,pid,doc,[(None,'done',{'source':checkpoint(path)},eps)],field)
    return n


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('--r1',type=Path,nargs='?',const=R1)
    cli.add_argument('--unseen',type=Path,nargs='?',const=LOCAL['unseen']/'runs.csv')
    cli.add_argument('--mapush',type=Path,nargs='?',const=MAP)
    args=cli.parse_args()
    if not(args.r1 or args.mapush) or (args.unseen and not args.r1):cli.error('대상 선택 · --r1 [--unseen] / --mapush')
    store=Store(DATA);init(store)
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        if args.r1:print('R1 추가 평가 행',import_r1(db,args.r1,args.unseen))
        if args.mapush:print('MAPush 추가 평가 행',import_mapush(db,args.mapush))
