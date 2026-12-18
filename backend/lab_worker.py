"""Explicit, one-batch local worker. Opening the browser never starts a job."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from contextvars import ContextVar
import fcntl
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .core import DATA, Store, digest, dumps
from .lab_import import R1, FILES, checkpoint, r1_episode, read_rows
from .lab_paths import LOCAL
from . import lab_environment
from .research import init, one, project_row, trial_context, validate_episodes, fingerprint

TRAIN_PY=LOCAL['train_python']
WEIGHTS=Path(__file__).with_name('r1_weights.py').resolve()


_lease = ContextVar('worker_lock_fd',default=None)


@contextmanager
def worker_guard(root):
    # The adapter inherits this open file description. A worker crash alone
    # cannot release the flock while its direct subprocess is still alive.
    with (root/'worker.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        token=_lease.set(lock.fileno())
        try:
            yield
        finally:
            _lease.reset(token)


def recover_interrupted(store,batch,tid):
    """Explicit local recovery. Never signal or restart another process."""
    with worker_guard(store.root/'research'),store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        t,experiment=trial_context(db,tid)
        if experiment['batch']!=batch or t['state'] not in ('training','evaluating'):
            raise ValueError('해당 묶음의 실행 중인 작업만 확인할 수 있습니다.')
        meta=json.loads(t['meta'])
        pid=meta.get('worker_pid')
        if type(pid) is not int or pid<1 or meta.get('lease_version')!=1 or not Path('/proc/self').is_dir():
            raise ValueError('실행기 상태를 확인할 수 없어 복구하지 않았습니다.')
        try:
            Path('/proc',str(pid)).stat()
        except FileNotFoundError:
            pass
        else:
            raise ValueError('실행기 PID가 사용 중입니다. 작업을 변경하지 않았습니다.')
        now=time.time()
        meta.update(recovered_from=t['state'],recovered_at=now,finished=now,
                    error='실행기 중단을 확인해 수동으로 오류 처리했습니다.')
        db.execute("UPDATE research_trials SET state='failed',updated=?,meta=? WHERE id=?",(now,dumps(meta),tid))


def adapter_files(script,profile):
    sources=profile.get('sources',[])
    if not isinstance(sources,list) or any(not isinstance(x,str) or not x for x in sources):
        raise ValueError('sources에 코드와 설정 파일 경로 목록을 지정하세요.')
    return {script.name:digest(script),**{
        f'source-{i}/{Path(path).name}':digest(Path(path).expanduser().resolve(strict=True))
        for i,path in enumerate(sources)}}


def save(store,job,state,meta,episodes=None):
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        _,exp=trial_context(db,job['id'],job['project'],job['generation'])
        if exp['id']!=job['experiment']:
            raise RuntimeError('실험이 바뀌었습니다.')
        changed=db.execute('UPDATE research_trials SET state=?,updated=?,meta=?,episodes=? WHERE id=? AND state=?',
                           (state,time.time(),dumps(meta),dumps(episodes or []),job['id'],job['state'])).rowcount
        if changed!=1:raise RuntimeError('작업 상태가 이미 변경됐습니다.')
        job['state']=state


def run_process(command,work,log,gpu=False):
    # A CLI-selected adapter receives every user parameter as JSON, never as executable text.
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',OMP_NUM_THREADS='1',MKL_NUM_THREADS='1',OPENBLAS_NUM_THREADS='1')
    for key in ('PYTHONPATH','PYTHONHOME','VIRTUAL_ENV','CONDA_PREFIX','CONDA_DEFAULT_ENV'):
        env.pop(key,None)
    env['PATH']=str(Path(command[0]).parent)+os.pathsep+env.get('PATH','')
    env['PYTHONNOUSERSITE']='1'
    if not gpu:env['CUDA_VISIBLE_DEVICES']=''
    fd=_lease.get()
    with (work/log).open('ab') as sink:
        subprocess.run(list(map(str,command)),cwd=work,env=env,stdout=sink,stderr=subprocess.STDOUT,check=True,
                       pass_fds=(fd,) if fd is not None else ())


def gpu_busy():
    # A training process can release CUDA between seeds. Respect the external
    # comparison's existing lock for the duration of the entire batch.
    marker=LOCAL['r1_progress']/'active.lock'
    if marker.is_file():
        with marker.open('rb') as guard:
            try:
                fcntl.flock(guard,fcntl.LOCK_SH|fcntl.LOCK_NB)
            except BlockingIOError:
                return True
    out=subprocess.run(['nvidia-smi','--query-compute-apps=pid','--format=csv,noheader,nounits'],
                       capture_output=True,text=True,check=True,timeout=5)
    return bool(out.stdout.strip())


def wait_until_ready(store,job,wait):
    while True:
        with store.connect() as db:
            if one(db,'trials',job['id'])['state']!='queued':
                return False
        if not gpu_busy():
            return True
        if not wait:
            raise RuntimeError('GPU 사용 중. 대기 작업을 그대로 유지했습니다.')
        print('GPU 사용 중 · 15초 뒤 다시 확인합니다. Ctrl+C로 대기 종료',flush=True)
        time.sleep(15)


def prepare_r1(req,work,source):
    cfg=json.loads((source/'config.json').read_text())
    if list(cfg['evaluation'])!=req['conditions'] or cfg['limits']!={'joint_rmse_deg':10.,'root_xy_rmse_m':.15,'keypoint_mean_m':.1}:
        raise ValueError('등록된 R1 평가 조건과 다릅니다.')
    for name in FILES:shutil.copyfile(source/name,work/name)
    shutil.copyfile(WEIGHTS,work/'start_trial.py')
    for name,value in req['changes'].items():
        keys=name.split('.');target=cfg
        for part in keys[:-1]:target=target[part]
        if keys[-1] not in target:raise ValueError('알 수 없는 설정입니다.')
        target[keys[-1]]=value
    if req['mode']!='evaluate':cfg['total_steps']=req['steps']
    (work/'config.json').write_text(dumps(cfg))
    return cfg


def run_r1(req,work,cfg,meta,stage):
    model=work/'model'
    if req['mode']=='evaluate':
        run_process([TRAIN_PY,'-B','start_trial.py','request.json'],work,'weights.log')
        actor=work/'actor.npz'
    else:
        run_process([TRAIN_PY,'-B','start_trial.py','request.json'],work,'train.log',gpu=True)
        size=cfg['horizon']*cfg['envs']
        steps=math.ceil(req['steps']/size)*size
        actor=model/f'actor-{steps:010d}.npz'
        if not actor.is_file():raise ValueError('최종 스텝의 Actor가 없습니다.')
        meta.update(steps=steps,checkpoint=checkpoint(model/'last.pt'))
    meta['actor']=checkpoint(actor)
    stage()
    arm=req['arm']
    run_process([cfg['native_python'],'-B','evaluate.py',f'{arm}{req["seed"]}={arm}:{actor}',
                 '--out',work/'evaluation','--runs',str(len(req['eval_seeds'])-1),'--workers','2'],work,'evaluate.log')
    rows=read_rows(work/'evaluation/runs.csv')
    if any(r['policy']!=arm+str(req['seed']) for r in rows):raise ValueError('정책 이름이 다릅니다.')
    return [r1_episode(r) for r in rows]


def generic(req,work,profile,meta,stage):
    command=[profile.get('python',sys.executable),'-B',profile['script']]
    if req['mode']!='evaluate':
        run_process([*command,'train','request.json'],work,'train.log',profile.get('gpu',False))
        model=work/'model.bin'
        if not model.is_file() or model.is_symlink() or not model.stat().st_size:
            raise ValueError('어댑터가 model.bin을 생성하지 않았습니다.')
        meta.update(checkpoint=checkpoint(model),steps=None)
    stage()
    command[0]=profile.get('eval_python',command[0])
    run_process([*command,'evaluate','request.json'],work,'evaluate.log',profile.get('eval_gpu',False))
    result=json.loads((work/'result.json').read_text())
    if type(result['seed']) is not int or result['seed']!=req['seed'] or result['protocol']!=req['protocol']:
        raise ValueError('결과의 학습 시드 또는 평가 기준이 다릅니다.')
    steps=result.get('steps')
    if steps is not None and (type(steps) is not int or steps<0):
        raise ValueError('기록한 학습 스텝은 0 이상의 정수여야 합니다.')
    meta['steps']=steps
    return result['episodes']


def execute(store,batch,profile=None,*,source=R1,execute=False,wait_for_gpu=False):
    init(store)
    with store.connect() as db:
        entries=list(db.execute('SELECT * FROM research_experiments WHERE batch=? ORDER BY added',(batch,)))
        if not entries:raise ValueError('실험 묶음을 찾을 수 없습니다.')
        pid=entries[0]['project']
        if any(e['project']!=pid for e in entries):
            raise ValueError('실험 묶음에 다른 프로젝트가 포함되어 있습니다.')
        project=project_row(db,pid)
        spec=json.loads(project['doc'])
        r1=spec.get('adapter')=='r1'
        linked=lab_environment.load(pid,spec)
        pinned=lab_environment.revision(linked) if linked else None
        if linked and not r1:
            if profile is not None and lab_environment.normalized(pid,spec,profile)!=linked:
                raise ValueError('연결한 프로젝트 실행 환경과 다릅니다.')
            profile=linked
        if r1:
            if profile:raise ValueError('R1은 내장 실행기를 사용합니다.')
            files={n:digest(source/n) for n in FILES}|{'start_trial.py':digest(WEIGHTS)}
            config=json.loads((source/'config.json').read_text())
            profile={'gpu':True}
        else:
            if not profile or profile['project']!=pid or profile['protocol']!=spec['protocol']:
                raise ValueError('이 프로젝트와 평가 기준에 맞는 로컬 실행 설정이 필요합니다.')
            script=Path(profile['script']).expanduser().resolve(strict=True)
            profile={**profile,'script':str(script)}
            files=adapter_files(script,profile)
            config=profile.get('defaults',{})
        versions=dict(code=fingerprint(files),profile=fingerprint(profile),base_config=fingerprint(config))
        jobs=[]
        for e in entries:
            plan=json.loads(e['doc'])
            if plan.get('runner_revision') and plan['runner_revision']!=pinned:
                raise ValueError('계획 등록 이후 실행 환경이 변경됐습니다. 대기 작업을 확인하세요.')
            if plan['mode']=='archive':raise ValueError('기존 기록은 실행할 수 없습니다.')
            if plan['protocol']!=spec['protocol']:raise ValueError('평가 기준 변경')
            if not r1 and not set(plan['changes'])<=set(profile.get('parameters',[])):
                raise ValueError('실행 설정에 없는 변수입니다.')
            arm='C'
            if plan.get('parent'):
                source_exp=one(db,'experiments',plan['parent'])
                if source_exp['project']!=pid:
                    raise ValueError('다른 프로젝트의 체크포인트입니다.')
                parent=json.loads(source_exp['doc'])
                arm=parent.get('arm','C')
            for row in db.execute('SELECT * FROM research_trials WHERE experiment=? AND state="queued" ORDER BY seed',(e['id'],)):
                if any(k in plan and plan[k]!=v for k,v in versions.items()):
                    raise ValueError('등록된 코드나 실행 설정이 바뀌었습니다. 새 실험을 만드세요.')
                meta=json.loads(row['meta'])
                if meta.get('parent') and digest(Path(meta['parent']['path']))!=meta['parent']['sha256']:
                    raise ValueError('부모 체크포인트가 변경됐습니다.')
                req={**plan,'project':pid,'experiment':e['id'],'id':row['id'],'seed':row['seed'],
                     'parent_file':('parent.pt' if r1 else 'parent.bin') if plan.get('parent') else None,
                     'conditions':spec.get('conditions',[]),'metrics':spec['metrics']}
                req.pop('planned_seeds',None)
                req.pop('criterion',None)  # Comparison metadata is not an adapter input.
                if r1:req['arm']=arm
                jobs.append((dict(row,project=pid,generation=project['generation']),req,meta))
    print(f'{spec["name"]} · 대기 {len(jobs)}건',flush=True)
    for _,req,_ in jobs:print(req['mode'],req['seed'],req['steps'],req['changes'],flush=True)
    if not execute or not jobs:return 0
    root=store.root/'research';root.mkdir(exist_ok=True)
    errors=0
    with worker_guard(root):
        for job,req,meta in jobs:
            if ((req['mode']!='evaluate' and profile.get('gpu')) or profile.get('eval_gpu')):
                if not wait_until_ready(store,job,wait_for_gpu):
                    continue
            work=root/job['id']
            with store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                latest=lab_environment.load(pid,spec)
                if pinned!=(lab_environment.revision(latest) if latest else None):
                    raise ValueError('실행 대기 중 환경이 변경됐습니다.')
                current,e=trial_context(db,job['id'],pid,job['generation'])
                if current['state']!='queued':continue
                if e['id']!=job['experiment'] or e['batch']!=batch:
                    raise ValueError('작업의 실험 또는 묶음이 바뀌었습니다.')
                doc=json.loads(e['doc'])
                if any(k in doc and doc[k]!=v for k,v in versions.items()):raise ValueError('실행 도중 코드나 기본 설정 변경')
                doc.update(versions)
                if r1:doc['arm']=req['arm']
                db.execute('UPDATE research_experiments SET doc=? WHERE id=?',(dumps(doc),job['experiment']))
                job['state']='evaluating' if req['mode']=='evaluate' else 'training'
                meta.update(started=time.time(),worker_pid=os.getpid(),lease_version=1,files=files,folder=str(work),request=req,
                            optimizer='fresh' if req['mode']=='finetune' else None)
                db.execute('UPDATE research_trials SET state=?,meta=?,updated=? WHERE id=?',
                           (job['state'],dumps(meta),time.time(),job['id']))
            try:
                work.mkdir(mode=0o700)
                if req['parent_file']:
                    parent=meta['parent'];dst=work/req['parent_file']
                    shutil.copyfile(parent['path'],dst)
                    if digest(dst)!=parent['sha256']:raise ValueError('부모 해시 불일치')
                if r1:
                    cfg=prepare_r1(req,work,source)
                    if (any(digest(source/n)!=files[n] for n in FILES)
                            or any(digest(work/n)!=sha for n,sha in files.items() if n!='config.json')):
                        raise ValueError('R1 소스 변경')
                else:
                    if adapter_files(script,profile)!=files:raise ValueError('실행기 변경')
                    cfg={**config,**req['changes']}
                    req['config']=cfg
                meta['config']=cfg
                (work/'request.json').write_text(dumps(req))
                def stage():
                    if not r1 and adapter_files(script,profile)!=files:
                        raise ValueError('평가 전에 실행기가 변경됐습니다.')
                    save(store,job,'evaluating',meta)
                episodes=(run_r1(req,work,cfg,meta,stage) if r1 else generic(req,work,profile,meta,stage))
                if not r1 and adapter_files(script,profile)!=files:
                    raise ValueError('평가 중 실행기가 변경됐습니다.')
                for key in ('actor','checkpoint'):
                    item=meta.get(key)
                    if item and digest(Path(item['path']))!=item['sha256']:
                        raise ValueError('평가 중 모델이 변경됐습니다.')
                if req['parent_file'] and digest(work/req['parent_file'])!=meta['parent']['sha256']:
                    raise ValueError('복사한 시작 모델이 변경됐습니다.')
                validate_episodes(episodes,spec,req['eval_seeds'])
                if req['conditions'] and set(e['condition'] for e in episodes)!=set(req['conditions']):raise ValueError('조건 누락')
                if req['parent_file'] and digest(Path(meta['parent']['path']))!=meta['parent']['sha256']:
                    raise ValueError('부모 파일이 실행 중 변경됐습니다.')
                (work/'episodes.json').write_text(dumps(episodes))
                meta['source']=checkpoint(work/'episodes.json')
                meta['finished']=time.time()
                save(store,job,'done',meta,episodes)
            except (Exception,KeyboardInterrupt) as exc:
                errors+=1
                meta.update(error=f'{type(exc).__name__} · {str(exc)[:400]}',finished=time.time())
                save(store,job,'failed',meta)
                print(meta['error'],flush=True)
                if isinstance(exc,KeyboardInterrupt):raise
            else:
                if (work/'replays.json').is_file():
                    # A rejected optional attachment must never mark completed science as failed.
                    try:
                        from .lab_replay import attach
                        attach(store,pid,job['experiment'],work/'replays.json',only_trial=job['id'])
                    except Exception as exc:
                        print('평가 완료 · 영상 연결 보류',type(exc).__name__,flush=True)
    return errors


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('batch')
    parser.add_argument('--profile',type=Path,help='로컬 어댑터 설정 JSON')
    parser.add_argument('--recover-interrupted',metavar='TRIAL_ID',help='종료가 확인된 작업 한 건을 오류로 기록')
    parser.add_argument('--execute',action='store_true',help='생략하면 사전 검사만 수행')
    parser.add_argument('--wait-for-gpu',action='store_true',help='GPU가 사용 중이면 이 묶음만 기다렸다가 실행')
    args=parser.parse_args()
    if args.recover_interrupted:
        if args.execute or args.wait_for_gpu or args.profile:
            parser.error('복구 명령에 실행 옵션을 함께 사용할 수 없습니다.')
        try:
            recover_interrupted(Store(DATA),args.batch,args.recover_interrupted)
        except (KeyError,ValueError,OSError) as exc:
            parser.error(f'복구할 수 없습니다. 실행 상태와 작업 번호를 확인하세요. {exc}')
        print('작업 한 건을 오류로 기록했습니다. 실행은 시작하지 않았습니다.')
        sys.exit(0)
    if args.wait_for_gpu and not args.execute:
        parser.error('--wait-for-gpu는 --execute와 함께 사용하세요.')
    cfg=json.loads(args.profile.read_text()) if args.profile else None
    sys.exit(int(execute(Store(DATA),args.batch,cfg,execute=args.execute,wait_for_gpu=args.wait_for_gpu)>0))
