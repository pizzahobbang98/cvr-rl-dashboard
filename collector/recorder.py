"""Opt-in recorder. No viewer, simulator, network or ML dependency is imported."""
from __future__ import annotations

import json
import math
import queue
import threading
import time
import uuid
from pathlib import Path


def plain(value):
    if hasattr(value,'detach'): value=value.detach().cpu().numpy()
    if hasattr(value,'tolist'): value=value.tolist()
    if isinstance(value,dict):return {str(k):plain(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [plain(v) for v in value]
    if isinstance(value,float) and not math.isfinite(value):return None
    if value is None or isinstance(value,(int,float,bool,str)):return value
    raise TypeError(f'지원하지 않는 기록 값: {type(value).__name__}')


class Recorder:
    """Record existing computation results; never calls policy.forward/env.step itself.

    `reward_terms` must contain final per-transition contributions, not raw rates.
    Keep this object outside a robot's hard real-time control loop.
    """
    def __init__(self,directory,*,policy_id=None,policy_name='Recorded policy',checkpoint=None,
                 capacity=256,chunk_size=64,max_bytes=1024**3,sample_every=1,metadata=None,model_sha256=None,signal_specs=None,robot=None,execution_identity=None):
        if capacity<1 or chunk_size<1 or max_bytes<1 or sample_every<1:
            raise ValueError('capacity/chunk_size/max_bytes/sample_every는 양수여야 합니다.')
        self.root=Path(directory).expanduser().resolve();self.root.mkdir(parents=True,exist_ok=True)
        if (self.root/'recording.json').exists():raise ValueError('기존 recording 폴더에 덮어쓸 수 없습니다.')
        self.manifest={'schema_version':1,'run_id':uuid.uuid4().hex,'policy_id':policy_id,'policy_name':policy_name,
                       'execution_identity':execution_identity,'checkpoint':checkpoint,'created_at':time.time(),'metadata':metadata or {},'sample_every':sample_every,'model_sha256':model_sha256,'signal_specs':signal_specs or {},'robot':robot,'media':[]}
        self.queue=queue.Queue(maxsize=capacity);self.chunk_size=chunk_size;self.max_bytes=max_bytes
        self.sample_every=max(1,sample_every);self.seen=0;self.written=0;self.dropped=0;self.errors=[]
        self.total_bytes=0;self.asset_bytes=0;self.closed=False;self.writer_complete=False;self.stop=threading.Event();self.hooks=[];self.activations={};self.gradients={}
        self.manifest_lock=threading.RLock()
        self._save_manifest()
        self.worker=threading.Thread(target=self._write,name='policy-inspector-writer',daemon=True);self.worker.start()

    def _save_manifest(self):
        with self.manifest_lock:
            self._write_manifest()

    def _write_manifest(self):
        doc=self.manifest|{'written':self.written,'dropped':self.dropped,'errors':self.errors[-8:],'closed':self.writer_complete,'bytes':self.total_bytes,'asset_bytes':self.asset_bytes,'max_bytes':self.max_bytes}
        tmp=self.root/'recording.json.tmp';tmp.write_text(json.dumps(doc,ensure_ascii=False,allow_nan=False));tmp.replace(self.root/'recording.json')

    def _error(self,message):
        self.errors.append(str(message));del self.errors[:-32]

    def record(self,*,step,env_id='0',episode_id='0',time_s=None,observations=None,policy_input=None,
               action=None,applied_action=None,reward=None,reward_terms=None,terminated=False,truncated=False,
               signals=None,sensors=None,policy_version=None,scope='transition'):
        if self.closed:return False
        self.seen+=1
        if (self.seen-1)%self.sample_every:return False
        try:
            item=plain({'step':int(step),'env_id':str(env_id),'episode_id':str(episode_id),'time_s':time_s,
                        'observations':observations,'policy_input':policy_input,'action':action,'applied_action':applied_action,
                        'reward':reward,'reward_terms':reward_terms or {},'terminated':bool(terminated),'truncated':bool(truncated),
                        'signals':signals or {},'activations':self.activations.copy(),'sensors':sensors or [],'policy_version':policy_version,'scope':scope})
            encoded=json.dumps(item,ensure_ascii=False,allow_nan=False)
            if len(encoded.encode())>8*1024*1024:raise ValueError('한 transition이 8 MiB를 초과합니다. 입력/activation을 선택해 줄이세요.')
            self.queue.put_nowait(encoded)
            return True
        except Exception as exc:
            self.dropped+=1
            if not isinstance(exc,queue.Full):self._error(exc)
            return False

    def record_update(self,*,update,metrics):
        return self.record(step=update,env_id='learner',episode_id='0',signals={'training':metrics,'gradients':self.gradients.copy()},scope='update')

    def attach(self,model,layer_names,*,capture_gradients=False):
        """Read selected module outputs. Model and buffers are not mutated.

        Copies to CPU may synchronize GPU work: select few modules and profile.
        The captured output belongs to the most recent forward, not a fresh pass.
        """
        wanted=set(layer_names)
        for name,module in model.named_modules():
            if name not in wanted:continue
            def hook(mod,args,output,layer=name):
                if self.closed:return
                try:
                    value=output[0] if isinstance(output,tuple) else output
                    value=value.detach()
                    if value.ndim>1:value=value[0]
                    value=value.flatten()
                    # Limit capture; a summary preserves actual source tensor shape.
                    sample=value[:1024].float().cpu().tolist()
                    self.activations[layer]={'sample':sample,'shape':list(output.shape) if hasattr(output,'shape') else [],'truncated':value.numel()>1024}
                except Exception as exc:self._error(f'{layer}: {exc}')
            self.hooks.append(module.register_forward_hook(hook))
        if capture_gradients:
            for name,parameter in model.named_parameters():
                if not parameter.requires_grad or not any(name==layer or name.startswith(layer+'.') for layer in wanted):continue
                def grad_hook(gradient,key=name):
                    try:self.gradients[key]={'norm':float(gradient.detach().float().norm().cpu()),'scope':'backward_pre_optimizer'}
                    except Exception as exc:self._error(exc)
                    return None
                self.hooks.append(parameter.register_hook(grad_hook))
        return self

    def save_array(self,name,array):
        import numpy as np
        if self.closed:raise RuntimeError('종료된 recorder입니다.')
        relative=Path('assets')/(uuid.uuid4().hex+'-'+Path(name).name+'.npy')
        path=self.root/relative;path.parent.mkdir(exist_ok=True)
        value=array.detach().cpu().numpy() if hasattr(array,'detach') else np.asarray(array)
        if value.dtype.hasobject:raise ValueError('object dtype 센서 배열은 지원하지 않습니다.')
        if self.total_bytes+self.asset_bytes+value.nbytes+1024>self.max_bytes:raise ValueError('기록 저장 한도를 넘는 센서 배열입니다.')
        np.save(path,value,allow_pickle=False);self.asset_bytes+=path.stat().st_size
        return str(relative)

    def add_media(self,path,*,source,env_id='0',episode_id='0',start_time=0,fps=30,duration,playback_rate=1,label='저장된 영상'):
        """Associate an already encoded clip from MuJoCo or Isaac RecordVideo.

        Invoke outside the control loop, after the encoder closes its file.
        Copying a large video consumes I/O; quotas include the video bytes.
        """
        import hashlib
        import shutil
        if self.closed:raise RuntimeError('종료된 recorder입니다.')
        path=Path(path).resolve()
        if path.suffix.lower() not in ['.mp4','.webm'] or not path.is_file():raise ValueError('MP4/WebM 영상이 필요합니다.')
        if fps<=0 or duration<=0 or playback_rate<=0:raise ValueError('시간 명세는 양수여야 합니다.')
        if self.total_bytes+self.asset_bytes+path.stat().st_size>self.max_bytes:raise ValueError('영상이 저장 한도를 초과합니다.')
        relative=Path('media')/(uuid.uuid4().hex+path.suffix.lower());destination=self.root/relative;destination.parent.mkdir(exist_ok=True)
        shutil.copy2(path,destination);self.asset_bytes+=destination.stat().st_size
        sha=hashlib.sha256(destination.read_bytes()).hexdigest()
        self.manifest['media'].append({'path':str(relative),'source':source,'env':str(env_id),'episode':str(episode_id),'start_time':start_time,'fps':fps,'duration':duration,'playback_rate':playback_rate,'label':label,'sha256':sha,'alignment':'collector_declared'})
        self._save_manifest()
        return str(relative)

    def _write(self):
        chunk=[];index=0;last=time.monotonic()
        def flush():
            nonlocal index,chunk,last
            if not chunk:return
            blob=('\n'.join(chunk)+'\n').encode()
            if self.total_bytes+self.asset_bytes+len(blob)>self.max_bytes:
                self.dropped+=len(chunk)
                message='저장 한도에 도달했습니다. 수집을 중지하세요.'
                if not self.errors or self.errors[-1]!=message:self._error(message)
                chunk=[];last=time.monotonic()
                try:self._save_manifest()
                except OSError:pass
                return
            try:
                target=self.root/f'chunk-{index:06d}.jsonl';tmp=target.with_suffix('.tmp')
                tmp.write_bytes(blob);tmp.replace(target)
                self.written+=len(chunk);self.total_bytes+=len(blob);index+=1
                self._save_manifest()
            except OSError as exc:self.dropped+=len(chunk);self._error(exc)
            chunk=[];last=time.monotonic()
        while not self.stop.is_set() or not self.queue.empty():
            try:chunk.append(self.queue.get(timeout=.2));self.queue.task_done()
            except queue.Empty:pass
            if len(chunk)>=self.chunk_size or time.monotonic()-last>1:flush()
        flush()
        self.writer_complete=True
        try:self._save_manifest()
        except OSError:pass

    def close(self):
        if self.closed:return
        self.closed=True
        for handle in self.hooks:handle.remove()
        self.hooks.clear();self.stop.set();self.worker.join(timeout=10)

    def __enter__(self):return self
    def __exit__(self,*args):self.close()
