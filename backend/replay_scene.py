"""One recorded scene, with small display-only view patches and one step clock."""
from collections import defaultdict
from pathlib import Path
import zipfile
import numpy as np
from .core import uid,digest

VIEWS = {'robot':'로봇 자세','points':'점군','coordinates':'센서 좌표','combined':'로봇 + 센서'}


def spatial_groups(run, env, episode):
    groups = defaultdict(list)
    for frame in run.get('sensor_frames', []):
        if (str(frame.get('env','0')),str(frame.get('episode','0'))) != (str(env),str(episode)):
            continue
        if frame.get('kind') not in ('pointcloud','elevation') or not frame.get('file'):
            continue
        groups[(frame['kind'],str(frame.get('id',frame['kind'])))].append(frame)
    return groups


def scene_info(run, env, episode):
    sensors = []
    verified = bool(run.get('metadata',{}).get('sensor_world_overlay',{}).get('verified'))
    aligned = run.get('metadata',{}).get('time_alignment') != 'not_aligned'
    pose = (run.get('robot') or {}).get('base_pose',{})
    world_pose = len(pose.get('position',[])) == 3 and len(pose.get('quaternion_xyzw',[])) == 4
    for (kind,name),frames in spatial_groups(run,env,episode).items():
        frames = sorted(frames,key=lambda f:f['step'])
        overlay = verified and aligned and world_pose and all(f.get('frame_id')=='world' and f.get('role') in ('policy_input','simulation_sensor','recorded_sensor') for f in frames)
        native_world = kind=='pointcloud' and all(f.get('frame_id')=='world' for f in frames)
        reference = not aligned or any(f.get('role')=='reference' for f in frames)
        label=('높이 입력 격자' if all(f.get('role')=='policy_input' for f in frames) else '높이 격자') if kind=='elevation' else ('시뮬 점군' if all(f.get('role')=='simulation_sensor' for f in frames) else '기록된 점군')
        sensors.append({'key':uid(kind,name),'id':name,'kind':kind,'label':label,
                        'frames':len(frames),'combined':overlay,'reference':reference,
                        'combined_reason':'' if overlay else '같은 실행의 세계 좌표·몸통 자세 정합이 확인되지 않았습니다.',
                        'native_frame':'world' if native_world else 'native_'+uid(kind,name),
                        'native_label':'세계 좌표 원본' if native_world else '원본 상대 높이 격자' if kind=='elevation' else '원본 센서 좌표',
                        'samples':[{'step':int(f['step']),'time_s':f.get('time_s'),'tolerance_steps':f.get('tolerance_steps',0)} for f in frames]})
    return {'sensors':sensors,'world_pose':world_pose,'coordinates_note':'세계·몸통 축 · 센서 장착 변환 미기록' if world_pose else '모델 기준·몸통 축 · 세계 위치·자세 미수집',
            'views':{'robot':True,'points':bool(sensors),'coordinates':True,'combined':any(s['combined'] for s in sensors)},
            'points_reason':'' if sensors else '이 환경·에피소드에는 점군·높이 격자 기록이 없습니다.'}


def selected_sensor(info, sensor=None):
    if sensor:
        entry=next((s for s in info['sensors'] if s['key']==sensor),None)
        if entry is None:raise ValueError('이 환경·에피소드에 없는 센서입니다.')
        return entry
    return next(iter(info['sensors']),None)


def scene_blueprint(run, raw, mode='robot', follow=True, step=None, sensor=None):
    import rerun as rr
    from .rerun_compat import spatial_view
    import rerun.blueprint as rrb
    if mode not in VIEWS:raise ValueError('지원하지 않는 3D 보기입니다.')
    env=str(raw['_env'][0]);episode=str(raw['_episode'][0])
    info=scene_info(run,env,episode);entry=selected_sensor(info,sensor)
    if mode=='points' and not entry:raise ValueError(info['points_reason'])
    if mode=='combined' and (not entry or not entry['combined']):raise ValueError(entry['combined_reason'] if entry else info['points_reason'])
    from .scene_logging import recorded_scene_camera
    target='world';contents=['robot/**','environment/**'];camera=recorded_scene_camera(run,raw)
    if mode=='points':
        target=entry['native_frame'];contents=[f'replay_sensors/{entry["key"]}/raw/**']
        center=np.zeros(3)
        if target=='world':
            pose=run['robot'].get('base_pose',{}).get('position',[])
            if len(pose)==3:
                idx=next((i for i in range(len(raw['_step'])) if all(raw[n][i] is not None and np.isfinite(raw[n][i]) for n in pose)),None)
                if idx is not None:center=np.array([raw[n][idx] for n in pose])
        offset=np.array([5.,-6.,4.]) if entry['kind']=='pointcloud' else np.array([1.3,-1.5,1.2])
        camera={'position':(center+offset).tolist(),'look_target':center.tolist(),'eye_up':[0,0,1]}
    else:
        if mode=='coordinates':contents+=['coordinates/**']
        if mode=='combined':contents+=[f'replay_sensors/{entry["key"]}/world/**']
        if follow:
            target='replay_view_origin';camera={'position':[1.05,-1.25,.8],'look_target':[0,0,0],'eye_up':[0,0,1]}
        elif step is not None:
            pose=run['robot'].get('base_pose',{}).get('position',[])
            idx=max(0,int(np.searchsorted(raw['_step'],step,side='right'))-1)
            if len(pose)==3 and all(raw[n][idx] is not None and np.isfinite(raw[n][idx]) for n in pose):
                center=np.array([raw[n][idx] for n in pose])+[0,0,-.08]
                camera={'position':(center+[1.05,-1.25,.8]).tolist(),'look_target':center.tolist(),'eye_up':[0,0,1]}
    return rrb.Blueprint(spatial_view(rrb.Spatial3DView,name=VIEWS[mode],origin='/',contents=contents,line_grid=False,
        spatial_information=rrb.SpatialInformation(target_frame=target,axes=rr.ViewCoordinates.RIGHT_HAND_Z_UP),background=[239,245,250],eye_controls=rrb.EyeControls3D(**camera)),collapse_panels=True)


def log_scene_extras(rec, run, raw):
    import rerun as rr
    from .scene_logging import aligned_height_points
    robot=run['robot'];pose=robot.get('base_pose',{}).get('position',[])
    rec.log('coordinates/world',rr.Arrows3D(origins=[[0,0,0]]*3,vectors=(np.eye(3)*.45).tolist(),colors=[[218,83,76],[65,151,102],[64,117,204]],labels=['X','Y','Z'],show_labels=True),rr.CoordinateFrame('world'),static=True)
    rec.log('coordinates/body',rr.Arrows3D(origins=[[0,0,0]]*3,vectors=(np.eye(3)*.3).tolist(),colors=[[218,83,76],[65,151,102],[64,117,204]],labels=['X','Y','Z'],show_labels=True),rr.CoordinateFrame('robot/'+robot['root_link']),static=True)
    if len(pose)==3:
        positions=np.array([[raw[n][i] for n in pose] for i in range(len(raw['_step']))],dtype=float)
        mask=np.isfinite(positions).all(1)
        rec.send_columns('tf/replay_view_origin',indexes=[rr.TimeColumn('step',sequence=np.array(raw['_step'])[mask])],columns=rr.Transform3D.columns(translation=positions[mask]+[0,0,-.08],parent_frame=['world']*int(mask.sum()),child_frame=['replay_view_origin']*int(mask.sum())))
    else:
        rec.log('tf/replay_view_origin',rr.Transform3D(translation=[0,0,.15],parent_frame='world',child_frame='replay_view_origin'),static=True)
    info=scene_info(run,str(raw['_env'][0]),str(raw['_episode'][0]))
    groups=spatial_groups(run,str(raw['_env'][0]),str(raw['_episode'][0]))
    errors=[];loaded={}
    for entry in info['sensors']:
        frames=groups[(entry['kind'],entry['id'])]
        loaded[entry['key']]=0
        for frame in sorted(frames,key=lambda f:f['step']):
            rec.set_time('step',sequence=int(frame['step']))
            root=f'replay_sensors/{entry["key"]}'
            try:
                path=Path(frame['file']['path']);world=None
                if frame['file'].get('sha256') and digest(path)!=frame['file']['sha256']:raise ValueError('등록한 원본과 센서 파일 해시가 다릅니다.')
                if entry['kind']=='elevation':
                    with np.load(path,allow_pickle=False) as a:
                        xx,yy=np.meshgrid(a['x'],a['y'],indexing='ij');zz=a['elevation_m']
                        if xx.shape!=zz.shape:raise ValueError('원본 높이 격자 형상이 다릅니다.')
                        mask=np.isfinite(zz)&np.isfinite(xx)&np.isfinite(yy)
                        native=np.stack([xx[mask],yy[mask],zz[mask]],axis=-1)
                        if entry['combined']:world=aligned_height_points(a)
                else:
                    native=np.load(path,allow_pickle=False)
                    if native.ndim!=2 or native.shape[1]<3:raise ValueError('점군은 [N,3+] 배열이어야 합니다.')
                    native=native[:,:3];native=native[np.isfinite(native).all(1)]
                    if entry['combined']:world=native
            except (OSError,ValueError,KeyError,EOFError,zipfile.BadZipFile) as exc:
                # A bad sensor frame must never prevent viewing valid robot states,
                # nor leave an earlier scan visible as if it were the failed frame.
                rec.log(root,rr.Clear(recursive=True))
                errors.append({'sensor':entry['key'],'step':int(frame['step']),'reason':str(exc)[:300]})
                continue
            rec.log(root+'/raw/points',rr.Points3D(native,radii=.008,colors=[48,139,170]),rr.CoordinateFrame(entry['native_frame']))
            if world is not None:rec.log(root+'/world/points',rr.Points3D(world,radii=.007,colors=[26,157,165]),rr.CoordinateFrame('world'))
            loaded[entry['key']]+=1
    return {'sensor_errors':errors,'sensor_loaded':loaded}


def view_patch(store, run_id, env, episode, mode='robot', follow=True, step=None, sensor=None):
    import rerun as rr
    from backend.rerun_compat import RrdReader
    from .robot import build_robot_rrd
    run=store.run(run_id);raw=store.table(run_id,env,episode,fields=list((run.get('robot') or {}).get('base_pose',{}).get('position',[]))).to_pydict()
    if not raw.get('_step'):raise ValueError('선택한 환경·에피소드에 자세 기록이 없습니다.')
    blueprint=scene_blueprint(run,raw,mode,follow,step,sensor)
    entry=RrdReader(build_robot_rrd(store,run_id,env,episode)).recordings()[0]
    rec=rr.RecordingStream(entry.application_id,recording_id=entry.recording_id,send_properties=False);memory=rec.memory_recording()
    rec.send_blueprint(blueprint)
    return memory.drain_as_bytes()
