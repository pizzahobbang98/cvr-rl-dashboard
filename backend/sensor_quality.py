"""Measured sensor integrity, with explicit validity and clock requirements."""
from __future__ import annotations

from collections import OrderedDict
from pathlib import Path
import threading
import zipfile
import math
import numpy as np
from .core import clean, dumps

_CACHE=OrderedDict()
_LOCK=threading.Lock()
_BUDGET=64*1024**2


def depth_units_per_meter(frame):
    scale=frame.get('depth_units_per_meter')
    if scale is None:scale={'m':1,'cm':100,'mm':1000}.get(frame.get('unit'))
    if scale is None:return None
    scale=float(scale)
    if not np.isfinite(scale) or scale<=0:raise ValueError('깊이 단위 환산값은 유한한 양수여야 합니다.')
    return scale


def _array(path):
    if path.stat().st_size>_BUDGET:raise ValueError('품질 분석 파일 한도는 64 MiB입니다.')
    if path.suffix.lower()=='.npz':
        with zipfile.ZipFile(path) as archive:
            if sum(i.file_size for i in archive.infolist())>_BUDGET:raise ValueError('압축 해제 배열 한도는 64 MiB입니다.')
            for item in archive.infolist():
                if not item.filename.endswith('.npy'):continue
                with archive.open(item) as stream:
                    version=np.lib.format.read_magic(stream)
                    if version==(1,0):shape,_,dtype=np.lib.format.read_array_header_1_0(stream)
                    elif version==(2,0):shape,_,dtype=np.lib.format.read_array_header_2_0(stream)
                    else:raise ValueError('품질 분석은 NPY 1.0/2.0 숫자 배열을 지원합니다.')
                    size=math.prod(shape)*dtype.itemsize
                    if dtype.kind not in 'biuf' or size>_BUDGET or size>item.file_size:raise ValueError('배열 형상·숫자 형식·메모리 한도를 확인하세요.')
        with np.load(path,allow_pickle=False) as arrays:
            result={k:arrays[k] for k in arrays.files}
        if any(v.dtype.kind not in 'biuf' for v in result.values()):raise ValueError('숫자 배열만 품질 분석할 수 있습니다.')
        return result
    arr=np.load(path,allow_pickle=False,mmap_mode='r')
    if arr.dtype.kind not in 'biuf' or arr.nbytes>_BUDGET:raise ValueError('숫자 배열과 64 MiB 한도를 확인하세요.')
    return arr


def _spatial(path,frame):
    kind=frame['kind'];metrics=[];notes=[]
    def add(key,label,value,unit='',detail=''):
        metrics.append({'key':key,'label':label,'value':value,'unit':unit,'detail':detail})
    def validity(valid):
        count=int(np.count_nonzero(valid));total=int(valid.size)
        add('valid_ratio','유효값 비율',100*count/total if total else None,'%', '아래 종류별 유효 기준으로 계산')
        add('valid_count','유효값 수',count,'개');add('missing_count','유효하지 않은 값',total-count,'개')
    if kind=='image':
        if path.suffix.lower()=='.npy':arr=_array(path)
        else:
            from PIL import Image
            with Image.open(path) as image:
                if image.width*image.height*len(image.getbands())*4>_BUDGET:raise ValueError('영상 해상도가 분석 한도를 초과합니다.')
                arr=np.asarray(image)
        if not isinstance(arr,np.ndarray) or arr.ndim not in (2,3):raise ValueError('영상 배열은 H×W 또는 H×W×C여야 합니다.')
        add('decoded','파일 읽기','정상');add('width','너비',int(arr.shape[1]),'px');add('height','높이',int(arr.shape[0]),'px')
        add('channels','채널 수',1 if arr.ndim==2 else int(arr.shape[2]),'개')
        expected=frame.get('resolution')
        if expected is not None:add('resolution_matches','등록 해상도 일치',list(expected)==[arr.shape[1],arr.shape[0]])
        notes.append('검은 픽셀과 0값은 정상 영상일 수 있습니다. 별도 유효 마스크 없이 유효 픽셀률을 만들지 않습니다.')
        rule='파일 해독과 배열 형상 확인'
    elif kind=='elevation':
        values=_array(path)
        if not isinstance(values,dict) or not {'elevation_m','x','y'}<=values.keys():raise ValueError('elevation_m/x/y 배열이 필요합니다.')
        z=values['elevation_m'];x=values['x'];y=values['y']
        if x.ndim!=1 or y.ndim!=1 or not len(x) or not len(y) or z.shape!=(len(x),len(y)):raise ValueError('고도 맵과 x/y 축 크기가 다릅니다.')
        for axis in [x,y]:
            if not np.isfinite(axis).all() or len(axis)>1 and not (np.all(np.diff(axis)>0) or np.all(np.diff(axis)<0)):
                raise ValueError('고도 맵 좌표축은 유한하고 단조로워야 합니다.')
        valid=np.isfinite(z);validity(valid)
        for name,axis in [('x',x),('y',y)]:
            if len(axis):add(name+'_span',name.upper()+' 셀 중심 범위',float(np.ptp(axis)),'m',f'{float(np.min(axis)):.3g}–{float(np.max(axis)):.3g} m')
            if len(axis)>1 and np.allclose(np.abs(np.diff(axis)),abs(axis[1]-axis[0])):add(name+'_pitch',name.upper()+' 셀 간격',float(abs(axis[1]-axis[0])),'m')
        hits=values.get('hit_count')
        if hits is not None:
            if hits.shape!=z.shape or not np.isfinite(hits).all() or np.any(hits<0):raise ValueError('관측 횟수 배열을 확인하세요.')
            add('observed_cells','관측 횟수 > 0인 셀',int(np.count_nonzero(hits>0)),'개')
            if valid.any():add('median_hits','유효 셀의 관측 횟수 중앙값',float(np.median(hits[valid])),'회')
            if not np.array_equal(hits>0,valid):notes.append('유효 높이와 관측 횟수>0의 마스크가 다릅니다. 수집 기준을 확인하세요.')
        notes.append('음수 높이도 유효합니다. 범위·분포는 센서 정확도나 잡음 평가가 아닙니다.')
        rule='높이가 유한한 셀; 음수·0 높이 포함'
    elif kind=='pointcloud':
        arr=_array(path)
        if not isinstance(arr,np.ndarray) or arr.ndim!=2 or arr.shape[1]<3:raise ValueError('점군은 N×3 이상의 배열이어야 합니다.')
        validity(np.isfinite(arr[:,:3]).all(axis=1));rule='XYZ가 모두 유한한 점; 원점 포함'
        notes.append('기대 빔 수가 없으면 점 손실률을 계산할 수 없습니다.')
    elif kind=='scan':
        arr=_array(path)
        if not isinstance(arr,np.ndarray):raise ValueError('스캔은 숫자 배열이어야 합니다.')
        arr=arr.reshape(-1);finite=np.isfinite(arr);low=frame.get('range_min',0);high=frame.get('range_max',np.inf)
        validity(finite&(arr>=low)&(arr<=high));add('no_return','비유한 거리값',int(np.count_nonzero(~finite)),'개')
        add('out_of_range','유한하지만 범위 밖',int(np.count_nonzero(finite&((arr<low)|(arr>high)))),'개')
        rule='유한한 거리이며 등록된 최소·최대 범위 안'
        if 'range_min' not in frame or 'range_max' not in frame:notes.append('거리 범위가 일부 미명시되어 0–무한대의 기본 경계를 사용했습니다.')
    elif kind=='depth':
        if path.suffix.lower()=='.npy':arr=_array(path)
        else:
            from PIL import Image
            with Image.open(path) as image:
                if image.width*image.height*4>_BUDGET:raise ValueError('깊이 영상 크기 한도를 초과합니다.')
                arr=np.asarray(image)
        if not isinstance(arr,np.ndarray) or arr.ndim!=2:raise ValueError('깊이 영상은 H×W여야 합니다.')
        valid=np.isfinite(arr)&(arr>0)
        for value in frame.get('invalid_values',[]):valid&=arr!=value
        scale=depth_units_per_meter(frame)
        if scale is not None:
            metres=arr/scale
            if frame.get('range_min') is not None:valid&=metres>=frame['range_min']
            if frame.get('range_max') is not None:valid&=metres<=frame['range_max']
            if valid.any():add('median_depth','유효 깊이 중앙값',float(np.median(metres[valid])),'m')
        else:notes.append('깊이 단위가 미명시되어 실제 거리와 거리 범위 검사는 보류했습니다.')
        validity(valid);rule='유한한 양수에서 등록 invalid 값을 제외; 단위가 있으면 거리 범위 적용'
    else:raise ValueError('지원하지 않는 센서 종류입니다.')
    result={'metrics':metrics,'validity_rule':rule,'notes':notes}
    if kind=='elevation' and z.size<=10000:
        result['coverage']={'x':x.tolist(),'y':y.tolist(),'valid':valid.tolist(),'height':np.where(valid,z,np.nan).tolist()}
    return clean(result)


def sensor_quality(store,run_id,*,kind,sensor_id,env='0',episode='0',step=0):
    run=store.run(run_id)
    frames=[f for f in run.get('sensor_frames',[]) if f.get('kind')==kind and str(f.get('id',kind))==sensor_id
            and str(f.get('env','0'))==env and str(f.get('episode','0'))==episode]
    if not frames:raise ValueError('선택한 센서 기록이 없습니다.')
    from .frame_clock import frame_at_or_before
    frames=sorted(frames,key=lambda f:f['step']);frame=frame_at_or_before(frames,step)
    if frame is None:return {'available':False,'frame_step':None,'requested_step':step,'frames':len(frames),'metrics':[],'temporal':{},'notice':'이 시점까지 수집된 센서 프레임이 없습니다.'}
    if not frame.get('file',{}).get('id'):raise ValueError('등록된 센서 파일이 없습니다.')
    source=store.file(frame['file']['id'])
    if source['policy_id']!=run['policy_id']:raise ValueError('센서 파일의 정책 연결을 확인하세요.')
    path=Path(source['path']);stat=path.stat()
    key=(source['sha256'],stat.st_size,stat.st_mtime_ns,dumps({k:frame[k] for k in ['kind','unit','resolution','depth_units_per_meter','invalid_values','range_min','range_max'] if k in frame}))
    with _LOCK:spatial=_CACHE.get(key)
    if spatial is None:
        spatial=_spatial(path,frame)
        with _LOCK:
            _CACHE[key]=spatial
            while len(_CACHE)>32:_CACHE.popitem(last=False)
    temporal={'interval':None,'missing_frames':None,'latency':None,'nonincreasing_timestamps':0,'points':[],'notes':[]}
    clock={}
    if run.get('data_file'):
        table=store.table(run_id,env,episode,[])
        raw=table.to_pydict();clock={s:t for s,t in zip(raw.get('_step',[]),raw.get('_time',[]))}
    times=[f.get('time_s',clock.get(f['step'])) for f in frames]
    declared_clocks={f.get('clock_id') for f in frames if f.get('clock_id') is not None}
    if len(declared_clocks)>1:temporal['notes'].append('기록 시각의 clock이 바뀌어 간격 계산을 보류했습니다.')
    if len(declared_clocks)<=1 and len(times)>1 and all(t is not None and np.isfinite(t) for t in times):
        delta=np.diff(times);positive=delta[delta>0];temporal['nonincreasing_timestamps']=int(np.count_nonzero(delta<=0))
        if len(positive):temporal['interval']={'median_ms':float(np.median(positive)*1000),'p95_ms':float(np.percentile(positive,95)*1000),'max_ms':float(np.max(positive)*1000),'count':int(len(positive)),'basis':'recorded_frame_times'}
        temporal['points']=[[f['step'],times[i],float(delta[i-1]*1000) if i>0 and delta[i-1]>0 else None] for i,f in enumerate(frames)][-5000:]
        if len(frames)>5000:temporal['notes'].append('간격 그래프는 마지막 5,000프레임입니다. 요약 통계는 전체 프레임에서 계산했습니다.')
    else:temporal['notes'].append('간격 계산에는 같은 센서의 두 개 이상 기록 시각이 필요합니다.')
    seq=[f.get('sequence') for f in frames]
    if len(seq)>1 and all(isinstance(s,int) and not isinstance(s,bool) for s in seq):
        delta=np.diff(seq)
        if np.all(delta>0):temporal['missing_frames']=int(np.maximum(delta-1,0).sum())
        else:temporal['notes'].append('sequence 중복/역행이 있어 누락 수를 확정하지 않습니다.')
    else:temporal['notes'].append('누락 수는 sequence 번호가 있어야 확인할 수 있습니다.')
    latencies=[]
    for f in frames:
        a=f.get('capture_time_s');b=f.get('receive_time_s');ca=f.get('capture_clock_id');cb=f.get('receive_clock_id')
        if a is not None and b is not None and ca and ca==cb and np.isfinite(a) and np.isfinite(b) and b>=a:latencies.append((b-a)*1000)
    if latencies:temporal['latency']={'median_ms':float(np.median(latencies)),'max_ms':float(np.max(latencies)),'count':len(latencies)}
    else:temporal['notes'].append('지연은 같은 clock의 capture/receive 시각이 있어야 확인할 수 있습니다.')
    return clean({**spatial,'frame_step':frame['step'],'requested_step':step,'frame_time':frame.get('time_s',clock.get(frame['step'])),
                  'frames':len(frames),'kind':kind,'sensor_id':sensor_id,'temporal':temporal,
                  'alignment':run.get('metadata',{}).get('time_alignment','recorded_step'),
                  'notice':'기록 간격은 센서의 실제 수집 주기와 다를 수 있으며, 긴 간격만으로 누락을 확정하지 않습니다.'})
