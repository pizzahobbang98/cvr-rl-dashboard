"""Only a local operator can register an executable. No server endpoint takes a path."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

from .core import DATA, ROOT, Store, digest
from .lab_paths import LOCAL

RUNNERS = ROOT/'local-inputs/runners'


def location(pid):
    if not re.fullmatch('[a-zA-Z0-9_-]{1,64}', pid):
        raise ValueError('프로젝트 ID 형식을 확인하세요.')
    return RUNNERS/(pid+'.json')


def interpreter(value):
    # Keep the final symlink: resolving venv/bin/python can lose the virtual environment.
    path = Path(value).expanduser().absolute()
    if not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError('Python 실행 파일을 확인하세요.')
    return str(path)


def normalized(pid, spec, raw):
    if not isinstance(raw,dict) or raw.get('project')!=pid or raw.get('protocol')!=spec['protocol']:
        raise ValueError('실행 설정의 프로젝트 또는 평가 기준이 다릅니다.')
    keys={'project','protocol','python','eval_python','script','sources','parameters','defaults','gpu','eval_gpu'}
    if raw.keys()-keys or any(type(raw.get(k,False)) is not bool for k in ['gpu','eval_gpu']):
        raise ValueError('실행 설정의 항목과 GPU 사용 여부를 확인하세요.')
    for name in ['sources','parameters']:
        if not isinstance(raw.get(name,[]),list) or any(not isinstance(t,str) or not t for t in raw.get(name,[])):
            raise ValueError('추가 파일과 설정 이름은 문자열 목록이어야 합니다.')
    if not isinstance(raw.get('defaults',{}),dict) or not raw.get('script'):
        raise ValueError('스크립트와 기본 설정을 확인하세요.')
    def file(v):
        path=Path(v).expanduser().resolve(strict=True)
        if not path.is_file():
            raise ValueError('일반 파일이 필요합니다.')
        return str(path)
    python=interpreter(raw.get('python',sys.executable))
    return dict(raw,python=python,eval_python=interpreter(raw.get('eval_python',python)),
                script=file(raw['script']),sources=[file(s) for s in raw.get('sources',[])])


def revision(profile):
    from .research import fingerprint
    files=[profile['python'],profile['eval_python'],profile['script'],*profile.get('sources',[])]
    return fingerprint([profile,{p:digest(Path(p)) for p in set(files)}])


def load(pid,spec):
    if spec.get('adapter')=='r1':
        source=LOCAL['r1']
        config=json.loads((source/'config.json').read_text())
        from .lab_import import FILES
        return normalized(pid,spec,dict(project=pid,protocol=spec['protocol'],python=str(LOCAL['train_python']),
            eval_python=config['native_python'],script=str(source/'train.py'),gpu=True,
            sources=[str(source/k) for k in FILES if k!='train.py']+[str(Path(__file__).with_name('r1_weights.py'))]))
    path=location(pid)
    if not path.exists() and not path.is_symlink():
        return None
    if path.is_symlink() or not path.is_file():
        raise ValueError('프로젝트 설정 파일을 확인하세요.')
    return normalized(pid,spec,json.loads(path.read_text()))


def status(pid,spec):
    """Redacted even for invalid profiles. Never invoke a user interpreter here."""
    builtin=spec.get('adapter')=='r1'
    try:
        profile=load(pid,spec)
        if not profile:
            return dict(state='unset',builtin=builtin)
        return dict(state='ready',builtin=builtin,revision=revision(profile),
                    separate=profile['python']!=profile['eval_python'],
                    train_gpu=profile.get('gpu',False),eval_gpu=profile.get('eval_gpu',False))
    except (OSError,ValueError,TypeError,KeyError,RuntimeError):
        return dict(state='invalid',builtin=builtin)


def register(store,pid,raw,replace=False):
    from .research import project, active_trials
    with store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        spec=project(db,pid)
        if spec.get('adapter')=='r1':
            raise ValueError('내장 실행기는 별도 로컬 설정을 사용합니다.')
        if active_trials(db,pid):
            raise ValueError('대기·실행 작업이 있는 프로젝트는 실행 환경을 바꿀 수 없습니다.')
        profile=normalized(pid,spec,raw)
        revision(profile)
        path=location(pid)
        if path.exists() and not replace:
            raise ValueError('이미 연결했습니다. 교체할 때만 --replace를 지정하세요.')
        path.parent.mkdir(parents=True,exist_ok=True)
        with NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as tmp:
            json.dump(profile,tmp,ensure_ascii=False,allow_nan=False,indent=2)
        try:
            os.replace(tmp.name,path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def main():
    from .research import init,project
    cli=argparse.ArgumentParser()
    cli.add_argument('project')
    cli.add_argument('--profile',type=Path)
    cli.add_argument('--replace',action='store_true')
    args=cli.parse_args()
    store=Store(DATA)
    init(store)
    try:
        if args.profile:
            register(store,args.project,json.loads(args.profile.read_text()),args.replace)
        with store.connect() as db:
            info=status(args.project,project(db,args.project))
        print(json.dumps(info,ensure_ascii=False))
        return int(info['state']!='ready')
    except (ValueError,TypeError,KeyError,OSError) as exc:
        cli.error(str(exc))


if __name__=='__main__':
    sys.exit(main())
