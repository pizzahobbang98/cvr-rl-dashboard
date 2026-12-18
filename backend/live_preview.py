"""Saved data producers for the real live rendering path. No ROS or control imports."""
from copy import deepcopy
from pathlib import Path
import json,threading,time
import numpy as np
from collector.live_pose import matrix,multiply

CAPTURE = 'go2-v54-v19'


def catalog(store, policy_id):
    store.policy(policy_id)
    out=[]
    for run in store.runs(policy_id):
        robot=run.get('robot') or {};pose=robot.get('base_pose') or {}
        if not robot.get('joints') or len(pose.get('position',[]))!=3 or len(pose.get('quaternion_xyzw',[]))!=4 or run['rows']>20000:
            continue
        episode=next((e for e in run.get('episodes',[]) if e.get('rows',2)>1),None)
        if episode is None:continue
        sim=any(s.get('provenance')=='recorded_sim_state' for s in run['signals'])
        out.append({'id':'run:'+run['id'],'label':run['name'],'kind':'simulation' if sim else 'recorded_run',
                    'run_id':run['id'],'note':'같은 실행의 자세·신호·점군 · 저장된 시각 간격으로 반복 재생' if run.get('sensor_frames') else '저장된 자세·신호 반복 재생 · 점군 없음'})
    path=store.root/'live-captures'/CAPTURE
    if (path/'source.json').is_file() and (path/'signals.json').is_file():
        config=json.loads((path/'source.json').read_text())
        if config['policy_id']==policy_id:
            out.append({'id':'capture:'+CAPTURE,'label':'실물 수신 기록 · 약30초','kind':'physical_capture',
                        'run_id':config['reference_run_id'],'note':'실제 관절·Point-LIO 기록 · 점군은 마지막1장만 보존됨'})
    return out


def sensor_coordinates(world_points,pose,mount_translation,mount_quaternion):
    """p_world → p_base → p_sensor, row-vector convention."""
    body=(np.asarray(world_points,dtype=float)-pose['position']) @ matrix(pose['quaternion_xyzw'])
    return ((body-mount_translation) @ matrix(mount_quaternion)).astype('<f4')


def corrected_capture_row(source,old_config,new_config):
    row={key:deepcopy(source[key]) for key in ['stream','source_time','clock_id','joints','signals','base_pose','transforms'] if key in source}
    if row.get('base_pose'):
        old=old_config['odom_to_base_quaternion_xyzw']
        world_imu=multiply(row['base_pose']['quaternion_xyzw'],[-old[0],-old[1],-old[2],old[3]])
        position=np.array([row['signals']['odom/source_position_'+a] for a in 'xyz'])+matrix(world_imu)@np.array(new_config['odom_to_base_translation'])
        row['base_pose']={'position':position.tolist(),'quaternion_xyzw':multiply(world_imu,new_config['odom_to_base_quaternion_xyzw']).tolist(),'frame_id':new_config['world_frame']}
        row['signals'].update({'base/'+a:float(v) for a,v in zip('xyz',position)})
    return row


class PreviewData:
    def __init__(self,store,entry,base_config):
        from .live import LiveConfig
        self.entry=entry;self.events=[];self.held_points=None;self.specs={}
        run=store.run(entry['run_id']);robot=run['robot']
        config=LiveConfig.model_validate({**base_config,'policy_id':run['policy_id'],'reference_run_id':run['id'],
            'label':'미리보기 · '+entry['label'],'source_type':'recorded_transport_test','mapping_confirmed':True,
            'motor_order':[j['name'] for j in robot['joints']],'history_seconds':30,'state_hz':50,'pose_hz':25,'sensor_hz':10}).model_dump()
        if entry['kind']=='physical_capture':
            path=store.root/'live-captures'/CAPTURE;old=json.loads((path/'source.json').read_text())
            frames=json.loads((path/'signals.json').read_text())['snapshot']['frames'];origin=frames[0]['time']
            self.events=[(f['time']-origin,'state',corrected_capture_row(f,old,config)) for f in frames]
            from backend.rerun_compat import RrdReader
            for chunk in RrdReader(path/'bootstrap-3.rrd').stream().to_chunks():
                if chunk.entity_path.lstrip('/')=='sensors/points':
                    batch=chunk.to_record_batch();self.held_points=np.asarray(batch['Points3D:positions'].to_pylist()[-1],dtype='<f4').tobytes()
            config['reference_floor']=True
            self.duration=self.events[-1][0]
            metadata={'position_label':'몸통 위치 · Point-LIO','torque_label':'추정 토크','sensor_note':'마지막 점군1장을 고정 표시 · 연속 센서 재생 아님',
                      'reference_surface':'first_received_pose','state_hz':len(frames)/self.duration,'sensor_hz':None,'held_points_only':True}
        else:
            config.update(world_frame='world',pose_source='odometry',reference_floor=False)
            config['topics']={'joint_states':'/preview/joints','odom':'/preview/pose','points':'/preview/points' if run.get('sensor_frames') else ''}
            if not config.get('points_transform_confirmed'):
                config.update(points_transform_confirmed=bool(run.get('sensor_frames')),points_frame='preview_body_sensor',points_to_base_translation=[0.,0.,0.],points_to_base_quaternion_xyzw=[0.,0.,0.,1.])
            episode=run['episodes'][0];raw=store.table(run['id'],str(episode['env']),str(episode['episode'])).to_pydict()
            times=np.asarray(raw['_time'],dtype=float)
            if len(times)<2 or not np.isfinite(times).all() or np.any(np.diff(times)<=0):raise ValueError('미리보기에는 단조 증가하는 시각 표본이 필요합니다.')
            self.duration=float(times[-1]-times[0]);poses=[]
            names=[s['name'] for s in run['signals'] if s['name'].startswith(('base/','joint/','drive/','imu/','gravity/','command/','contact/','foot_force','action/'))][:200]
            aliases={'gravity/'+a:'imu/gravity_'+a for a in 'xyz'}|{'imu/a'+a:'imu/acc/'+a for a in 'xyz'}
            for spec in run['signals']:
                if spec['name'] in names:self.specs[aliases.get(spec['name'],spec['name'])]={**spec,'name':aliases.get(spec['name'],spec['name'])}
            for i,t in enumerate(times):
                pose={group:[raw[n][i] for n in fields] for group,fields in robot['base_pose'].items() if group in ['position','quaternion_xyzw']};pose['frame_id']='world';poses.append(pose)
                signals={aliases.get(n,n):raw[n][i] for n in names}
                joints={j['name']:raw[j['fields']['position']][i] for j in robot['joints']}
                for j in robot['joints']:
                    for quantity,field in j['fields'].items():signals[f'joint/{j["name"]}/{quantity}']=raw[field][i]
                self.events.append((float(t-times[0]),'state',{'stream':'saved_state','source_time':float(t),'clock_id':'recorded_simulation_time' if entry['kind']=='simulation' else 'recorded_run_time','joints':joints,'signals':signals,'base_pose':pose}))
            lookup={int(step):i for i,step in enumerate(raw['_step'])};point_count=0
            for frame in run.get('sensor_frames',[]):
                if frame.get('kind')!='pointcloud' or str(frame.get('env','0'))!=str(episode['env']) or str(frame.get('episode','0'))!=str(episode['episode']):continue
                if frame.get('frame_id')!='world':continue
                i=lookup.get(frame['step'])
                if i is None or abs(frame.get('time_s',times[i])-times[i])>1e-5:continue
                points=np.load(frame['file']['path'],allow_pickle=False)
                if points.ndim!=2 or points.shape[1]!=3 or len(points)>200000 or not np.isfinite(points).all():raise ValueError('저장 점군 형식·크기를 확인하세요.')
                local=sensor_coordinates(points,poses[i],np.array(config['points_to_base_translation']),config['points_to_base_quaternion_xyzw'])
                self.events.append((float(times[i]-times[0]),'points',local.tobytes()));point_count+=1
            self.events.sort(key=lambda e:(e[0],e[1]!='state'))
            metadata={'position_label':'몸통 위치 · 시뮬레이션' if entry['kind']=='simulation' else '몸통 위치 · 저장 기록','torque_label':'시뮬 토크' if entry['kind']=='simulation' else '기록 토크',
                      'sensor_note':'같은 실행의 표시용 raycast · 실제 LiDAR 아님' if entry['kind']=='simulation' else '같은 기록의 점군',
                      'reference_surface':'simulation_scene' if robot.get('scene_boxes') else 'none','scene_boxes':robot.get('scene_boxes',[]),
                      'state_hz':(len(times)-1)/self.duration,'sensor_hz':(point_count-1)/self.duration if point_count else None}
        if not 0<self.duration<=600:raise ValueError('미리보기 기록 길이는0~600초 이내여야 합니다.')
        config['preview']={**entry,**metadata,'duration_s':self.duration,'position_s':0.,'loop':1,'skipped_events':0,'state':'playing','no_robot_connection':True}
        self.config=config


class PreviewProducer:
    def __init__(self,session,data):
        self.session=session;self.data=data;self.stop=threading.Event()
        self.thread=threading.Thread(target=self.work,name='cvr-preview-'+session.id,daemon=True)
        session.preview=dict(data.config['preview'])
        for name,spec in data.specs.items():session.known_specs[name]={**session.known_specs.get(name,{}),**spec}

    def start(self):self.thread.start()

    def work(self):
        sequence=0;loop=0
        try:
            # The viewer opens the WebSocket only after its 3D channel is ready.
            # Starting before this would skip the beginning during WASM/model loading.
            while not self.session.viewer_count:
                if self.stop.wait(.05) or not self.session.active:return
                if time.monotonic()-self.session.last_viewer_seen>120:self.session.close();return
            if self.data.held_points:self.session.sensor('points',self.data.held_points,self.data.config['points_frame'],None,'saved_single_scan')
            while not self.stop.is_set() and self.session.active:
                started=time.monotonic();loop+=1
                for position,kind,payload in self.data.events:
                    if self.stop.wait(max(0.,started+position-time.monotonic())) or not self.session.active:return
                    if not self.session.viewer_count and time.monotonic()-self.session.last_viewer_seen>120:
                        self.session.close();return
                    if time.monotonic()-started-position>.25:
                        self.session.preview['skipped_events']+=1;continue
                    if kind=='state':
                        self.session.ingest({**payload,'sequence':sequence,'producer_id':'saved-preview'});sequence+=1
                    else:self.session.sensor('points',payload,self.data.config['points_frame'],position,'recorded_simulation_time' if self.data.entry['kind']=='simulation' else 'recorded_run_time')
                    self.session.preview.update(position_s=position,loop=loop)
                if self.stop.wait(.02):return
        except Exception as exc:
            self.session.last_error='저장 자료 재생: '+str(exc);self.session.preview['state']='error'

    def close(self):
        self.stop.set()
        if self.thread.is_alive() and self.thread is not threading.current_thread():self.thread.join(timeout=3)
