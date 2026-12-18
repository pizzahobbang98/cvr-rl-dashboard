"""Run-specific media, marks and display-only replay. No policy execution."""
from pathlib import Path
import json
from typing import Literal
import subprocess
import sys
import threading
import time

from fastapi import HTTPException
from fastapi.responses import FileResponse,Response
from pydantic import BaseModel,Field
from .core import clean,digest,uid
from .render_device import worker_environment
from .sessions import annotations,save_annotation,rename_annotation

class Mark(BaseModel):
    env:str='0'
    episode:str='0'
    step:int
    end_step:int|None=None
    label:str
    focus:dict|None=None

class MarkName(BaseModel):
    label:str

class JointSelection(BaseModel):
    env:str='0'
    episode:str='0'
    joint:str|None=None
    previous_joint:str|None=None
    incremental:bool=False

class Render(BaseModel):
    device:Literal["cpu","auto"]="cpu"
    env:str='0'
    episode:str='0'
    start_step:int=0
    end_step:int=100
    fps:int=25
    width:int=960
    height:int=540
    highlight_joints:list[str]=Field(default_factory=list)

class Media(BaseModel):
    path:str
    source:str='Isaac Sim'
    label:str='연결한 영상'
    env:str='0'
    episode:str='0'
    start_time:float=0
    playback_rate:float=1
    fps:float
    duration:float


def install(app,store,allowed,context):
    jobs=store.root/'jobs';jobs.mkdir(exist_ok=True)
    job_lock=threading.Lock();processes=[]

    @app.get('/api/runs/{run_id}/robot')
    def robot(run_id:str,env:str|None=None,episode:str|None=None):
        from .robot import robot_info
        run=store.run(run_id)
        if env is not None or episode is not None:env,episode=context(run,env,episode)
        return robot_info(run,env,episode)

    @app.post('/api/runs/{run_id}/robot/view')
    def robot_view(run_id:str,env:str|None=None,episode:str|None=None,mode:str='robot',follow:bool=True,step:int|None=None,sensor:str|None=None):
        from .replay_scene import view_patch
        env,episode=context(store.run(run_id),env,episode)
        try:payload=view_patch(store,run_id,env,episode,mode,follow,step,sensor)
        except (ValueError,OSError) as exc:raise HTTPException(400,str(exc)) from exc
        return Response(payload,media_type='application/octet-stream',headers={'Cache-Control':'no-store'})

    @app.get('/api/runs/{run_id}/robot/scene-status')
    def robot_scene_status(run_id:str,env:str|None=None,episode:str|None=None):
        from .robot import build_robot_rrd
        env,episode=context(store.run(run_id),env,episode)
        try:path=build_robot_rrd(store,run_id,env,episode)
        except (ValueError,OSError) as exc:raise HTTPException(400,str(exc)) from exc
        return __import__('json').loads(path.with_suffix('.metrics.json').read_text())

    @app.get('/api/runs/{run_id}/robot/recording.rrd')
    def robot_rrd(run_id:str,env:str|None=None,episode:str|None=None):
        from .robot import build_robot_rrd
        env,episode=context(store.run(run_id),env,episode)
        try:return FileResponse(build_robot_rrd(store,run_id,env,episode),media_type='application/octet-stream')
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc

    @app.post('/api/runs/{run_id}/robot/retry')
    def retry_scene(run_id:str,env:str|None=None,episode:str|None=None):
        from .robot import build_robot_rrd
        env,episode=context(store.run(run_id),env,episode)
        try:path=build_robot_rrd(store,run_id,env,episode,retry=True)
        except (ValueError,OSError) as exc:raise HTTPException(400,str(exc)) from exc
        return __import__('json').loads(path.with_suffix('.metrics.json').read_text())

    @app.post('/api/runs/{run_id}/robot/selection')
    def select_joint(run_id:str,body:JointSelection):
        from .robot import robot_selection_patch
        env,episode=context(store.run(run_id),body.env,body.episode)
        try:payload=robot_selection_patch(store,run_id,env,episode,body.joint,previous_joint=body.previous_joint,incremental=body.incremental)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
        return Response(payload,media_type='application/octet-stream',headers={'Cache-Control':'no-store'})

    @app.get('/api/runs/{run_id}/media')
    def media(run_id:str,env:str|None=None,episode:str|None=None):
        run=store.run(run_id);env,episode=context(run,env,episode)
        return [m for m in run.get('media',[]) if str(m.get('env','0'))==env and str(m.get('episode','0'))==episode]

    @app.get('/api/runs/{run_id}/media/{media_id}')
    def media_file(run_id:str,media_id:str):
        media=next((m for m in store.run(run_id).get('media',[]) if m['id']==media_id),None)
        if not media:raise HTTPException(404,'영상이 없습니다.')
        file=store.file(media['file']['id']);path=Path(file['path'])
        if not path.is_file():raise HTTPException(404,'영상 파일이 없습니다.')
        if digest(path)!=file['sha256']:raise HTTPException(409,'영상이 등록 이후 변경되었습니다.')
        return FileResponse(path,media_type='video/webm' if path.suffix=='.webm' else 'video/mp4')

    @app.post('/api/runs/{run_id}/media')
    def attach_media(run_id:str,body:Media):
        run=store.run(run_id);env,episode=context(run,body.env,body.episode)
        if not any(str(e['env'])==env and str(e['episode'])==episode for e in run['episodes']):raise HTTPException(400,'에피소드가 없습니다.')
        path=Path(body.path).expanduser().resolve()
        if not any(path.is_relative_to(p.resolve()) for p in allowed):raise HTTPException(403,'허용 폴더 밖입니다.')
        if not path.is_file() or path.suffix.lower() not in ['.webm','.mp4']:raise HTTPException(400,'MP4/WebM 파일을 선택하세요.')
        if not 0<body.fps<=240 or not 0<body.duration<=86400 or not 0<body.playback_rate<=16:raise HTTPException(400,'fps/길이/재생 배율을 확인하세요.')
        from .media_validation import validate_media
        raw=store.table(run_id,env,episode,[]).to_pydict()
        try:check=validate_media(path,body.model_dump(),list(zip(raw['_step'],raw['_time'])))
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
        entry={'validation':check,**body.model_dump(exclude={'path'}),'id':uid(run_id,path,digest(path)),'file':store.register_file(run['policy_id'],path),'alignment':'user_declared'}
        store.add_media(run_id,entry)
        return entry

    @app.get('/api/runs/{run_id}/marks')
    def marks(run_id:str,env:str|None=None,episode:str|None=None):
        run=store.run(run_id);env,episode=context(run,env,episode)
        named=[e for e in run.get('named_events',[]) if str(e.get('env','0'))==env and str(e.get('episode','0'))==episode]
        return sorted(named+annotations(store,run_id,env,episode),key=lambda e:e['step'])

    @app.post('/api/runs/{run_id}/marks')
    def mark(run_id:str,body:Mark):
        try:return save_annotation(store,run_id,body.model_dump(exclude_none=True))
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc

    @app.delete('/api/runs/{run_id}/marks/{mark_id}')
    def delete_mark(run_id:str,mark_id:str):
        annotations(store,run_id,'0','0')
        with store.connect() as connection:connection.execute('DELETE FROM annotations WHERE id=? AND run_id=?',(mark_id,run_id))
        return {'deleted':True}

    @app.patch('/api/runs/{run_id}/marks/{mark_id}')
    def rename_mark(run_id:str,mark_id:str,body:MarkName):
        try:return rename_annotation(store,run_id,mark_id,body.label)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc

    @app.post('/api/runs/{run_id}/render/cpu')
    def render_cpu(run_id:str,body:Render):
        # Old servers ignore unknown JSON fields. A dedicated path fails closed
        # when a new page is opened against a server without CPU mode.
        if body.device!='cpu':
            raise HTTPException(400,'이 경로는 CPU 전용입니다.')
        return render(run_id,body)

    @app.post('/api/runs/{run_id}/render')
    def render(run_id:str,body:Render):
        run=store.run(run_id);env,episode=context(run,body.env,body.episode)
        source=run.get('replay')
        if not source:raise HTTPException(400,'이 실행에는 재렌더용 장면·상태가 없습니다.')
        if source.get('env','0')!=env or source.get('episode','0')!=episode:raise HTTPException(400,'재렌더 원본과 선택한 에피소드가 다릅니다.')
        if not 0<=body.start_step<body.end_step or body.end_step-body.start_step>1500 or body.fps not in [10,25,50] or body.width not in [640,960,1280] or body.height not in [360,540,720]:raise HTTPException(400,'최대 1500 step, 제공된 해상도·fps를 선택하세요.')
        rows=store.table(run_id,env,episode,[])
        if not rows.num_rows or body.start_step<min(rows['_step'].to_pylist()) or body.end_step>max(rows['_step'].to_pylist()):raise HTTPException(400,'영상 구간이 기록 범위를 벗어났습니다.')
        if set(body.highlight_joints)-{j['name'] for j in run.get('robot',{}).get('joints',[])}:raise HTTPException(400,'알 수 없는 관절입니다.')
        with job_lock:
            processes[:]=[p for p in processes if p.poll() is None]
            if processes:raise HTTPException(409,'다른 영상 생성이 진행 중입니다.')
            try:
                child_env=worker_environment(body.device)
            except RuntimeError as exc:
                raise HTTPException(503,str(exc)) from exc
            job_id=uid(run_id,time.time_ns());path=jobs/f'{job_id}.json'
            path.write_text(json.dumps({'id':job_id,'run_id':run_id,'data_root':str(store.root),'request':body.model_dump(),'status':'queued'}))
            with (jobs/f'{job_id}.log').open('w') as logfile:
                process=subprocess.Popen([sys.executable,'-B','-m','backend.render_worker',str(path)],
                    cwd=Path(__file__).resolve().parents[1],env=child_env,stdout=logfile,stderr=subprocess.STDOUT)
            processes.append(process)
        return {'id':job_id,'status':'queued'}

    @app.get('/api/jobs/{job_id}')
    def job(job_id:str):
        if not job_id.isalnum():raise HTTPException(404)
        path=jobs/f'{job_id}.json'
        if not path.is_file():raise HTTPException(404)
        return clean(json.loads(path.read_text()))
