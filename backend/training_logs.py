"""Read a bounded scalar snapshot of a registered log. No import or evaluation."""
from __future__ import annotations
import csv
import io
import json
import math
import re
from collections import Counter
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel, Field

MAX_BYTES=32*1024**2
MAX_POINTS=1000
STEPS=('steps','step','global_step','total_steps','timesteps','total_timesteps','num_timesteps',
       'env_steps','train/step','train.step','iteration','iterations','update','updates','iter','epoch')
SEEDS=('train_seed','training_seed','seed')
PRIVATE=re.compile(r'pass(word)?|credential|token|secret|api.?key|private.?key|authorization|email|user.?name',re.I)


class Selection(BaseModel):
    file: str = Field(min_length=1,max_length=1024)
    x: str | None = None
    y: str | None = None


def number(value):
    if isinstance(value,bool) or not isinstance(value,(str,int,float)):
        return None
    try:
        n=float(value)
        return n if math.isfinite(n) else None
    except (OverflowError,ValueError):
        return None


def flatten(row,prefix='',depth=0):
    if depth>5:
        return
    for k,v in row.items():
        if not isinstance(k,str) or not k.strip() or PRIVATE.search(k):
            continue
        name=prefix+k.strip()
        if len(name)>96:
            continue
        if isinstance(v,dict):
            yield from flatten(v,name+'.',depth+1)
        elif not isinstance(v,list):
            yield name,v


def entries(text,suffix):
    if suffix=='.csv':
        reader=csv.reader(io.StringIO(text,newline=''),strict=True)
        keys=[s.strip() for s in next(reader,[])]
        if not keys or len(set(keys))!=len(keys) or len(keys)>256:
            raise ValueError('CSV 첫 줄의 열 이름과 중복을 확인하세요.')
        for row in reader:
            if row:
                yield dict(zip(keys,row)) if len(row)==len(keys) else None
    else:
        for line in text.splitlines():
            if not line.strip():continue
            try:
                value=json.loads(line)
                yield value if isinstance(value,dict) else None
            except (ValueError,RecursionError):
                yield None


def sample(points):
    # Keep endpoints and local min/max, in source order. Do not smooth.
    n=len(points)
    if n<=MAX_POINTS:return points
    size=math.ceil((n-2)/(MAX_POINTS//2-1))
    result=[points[0]]
    for i in range(1,n-1,size):
        idx=range(i,min(i+size,n-1))
        for k in sorted({min(idx,key=lambda k:points[k][1]),max(idx,key=lambda k:points[k][1])}):
            result.append(points[k])
    return result+[points[-1]]


def analyze(path,selection):
    with path.open('rb') as stream:
        return analyze_stream(stream,path.suffix.lower(),selection)


def analyze_stream(stream,suffix,selection):
    raw=stream.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:
        raise ValueError('32 MiB 이하의 로그를 선택하세요.')
    count=Counter()
    rows=[]
    cells=0
    for original in entries(raw.decode('utf-8-sig'),suffix):
        row={}
        for key,value in flatten(original or {}):
            if key in row:raise ValueError('중첩된 열 이름이 중복됩니다.')
            row[key]=value
            if number(value) is not None:count[key]+=1
        cells+=len(row)
        if len(rows)>=200000 or cells>1500000 or len(count)>256:
            raise ValueError('한 파일은 20만 행, 150만 값, 숫자 열 256개까지 지원합니다.')
        rows.append(row)
    names={k.lower():k for k in count}
    axes=[names[k] for k in STEPS if k in names]
    x=selection.x or next(iter(axes),None)
    seed=next((names[k] for k in SEEDS if k in names),None)
    if x is not None and x not in count:raise ValueError('선택한 가로축 열이 없습니다.')
    metrics=[k for k in count if k!=x and k.lower() not in (*SEEDS,*STEPS)]
    metrics.sort(key=lambda k:(not re.search('reward|return|success|loss|error',k,re.I),-count[k]))
    y=selection.y or next(iter(metrics),None)
    if y is not None and y not in metrics:raise ValueError('같은 이름의 지표 열이 없습니다.')
    info=dict(rows=len(rows),columns=[k for k in count if k.lower() not in SEEDS],
              metrics=metrics,x=x,y=y,seed_key=seed,series=[],omitted=0,invalid=0)
    if not x or not y:
        return info
    latest={}
    counts=Counter()
    for row in rows:
        a,b=number(row.get(x)),number(row.get(y))
        s=number(row.get(seed)) if seed else None
        if (a is None or a<0 or b is None or (seed and (s is None or not s.is_integer()))):
            info['invalid']+=1
            latest.clear()
            continue
        # A named group is split even when two groups happen to share a step.
        key=(int(s) if seed else None,*(str(row.get(k,'')) for k in ('condition','clip','split','policy')))
        item=latest.get(key)
        if not item or a<=item['points'][-1][0]:
            if len(info['series'])>=40:
                raise ValueError('구간이 40개를 넘습니다. 중복 스텝과 가로축을 확인하거나 로그를 나눠 주세요.')
            counts[key]+=1
            group=' · '.join(k[:60] for k in key[1:] if k)
            item=dict(seed=key[0],group=group,segment=counts[key],points=[])
            info['series'].append(item)
            latest[key]=item
        item['points'].append([a,b])
    for item in info['series']:
        item['n']=len(item['points'])
        item['points']=sample(item['points'])
        info['omitted']+=item['n']-len(item['points'])
    return info


def install(app,store,open_registered):
    @app.post('/api/policies/{policy_id}/training-log')
    def curve(policy_id:str,body:Selection):
        policy=store.policy(policy_id)
        files=(policy.get('bundle') or {}).get('other_logs') or []
        if not any(f['name']==body.file for f in files) or not body.file.lower().endswith(('.csv','.jsonl')):
            raise HTTPException(400,'등록된 CSV 또는 JSONL을 선택하세요.')
        try:
            with open_registered(policy,body.file) as stream:
                return analyze_stream(stream,Path(body.file).suffix.lower(),body)
        except (OSError,csv.Error,UnicodeError) as exc:
            raise HTTPException(400,'UTF-8 파일과 CSV 열 구분을 확인하세요.') from exc
        except ValueError as exc:
            raise HTTPException(400,str(exc)) from exc
