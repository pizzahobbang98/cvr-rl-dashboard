"""Read-only model folder discovery shared by preview and the importer."""
import hashlib
import json
import os
from pathlib import Path

CONFIGS = {
    'manifest': ('MANIFEST.yaml','manifest.yaml','manifest.json','metadata.json'),
    'agent': ('training_params/agent.yaml','params/agent.yaml','checkpoint/params/agent.yaml','agent.yaml'),
    'environment': ('training_params/env.yaml','params/env.yaml','checkpoint/params/env.yaml','env.yaml'),
    'deployment': ('training_params/deploy.yaml','params/deploy.yaml','deploy.yaml','config/config.yaml'),
    'provenance': ('PROVENANCE.json','provenance.json'),
    'config': ('config.json','config.yaml'),
    'io': ('model_io.json',),
}
WEIGHTS = ('.pt','.pth','.ckpt','.npz')
LIMIT = 12000


def regular(root, relative):
    path = root / relative
    if not relative or Path(relative).is_absolute() or '..' in Path(relative).parts:
        raise ValueError('폴더 안의 파일을 선택하세요.')
    if not path.is_file() or path.resolve()!=path or not path.is_relative_to(root):
        raise ValueError('파일이 없거나 심볼릭 링크입니다. 폴더를 다시 확인하세요.')
    return path


def inventory(root):
    """Do not parse model weights, logs or configs when browsing."""
    if not root.is_dir():
        raise ValueError('모델이 들어 있는 폴더를 선택하세요.')
    groups = {k:[] for k in ('models','checkpoints','settings','logs','other_logs','evaluations')}
    stats = []
    selected = {}
    for role, choices in CONFIGS.items():
        for rel in choices:
            path = root/rel
            if path.is_file() and path.resolve()==path:
                selected[rel] = role
                break

    def add(group,path,role=None):
        rel = path.relative_to(root).as_posix()
        s = path.stat()
        groups[group].append(dict(name=rel,size=s.st_size,role=role))
        # Live event files grow while training. Their identity matters, not a moving tail.
        stats.append((group,rel,s.st_ino,None if group in ('logs','other_logs') else (s.st_size,s.st_mtime_ns)))

    for rel,role in selected.items():
        add('settings',root/rel,role)
    visited = 0
    def scan(folder,area=''):
        nonlocal visited
        with os.scandir(folder) as files:
            for f in files:
                visited += 1
                if visited>LIMIT:
                    raise ValueError('파일이 너무 많습니다. 한 실행의 폴더를 선택하세요.')
                if f.is_symlink():
                    continue
                path = Path(f.path)
                if f.is_dir(follow_symlinks=False):
                    if not area and f.name in ('exported','checkpoint','checkpoints','tensorboard','training_logs','logs','evaluation'):
                        scan(path,f.name)
                    elif area in ('tensorboard','training_logs','logs','evaluation'):
                        if len(path.relative_to(root).parts)>16:
                            raise ValueError('하위 폴더가 너무 깊습니다. 실행 폴더를 선택하세요.')
                        scan(path,area)
                    continue
                if not f.is_file(follow_symlinks=False):
                    continue
                if area in ('','exported') and path.suffix.lower()=='.onnx':
                    add('models',path)
                if area in ('','checkpoint','checkpoints','exported') and path.suffix.lower() in WEIGHTS:
                    add('checkpoints',path)
                if area in ('','logs','tensorboard','training_logs') and f.name.startswith('events.out.tfevents.'):
                    add('logs',path)
                if area in ('','logs','training_logs','tensorboard') and path.suffix.lower() in ('.jsonl','.csv'):
                    add('other_logs',path)
                if area=='evaluation' and path.suffix=='.json' and f.stat().st_size<=32*1024**2:
                    add('evaluations',path)
    scan(root)
    for entries in groups.values():
        entries.sort(key=lambda item:item['name'])
    stamp=hashlib.sha256(json.dumps([str(root),sorted(stats)]).encode()).hexdigest()
    return dict(**groups,revision=stamp,log_limit=8)


def children(path,roots):
    if not path.is_dir():
        raise ValueError('폴더를 찾을 수 없습니다.')
    names=[]
    with os.scandir(path) as it:
        for f in it:
            if f.name.startswith('.') or f.is_symlink() or not f.is_dir(follow_symlinks=False):
                continue
            if len(names)>=2000:
                raise ValueError('하위 폴더가 많습니다. 주소를 직접 입력하세요.')
            names.append(f.name)
    up=any(path.parent.is_relative_to(p.resolve()) for p in roots)
    return dict(path=str(path),parent=str(path.parent) if up else None,folders=sorted(names))
