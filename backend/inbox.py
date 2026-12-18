"""Opt-in local inbox. Identity must be explicit and a model digest must match."""
from pathlib import Path
import json
import threading
from pydantic import BaseModel
from .core import read_config,digest

class WatchSetting(BaseModel):
    enabled:bool


def install(app,store):
    root=store.root/'inbox';root.mkdir(exist_ok=True);settings=store.root/'inbox-settings.json'
    enabled=json.loads(settings.read_text()).get('enabled',False) if settings.exists() else False
    state={'enabled':enabled,'path':str(root),'connected':0,'last_error':None};stop=threading.Event();seen={}
    def scan():
        for folder in sorted(root.iterdir())[:100]:
            if not folder.is_dir() or not folder.resolve().is_relative_to(root.resolve()):continue
            manifest=next((folder/name for name in ['session.json','recording.json'] if (folder/name).is_file()),None)
            if not manifest:continue
            stamp=digest(manifest)
            if seen.get(str(manifest))==stamp:continue
            try:
                doc=read_config(manifest);policy=store.policy(doc['policy_id'])
                from .identity import session_policy
                expected=session_policy(policy,doc).get('model_source',{}).get('sha256')
                if not expected or expected!=doc.get('model_sha256'):raise ValueError('정책 모델 SHA256 일치가 필요합니다.')
                with store.lock:
                    if manifest.name=='session.json':
                        from .sessions import import_session
                        import_session(store,folder)
                    else:
                        from .recordings import import_recording
                        import_recording(store,folder,policy['id'])
                seen[str(manifest)]=stamp;state['connected']+=1;state['last_error']=None
            except Exception as exc:state['last_error']=f'{folder.name}: {str(exc)}'
    def work():
        while not stop.wait(2):
            if state['enabled']:scan()
    worker=threading.Thread(target=work,name='cvr-local-inbox',daemon=True)
    app.router.add_event_handler('startup',worker.start)
    def shutdown():stop.set();worker.join(timeout=3)
    app.router.add_event_handler('shutdown',shutdown)
    @app.get('/api/inbox')
    def status():return state
    @app.post('/api/inbox')
    def setting(body:WatchSetting):
        state['enabled']=body.enabled;settings.write_text(json.dumps({'enabled':body.enabled}));return state
