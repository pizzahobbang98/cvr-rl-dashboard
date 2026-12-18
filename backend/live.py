"""Read-only telemetry boundary and bounded Rerun transport, separate from replay."""
from pathlib import Path
from collections import deque,defaultdict
import asyncio,json,math,threading,time,uuid
import numpy as np
from fastapi import HTTPException,Request,WebSocket,WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel,Field
from .core import clean

class LiveConfig(BaseModel):
    policy_id:str
    reference_run_id:str
    label:str=Field(default='Go2 실물',min_length=1,max_length=100)
    source_type:str='real_robot'
    world_frame:str=Field(default='odom',min_length=1,max_length=100)
    pose_source:str='imu_relative'
    odom_child_frame:str=''
    odom_to_base_translation:list[float]|None=None
    odom_to_base_quaternion_xyzw:list[float]|None=None
    overlay_points:bool=False
    points_frame:str=''
    points_to_base_translation:list[float]|None=None
    points_to_base_quaternion_xyzw:list[float]|None=None
    points_transform_confirmed:bool=False
    points_transform_note:str=Field(default='',max_length=500)
    reference_floor:bool=False
    topics:dict=Field(default_factory=lambda:{'lowstate':'/lowstate','joint_states':'','imu':'','odom':'','image':'','points':'','tf':''})
    motor_order:list[str]=Field(default_factory=lambda:[f'{leg}_{part}_joint' for leg in ['FR','FL','RR','RL'] for part in ['hip','thigh','calf']])
    mapping_confirmed:bool=False
    history_seconds:float=Field(default=30,ge=1,le=300)
    max_samples:int=Field(default=6000,ge=100,le=30000)
    pose_hz:float=Field(default=25,ge=1,le=60)
    sensor_hz:float=Field(default=10,ge=1,le=30)
    state_hz:float=Field(default=50,ge=1,le=500)

class LiveSample(BaseModel):
    stream:str=Field(default='state',max_length=80)
    source_time:float|None=None
    clock_id:str=Field(default='unspecified',max_length=100)
    sequence:int|None=None
    producer_id:str=Field(default='',max_length=80)
    joints:dict[str,float]=Field(default_factory=dict)
    signals:dict[str,float|None]=Field(default_factory=dict)
    base_pose:dict|None=None
    transforms:list[dict]=Field(default_factory=list,max_length=200)
    adapter_dropped:int=Field(default=0,ge=0)

class LiveSelection(BaseModel):
    joint:str|None=None
    previous_joint:str|None=None


def specs_for(run):
    from .semantics import joint_label
    out=[]
    for joint in run['robot']['joints']:
        for q,unit,label,provenance in [('position','rad','관절 각도','measured'),('velocity','rad/s','관절 속도','measured'),('torque','N·m','추정 토크','estimated'),('target','rad','적용 목표','command'),('error','rad','목표 − 관절 각도','derived')]:
            out.append({'name':f'joint/{joint["name"]}/{q}','display_name':f'{joint_label(joint["name"])} · {label}','joint':joint['name'],'quantity':q,'unit':unit,'provenance':provenance,'category':'관절'})
    for axis in 'xyz':
        for prefix,label,unit in [('base/','몸체 위치','m'),('base/v','세계 기준 속도','m/s'),('base/w','IMU 각속도','rad/s')]:
            out.append({'name':prefix+axis,'display_name':label+' '+axis.upper(),'unit':unit,'frame_id':'world' if prefix!='base/w' else 'imu','category':'몸체','provenance':'estimated' if prefix!='base/w' else 'measured'})
    for axis in 'xyz':
        out.append({'name':'imu/acc/'+axis,'display_name':'IMU 가속도 '+axis.upper(),'unit':'m/s²','frame_id':'imu','category':'몸체','provenance':'measured'})
        out.append({'name':'odom/body_v'+axis,'display_name':'몸체 기준 속도 '+axis.upper(),'unit':'m/s','frame_id':'odom_child','category':'몸체','provenance':'estimated'})
        out.append({'name':'odom/source_v'+axis,'display_name':'LiDAR IMU 기준 속도 '+axis.upper(),'unit':'m/s','frame_id':'odom_child','category':'위치 추정 원본','provenance':'estimated'})
        out.append({'name':'odom/source_position_'+axis,'display_name':'LiDAR IMU 위치 '+axis.upper(),'unit':'m','frame_id':'world','category':'위치 추정 원본','provenance':'estimated'})
        for prefix,label in [('imu','몸통 IMU'),('odom','위치 추정')]:
            out.append({'name':prefix+'/gravity_'+axis,'display_name':label+' · 중력 방향 '+axis.upper(),'unit':'','category':'자세','provenance':'derived'})
    out.extend([{'name':'pose/gravity_disagreement_deg','display_name':'IMU ↔ 위치 추정 기울기 차이','unit':'°','category':'자세','provenance':'derived'}, {'name':'pose/position_age_s','display_name':'표시 자세의 위치 표본 나이','unit':'s','category':'통신','provenance':'derived'}])
    for prefix,label in [('imu','몸통 IMU'),('odom','위치 추정')]:
        for a in 'xyzw':out.append({'name':prefix+'/body_q'+a,'display_name':label+' quaternion '+a,'unit':'','category':'자세 원본','provenance':'provided'})
    for index in range(4):out.append({'name':f'foot_force_raw/{index}','display_name':f'발 힘 원본 채널 {index+1}','unit':'','category':'접촉','provenance':'raw_uncalibrated'})
    out.extend([{'name':'power_v','display_name':'전원 전압','unit':'V','category':'장치','provenance':'provided'},{'name':'power_a','display_name':'전원 전류','unit':'A','category':'장치','provenance':'provided'}])
    return out

class LiveSession:
    def __init__(self,store,config):
        import rerun as rr
        import rerun.blueprint as rrb
        from rerun.urdf import UrdfTree
        self.store=store;self.config=config;self.run=store.run(config['reference_run_id']);self.robot=self.run['robot'];self.id=config['id']
        self.lock=threading.RLock();self.started=time.monotonic();self.started_at=time.time();self.last_received=None;self.active=True;self.tick=0
        self.viewer_count=0;self.last_viewer_seen=time.monotonic();self.preview=config.get('preview')
        self.samples=deque();self.sample_sizes=deque();self.sample_bytes=0;self.packets=deque();self.packet_bytes=0;self.packet_sequence=0;self.packet_limit=48*1024**2
        self.capture=None;self.pose_history=deque();self.pose_history_bytes=0;self.sensor_history=deque();self.sensor_history_bytes=0
        self.joint_received={};self.sources={};self.stream_times=defaultdict(lambda:deque(maxlen=128));self.last_error='';self.latest_pose=None;self.latest_blueprint=None;self.camera_anchored=False;self.latest_sensors={};self.last_pose_publish=0;self.last_sensor_publish={};self.latest_joints={};self.latest_base=None;self.pose_dirty=False;self.stop_event=threading.Event();self.latest_transforms={};self.known_specs={s['name']:s for s in specs_for(self.run)}
        self.counts={'accepted':0,'rejected':0,'buffer_evicted':0,'packet_evicted':0,'display_skipped':0,'sensor_frames':0,'adapter_dropped':0}
        self.recording_id='live-'+uuid.uuid4().hex;self.application_id='CVR Lab-RL DashBoard live'
        self.rec=rr.RecordingStream(self.application_id,recording_id=self.recording_id);self.binary=self.rec.binary_stream()
        from .display_assets import display_urdf
        display_path,self.display_assets=display_urdf(self.robot['urdf'],self.robot['model_signature'],str(store.root))
        self.tree=UrdfTree.from_file_path(display_path,entity_path_prefix='robot',frame_prefix='robot/',static_transform_entity_path='robot/static_transforms')
        self.rec.log('/',rr.ViewCoordinates.RIGHT_HAND_Z_UP,rr.CoordinateFrame(config['world_frame']),static=True)
        self.tree.log_urdf_to_recording(self.rec)
        self.rec.log('robot/base_pose',rr.Transform3D(parent_frame=config['world_frame'],child_frame='robot/'+self.robot['root_link']),static=True)
        self.rec.log('tf/view_origin',rr.Transform3D(parent_frame=config['world_frame'],child_frame='cvr_view_origin'),static=True)
        from .live_scene import log_frames
        self.view_mode='robot';self.view_follow=True;self.floor_z=None;self.last_base_received=None;self.display_tick=0
        log_frames(self.rec,config,self.robot['root_link'])
        if self.preview and self.preview.get('scene_boxes'):
            for i,box in enumerate(self.preview['scene_boxes']):
                self.rec.log(f'reference/environment/{i}',rr.Boxes3D(centers=[box['center']],half_sizes=[box['half_size']],colors=[216,227,236]),rr.CoordinateFrame(config['world_frame']),static=True)
        self.rec.send_blueprint(self.make_blueprint());self.rec.flush();self.initial=self.binary.read()
        from xml.etree import ElementTree
        self.links={v.get('name') for v in ElementTree.parse(self.robot['urdf']).findall('link')}
        self.parts=__import__('backend.robot',fromlist=['selection_parts']).selection_parts(self.run)
        self.worker=threading.Thread(target=self._publish_loop,name='cvr-live-'+self.id,daemon=True);self.worker.start()

    def make_blueprint(self,center=None,mode='robot',follow=True):
        import rerun as rr
        from .rerun_compat import spatial_view
        import rerun.blueprint as rrb
        config=self.config;center=np.array(center if center is not None else [0,0,.15],dtype=float)
        from .live_scene import VIEWS
        if mode not in VIEWS:raise ValueError('지원하지 않는 3D 보기입니다.')
        if mode=='camera':
            if not config['topics'].get('image'):raise ValueError('카메라 토픽이 없습니다.')
            return rrb.Blueprint(spatial_view(rrb.Spatial2DView,name='카메라',origin='sensors/camera'),collapse_panels=True)
        if mode=='points':
            target=self.sources.get('points',{}).get('frame_id') or config.get('points_frame') or 'lidar'
            center=np.zeros(3);contents=['sensors/raw_points/**'];offset=np.array([5.,-6.,4.])
        else:
            if mode=='combined' and not config.get('points_transform_confirmed'):raise ValueError('로봇+센서 보기에는 확인된 점군 장착 변환이 필요합니다.')
            if mode=='combined' and self.preview and self.preview.get('held_points_only'):raise ValueError('이 실물 기록은 같은 시각의 연속 점군이 없어 개별 점군 보기만 지원합니다.')
            target=config['world_frame'];offset=np.array([1.05,-1.25,.8])
            contents=['robot/**','reference/**']
            if mode=='coordinates':contents+=['coordinates/**']
            if mode=='combined':contents+=['sensors/points/**','coordinates/lidar/**']
            if follow:target='cvr_view_origin';center=np.zeros(3)
        main=spatial_view(rrb.Spatial3DView,name=VIEWS[mode],origin='/',contents=contents,line_grid=False,spatial_information=rrb.SpatialInformation(target_frame=target,axes=rr.ViewCoordinates.RIGHT_HAND_Z_UP),background=[239,245,250],eye_controls=rrb.EyeControls3D(position=(center+offset).tolist(),look_target=center.tolist(),eye_up=[0,0,1]))
        return rrb.Blueprint(main,collapse_panels=True)

    def fit_view(self,step=None,mode=None,follow=None):
        import rerun as rr
        with self.lock:
            pose=self.latest_base
            if step is not None:pose=next((f['base_pose'] for f in reversed(self.samples) if f['step']<=step and f.get('base_pose')),None)
            center=(np.array(pose.get('position',[0,0,.15]))+[0,0,-.08]).tolist() if pose else [0,0,.15]
            selected_mode=mode or self.view_mode
            selected_follow=self.view_follow if follow is None else follow
            blueprint=self.make_blueprint(center,selected_mode,selected_follow);self.view_mode=selected_mode;self.view_follow=selected_follow
            rec=rr.RecordingStream(self.application_id,recording_id=self.recording_id,send_properties=False);memory=rec.memory_recording();rec.send_blueprint(blueprint)
            return memory.drain_as_bytes()

    def _packet(self,blob,kind):
        if not blob:return
        self.packet_sequence+=1;self.packets.append((self.packet_sequence,blob));self.packet_bytes+=len(blob)
        while self.packets and (self.packet_bytes>self.packet_limit or len(self.packets)>128):
            _,old=self.packets.popleft();self.packet_bytes-=len(old);self.counts['packet_evicted']+=1
        if kind=='pose':
            self.latest_pose=blob;self.pose_history.append((self.tick,time.monotonic(),blob));self.pose_history_bytes+=len(blob)
            while self.pose_history and (time.monotonic()-self.pose_history[0][1]>self.config['history_seconds'] or self.pose_history_bytes>16*1024**2):self.pose_history_bytes-=len(self.pose_history.popleft()[2])
        elif kind=='blueprint':self.latest_blueprint=blob
        else:
            self.latest_sensors[kind]=blob
            self.sensor_history.append((self.tick,kind,blob));self.sensor_history_bytes+=len(blob)
            while self.sensor_history and (self.sensor_history_bytes>16*1024**2 or len(self.sensor_history)>256):self.sensor_history_bytes-=len(self.sensor_history.popleft()[2])

    def frozen_scene(self,step):
        """Pin the actual published transforms, never an inferred default pose."""
        with self.lock:
            entry=next((item for item in reversed(self.pose_history) if item[0]<=step),None)
            if entry is None:raise ValueError('이 시점의 자세가 보존 범위를 벗어났습니다. 최신 따라가기로 복귀하세요.')
            sensors={}
            for at,kind,blob in self.sensor_history:
                if at<=step:sensors[kind]=blob
            return [entry[2],*sensors.values()]

    def _drain(self,kind):
        self.rec.flush();self._packet(self.binary.read(),kind)

    def freshness(self):
        now=time.monotonic()
        def item(stamp,configured=True):
            age=None if stamp is None else max(0.,now-stamp)
            return {'age_s':age,'state':'not_configured' if not configured else 'missing' if age is None else 'fresh' if age<=1 else 'stale'}
        result={'joints':item(min(self.joint_received.values(),default=None)),'pose':item(self.last_base_received)}
        result['joints']['fresh_count']=sum(now-v<=1 for v in self.joint_received.values())
        for kind,topic in [('points','points'),('image','image')]:result[kind]=item(self.sources.get(kind,{}).get('received_mono'),bool(self.config['topics'].get(topic)))
        return result

    def status(self):
        with self.lock:
            age=None if self.last_received is None else time.monotonic()-self.last_received
            state='stopped' if not self.active else 'waiting' if age is None else 'receiving' if age<1 else 'stale'
            return {'id':self.id,'recording_id':self.recording_id,'checked_at':time.time(),'state':state,'last_received_age_s':age,'started_at':self.started_at,'samples':len(self.samples),'tick':self.tick,
                    'capture':self.capture.status() if self.capture else None,'freshness':self.freshness(),'error':self.last_error,'source_type':self.config['source_type'],'mapping_confirmed':self.config['mapping_confirmed'],'counts':dict(self.counts),'preview':dict(self.preview) if self.preview else None,
                    'streams':{key:{**v,'age_s':time.monotonic()-v['received_mono'],'rate_hz':(len(self.stream_times[key])-1)/(self.stream_times[key][-1]-self.stream_times[key][0]) if len(self.stream_times[key])>1 and self.stream_times[key][-1]>self.stream_times[key][0] else None} for key,v in self.sources.items()},
                    'joint_count':len(self.latest_joints),'expected_joints':len(self.robot['joints']),'pose_mode':self.config['pose_source'] if self.latest_base and self.latest_base.get('position') is not None else 'relative_position_unknown','pose_age_s':None if self.last_base_received is None else time.monotonic()-self.last_base_received,'floor_z':self.floor_z,'display_tick':self.display_tick,'display_hz_limit':self.config['pose_hz'],'sample_bytes':self.sample_bytes,'packet_bytes':self.packet_bytes,'retention_seconds':self.config['history_seconds'],'clock_note':'수신 시각 기준 표시 · 원본 clock/시각 별도 보존'}

    def ingest(self,sample):
        import rerun as rr
        value=LiveSample.model_validate(sample).model_dump();joints=value['joints'];signals=value['signals']
        with self.lock:
            if not self.active:raise ValueError('수신 준비를 다시 시작하세요.')
            try:
                if len(signals)>256 or len(joints)>64 or any(not math.isfinite(v) for v in joints.values()) or any(v is not None and not math.isfinite(v) for v in signals.values()):raise ValueError('유한한 신호·관절 값과 채널 수를 확인하세요.')
                if value['source_time'] is not None and not math.isfinite(value['source_time']):raise ValueError('원본 시각을 확인하세요.')
                if any(len(n)>200 for n in signals) or len(set(signals)-set(self.known_specs))+len(self.known_specs)>1024:raise ValueError('실시간 신호 명세는 최대1024개입니다.')
                if value['stream'] not in self.sources and len(self.sources)>=32:raise ValueError('수신 스트림은 최대32개입니다.')
                if len(set(tf.get('child') for tf in value['transforms'])|set(self.latest_transforms))>512:raise ValueError('누적 좌표 변환은 최대512개입니다.')
                names={j['name'] for j in self.robot['joints']}
                if set(joints)-names:raise ValueError('URDF에 없는 관절입니다.')
                for name,v in joints.items():signals.setdefault(f'joint/{name}/position',v)
                pose=value['base_pose']
                if pose:
                    q=pose.get('quaternion_xyzw');pos=pose.get('position')
                    if q is None or len(q)!=4 or not np.isfinite(q).all() or np.linalg.norm(q)<1e-9:raise ValueError('몸체 quaternion xyzw를 확인하세요.')
                    if pos is not None and (len(pos)!=3 or not np.isfinite(pos).all()):raise ValueError('몸체 위치를 확인하세요.')
                for tf in value['transforms']:
                    if not all(isinstance(tf.get(k),str) and 0<len(tf[k])<=200 for k in ['parent','child']) or len(tf.get('translation',[]))!=3 or len(tf.get('quaternion_xyzw',[]))!=4 or not np.isfinite(tf['translation']+tf['quaternion_xyzw']).all() or np.linalg.norm(tf['quaternion_xyzw'])<1e-9:raise ValueError('좌표 변환을 확인하세요.')
                previous=self.sources.get(value['stream'])
                if previous and previous.get('producer_id','')==value['producer_id'] and value['sequence'] is not None and previous.get('sequence') is not None and value['sequence']<=previous['sequence']:raise ValueError('중복·역순 수신 sequence입니다.')
            except (ValueError,TypeError,OverflowError) as exc:
                self.counts['rejected']+=1;raise ValueError(str(exc)) from exc
            now=time.monotonic();self.tick+=1;self.last_received=now;self.counts['accepted']+=1;self.counts['adapter_dropped']=max(self.counts['adapter_dropped'],value['adapter_dropped'])
            self.stream_times[value['stream']].append(now)
            self.sources[value['stream']]={'sequence':value['sequence'],'producer_id':value['producer_id'],'source_time':value['source_time'],'clock_id':value['clock_id'],'received_mono':now}
            frame={'step':self.tick,'time':now-self.started,'received_at':time.time(),**value};frame['signals']=signals;size=len(json.dumps(frame,allow_nan=False).encode());self.samples.append(frame);
            if self.capture:self.capture.offer({'kind':'state','frame':frame})
            self.sample_sizes.append(size);self.sample_bytes+=size
            while self.samples and (len(self.samples)>self.config['max_samples'] or self.sample_bytes>16*1024**2 or now-self.started-self.samples[0]['time']>self.config['history_seconds']):
                self.samples.popleft();self.sample_bytes-=self.sample_sizes.popleft();self.counts['buffer_evicted']+=1
            for name in signals:
                if name not in self.known_specs:self.known_specs[name]={'name':name,'display_name':name,'unit':'','category':'추가 수신','provenance':'provided'}
            self.latest_joints.update(joints);self.joint_received.update({name:now for name in joints})
            if pose:self.latest_base=pose;self.last_base_received=now
            for tf in value['transforms']:self.latest_transforms[tf['child']]=tf
            if joints or pose or value['transforms']:self.pose_dirty=True
            self.publish_latest()
            return {'accepted':True,'step':self.tick}

    def _publish_loop(self):
        while not self.stop_event.wait(1/self.config['pose_hz']):
            try:self.publish_latest()
            except Exception as exc:self.last_error=str(exc)

    def publish_latest(self,force=False):
        import rerun as rr
        with self.lock:
            if not self.active or not self.pose_dirty:return
            now=time.monotonic()
            if not force and now-self.last_pose_publish<1/self.config['pose_hz']:return
            if self.config.get('reference_floor') and self.floor_z is None and len(self.latest_joints)==len(self.robot['joints']):
                from .live_scene import reference_floor,log_floor
                self.floor_z=reference_floor(self.robot['urdf'],self.latest_joints,self.latest_base)
                if self.floor_z is not None:
                    log_floor(self.rec,self.floor_z,self.latest_base['position'],self.config['world_frame']);self._drain('floor')
            self.rec.set_time('step',sequence=self.tick);pose=self.latest_base
            if pose:
                q=np.array(pose['quaternion_xyzw'],dtype=float);q/=np.linalg.norm(q)
                self.rec.log('robot/base_pose',rr.Transform3D(translation=pose.get('position',[0,0,0]),quaternion=q,parent_frame=pose.get('frame_id',self.config['world_frame']),child_frame='robot/'+self.robot['root_link']))
                focus=(np.array(pose.get('position',[0,0,0]))+[0,0,-.08]).tolist()
                self.rec.log('tf/view_origin',rr.Transform3D(translation=focus,parent_frame=pose.get('frame_id',self.config['world_frame']),child_frame='cvr_view_origin'))
            for name,v in self.latest_joints.items():self.rec.log('robot/joints/'+name,self.tree.get_joint_by_name(name).compute_transform(v,clamp=False))
            for tf in self.latest_transforms.values():
                parent='robot/'+tf['parent'] if tf['parent'] in self.links else tf['parent'];child='robot/'+tf['child'] if tf['child'] in self.links else tf['child']
                # URDF + received joint angles own the robot tree. TF supplies external sensor frames.
                if tf['child'] in self.links:continue
                self.rec.log('tf/'+tf['child'],rr.Transform3D(translation=tf['translation'],quaternion=tf['quaternion_xyzw'],parent_frame=parent,child_frame=child))
            self._drain('pose');self.last_pose_publish=now;self.pose_dirty=False;self.display_tick=self.tick
            if not self.camera_anchored:
                self._packet(self.fit_view(),'blueprint');self.camera_anchored=True

    def sensor(self,kind,blob,frame_id,source_time,clock_id):
        import rerun as rr
        from PIL import Image
        from io import BytesIO
        if len(blob)>8*1024**2:raise ValueError('센서 프레임은 8MiB 이하여야 합니다.')
        if kind not in ['image','points']:raise ValueError('지원하는 센서 종류는 image/points입니다.')
        if source_time is not None and not math.isfinite(source_time):raise ValueError('센서 원본 시각을 확인하세요.')
        if not frame_id or len(frame_id)>200:raise ValueError('센서 좌표계 이름이 필요합니다.')
        if kind=='points' and self.config.get('points_transform_confirmed') and frame_id!=self.config['points_frame']:raise ValueError('점군 frame_id가 확인된 장착 변환과 다릅니다.')
        if kind=='points':
            if not blob or len(blob)%12 or len(blob)>200000*12:raise ValueError('XYZ float32 little-endian 점군(최대20만점)이 필요합니다.')
            points=np.frombuffer(blob,dtype='<f4').reshape(-1,3)
            if not np.isfinite(points).all():raise ValueError('유효하지 않은 점은 어댑터에서 제외하세요.')
            obj=rr.Points3D(positions=points,radii=.008,colors=[69,159,179])
        else:
            with Image.open(BytesIO(blob)) as im:
                if im.format not in ['JPEG','PNG'] or im.width*im.height>12000000:raise ValueError('JPEG/PNG와 해상도를 확인하세요.')
                media_type='image/jpeg' if im.format=='JPEG' else 'image/png';im.verify()
            obj=rr.EncodedImage(contents=blob,media_type=media_type)
        with self.lock:
            if not self.active:raise ValueError('수신 준비를 다시 시작하세요.')
            now=time.monotonic();previous=self.last_sensor_publish.get(kind,0)
            if now-previous<1/self.config['sensor_hz']:self.counts['display_skipped']+=1;return {'accepted':False,'reason':'display_rate_limit'}
            self.tick+=1;self.last_received=now;self.rec.set_time('step',sequence=self.tick)
            world=None
            entity='sensors/points' if kind=='points' else 'sensors/camera'
            alignment='separate_sensor_view';alignment_delta=None
            if kind=='points':
                self.rec.log('sensors/raw_points',obj,rr.CoordinateFrame(frame_id))
                if self.config.get('points_transform_confirmed'):
                    candidates=[f for f in self.samples if f.get('base_pose',{} ) and f['base_pose'].get('position') is not None and f['clock_id']==clock_id and f.get('source_time') is not None and source_time is not None and clock_id!='unspecified']
                    matched=min(candidates,key=lambda f:abs(f['source_time']-source_time),default=None)
                    alignment_delta=abs(matched['source_time']-source_time) if matched else None
                    if matched and alignment_delta<=.12:
                        from collector.live_pose import matrix
                        pose=matched['base_pose'];mount_r=matrix(self.config['points_to_base_quaternion_xyzw']);mount_t=np.array(self.config['points_to_base_translation'])
                        world=(points@mount_r.T+mount_t)@matrix(pose['quaternion_xyzw']).T+pose['position']
                        self.rec.log(entity,rr.Points3D(world.astype(np.float32),radii=.008,colors=[69,159,179]),rr.CoordinateFrame(self.config['world_frame']))
                        alignment='world_at_capture_time'
                    else:
                        self.rec.log(entity,rr.Clear(recursive=True));alignment='awaiting_matching_pose'
                else:self.rec.log(entity,obj,rr.CoordinateFrame(frame_id))
            else:self.rec.log(entity,obj,rr.CoordinateFrame(frame_id))
            if self.capture:self.capture.offer({'kind':kind,'blob':blob,'world':world,'frame_id':frame_id,'source_time':source_time,'clock_id':clock_id,'step':self.tick,'received_time':now-self.started})
            self._drain(kind);self.last_sensor_publish[kind]=now;self.counts['sensor_frames']+=1;self.display_tick=self.tick
            self.stream_times[kind].append(now)
            self.sources[kind]={'source_time':source_time,'clock_id':clock_id,'received_mono':now,'bytes':len(blob),'frame_id':frame_id,'alignment':alignment,'pose_time_delta_s':alignment_delta}
            return {'accepted':True,'step':self.tick}

    def selection(self,joint,previous):
        import rerun as rr
        from .robot import _original_materials
        parts={p['name']:p for p in self.parts}
        if any(j and j not in parts for j in [joint,previous]):raise ValueError('알 수 없는 부위입니다.')
        selected=set(parts[joint]['entity_paths']) if joint else set();old=set(parts[previous]['entity_paths']) if previous else set()
        rec=rr.RecordingStream(self.application_id,recording_id=self.recording_id,send_properties=False);memory=rec.memory_recording()
        for path,material in _original_materials(self.robot['urdf'],self.robot['model_signature']).items():
            if path in selected|old:rec.log(path,getattr(rr,material['archetype']).from_fields(**{material['field']:[255,136,38,255] if path in selected else material['original']}),static=True)
        return memory.drain_as_bytes()

    def snapshot(self,after=0,limit=1000):
        with self.lock:
            frames=[f for f in self.samples if f['step']>after]
            return {'type':'telemetry','status':self.status(),'signals':list(self.known_specs.values()),'buffer_truncated':limit is not None and len(frames)>limit,'frames':frames[-limit:] if limit is not None else frames}

    def close(self):
        with self.lock:
            if not self.active:return
            self.active=False;self.stop_event.set()
        self.worker.join(timeout=2)
        if self.capture:self.capture.stop();self.capture.thread.join(timeout=8)
        with self.lock:self.rec.disconnect();self.binary.read();self.packets.clear();self.packet_bytes=0;self.initial=b'';self.latest_pose=None;self.latest_blueprint=None;self.latest_sensors.clear();self.pose_history.clear();self.pose_history_bytes=0;self.sensor_history.clear();self.sensor_history_bytes=0

class LiveManager:
    def __init__(self,store):self.store=store;self.sessions={};self.lock=threading.RLock();self.preview_configs={};self.previews={}
    def configs(self,pid=None):
        with self.store.connect() as c:
            c.execute('CREATE TABLE IF NOT EXISTS live_sources(id TEXT PRIMARY KEY,policy_id TEXT NOT NULL,document TEXT NOT NULL)')
            docs=[json.loads(r[0]) for r in c.execute('SELECT document FROM live_sources ORDER BY rowid DESC')]
        with self.lock:docs=list(self.preview_configs.values())+docs
        return [d for d in docs if pid is None or d['policy_id']==pid]
    def config(self,sid):
        value=next((d for d in self.configs() if d['id']==sid),None)
        if not value:raise KeyError('수신 설정이 없습니다.')
        return value
    def save(self,body,sid=None):
        if sid in self.preview_configs:raise ValueError('미리보기 설정은 원본 실물 설정으로 저장할 수 없습니다.')
        if not sid and len(self.configs())>=32:raise ValueError('수신 설정은 최대32개까지 저장할 수 있습니다.')
        doc=LiveConfig.model_validate(body).model_dump();self.store.policy(doc['policy_id']);run=self.store.run(doc['reference_run_id'])
        if run['policy_id']!=doc['policy_id'] or not run.get('robot'):raise ValueError('정책에 연결된 로봇 자산을 선택하세요.')
        if doc['pose_source'] not in ['imu_relative','odometry','imu_with_odometry']:raise ValueError('몸체 위치 출처를 확인하세요.')
        if doc['pose_source'] in ['odometry','imu_with_odometry'] and not doc['topics'].get('odom'):raise ValueError('위치 추정 연동에는 Odometry 토픽이 필요합니다.')
        if doc['pose_source']=='imu_with_odometry' and not doc['topics'].get('lowstate'):raise ValueError('몸통 IMU 자세에는 LowState 토픽이 필요합니다.')
        offset=doc.get('odom_to_base_translation');rotation=doc.get('odom_to_base_quaternion_xyzw')
        if offset is not None or rotation is not None:
            if not doc['odom_child_frame'] or offset is None or rotation is None or len(offset)!=3 or len(rotation)!=4 or not np.isfinite(offset+rotation).all() or np.linalg.norm(rotation)<1.e-9:raise ValueError('위치 추정 child frame과 몸통 장착 변환을 확인하세요.')
        if doc['overlay_points'] and not doc['topics'].get('tf'):raise ValueError('점군 정합에는 확인된 TF 토픽이 필요합니다.')
        if doc['points_transform_confirmed']:
            p,q=doc['points_to_base_translation'],doc['points_to_base_quaternion_xyzw']
            if not doc['topics'].get('points') or not doc['points_frame'] or p is None or q is None or len(p)!=3 or len(q)!=4 or not np.isfinite(p+q).all() or np.linalg.norm(q)<1e-9:raise ValueError('점군 프레임과 확인된 몸통 장착 변환을 확인하세요.')
        if doc['source_type'] not in ['real_robot','recorded_transport_test']:raise ValueError('수신 자료 종류를 확인하세요.')
        if set(doc['topics'])-{'lowstate','joint_states','imu','odom','image','points','tf','policy'} or any(not isinstance(t,str) or t and not t.startswith('/') for t in doc['topics'].values()):raise ValueError('ROS2 토픽 이름을 확인하세요.')
        names={j['name'] for j in run['robot']['joints']}
        if len(doc['motor_order'])!=len(set(doc['motor_order'])) or set(doc['motor_order'])!=names:raise ValueError('로봇 관절과 SDK 순서의 매핑을 확인하세요.')
        if sid and sid in self.sessions and self.sessions[sid].active:raise ValueError('수신을 정지한 뒤 설정을 바꾸세요.')
        doc['id']=sid or uuid.uuid4().hex[:20];doc['policy_association']='user_selected_reference_not_execution_verification'
        self.configs()
        with self.store.connect() as c:c.execute('INSERT INTO live_sources VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET document=excluded.document',(doc['id'],doc['policy_id'],json.dumps(doc,ensure_ascii=False)))
        return doc
    def start(self,sid):
        with self.lock:
            current=self.sessions.get(sid)
            if current and current.active:return current
            if sum(s.active for s in self.sessions.values())>=2:raise ValueError('동시에 최대2개 수신 화면을 준비할 수 있습니다.')
            session=LiveSession(self.store,self.config(sid));self.sessions[sid]=session;return session
    def session(self,sid):
        self.config(sid);value=self.sessions.get(sid)
        if not value or not value.active:raise ValueError('대시보드에서 수신 준비를 시작하세요.')
        return value

    def stop_preview(self,sid):
        if hasattr(self,'native_viewers'):self.native_viewers.stop_source(sid)
        driver=self.previews.pop(sid,None)
        if driver:driver.close()
        session=self.sessions.pop(sid,None)
        if session:session.close()
        self.preview_configs.pop(sid,None)

    def start_preview(self,policy_id,dataset_id=None,restart=False):
        from .live_preview import catalog,PreviewData,PreviewProducer
        with self.lock:
            entries=catalog(self.store,policy_id)
            entry=next((e for e in entries if e['id']==dataset_id),None) if dataset_id else next(iter(entries),None)
            if not entry:raise ValueError('이 정책에 재생할 자세·관절 기록이 없거나 선택한 자료가 없습니다.')
            for sid,driver in list(self.previews.items()):
                if driver.session.config['policy_id']!=policy_id:continue
                if not restart and driver.data.entry['id']==entry['id'] and driver.session.active:return driver.session.config
                self.stop_preview(sid)
            base=next((c for c in self.configs(policy_id) if c['source_type']=='real_robot'),{})
            data=PreviewData(self.store,entry,base);sid='preview-'+uuid.uuid4().hex[:16]
            self.preview_configs[sid]={**data.config,'id':sid,'policy_association':'saved_record_preview_not_live_execution'}
            try:
                session=self.start(sid);driver=PreviewProducer(session,data);self.previews[sid]=driver;driver.start()
            except Exception:
                self.stop_preview(sid);raise
            return self.preview_configs[sid]


def install(app,store):
    manager=LiveManager(store);app.state.live_manager=manager
    from .native_viewers import install as install_native
    native=install_native(app,store,manager)
    def shutdown():
        native.close()
        for driver in list(manager.previews.values()):driver.close()
        for session in list(manager.sessions.values()):session.close()
    app.router.add_event_handler('shutdown',shutdown)
    @app.get('/api/live-preview/catalog')
    def preview_catalog(policy_id:str):
        from .live_preview import catalog
        return catalog(store,policy_id)
    @app.post('/api/live-preview/start')
    def preview_start(body:dict):
        try:return manager.start_preview(body.get('policy_id'),body.get('dataset_id'),bool(body.get('restart')))
        except (ValueError,KeyError) as exc:raise HTTPException(400,str(exc)) from exc
    @app.get('/api/live-sources')
    def sources(policy_id:str|None=None):return [{**d,'status':manager.sessions[d['id']].status() if d['id'] in manager.sessions else {'state':'stopped'}} for d in manager.configs(policy_id)]
    @app.post('/api/live-sources')
    def configure(body:LiveConfig):
        try:return manager.save(body.model_dump())
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    @app.put('/api/live-sources/{sid}')
    def update(sid:str,body:LiveConfig):
        manager.config(sid)
        try:return manager.save(body.model_dump(),sid)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    @app.get('/api/live-sources/{sid}')
    def source(sid:str):
        d=manager.config(sid);runtime=manager.sessions.get(sid)
        return {**d,'status':runtime.status() if runtime else {'state':'stopped'},'robot':{'parts':__import__('backend.robot',fromlist=['selection_parts']).selection_parts(store.run(d['reference_run_id']))},'signals':specs_for(store.run(d['reference_run_id'])),'adapter_command':f'python3 -m collector.ros2_live --source {sid} --probe'}
    @app.post('/api/live-sources/{sid}/start')
    def start(sid:str):
        try:return manager.start(sid).status()
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    @app.post('/api/live-sources/{sid}/stop')
    def stop(sid:str):
        manager.config(sid);runtime=manager.sessions.get(sid)
        native.stop_source(sid)
        if sid in manager.preview_configs:
            manager.stop_preview(sid);return {'state':'stopped','robot_control_unchanged':True}
        if runtime:runtime.close()
        return {'state':'stopped','robot_control_unchanged':True}
    @app.delete('/api/live-sources/{sid}')
    def remove(sid:str):
        stop(sid)
        with store.connect() as c:c.execute('DELETE FROM live_sources WHERE id=?',(sid,))
        manager.sessions.pop(sid,None);return {'removed':True}
    @app.post('/api/live-sources/{sid}/samples')
    def sample(sid:str,body:LiveSample):
        try:return manager.session(sid).ingest(body.model_dump())
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    @app.post('/api/live-sources/{sid}/sensors/{kind}')
    async def sensor(sid:str,kind:str,request:Request,frame_id:str,source_time:float|None=None,clock_id:str='unspecified'):
        chunks=[];size=0
        async for chunk in request.stream():
            size+=len(chunk)
            if size>8*1024**2:raise HTTPException(413,'센서 프레임 크기 한도 초과')
            chunks.append(chunk)
        try:return await asyncio.to_thread(manager.session(sid).sensor,kind,b''.join(chunks),frame_id,source_time,clock_id)
        except (ValueError,OSError) as exc:raise HTTPException(400,str(exc)) from exc
    @app.post('/api/live-sources/{sid}/selection')
    def selection(sid:str,body:LiveSelection):
        try:return Response(manager.session(sid).selection(body.joint,body.previous_joint),media_type='application/octet-stream')
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    @app.post('/api/live-sources/{sid}/view')
    def view(sid:str,step:int|None=None,mode:str|None=None,follow:bool=True):
        try:return Response(manager.session(sid).fit_view(step,mode,follow),media_type='application/octet-stream')
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    @app.get('/api/live-sources/{sid}/buffer')
    def buffer(sid:str):
        try:
            manager.config(sid);session=manager.sessions.get(sid)
            if not session:raise ValueError('현재 서버에 남은 수신 버퍼가 없습니다.')
            data={'config':session.config,'snapshot':session.snapshot(limit=None),'note':'최근 신호 원본 · 카메라/점군 전체 이력과 전체 실행이 아님'}
            return Response(json.dumps(clean(data),ensure_ascii=False),media_type='application/json',headers={'Content-Disposition':f'attachment; filename="live-signals-{sid}.json"'})
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    @app.post('/api/live-sources/{sid}/capture/start')
    def capture_start(sid:str,body:dict):
        from .live_capture import LiveCapture
        try:
            session=manager.session(sid)
            with session.lock:
                if session.capture and not session.capture.done.is_set():raise ValueError('이미 기록 중이거나 저장 중입니다.')
                session.capture=LiveCapture(session,str(body.get('label','선택한 실행')))
                return session.capture.status()
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    @app.post('/api/live-sources/{sid}/capture/stop')
    def capture_stop(sid:str):
        session=manager.sessions.get(sid)
        if not session or not session.capture:raise HTTPException(400,'진행 중인 기록이 없습니다.')
        session.capture.stop();return session.capture.status()
    @app.get('/api/live-sources/{sid}/capture')
    def capture_status(sid:str):
        session=manager.sessions.get(sid)
        return session.capture.status() if session and session.capture else None
    @app.get('/api/live-sources/{sid}/frozen')
    def frozen(sid:str,step:int):
        import struct
        try:blobs=manager.session(sid).frozen_scene(step)
        except ValueError as exc:raise HTTPException(410,str(exc)) from exc
        # Separate RRD streams retain their headers; never concatenate their bytes.
        return Response(b''.join(struct.pack('<I',len(blob))+blob for blob in blobs),media_type='application/octet-stream')
    @app.websocket('/api/live-sources/{sid}/stream')
    async def stream(sid:str,ws:WebSocket):
        from urllib.parse import urlparse
        if ws.headers.get('origin') and urlparse(ws.headers['origin']).netloc!=ws.headers.get('host'):await ws.close(code=1008);return
        try:session=manager.session(sid)
        except (ValueError,KeyError):await ws.close(code=1008);return
        await ws.accept();last_frame=0
        with session.lock:session.viewer_count+=1;session.last_viewer_seen=time.monotonic()
        session.publish_latest(force=True)
        with session.lock:
            sequence=session.packet_sequence;bootstrap=[session.initial,*([session.latest_blueprint] if session.latest_blueprint else []),*([session.latest_pose] if session.latest_pose else []),*session.latest_sensors.values()]
        try:
            for blob in bootstrap:await ws.send_bytes(blob)
            last_meta=0;last_cursor=-1
            while session.active:
                with session.lock:
                    resync=bool(session.packets and sequence<session.packets[0][0]-1)
                    packets=[p for p in session.packets if p[0]>sequence]
                if resync:
                    await ws.send_json({'type':'resync_required'});await ws.close(code=1013);return
                for sequence,blob in packets:await ws.send_bytes(blob)
                if time.monotonic()-last_meta>=.2:
                    snapshot=session.snapshot(last_frame);await ws.send_json(clean(snapshot))
                    if snapshot['frames']:last_frame=snapshot['frames'][-1]['step']
                    last_meta=time.monotonic()
                if session.display_tick!=last_cursor:
                    last_cursor=session.display_tick
                    await ws.send_json({'type':'cursor','step':last_cursor,'recording_id':session.recording_id})
                await asyncio.sleep(.03)
            await ws.send_json({'type':'stopped'});await ws.close()
        except WebSocketDisconnect:pass
        finally:
            with session.lock:session.viewer_count=max(0,session.viewer_count-1);session.last_viewer_seen=time.monotonic()
