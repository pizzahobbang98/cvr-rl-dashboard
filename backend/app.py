from __future__ import annotations

import csv
import io
import json
import math
import os
import threading
import time
import zipfile
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlparse

import numpy as np
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .core import DATA, ROOT, Store, clean, digest, dumps, flatten, read_config, uid
from .desktop_picker import DesktopPicker, check_folder, open_desktop_file
from .local_folders import install as install_local_folders
from .importer import import_bundle, import_csv
from .semantics import enrich_policy,enrich_run,meaning

DEFAULT_ALLOWED = [Path.home() / p for p in ['HandStand/artifacts','HandStand_balance/artifacts','HandStand_balance/experiments','CartpoleStudy/logs','unitree_rl_lab/artifacts','robot_lab/logs']]


class ImportRequest(BaseModel):
    path: str
    name: str | None = None
    policy_id: str | None = None
    kind: str = 'bundle'
    model: str | None = None
    revision: str | None = None
    selection: str | None = Field(default=None, max_length=64)
    metadata: dict = Field(default_factory=dict)


def create_app(data_root: Path = DATA):
    store = Store(data_root)
    app = FastAPI(title='CVR Lab-RL DashBoard', version='0.1.0')
    app.state.store = store
    import_lock = threading.Lock()
    desktop = DesktopPicker()
    install_local_folders(app, desktop, store.root)
    allowed = DEFAULT_ALLOWED + [store.root, *(Path(p).expanduser().resolve() for p in os.environ.get('POLICY_INSPECTOR_ALLOWED_ROOTS','').split(os.pathsep) if p)]

    def context(run,env,episode):
        candidates=[r for r in run.get('episodes',[]) if env is None or str(r['env'])==env]
        if env is None and len({str(r['env']) for r in candidates})>1:raise HTTPException(400,'환경을 선택하세요. 서로 다른 환경의 시간축은 합치지 않습니다.')
        if env is None and candidates:env=str(candidates[0]['env'])
        if episode is None and len({str(r['episode']) for r in candidates})>1:raise HTTPException(400,'에피소드를 선택하세요.')
        if episode is None and candidates:episode=str(candidates[0]['episode'])
        return env,episode

    @app.middleware('http')
    async def local_boundary(request: Request, call_next):
        host = request.headers.get('host','').split(':')[0]
        if host not in ['127.0.0.1','localhost','[','testserver']:
            return JSONResponse({'detail':'로컬 호스트로만 접근할 수 있습니다.'}, status_code=403)
        if request.method not in ['GET','HEAD','OPTIONS']:
            origin = request.headers.get('origin')
            if origin and urlparse(origin).netloc != request.headers.get('host'):
                return JSONResponse({'detail':'다른 출처에서 보낸 쓰기 요청을 거절했습니다.'}, status_code=403)
        result = await call_next(request)
        result.headers['X-Content-Type-Options'] = 'nosniff'
        result.headers['Referrer-Policy'] = 'same-origin'
        return result

    @app.exception_handler(KeyError)
    async def key_error(request, exc): return JSONResponse({'detail': str(exc).strip("'")}, status_code=404)

    @app.get('/api/health')
    def health():
        import importlib.metadata
        versions={}
        for name in ['fastapi','numpy','pyarrow','rerun-sdk']:
            try:versions[name]=importlib.metadata.version(name)
            except importlib.metadata.PackageNotFoundError:versions[name]=None
        return {'status':'ok','mode':'local','project_folders':True,'local_folders':True,'pid':os.getpid(),'data_root':str(store.root),'policies':len(store.policies()),'versions':versions}

    @app.get('/api/workspace/storage')
    def storage_info():
        from .cache_management import cache_info
        return cache_info(store)

    @app.post('/api/workspace/cache/prune')
    def clear_cache():
        from .cache_management import prune_cache
        from .robot import _rrd_lock
        with _rrd_lock:return prune_cache(store)

    @app.post('/api/workspace/backup')
    def workspace_backup():
        from .workspace_backup import create_backup
        manager=getattr(app.state,'live_manager',None)
        if manager and any(s.active or s.capture and not s.capture.done.is_set() for s in manager.sessions.values()):raise HTTPException(400,'수신과 선택 기록을 종료하고 저장 완료 후 백업하세요.')
        output=store.root/'exports'/f'workspace-{time.time_ns()}.cvr.zip'
        try:create_backup(store,output)
        except (ValueError,OSError) as exc:raise HTTPException(400,str(exc)) from exc
        return FileResponse(output,media_type='application/zip',filename=output.name)

    @app.get('/api/policies')
    def policies(project_id: str | None = None):
        records = store.policies()
        if project_id:
            from .research import project
            with store.connect() as db:
                spec = project(db,project_id)
            folder = spec.get('_local_folder')
            if folder:
                linked = {link['policy_id'] for link in spec.get('model_links',[])}
                linked.add(spec.get('policy_id'))
                root = Path(folder['path'])
                records = [p for p in records if p['id'] in linked or
                           (p.get('bundle') and Path(p['root']).is_relative_to(root))]
        return [{k:p.get(k) for k in ['id','name','algorithm','inputs','outputs','control_dt','imported_at','data_origin','warnings','featured']} |
                {'training_files':[f['name'] for f in (p.get('bundle') or {}).get('other_logs',[])],
                 'runs':len(store.runs(p['id'])),'evaluations':len(store.evaluations(p['id']))} for p in records]

    @app.get('/api/policies/{policy_id}')
    def policy(policy_id: str):
        result = enrich_policy(store.policy(policy_id))
        if 'channels' not in result:
            from .model_channels import channel_map
            result['channels']=channel_map(result)
        result['runs'] = [enrich_run(r) for r in store.runs(policy_id)]
        result['evaluations'] = store.evaluations(policy_id)
        result['evaluation_labels']={name:{**meaning(name),**result.get('evaluation_labels',{}).get(name,{})} for record in result['evaluations'] for name in record['metrics']}
        return result

    @app.get('/api/allowed-roots')
    def allowed_roots(): return {'paths':[str(p) for p in allowed if p.exists()]}

    def allowed_path(value):
        if not value.strip():
            raise HTTPException(400,'폴더 경로를 입력하세요.')
        path = Path(value).expanduser().resolve()
        if not any(path.is_relative_to(p.resolve()) for p in allowed):
            raise HTTPException(403,'허용된 데이터 폴더 밖입니다. 시작 설정 POLICY_INSPECTOR_ALLOWED_ROOTS에 폴더를 추가하세요.')
        if not path.exists(): raise HTTPException(400,'경로가 존재하지 않습니다.')
        return path

    def open_registered(policy, relative):
        # Callers first check membership in the registered logs or checkpoints.
        from .model_bundle import regular
        identity = (policy.get('bundle') or {}).get('desktop_identity')
        if identity is not None:
            return open_desktop_file(Path(policy['root']), identity, relative)
        return regular(allowed_path(policy['root']), relative).open('rb')

    @app.post('/api/import/pick-folder')
    def pick_folder(request: Request):
        return desktop.pick(request)

    @app.post('/api/import/folders')
    def folders(body: ImportRequest):
        from .model_bundle import children
        try:return children(allowed_path(body.path),allowed)
        except (ValueError,OSError) as exc:raise HTTPException(400,'폴더 목록을 읽을 수 없습니다. 경로와 접근 권한을 확인하세요.') from exc

    @app.post('/api/import/preview')
    def preview(body: ImportRequest):
        from .model_bundle import inventory
        try:
            if not body.selection:
                return inventory(allowed_path(body.path))
            root, identity = desktop.resolve(body)
            files = inventory(root)
            check_folder(root, identity)
            return files
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
        except OSError as exc:raise HTTPException(400,'폴더의 파일을 확인할 수 없습니다.') from exc

    @app.post('/api/import')
    def add_source(body: ImportRequest):
        if not import_lock.acquire(blocking=False): raise HTTPException(409,'다른 가져오기가 진행 중입니다.')
        try:
            identity = None
            if body.selection:
                path, identity = desktop.resolve(body)
                if not body.revision:
                    raise HTTPException(400, '먼저 연결할 파일 목록을 확인하세요.')
            else:
                path = allowed_path(body.path)
            if body.kind == 'csv':
                if not body.policy_id: raise ValueError('CSV를 연결할 정책을 선택하세요.')
                store.policy(body.policy_id)
                result = import_csv(store,body.policy_id,path,body.metadata)
            elif body.kind == 'recording':
                from .recordings import import_recording
                result = import_recording(store,path,body.policy_id)
            elif body.kind == 'sensor':
                from .recordings import import_sensor_asset
                if not body.policy_id: raise ValueError('정책을 선택하세요.')
                result = import_sensor_asset(store,body.policy_id,path,body.metadata)
            elif body.kind == 'session':
                from .sessions import import_session
                result = import_session(store,path)
            elif body.kind == 'controller':
                from .controllers import import_controller
                result = import_controller(store,path)
            elif body.kind == 'bundle':
                result = import_bundle(store,path,body.name,model=body.model,revision=body.revision,desktop_identity=identity)
                if body.selection:
                    desktop.complete(body.selection)
            else: raise ValueError('지원하지 않는 가져오기 형식입니다.')
            return clean(result)
        except (ValueError,OSError) as exc: raise HTTPException(400,str(exc)) from exc
        finally: import_lock.release()

    @app.get('/api/runs/{run_id}')
    def run_info(run_id: str):
        run=store.run(run_id)
        if run.get('recording_root'):
            root=Path(run['recording_root']);manifest=root/'recording.json'
            if manifest.is_file():
                current=read_config(manifest)
                if (current.get('written'),current.get('dropped'),current.get('closed')) != (run['metadata'].get('written'),run['metadata'].get('dropped'),run['metadata'].get('closed')):
                    with store.lock:
                        from .recordings import import_recording
                        import_recording(store,root,run['policy_id'])
                        run=store.run(run_id)
        return enrich_run(run)

    @app.get('/api/runs/{run_id}/availability')
    def availability(run_id: str, env: str | None = None, episode: str | None = None):
        from .availability import signal_availability
        run=enrich_run(store.run(run_id));env,episode=context(run,env,episode)
        return signal_availability(store.table(run_id,env,episode),run.get('signals',[]))

    @app.get('/api/runs/{run_id}/signals')
    def signals(run_id: str, fields: str = '', env: str | None = None, episode: str | None = None, limit: int = 1800):
        run = enrich_run(store.run(run_id))
        env,episode=context(run,env,episode)
        names = [s['name'] for s in run.get('signals',[])]
        selected = fields.split(',') if fields else names[:4]
        if any(n not in names for n in selected): raise HTTPException(400,'없는 신호를 요청했습니다.')
        if len(selected)>16: raise HTTPException(400,'한 번에 최대 16개 신호를 조회할 수 있습니다.')
        limit = max(32,min(limit,10000))
        table = store.table(run_id,env,episode,selected)
        raw = table.to_pydict(); count = table.num_rows
        if not count: return {'points':[], 'fields':selected,'count':0,'source_count':0}
        indices = np.arange(count)
        if count > limit:
            # Envelope reduction keeps extrema of each selected series, endpoints and gaps.
            bucket_count = max(1,limit//(2*len(selected)+3))
            candidates = {0,count-1}
            for chunk in np.array_split(indices,bucket_count):
                candidates.add(int(chunk[0]));candidates.add(int(chunk[-1]))
                for name in selected:
                    vals = np.array([raw[name][i] if raw[name][i] is not None else np.nan for i in chunk],dtype=float)
                    if np.isfinite(vals).any():
                        candidates.add(int(chunk[np.nanargmin(vals)]));candidates.add(int(chunk[np.nanargmax(vals)]))
                    gaps = np.where(~np.isfinite(vals))[0]
                    if gaps.size:candidates.add(int(chunk[gaps[0]]))
            indices = np.array(sorted(candidates))
        return clean({'fields':selected,'points': [[raw['_step'][i],raw['_time'][i],*[raw[n][i] for n in selected]] for i in indices],
                      'count':len(indices),'source_count':count,'reduction':'extrema_envelope' if count>limit else 'none', 'axis':run['axis'],
                      'min_step':raw['_step'][0],'max_step':raw['_step'][-1]})

    @app.get('/api/runs/{run_id}/clock')
    def clock(run_id:str,env:str|None=None,episode:str|None=None):
        run=store.run(run_id);env,episode=context(run,env,episode)
        raw=store.table(run_id,env,episode,[]).to_pydict()
        points=sorted(zip(raw.get('_step',[]),raw.get('_time',[])),key=lambda p:p[0])
        if len({p[0] for p in points})!=len(points):raise HTTPException(400,'중복된 step이 있어 정확한 재생이 불가능합니다.')
        timed=bool(points) and all(p[1] is not None and math.isfinite(p[1]) for p in points) and all(b[1]>a[1] for a,b in zip(points,points[1:]))
        return clean({'points':points,'source_count':len(points),'count':len(points),'reduction':'none','time_valid':timed,
                      'min_step':points[0][0] if points else 0,'max_step':points[-1][0] if points else 0,
                      'control_dt':run.get('metadata',{}).get('conditions',{}).get('control_dt') or store.policy(run['policy_id']).get('control_dt'),
                      'timing_note':None if timed else '원본 시각이 없거나 증가하지 않아 step 축으로 표시합니다.'})

    @app.get('/api/runs/{run_id}/snapshot')
    def snapshot(run_id: str, step: int=0, env: str | None=None, episode: str | None=None):
        run = store.run(run_id);env,episode=context(run,env,episode);table=store.table(run_id,env,episode)
        if table.num_rows==0:return {'step':None,'signals':{},'events':[]}
        steps=np.array(table['_step']);index=int(np.argmin(abs(steps-step)))
        row=table.slice(index,1).to_pylist()[0]
        rewards={n:row.get(n) for n in run.get('reward_fields',[])}
        events=[n for n,v in row.items() if v and any(k in n for k in ['transition_done','terminated','truncated','raw_landing','raw_liftoff'])]
        return clean({'step':row.pop('_step'),'time':row.pop('_time'),'env':row.pop('_env'),'episode':row.pop('_episode'),
                      'signals':row,'reward_terms':rewards,'events':events})

    @app.get('/api/runs/{run_id}/inspect')
    def inspect(run_id:str,fields:str,step:int=0,reference_step:int|None=None,start_step:float|None=None,end_step:float|None=None,start_time:float|None=None,end_time:float|None=None,
                env:str|None=None,episode:str|None=None):
        from .inspection import inspect_samples
        run=enrich_run(store.run(run_id));env,episode=context(run,env,episode)
        selected=list(dict.fromkeys(fields.split(',')))
        if not selected or len(selected)>16 or any(n not in {s['name'] for s in run['signals']} for n in selected):
            raise HTTPException(400,'실제 수집된 신호를 1–16개 선택하세요.')
        try:return inspect_samples(store.table(run_id,env,episode,selected),selected,step=step,reference_step=reference_step,start_step=start_step,end_step=end_step,start_time=start_time,end_time=end_time)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc

    @app.get('/api/runs/{run_id}/events')
    def events(run_id:str,env:str|None=None,episode:str|None=None):
        run=store.run(run_id);env,episode=context(run,env,episode)
        names=[s['name'] for s in run.get('signals',[]) if any(k in s['name'] for k in ['transition_done','terminated','truncated','raw_landing','raw_liftoff'])]
        if not names:return []
        data=store.table(run_id,env,episode,names).to_pydict();out=[]
        for i,step in enumerate(data['_step']):
            for name in names:
                if data[name][i]:out.append({'step':step,'name':name,'time':data['_time'][i]})
        return out[:5000]

    @app.get('/api/policies/{policy_id}/evaluations')
    def evaluations(policy_id:str): return store.evaluations(policy_id)

    @app.get('/api/policies/{policy_id}/reward-sources')
    def sources(policy_id:str):
        from .sources import reward_sources
        return reward_sources(store.policy(policy_id))

    @app.get('/api/files/{file_id}')
    def source_file(file_id:str):
        record=store.file(file_id);path=Path(record['path'])
        if path.suffix.lower() in ('.usd', '.zip'):
            scene = store.policy(record['policy_id']).get('course_scene') or {}
            key = 'stage' if path.suffix.lower() == '.usd' else 'download'
            if (scene.get(key) or {}).get('id') != file_id:
                raise HTTPException(400, '등록된 코스 파일만 내려받을 수 있습니다.')
        elif path.suffix.lower() not in ['.yaml','.yml','.json','.csv','.txt','.png','.jpg','.jpeg','.webp','.rrd','.npz']:
            raise HTTPException(400,'이 형식은 파일 뷰어에서 제공하지 않습니다.')
        if not path.is_file():raise HTTPException(404,'원본 파일이 이동되었거나 없습니다.')
        if digest(path)!=record['sha256']:raise HTTPException(409,'등록 후 원본 파일이 변경되었습니다. 다시 가져오세요.')
        return FileResponse(path,filename=path.name)

    @app.get('/api/policies/{policy_id}/diff/{other_id}')
    def diff(policy_id:str,other_id:str):
        a=store.policy(policy_id);b=store.policy(other_id)
        af=flatten(a['config'],limit=30000,include_strings=True);bf=flatten(b['config'],limit=30000,include_strings=True)
        return [{'key':k,'a':af.get(k),'b':bf.get(k)} for k in sorted(af.keys()|bf.keys()) if af.get(k)!=bf.get(k)][:3000]

    @app.get('/api/runs/{run_id}/export')
    def export_run(run_id:str,format:str='csv',fields:str='',env:str|None=None,episode:str|None=None,start_step:float|None=None,end_step:float|None=None,start_time:float|None=None,end_time:float|None=None):
        run=enrich_run(store.run(run_id));names=[s['name'] for s in run.get('signals',[])]
        if any(v is not None for v in [start_step,end_step,start_time,end_time]):
            env,episode=context(run,env,episode)
            if start_step is not None and end_step is not None and start_step>end_step:raise HTTPException(400,'시작 step은 종료 step보다 클 수 없습니다.')
            if any(v is not None and not math.isfinite(v) for v in [start_time,end_time,start_step,end_step]):raise HTTPException(400,'유한한 시각을 입력하세요.')
            if start_time is not None and end_time is not None and start_time>end_time:raise HTTPException(400,'시작 시각은 종료 시각보다 클 수 없습니다.')
        if format in ['svg','pdf','png']:env,episode=context(run,env,episode)
        selected=fields.split(',') if fields else names
        if any(n not in names for n in selected):raise HTTPException(400,'없는 신호입니다.')
        table=store.table(run_id,env,episode,selected)
        if start_step is not None:
            import pyarrow.compute as pc
            table=table.filter(pc.greater_equal(table['_step'],start_step))
        if end_step is not None:
            import pyarrow.compute as pc
            table=table.filter(pc.less_equal(table['_step'],end_step))
        if start_time is not None or end_time is not None:
            import pyarrow.compute as pc
            if start_time is not None:table=table.filter(pc.greater_equal(table['_time'],start_time-1e-9))
            if end_time is not None:table=table.filter(pc.less_equal(table['_time'],end_time+1e-9))
        raw=table.to_pydict()
        meta={'run':run,'selection':{'env':env,'episode':episode,'fields':selected,'start_step':start_step,'end_step':end_step,'start_time':start_time,'end_time':end_time},'signal_specs':enrich_run(run)['signals'],'rows':table.num_rows,'raw_unsmoothed':True}
        if format=='csv':
            output=io.StringIO();writer=csv.writer(output);writer.writerow(raw.keys())
            writer.writerows(zip(*raw.values()))
            return Response('\ufeff'+output.getvalue(),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="run-{run_id}.csv"'})
        if format in ['svg','pdf','png']:
            if not selected or table.num_rows==0:raise HTTPException(400,'그릴 신호가 없습니다.')
            from .exports import plot_signals
            blob=plot_signals(raw,selected[:8],run,format)
            return Response(blob,media_type={'svg':'image/svg+xml','pdf':'application/pdf','png':'image/png'}[format],headers={'Content-Disposition':f'attachment; filename="signals-{run_id}.{format}"'})
        if format=='json':return clean(meta|{'data':raw})
        raise HTTPException(400,'csv/json/svg/pdf/png 중 선택하세요.')

    @app.get('/api/policies/{policy_id}/export')
    def export_policy(policy_id:str):
        policy=store.policy(policy_id);evaluations=store.evaluations(policy_id);runs=store.runs(policy_id)
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w',zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('policy.json',dumps(policy))
            archive.writestr('evaluations.json',dumps(evaluations))
            archive.writestr('runs.json',dumps(runs))
            archive.writestr('README.txt','실제 가져온 기록과 원본 출처의 묶음입니다. evaluation seed와 training seed를 구분하세요. 미기록 데이터는 포함하지 않습니다.\n')
            metrics=sorted({k for e in evaluations for k in e['metrics']})
            out=io.StringIO();writer=csv.writer(out);writer.writerow(['source','seed','seed_role','task',*metrics])
            for e in evaluations:writer.writerow([e['source'],e['seed'],e['seed_role'],e['protocol'].get('task'),*[e['metrics'].get(k) for k in metrics]])
            archive.writestr('evaluations.csv','\ufeff'+out.getvalue())
        return Response(stream.getvalue(),media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="policy-{policy_id}.zip"'})

    @app.get('/api/runs/{run_id}/sensors')
    def sensors(run_id:str,env:str='0',episode:str='0',step:int=0):
        from .recordings import sensor_frames
        return sensor_frames(store,run_id,env,episode,step)

    @app.get('/api/runs/{run_id}/sensor-quality')
    def quality(run_id:str,kind:str,sensor_id:str,env:str='0',episode:str='0',step:int=0):
        from .sensor_quality import sensor_quality
        try:return sensor_quality(store,run_id,kind=kind,sensor_id=sensor_id,env=env,episode=episode,step=step)
        except (ValueError,OSError,TypeError,zipfile.BadZipFile) as exc:raise HTTPException(400,str(exc)) from exc

    @app.get('/api/policies/{policy_id}/evaluation-plot')
    def evaluation_plot(policy_id:str,condition:str,metric:str,format:str='svg'):
        if format not in ['svg','pdf','png']:raise HTTPException(400,'지원하지 않는 그림 형식입니다.')
        records=[r for r in store.evaluations(policy_id) if r['protocol'].get('condition_id')==condition and isinstance(r['metrics'].get(metric),(int,float))]
        if not records:raise HTTPException(400,'평가 조건과 지표를 확인하세요.')
        from .exports import plot_evaluations
        blob=plot_evaluations(records,metric,format)
        return Response(blob,media_type={'svg':'image/svg+xml','pdf':'application/pdf','png':'image/png'}[format],headers={'Content-Disposition':f'attachment; filename="evaluation-{condition}.{format}"'})

    @app.get('/api/runs/{run_id}/recording.rrd')
    @app.get('/api/runs/{run_id}/rrd')
    def rrd(run_id:str,env:str='0',episode:str='0',kind:str|None=None,sensor_id:str|None=None,view:str='scene'):
        from .recordings import build_rrd
        try:path=build_rrd(store,run_id,env,episode,kind,sensor_id,view)
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
        return FileResponse(path,media_type='application/octet-stream')

    @app.websocket('/api/live')
    async def live(websocket:WebSocket):
        import asyncio
        origin=websocket.headers.get('origin')
        if origin and urlparse(origin).netloc!=websocket.headers.get('host'):
            await websocket.close(code=1008);return
        await websocket.accept()
        try:
            while True:
                await websocket.send_json({'type':'catalog','policies':len(store.policies()),'runs':sum(len(store.runs(p['id'])) for p in store.policies()),'server_time':time.time()})
                await asyncio.sleep(2)
        except WebSocketDisconnect:pass

    from .research import install as install_research
    install_research(app,store)
    from .project_folders import install as install_project_folders
    install_project_folders(app,store,desktop,allowed_path,import_lock)
    from .model_links import install as install_model_links
    install_model_links(app,store,open_registered)
    from .training_logs import install as install_training_logs
    install_training_logs(app,store,open_registered)

    from .experience import install
    install(app,store,allowed,context)
    from .workspace_tree import install as install_workspace
    install_workspace(app,store)
    from .inbox import install as install_inbox
    install_inbox(app,store)

    from .live import install as install_live
    install_live(app,store)
    from .figures import install as install_figures
    install_figures(app,store,allowed)

    from .sharing import install as install_sharing
    install_sharing(app,store)

    dist=ROOT/'frontend'/'dist'
    if dist.exists():
        app.mount('/assets',StaticFiles(directory=dist/'assets'),name='assets')
        @app.get('/{path:path}')
        def frontend(path:str):
            target=(dist/path).resolve()
            if target.is_relative_to(dist.resolve()) and target.is_file():return FileResponse(target)
            if path.startswith('api/'):raise HTTPException(404)
            return FileResponse(dist/'index.html')
    return app


app=create_app()
