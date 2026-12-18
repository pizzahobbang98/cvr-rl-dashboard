from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from .core import Store,clean,flatten,read_config,uid


def inside(root,relative):
    target=(root/relative).resolve()
    if not target.is_relative_to(root.resolve()):raise ValueError('기록 asset 경로가 recording 폴더 밖입니다.')
    if not target.is_file():raise ValueError('기록 asset이 없습니다.')
    return target


def import_recording(store:Store,root:Path,policy_id=None):
    with store.lock:
        return _import_recording(store,root,policy_id)


def _import_recording(store,root,policy_id):
    root=root.resolve();manifest=read_config(root/'recording.json')
    if manifest.get('schema_version')!=1:raise ValueError('지원하지 않는 recording schema입니다.')
    policy_id=policy_id or manifest.get('policy_id') or uid('recorded',manifest['policy_name'],manifest.get('checkpoint'))
    try:store.policy(policy_id)
    except KeyError:
        store.save_policy({'id':policy_id,'name':manifest['policy_name'],'root':str(root),'algorithm':manifest.get('metadata',{}).get('algorithm','unknown'),
                           'model':None,'config':{},'manifest':manifest,'provenance':{},'observation_specs':[],'reward_specs':[],
                           'inputs':[],'outputs':[],'warnings':[],'data_origin':'recorded_actual_execution'})
    from .identity import session_policy
    expected=session_policy(store.policy(policy_id),manifest).get('model_source',{}).get('sha256')
    if manifest.get('model_sha256') and expected and manifest['model_sha256']!=expected:raise ValueError('Recorder 모델 SHA256이 정책과 다릅니다.')
    from .identity import verify_identity
    policy=store.policy(policy_id)
    identity=verify_identity(policy,manifest) if expected or policy.get('execution_stack') else {'status':'identity_unavailable'}
    allowed_specs={'display_name','description','category','unit','joint','quantity','frame_id','source','provenance'}
    if any(set(spec)-allowed_specs for spec in manifest.get('signal_specs',{}).values()):raise ValueError('신호 명세에서는 원본 이름·범위를 바꿀 수 없습니다.')
    ids={'transition':uid(policy_id,manifest['run_id']),'update':uid(policy_id,manifest['run_id'],'updates')}
    existing={}
    for scope,run_id in ids.items():
        try:existing[scope]=store.run(run_id)
        except KeyError:pass
    processed=set(name for r in existing.values() for name in r.get('imported_chunks',[]))
    chunks=[c for c in sorted(root.glob('chunk-*.jsonl')) if c.name not in processed]
    rows_by_scope=defaultdict(list);frames=[]
    for chunk in chunks:
        if chunk.stat().st_size>512*1024**2:raise ValueError('기록 chunk 크기 한도 초과')
        with chunk.open() as stream:
            for line in stream:
                row=json.loads(line);scope=row.get('scope','transition')
                if scope not in ids:raise ValueError('기록 scope는 transition 또는 update여야 합니다.')
                signals={}
                for key in ['observations','policy_input','action','applied_action','signals','activations']:
                    signals.update(flatten(row.get(key),key))
                if scope=='update':signals={k:v for k,v in signals.items() if k.startswith('signals/')}
                else:
                    signals['reward_total']=row.get('reward')
                    signals.update({f'reward_{k}':v for k,v in row.get('reward_terms',{}).items()})
                    signals['terminated']=float(bool(row.get('terminated')));signals['truncated']=float(bool(row.get('truncated')))
                record={'_step':int(row['step']),'_time':row.get('time_s'),'_env':str(row['env_id']),'_episode':str(row['episode_id']),**signals}
                rows_by_scope[scope].append(record)
                if scope=='transition':
                    for frame in row.get('sensors',[]):
                        frame={**frame,'step':record['_step'],'env':record['_env'],'episode':record['_episode']}
                        if frame.get('path'):
                            path=inside(root,frame['path']);frame['file']=store.register_file(policy_id,path)
                        frames.append(frame)
    if not existing and not any(rows_by_scope.values()):raise ValueError('완성된 기록 chunk가 아직 없습니다.')
    # Validate every scope and every clip before appending any immutable part.
    clocks={}
    for scope in ids:
        old=existing.get(scope)
        raw=store.table(old['id'],fields=[]).to_pydict() if old else {}
        values=[{'_env':e,'_episode':ep,'_step':step,'_time':t} for e,ep,step,t in zip(raw.get('_env',[]),raw.get('_episode',[]),raw.get('_step',[]),raw.get('_time',[]))]+rows_by_scope[scope]
        groups=defaultdict(list)
        for row in values:
            key=(row['_env'],row['_episode']);previous=groups[key][-1] if groups[key] else None
            if previous and row['_step']<=previous[0]:raise ValueError('Recorder의 step은 에피소드별로 중복 없이 증가해야 합니다.')
            t=row['_time']
            if t is not None and (not np.isfinite(t) or previous and previous[1] is not None and t<=previous[1]):raise ValueError('Recorder 시각은 유한하며 증가해야 합니다.')
            groups[key].append((row['_step'],t))
        clocks[scope]=groups
    from .media_validation import validate_media
    media_checks={}
    for entry in manifest.get('media',[]):
        key=(str(entry.get('env','0')),str(entry.get('episode','0')))
        if key not in clocks['transition']:raise ValueError('영상과 기록의 환경·에피소드가 다릅니다.')
        path=inside(root,entry['path'])
        media_checks[entry['path']]=validate_media(path,entry,clocks['transition'][key])
    for scope in ids:
        rows=rows_by_scope[scope];old=existing.get(scope)
        if not rows and not old:continue
        names=sorted(set(s['name'] for s in (old or {}).get('signals',[]))|{k for r in rows for k in r if not k.startswith('_')})
        counts=defaultdict(int,{(e['env'],e['episode']):e['count'] for e in (old or {}).get('episodes',[])})
        for r in rows:counts[(r['_env'],r['_episode'])]+=1
        reward_fields=[n for n in names if n.startswith('reward_') and n!='reward_total']
        residuals=[abs(r['reward_total']-sum(r[n] for n in reward_fields)) for r in rows
                   if reward_fields and isinstance(r.get('reward_total'),(int,float))
                   and all(isinstance(r.get(n),(int,float)) for n in reward_fields)]
        run={**(old or {}),'id':ids[scope],'policy_id':policy_id,'name':(manifest.get('metadata',{}).get('name') or root.name)+(' · updates' if scope=='update' else ''),
             'kind':'training' if scope=='update' else 'recording','axis':'update' if scope=='update' else 'episode_step','source':{'path':str(root)},
             'rows':(old or {}).get('rows',0)+len(rows),'metadata':manifest|({'warning':'기록된 learner update 지표입니다. 에피소드 step과 구분합니다.'} if scope=='update' else {}),
             'signals':[{'name':n,'unit':'','scope':scope,'provenance':'measured'} for n in names],
             'episodes':[{'env':e,'episode':ep,'count':count} for (e,ep),count in counts.items()],
             'reward_fields':reward_fields,'reward_semantics':'recorded_contribution',
             'reward_residual_max':max([*(([old['reward_residual_max']]) if old and old.get('reward_residual_max') is not None else []),*residuals],default=None),
             'reward_validated_rows':(old or {}).get('reward_validated_rows',0)+len(residuals),
             'sensor_frames':(old or {}).get('sensor_frames',[])+(frames if scope=='transition' else []),'recording_root':str(root),
             'identity_validation':identity,'execution_identity':manifest.get('execution_identity'),'live':not manifest.get('closed',False),'revision':(old or {}).get('revision',0)+len(rows),
             'imported_chunks':sorted(processed|{c.name for c in chunks})}
        run['signals']=[signal|manifest.get('signal_specs',{}).get(signal['name'],{}) for signal in run['signals']]
        if scope=='transition':
            if manifest.get('robot'):
                from .robot import prepare_robot
                run['robot']=prepare_robot(store,policy_id,root,manifest['robot'],set(names))
            media=[]
            from .core import digest
            for entry in manifest.get('media',[]):
                path=inside(root,entry['path'])
                if path.suffix.lower() not in ['.mp4','.webm']:raise ValueError('지원하지 않는 영상 형식입니다.')
                if entry.get('sha256') and entry['sha256']!=digest(path):raise ValueError('영상 SHA256이 다릅니다.')
                if not any(e['env']==str(entry.get('env','0')) and e['episode']==str(entry.get('episode','0')) for e in run['episodes']):raise ValueError('영상과 기록의 환경·에피소드가 다릅니다.')
                media.append(entry|{'validation':media_checks[entry['path']],'id':uid(run['id'],path,digest(path)),'file':store.register_file(policy_id,path)})
            if media:run['media']=list({m['id']:m for m in run.get('media',[])+media}.values())
        if rows:store.append_run(run,rows)
        else:store.save_run(run)
        existing[scope]=run
    return existing.get('transition') or existing['update']


def import_sensor_asset(store,policy_id,path,metadata):
    store.policy(policy_id);path=path.resolve()
    if path.suffix!='.npz':raise ValueError('독립 센서 자료는 현재 npz elevation map을 지원합니다. 시간 기록은 Recorder를 사용하세요.')
    with np.load(path,allow_pickle=False) as arrays:
        if not {'elevation_m','x','y'}.issubset(arrays.files):raise ValueError('elevation_m/x/y 배열이 필요합니다.')
        info={k:{'shape':list(arrays[k].shape),'dtype':str(arrays[k].dtype)} for k in arrays.files}
    source=store.register_file(policy_id,path)
    run={'id':uid(policy_id,path),'policy_id':policy_id,'name':metadata.get('name') or path.parent.name,
         'kind':'sensor_reference','axis':'static','source':source,'rows':0,'signals':[],'episodes':[],
         'metadata':metadata|{'role':'reference','time_alignment':'not_aligned','arrays':info},
         'sensor_frames':[{'id':'elevation','kind':'elevation','role':'reference','file':source,'step':0,'env':'0','episode':'0'}]}
    store.save_run(run);return run


def sensor_frames(store,run_id,env,episode,step):
    run=store.run(run_id);groups=defaultdict(list)
    for frame in run.get('sensor_frames',[]):
        if str(frame.get('env','0'))==env and str(frame.get('episode','0'))==episode:
            groups[frame.get('id',frame.get('kind','sensor'))].append(frame)
    selected=[]
    for name,frames in groups.items():
        from .frame_clock import frame_at_or_before
        found=frame_at_or_before(frames,step)
        if found is None:continue
        frame=found.copy()
        frame['step_delta']=frame['step']-step
        frame['stale']=abs(frame['step_delta'])>frame.get('tolerance_steps',0)
        selected.append(frame)
    return {'frames':selected,'time_alignment':run.get('metadata',{}).get('time_alignment','recorded_step'),
            'available':bool(run.get('sensor_frames'))}


def build_rrd(store,run_id,env,episode,kind=None,sensor_id=None,view='scene'):
    # Both robot and sensor panes may request the same scene concurrently.
    from .robot import _rrd_lock
    with _rrd_lock:
        return _build_rrd(store,run_id,env,episode,kind,sensor_id,view)


def _build_rrd(store,run_id,env,episode,kind=None,sensor_id=None,view='scene'):
    import rerun as rr
    import rerun.blueprint as rrb
    if view not in ['scene','points']:raise ValueError('지원하지 않는 센서 표시 방식입니다.')
    run=store.run(run_id)
    frames=[f for f in run.get('sensor_frames',[]) if str(f.get('env','0'))==env and str(f.get('episode','0'))==episode and (kind is None or f['kind']==kind) and (sensor_id is None or str(f.get('id',f['kind']))==sensor_id)]
    if not frames:raise ValueError('이 환경·에피소드에는 센서 기록이 없습니다.')
    overlay=view=='scene' and all(f['kind'] in ['pointcloud','elevation'] for f in frames) and bool(run.get('metadata',{}).get('sensor_world_overlay',{}).get('verified')) and bool(run.get('robot'))
    if overlay and any(f.get('frame_id')!='world' or f.get('role') not in ['policy_input','simulation_sensor','recorded_sensor'] for f in frames):raise ValueError('세계 좌표 센서와 같은 실행의 로봇 연결을 확인하세요.')
    signature=uid('sensor-view-v24-finalized',run_id,env,episode,kind,sensor_id,run.get('revision'),len(frames),view,overlay,run.get('robot',{}).get('model_signature'))
    output=store.root/'rrd'/f'{signature}.rrd'
    if output.exists():return output
    rec=rr.RecordingStream('policy-inspector',recording_id=signature)
    temporary=output.with_suffix('.building.rrd')
    rec.save(temporary)
    if not overlay and any(f['kind']=='elevation' for f in frames):rec.log('sensors',rr.ViewCoordinates.RIGHT_HAND_Z_UP,static=True)
    views=[]
    image_sources={str(f.get('id',f['kind'])) for f in frames if f['kind'] in ['image','depth','scan']}
    for source_id in sorted(image_sources):
        source_frames=[f for f in frames if str(f.get('id',f['kind']))==source_id]
        origin='sensors/'+rr.escape_entity_path_part(source_id)
        # A 2D view must live in the pinhole's image plane, not its 3D parent.
        if all(f.get('camera_matrix') is not None for f in source_frames):origin+='/camera'
        views.append(rrb.Spatial2DView(origin=origin,contents=[origin+'/**']))
    if overlay:
        from .scene_logging import log_recorded_scene,recorded_scene_camera
        table=store.table(run_id,env,episode)
        raw=table.to_pydict();log_recorded_scene(rec,run['robot'],raw)
    if any(f['kind'] in ['pointcloud','elevation'] for f in frames):
        views.append(rrb.Spatial3DView(origin='/' if overlay else 'sensors',contents=['sensors/**','robot/**','environment/**'] if overlay else ['sensors/**'],background=[250,251,253],**({'spatial_information':rrb.SpatialInformation(target_frame='world',axes=rr.ViewCoordinates.RIGHT_HAND_Z_UP),'eye_controls':rrb.EyeControls3D(**recorded_scene_camera(run,raw))} if overlay else {})))
    rec.send_blueprint(rrb.Blueprint(rrb.Horizontal(*views),collapse_panels=True))
    for frame in frames:
        if not frame.get('file'):continue
        path=Path(frame['file']['path']);entity=f'sensors/{frame.get("id",frame["kind"])}'
        rec.set_time('step',sequence=int(frame['step']))
        if frame.get('translation') is not None:
            rec.log(entity,rr.Transform3D(translation=frame['translation'],quaternion=frame.get('quaternion_xyzw')))
        if frame.get('camera_matrix') is not None:
            rec.log(entity+'/camera',rr.Pinhole(image_from_camera=frame['camera_matrix'],resolution=frame.get('resolution')))
        if frame['kind']=='elevation':
            with np.load(path,allow_pickle=False) as values:
                if overlay:
                    from .scene_logging import aligned_height_points
                    points=aligned_height_points(values)
                    rec.log(entity+'/points',rr.Points3D(points,colors=[26,157,165],radii=.007),rr.CoordinateFrame('world'))
                else:
                    xx,yy=np.meshgrid(values['x'],values['y'],indexing='ij');zz=values['elevation_m'];valid=np.isfinite(zz)
                    rec.log(entity+'/points',rr.Points3D(np.stack([xx[valid],yy[valid],zz[valid]],axis=-1),colors=[72,126,184],radii=.006))
                # Invalid cells remain absent, never zero-filled.
        elif frame['kind'] in ['image','depth']:
            if path.suffix=='.npy':arr=np.load(path,allow_pickle=False)
            else:
                from PIL import Image
                arr=np.asarray(Image.open(path))
            image_path=entity+('/camera/image' if frame.get('camera_matrix') is not None else '/image')
            from .sensor_quality import depth_units_per_meter
            meter=depth_units_per_meter(frame) if frame['kind']=='depth' else None
            rec.log(image_path,rr.DepthImage(arr,meter=meter) if meter is not None else rr.Image(arr))
        elif frame['kind']=='pointcloud':
            if path.suffix.lower() in ['.png','.jpg','.jpeg']:
                import imageio.v2 as imageio
                arr=imageio.imread(path)
            else:arr=np.load(path,allow_pickle=False)
            if arr.ndim!=2 or arr.shape[1]<3:raise ValueError('pointcloud는 [N,3+] 배열이어야 합니다.')
            rec.log(entity+'/points',rr.Points3D(arr[:,:3],radii=.008,colors=[48,139,170]),*([rr.CoordinateFrame('world')] if overlay else []))
        elif frame['kind']=='scan':
            ranges=np.load(path,allow_pickle=False).reshape(-1);angles=float(frame.get('angle_min',0))+np.arange(len(ranges))*float(frame['angle_increment'])
            valid=np.isfinite(ranges)&(ranges>=frame.get('range_min',0))&(ranges<=frame.get('range_max',np.inf))
            rec.log(entity+'/scan',rr.Points2D(np.stack([np.cos(angles[valid])*ranges[valid],np.sin(angles[valid])*ranges[valid]],axis=-1)))
    rec.flush()
    rec.disconnect()
    from backend.rerun_compat import RrdReader
    RrdReader(temporary).store()  # Never expose an in-progress HTTP asset.
    temporary.replace(output)
    return output
