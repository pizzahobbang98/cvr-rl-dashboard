"""Own only native visualization child processes. Never launch a robot controller."""
from pathlib import Path
import importlib.util,json,logging,os,subprocess,sys,threading,time,uuid
from fastapi import HTTPException,Request

ROOT=Path(__file__).resolve().parents[1]
ENGINES={'mujoco':'MuJoCo','isaac':'Isaac Sim'}


class PoseAccessFilter(logging.Filter):
    def filter(self,record):
        args=record.args
        # Fifty healthy polling requests per second must not grow the server log.
        if isinstance(args,tuple) and len(args)==5:
            _,method,path,_,status=args
            if method=='GET' and str(path).split('?')[0].endswith('/native-pose') and str(status)=='200':return False
        return True


_pose_access_filter=PoseAccessFilter()


def pose_snapshot(manager,sid):
    """Small latest-state channel; no graph history, point cloud, image, or RRD copy."""
    config=manager.config(sid);session=manager.sessions.get(sid)
    if not session or not session.active:return {'state':'stopped','joints':{},'base_pose':None}
    with session.lock:
        now=time.monotonic();session.last_viewer_seen=now
        return {'state':'receiving' if session.last_received is not None and now-session.last_received<1 else 'waiting' if session.last_received is None else 'stale',
                'recording_id':session.recording_id,'tick':session.tick,'checked_at':time.time(),
                'joints':dict(session.latest_joints),'joint_age_s':{k:max(0.,now-v) for k,v in session.joint_received.items()},
                'base_pose':dict(session.latest_base) if session.latest_base else None,'pose_age_s':None if session.last_base_received is None else max(0.,now-session.last_base_received),
                'floor_z':session.floor_z,'world_frame':config['world_frame'],'preview':bool(config.get('preview'))}


def interpreter(engine):
    if engine=='mujoco':return Path(sys.executable)
    configured=os.environ.get('POLICY_INSPECTOR_ISAAC_PYTHON')
    candidates=[Path(configured)] if configured else [Path.home()/'miniconda3/envs/env_isaaclab/bin/python']
    for python in candidates:
        if python.is_file() and any(python.parent.parent.glob('lib/python*/site-packages/isaacsim/__init__.py')):return python
    return None


class NativeViewers:
    def __init__(self,store,live):
        self.store=store;self.live=live;self.lock=threading.RLock();self.jobs={};self.closed=False
        self.root=store.root/'native-viewers';self.root.mkdir(exist_ok=True)

    def capability(self,engine):
        python=interpreter(engine);reason=''
        if not os.environ.get('DISPLAY'):reason='데스크톱 화면에 연결된 대시보드 서버가 필요합니다.'
        elif engine=='mujoco' and importlib.util.find_spec('mujoco') is None:reason='대시보드 환경에 MuJoCo가 설치되어 있지 않습니다.'
        elif python is None:reason='Isaac Sim Python 환경을 찾지 못했습니다.'
        return {'engine':engine,'label':ENGINES[engine],'available':not reason,'reason':reason,'window':'native_desktop'}

    def status(self,sid):
        self.live.config(sid)
        with self.lock:
            result=[]
            for engine in ENGINES:
                entry={**self.capability(engine),'state':'closed'};job=self.jobs.get(engine)
                if job and job['sid']==sid:
                    proc=job.get('process');entry.update(state=job['state'],error=job.get('error',''))
                    if proc:
                        code=proc.poll()
                        try:
                            status=json.loads(job['status_file'].read_text());entry.update({k:v for k,v in status.items() if k in ['state','error','applied_frames','updated_at','position_known']})
                        except (OSError,ValueError):pass
                        if entry.get('updated_at') and time.time()-entry['updated_at']>3 and entry['state']=='receiving':entry['state']='stale'
                        if code is not None:
                            entry['state']='closed' if job['stop'].is_set() else 'failed' if entry['state']=='failed' or code!=0 else 'closed'
                            if entry['state']=='failed' and not entry.get('error'):entry['error']='뷰어 실행에 실패했습니다. '+str(job['log'])
                        elif entry['state'] in ['closed','failed']:entry['state']='stopping' if job['stop'].is_set() else entry['state']
                    entry['running']=bool(proc and proc.poll() is None) or job['state']=='starting' and not job['stop'].is_set()
                else:entry['running']=False
                result.append(entry)
            return result

    def start(self,sid,engine,port):
        if engine not in ENGINES:raise ValueError('지원하지 않는 뷰어입니다.')
        config=self.live.config(sid);self.live.session(sid)
        capability=self.capability(engine)
        if not capability['available']:raise ValueError(capability['reason'])
        if config.get('topics',{}).get('lowstate') and not config.get('mapping_confirmed'):raise ValueError('Go2 관절 매핑을 확인한 뒤 뷰어를 여세요.')
        with self.lock:
            if self.closed:raise ValueError('대시보드가 종료 중입니다.')
            previous=self.jobs.get(engine)
            if previous and (previous['state']=='starting' and not previous['stop'].is_set() or previous.get('process') and previous['process'].poll() is None):
                if previous['sid']!=sid:raise ValueError(ENGINES[engine]+' 창이 다른 수신 설정에 연결되어 있습니다. 그 창을 먼저 닫으세요.')
                return self.status(sid)
            folder=self.root/uuid.uuid4().hex;folder.mkdir()
            job={'sid':sid,'engine':engine,'state':'starting','stop':threading.Event(),'status_file':folder/'status.json','log':folder/'viewer.log','launch':folder/'launch.json'}
            self.jobs[engine]=job
            job['thread']=threading.Thread(target=self._launch,args=(job,config,port),name='cvr-native-launch-'+engine,daemon=True);job['thread'].start()
        return self.status(sid)

    def _launch(self,job,config,port):
        try:
            from collector.twin_model import prepare
            robot=self.store.run(config['reference_run_id'])['robot']
            model,scene=prepare(robot['urdf'],self.root/'models',[j['name'] for j in robot['joints']])
            descriptor={'engine':job['engine'],'model':str(model),'scene':str(scene),'status_file':str(job['status_file']),
                        'pose_url':f'http://127.0.0.1:{port}/api/live-sources/{job["sid"]}/native-pose','preview':bool(config.get('preview'))}
            job['launch'].write_text(json.dumps(descriptor))
            python=interpreter(job['engine']);env=os.environ.copy();env['PYTHONUNBUFFERED']='1';env['PATH']=str(python.parent)+os.pathsep+env.get('PATH','')
            # Never inherit another project's import path or its robot controller hooks.
            env.pop('PYTHONPATH',None)
            with self.lock:
                if job['stop'].is_set() or self.closed:job['state']='closed';return
                with job['log'].open('ab') as log:
                    job['process']=subprocess.Popen([str(python),'-m','collector.native_viewer','--launch',str(job['launch'])],cwd=ROOT,env=env,stdout=log,stderr=log,start_new_session=True)
                job['state']='running'
                job['watcher']=threading.Thread(target=self._watch_startup,args=(job,),name='cvr-native-startup-'+job['engine'],daemon=True);job['watcher'].start()
        except Exception as exc:
            with self.lock:job['state']='closed' if job['stop'].is_set() else 'failed';job['error']=str(exc)[:700]

    def _watch_startup(self,job,timeout=150):
        deadline=time.monotonic()+timeout;proc=job['process']
        while not job['stop'].wait(.25) and proc.poll() is None:
            try:
                if json.loads(job['status_file'].read_text()).get('state') in ['waiting','receiving','stale','failed','closed']:return
            except (OSError,ValueError):pass
            if time.monotonic()>deadline:
                # SDK startup can fail before its own event loop is able to report an error.
                error=ENGINES[job['engine']]+' 시작 시간이 초과됐습니다. 뷰어 로그와 GPU 여유를 확인하세요.'
                job['status_file'].write_text(json.dumps({'state':'failed','updated_at':time.time(),'error':error}))
                proc.terminate()
                try:proc.wait(timeout=4)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=3)
                return

    def stop(self,sid,engine):
        if engine not in ENGINES:raise ValueError('지원하지 않는 뷰어입니다.')
        with self.lock:
            job=self.jobs.get(engine)
            if not job or job['sid']!=sid:return
            job['stop'].set();proc=job.get('process');job['state']='closed'
        if proc and proc.poll() is None:
            proc.terminate()
            try:proc.wait(timeout=4)
            except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=3)
        # Popen ownership is retained; no kill-by-name or signals to existing simulators.

    def stop_source(self,sid):
        for engine in ENGINES:self.stop(sid,engine)

    def close(self):
        with self.lock:self.closed=True;jobs=list(self.jobs.values())
        for job in jobs:self.stop(job['sid'],job['engine'])


def install(app,store,live):
    logging.getLogger('uvicorn.access').addFilter(_pose_access_filter)
    native=NativeViewers(store,live);live.native_viewers=native;app.state.native_viewers=native
    @app.get('/api/live-sources/{sid}/native-pose')
    def pose(sid:str):return pose_snapshot(live,sid)
    @app.get('/api/live-sources/{sid}/native-viewers')
    def status(sid:str):return native.status(sid)
    @app.post('/api/live-sources/{sid}/native-viewers/{engine}/start')
    def start(sid:str,engine:str,request:Request):
        try:return native.start(sid,engine,request.url.port or 8765)
        except (ValueError,KeyError) as exc:raise HTTPException(400,str(exc)) from exc
    @app.post('/api/live-sources/{sid}/native-viewers/{engine}/stop')
    def stop(sid:str,engine:str):
        live.config(sid)
        try:native.stop(sid,engine);return native.status(sid)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
    return native
