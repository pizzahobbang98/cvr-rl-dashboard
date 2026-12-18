"""Exact, read-only measurements of recorded samples (never display reductions)."""
from __future__ import annotations

import numpy as np
from .core import clean


def inspect_samples(table, fields, *, step=0, reference_step=None, start_step=None, end_step=None,start_time=None,end_time=None):
    if start_step is not None and end_step is not None and start_step > end_step:
        raise ValueError('시작 step은 종료 step보다 클 수 없습니다.')
    if any(t is not None and not np.isfinite(t) for t in [start_time,end_time,start_step,end_step]):raise ValueError('구간은 유한한 값이어야 합니다.')
    if start_time is not None and end_time is not None and start_time>end_time:raise ValueError('시작 시각은 종료 시각보다 클 수 없습니다.')
    if not table.num_rows:
        return {'current':None,'reference':None,'statistics':[], 'source_count':0,'window_count':0,'basis':'original_samples'}
    raw=table.to_pydict()
    steps=np.asarray(raw['_step'],dtype=float)
    def sample(index):
        return {'step':raw['_step'][index],'time':raw['_time'][index],
                'values':{name:raw[name][index] for name in fields}}
    current=sample(int(np.argmin(np.abs(steps-step))))
    reference=None if reference_step is None else sample(int(np.argmin(np.abs(steps-reference_step))))
    mask=np.ones(len(steps),dtype=bool)
    if start_step is not None:mask&=steps>=start_step
    if end_step is not None:mask&=steps<=end_step
    times=np.asarray([np.nan if t is None else t for t in raw['_time']],dtype=float)
    if start_time is not None:mask&=times>=start_time-1e-9
    if end_time is not None:mask&=times<=end_time+1e-9
    indexes=np.flatnonzero(mask)
    statistics=[]
    for name in fields:
        values=np.asarray([np.nan if v is None else v for v in raw[name]],dtype=float)
        valid=indexes[np.isfinite(values[indexes])]
        item={'name':name,'count':int(len(valid)),'missing_count':int(len(indexes)-len(valid)),
              'min':None,'max':None,'mean':None,'delta':None}
        if len(valid):
            low=int(valid[np.argmin(values[valid])]);high=int(valid[np.argmax(values[valid])])
            item.update(min={'value':float(values[low]),'step':raw['_step'][low],'time':raw['_time'][low]},
                        max={'value':float(values[high]),'step':raw['_step'][high],'time':raw['_time'][high]},
                        mean=float(np.mean(values[valid])))
        a=current['values'][name];b=reference['values'][name] if reference else None
        if a is not None and b is not None and np.isfinite(a) and np.isfinite(b):item['delta']=a-b
        statistics.append(item)
    return clean({'current':current,'reference':reference,'statistics':statistics,'source_count':len(steps),
                  'window_count':int(len(indexes)),'window_start':sample(int(indexes[0])) if len(indexes) else None,
                  'window_end':sample(int(indexes[-1])) if len(indexes) else None,'basis':'original_samples','smoothing':0})
