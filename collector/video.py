"""Opt-in periodic/event RGB clips; encoding runs off the caller's thread.

Supply an existing rendered RGB frame. This helper never renders an environment,
steps a simulator, runs a policy, connects to a robot, or starts Isaac Sim.
"""
from pathlib import Path
import queue
import threading
import uuid


class VideoCapture:
    def __init__(self,recorder,*,source,fps=25,interval_steps=1000,clip_frames=100,env_id='0',episode_id='0',capacity=16):
        if min(fps,interval_steps,clip_frames,capacity)<=0 or fps>120 or clip_frames>1500 or capacity>64:raise ValueError('capture 설정은 양수여야 합니다.')
        self.recorder=recorder;self.source=source;self.fps=fps;self.interval=interval_steps;self.length=clip_frames
        self.env=str(env_id);self.episode=str(episode_id);self.queue=queue.Queue(maxsize=capacity)
        self.closed=False;self.active=False;self.captured=0;self.dropped=0;self.errors=[];self.clip=None
        self.thread=threading.Thread(target=self._work,name='cvr-video-encoder',daemon=True);self.thread.start()

    def capture(self,*,step,time_s,rgb,trigger=False):
        """Copy a selected existing RGB frame. Returns False on back pressure.

        Call at the desired fps, outside hard real-time loops. Intervals use the
        caller's step; trigger=True starts an event clip. No pre-event buffer.
        """
        if self.closed:return False
        import numpy as np
        frame=np.asarray(rgb)
        if frame.ndim!=3 or frame.shape[2]!=3 or frame.dtype!=np.uint8:raise ValueError('RGB uint8 H×W×3 프레임이 필요합니다.')
        if frame.shape[0]*frame.shape[1]>1920*1080:raise ValueError('최대 1920×1080 프레임입니다.')
        if not self.active:
            if not trigger and step%self.interval:return False
            self.clip=uuid.uuid4().hex;self.active=True;self.captured=0
        final=self.captured+1>=self.length
        try:self.queue.put_nowait((self.clip,float(time_s),frame.copy(),final))
        except queue.Full:self.dropped+=1;return False
        self.captured+=1
        if final:self.active=False
        return True

    def _work(self):
        import imageio.v2 as imageio
        import hashlib
        writer=None;current=None;times=[];path=None
        def finish():
            nonlocal writer,path,times
            if writer is None:return
            writer.close();writer=None
            try:
                if self.recorder.closed:raise RuntimeError('Recorder보다 VideoCapture를 먼저 종료하세요.')
                if self.recorder.total_bytes+self.recorder.asset_bytes+path.stat().st_size>self.recorder.max_bytes:raise ValueError('영상 저장 한도 초과')
                relative=path.relative_to(self.recorder.root)
                self.recorder.asset_bytes+=path.stat().st_size
                with self.recorder.manifest_lock:
                    self.recorder.manifest['media'].append({'path':str(relative),'source':self.source,'label':'자동 수집 클립','env':self.env,'episode':self.episode,'fps':self.fps,'duration':len(times)/self.fps,'start_time':times[0],'frame_times':times.copy(),'playback_rate':1,'alignment':'per_frame_source_time','sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
                    self.recorder._save_manifest()
            except Exception as exc:self.errors.append(str(exc));self.closed=True;path.unlink(missing_ok=True)
            times=[]
        try:
            while True:
                item=self.queue.get()
                if item is None:break
                clip,time_s,frame,final=item
                if clip!=current:
                    finish();current=clip;path=self.recorder.root/'media'/f'auto-{clip}.mp4';path.parent.mkdir(exist_ok=True)
                    writer=imageio.get_writer(path,fps=self.fps,codec='libx264',macro_block_size=2)
                if times and time_s<=times[-1]:raise ValueError('프레임의 실행 시간은 증가해야 합니다.')
                writer.append_data(frame);times.append(time_s)
                if len(times)%10==0 and path.exists() and self.recorder.total_bytes+self.recorder.asset_bytes+path.stat().st_size>self.recorder.max_bytes:raise ValueError('영상 저장 한도 초과')
                if final:finish();current=None
        except Exception as exc:self.errors.append(str(exc));self.closed=True
        finally:finish()

    def close(self):
        self.closed=True
        if self.thread.is_alive():
            while self.thread.is_alive():
                try:self.queue.put(None,timeout=.5);break
                except queue.Full:continue
            self.thread.join(timeout=30)
            if self.thread.is_alive():raise RuntimeError('영상 encoder가 아직 종료 중입니다.')
        with self.recorder.manifest_lock:
            self.recorder.manifest['metadata']['video_capture']={'source':self.source,'dropped_frames':self.dropped,'errors':self.errors[-8:]}
            self.recorder._save_manifest()

    def __enter__(self):return self
    def __exit__(self,*args):self.close()
