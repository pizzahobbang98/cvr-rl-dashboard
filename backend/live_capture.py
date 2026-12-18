"""Explicit selected-run recording. Disk work never runs in a telemetry callback."""
from pathlib import Path
import copy,json,queue,threading,time,uuid
import numpy as np
from .core import clean,uid


class LiveCapture:
    def __init__(self,session,label):
        self.session=session;self.id=uuid.uuid4().hex[:20];self.root=session.store.root/'live-recordings'/self.id
        self.root.mkdir(parents=True);self.label=label.strip()[:100] or '선택한 실행'
        self.started=time.monotonic();self.started_wall=time.time();self.offset=self.started-session.started
        self.queue=queue.Queue(maxsize=64);self.stopping=threading.Event();self.done=threading.Event()
        self.error='';self.dropped=0;self.written=0;self.bytes=0;self.run_id=None;self.frames=[];self.lock=threading.Lock();self.queued_bytes=0
        self.thread=threading.Thread(target=self.work,name='cvr-capture-'+self.id,daemon=True);self.thread.start()

    def offer(self,event):
        if self.stopping.is_set():return
        # Sensor packets are bounded to8MiB and scalar rows validated upstream.
        size=len(event.get('blob',b''))+getattr(event.get('world'),'nbytes',0)+16384
        with self.lock:
            if self.queued_bytes+size>32*1024**2:self.dropped+=1;return
            try:self.queue.put_nowait((event,size));self.queued_bytes+=size
            except queue.Full:self.dropped+=1

    def status(self):
        return {'id':self.id,'label':self.label,'state':'failed' if self.error else 'saved' if self.done.is_set() else 'saving' if self.stopping.is_set() else 'recording',
                'started_at':self.started_wall,'written':self.written,'dropped':self.dropped,'bytes':self.bytes,'error':self.error,'run_id':self.run_id,'path':str(self.root)}

    def stop(self):self.stopping.set()

    def work(self):
        path=self.root/'signals.jsonl'
        try:
            with path.open('w') as output:
                while not self.stopping.is_set() or not self.queue.empty():
                    try:event,size=self.queue.get(timeout=.1)
                    except queue.Empty:continue
                    try:
                        if event['kind']=='state':
                            line=json.dumps(clean(event['frame']),ensure_ascii=False,allow_nan=False)+'\n';output.write(line);self.bytes+=len(line.encode())
                        else:
                            index=len(self.frames);kind=event['kind'];blob=event['blob'];suffix='.npy' if kind=='points' else '.png' if blob.startswith(b'\x89PNG') else '.jpg'
                            target=self.root/f'{index:08d}{suffix}'
                            if kind=='points':np.save(target,np.frombuffer(blob,dtype='<f4').reshape(-1,3))
                            else:target.write_bytes(blob)
                            world=event.get('world');original=target
                            if world is not None:
                                target=self.root/f'{index:08d}-world.npy';np.save(target,world)
                            self.frames.append({'id':kind,'kind':'pointcloud' if kind=='points' else 'image','path':str(target),'original_path':str(original),
                                'step':event['step'],'env':'0','episode':'0','time_s':event['received_time']-self.offset,'source_time':event['source_time'],'clock_id':event['clock_id'],
                                'frame_id':self.session.config['world_frame'] if world is not None else event['frame_id'],'role':'recorded_sensor' if not self.session.preview else 'simulation_sensor',
                                'world_registered':world is not None,'tolerance_steps':0})
                            self.bytes+=len(blob)+(int(world.nbytes) if world is not None else 0)
                        self.written+=1
                        if self.bytes>=2*1024**3 or time.monotonic()-self.started>=3600:self.stopping.set()
                    finally:
                        with self.lock:self.queued_bytes-=size
                        self.queue.task_done()
            self.finalize(path)
        except Exception as exc:self.error=str(exc)
        finally:
            self.done.set();(self.root/'capture.json').write_text(json.dumps(self.status(),ensure_ascii=False,indent=2))

    def finalize(self,path):
        session=self.session;store=session.store;names=set();count=0
        def rows():
            with path.open() as stream:
                for line in stream:
                    f=json.loads(line);signals=f['signals'].copy();pose=f.get('base_pose') or {}
                    for axis,value in zip('xyz',pose.get('position',[])):signals['base/'+axis]=value
                    for axis,value in zip('xyzw',pose.get('quaternion_xyzw',[])):signals['base/q'+axis]=value
                    signals['capture/source_time']=f.get('source_time')
                    yield {'_step':f['step'],'_time':f['time']-self.offset,'_env':'0','_episode':'0',**signals}
        for row in rows():names.update(n for n in row if not n.startswith('_'));count+=1
        if not count:raise ValueError('기록 구간에 수신된 로봇 상태가 없습니다. 원본 수신 파일은 보존했습니다.')
        robot=copy.deepcopy(session.robot)
        joints=[]
        for j in robot['joints']:
            fields={q:f'joint/{j["name"]}/{q}' for q in ['position','velocity','target','error','torque'] if f'joint/{j["name"]}/{q}' in names}
            if 'position' in fields:joints.append({**j,**fields,'fields':fields})
        robot['joints']=joints
        pose={'position':['base/'+a for a in 'xyz'],'quaternion_xyzw':['base/q'+a for a in 'xyzw']}
        robot['base_pose']=pose if all(n in names for group in pose.values() for n in group) else {}
        specs=[session.known_specs.get(n,{'name':n,'display_name':n,'provenance':'provided','category':'기록 원본'}) for n in sorted(names)]
        frames=[]
        for frame in self.frames:
            frames.append({k:v for k,v in frame.items() if k not in ['path','original_path']}|{'file':store.register_file(session.config['policy_id'],Path(frame['path'])),'original_file':store.register_file(session.config['policy_id'],Path(frame['original_path']))})
        registered=bool(frames) and all(f.get('world_registered') for f in frames if f['kind']=='pointcloud') and any(f['kind']=='pointcloud' for f in frames)
        self.run_id=uid('live-capture',self.id)
        run={'id':self.run_id,'policy_id':session.config['policy_id'],'name':self.label,'kind':'telemetry','axis':'episode_step','rows':count,'signals':specs,'episodes':[{'env':'0','episode':'0','count':count}],
             'robot':robot if joints else None,'sensor_frames':frames,'media':[],'reward_fields':[],
             'source':store.register_file(session.config['policy_id'],path),
             'metadata':{'source':'simulation' if session.preview else 'real_recording' if session.config['source_type']=='real_robot' else 'recorded_transport_test',
                         'capture_id':self.id,'time_alignment':'recorded_step','sensor_world_overlay':{'verified':registered,'basis':'registered at capture time, original sensor file also preserved'},
                         'policy_association':'user_selected_reference_not_execution_verification','capture_dropped':self.dropped,'capture_bytes':self.bytes,'source_config':session.config,
                         'display_note':'사용자가 선택한 수신 구간입니다. 원본 clock·시각은 signals.jsonl과 센서 원본에 보존합니다. 정책 가중치 실행 검증은 별도입니다.'}}
        # Two streaming passes discover sparse channels and write fixed-size row
        # groups. A long selected run never accumulates all scalar rows in RAM.
        import pyarrow as pa
        import pyarrow.parquet as pq
        schema=pa.schema([('_step',pa.int64()),('_time',pa.float64()),('_env',pa.string()),('_episode',pa.string()),*[(n,pa.float64()) for n in sorted(names)]])
        output=store.root/'runs'/f'{self.run_id}.parquet';temporary=output.with_suffix('.building.parquet');batch=[]
        with pq.ParquetWriter(temporary,schema,compression='zstd') as writer:
            for row in rows():
                batch.append(row)
                if len(batch)>=1000:writer.write_table(pa.Table.from_pylist(batch,schema=schema));batch=[]
            if batch:writer.write_table(pa.Table.from_pylist(batch,schema=schema))
        temporary.replace(output);run['data_file']=str(output);store.save_run(run)
