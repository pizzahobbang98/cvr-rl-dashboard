"""Read-only Gazebo capture. Run with the system Python and Gazebo bindings.

The RGB stream uses the sensor's native simulation timestamps. The overview
captures the Gazebo client window and associates each frame with the latest
received world clock (render latency is not measured). Neither path steps or
controls the simulator. Pose samples retain their own native timestamps.
"""
import argparse
import json
import signal
import subprocess
import threading
import time
from pathlib import Path

import numpy as np
from gz.msgs10.clock_pb2 import Clock
from gz.msgs10.image_pb2 import Image
from gz.msgs10.pose_v_pb2 import Pose_V
from gz.transport13 import Node


class Movie:
    def __init__(self, path, width, height, fps):
        self.path=Path(path); self.fps=fps; self.times=[]; self.ages=[]
        self.process=subprocess.Popen(['ffmpeg','-nostdin','-y','-loglevel','error',
            '-f','rawvideo','-pixel_format','rgb24','-video_size',f'{width}x{height}',
            '-framerate',str(fps),'-i','pipe:0','-an','-c:v','libx264','-preset','veryfast',
            '-crf','23','-pix_fmt','yuv420p','-movflags','+faststart',str(path)],stdin=subprocess.PIPE)

    def write(self, rgb, stamp, age=None):
        if self.times and stamp<=self.times[-1]:return
        self.process.stdin.write(np.ascontiguousarray(rgb).tobytes())
        self.times.append(float(stamp)); self.ages.append(age)

    def finish(self, label, mapping):
        self.process.stdin.close()
        if self.process.wait(timeout=30):raise RuntimeError('ffmpeg encoding failed')
        if not self.times:raise RuntimeError('No source frames received')
        return {'path':self.path.name,'source':'Gazebo','label':label,'env':'0','episode':'0',
            'fps':self.fps,'duration':len(self.times)/self.fps,'start_time':self.times[0],
            'frame_times':self.times,'playback_rate':1,'time_mapping':mapping,
            'clock_receive_age_s':self.ages if any(a is not None for a in self.ages) else None}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--window',type=lambda s:int(s,0),required=True)
    parser.add_argument('--world',default='nongps_room')
    parser.add_argument('--model',default='x500_depth_0')
    parser.add_argument('--fps',type=int,default=30)
    parser.add_argument('--max-seconds',type=float,default=300)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    import gi
    gi.require_version('Gdk','3.0');gi.require_version('GdkX11','3.0')
    from gi.repository import Gdk,GdkX11
    display=Gdk.Display.get_default()
    window=GdkX11.X11Window.foreign_new_for_display(display,args.window)
    window.move_resize(80,60,1280,900);window.set_keep_above(True);display.flush()
    time.sleep(.5)
    # Omit the entity inspector and toolbar; capture the actual scene viewport.
    # Query the X server after resize; the foreign window's cached size may be stale.
    _,_,win_width,win_height=window.get_geometry()
    width=(win_width-420)//2*2;height=(win_height-190)//2*2
    overview=Movie(args.output/'gazebo-overview.mp4',width,height,args.fps)
    rgb_movie=None;lock=threading.Lock();done=threading.Event();latest=[None,None];errors=[]
    pose_file=(args.output/'gazebo-pose.jsonl').open('w');last_pose=[-float('inf')]
    signal.signal(signal.SIGINT,lambda *_:done.set());signal.signal(signal.SIGTERM,lambda *_:done.set())
    node=Node()
    def clock(m):latest[:]=[m.sim.sec+m.sim.nsec*1e-9,time.monotonic()]
    def image(m):
        nonlocal rgb_movie
        if done.is_set():return
        try:
            stamp=m.header.stamp.sec+m.header.stamp.nsec*1e-9
            with lock:
                if rgb_movie and stamp-rgb_movie.times[-1]<1/args.fps:return
                if m.pixel_format_type!=3:raise ValueError(f'Expected RGB_INT8, got {m.pixel_format_type}')
                rgb=np.frombuffer(m.data,dtype=np.uint8).reshape(m.height,m.step)[:,:m.width*3].reshape(m.height,m.width,3)
                if rgb_movie is None:rgb_movie=Movie(args.output/'gazebo-camera.mp4',m.width,m.height,args.fps)
                rgb_movie.write(rgb,stamp)
        except Exception as exc:errors.append(str(exc));done.set()
    def pose(m):
        if done.is_set():return
        stamp=m.header.stamp.sec+m.header.stamp.nsec*1e-9
        if stamp<=last_pose[0]:return
        rotors={p.name:[p.orientation.x,p.orientation.y,p.orientation.z,p.orientation.w]
                for p in m.pose if p.name in ['rotor_0','rotor_1','rotor_2','rotor_3']}
        for p in m.pose:
            if p.name==args.model:
                pose_file.write(json.dumps({'t':stamp,'position':[p.position.x,p.position.y,p.position.z],
                    'quaternion_xyzw':[p.orientation.x,p.orientation.y,p.orientation.z,p.orientation.w],
                    'rotor_quaternion_xyzw':rotors})+'\n')
                pose_file.flush();last_pose[0]=stamp;break
    topics=[('/world/'+args.world+'/clock',Clock,clock),('/camera',Image,image),
        ('/world/'+args.world+'/dynamic_pose/info',Pose_V,pose)]
    for topic,typ,cb in topics:
        if not node.subscribe(typ,topic,cb):raise RuntimeError('Subscription failed: '+topic)
    deadline=time.monotonic()+args.max_seconds
    print('Capturing overview, native RGB camera and world pose',flush=True)
    try:
        while time.monotonic()<deadline and not done.is_set() and not (args.output/'STOP').exists():
            begin=time.monotonic();stamp,received=latest
            if stamp is not None and (not overview.times or stamp>overview.times[-1]):
                pixbuf=Gdk.pixbuf_get_from_window(window,0,150,width,height)
                if pixbuf is None:raise RuntimeError('Gazebo window is unavailable')
                pixels=np.frombuffer(pixbuf.get_pixels(),dtype=np.uint8).reshape(height,pixbuf.get_rowstride())
                overview.write(pixels[:,:width*pixbuf.get_n_channels()].reshape(height,width,-1)[:,:,:3],stamp,begin-received)
            done.wait(max(0,1/args.fps-(time.monotonic()-begin)))
    finally:
        done.set()
        for topic,_,_ in topics:node.unsubscribe(topic)
        window.set_keep_above(False);display.flush();pose_file.close()
        with lock:
            media=[overview.finish('외부 시점 · Gazebo 화면 (수신 clock 기준)','per_frame_received_world_clock')]
            if rgb_movie:media.append(rgb_movie.finish('기체 RGB 카메라 · 센서 원본 시각','per_frame_sensor_header'))
        (args.output/'capture.json').write_text(json.dumps({'media':media,'errors':errors,
            'overview_alignment_note':'프레임 캡처 직전 수신한 world clock. GUI 렌더 지연은 미측정.',
            'camera_alignment_note':'Gazebo Image.header.stamp 원본 시뮬레이션 시각.'},ensure_ascii=False))
    if errors:raise RuntimeError('; '.join(errors))
    print('Saved',[(m['path'],len(m['frame_times'])) for m in media],flush=True)


if __name__=='__main__':main()
