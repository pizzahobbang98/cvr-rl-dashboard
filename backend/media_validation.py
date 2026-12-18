"""Validate decoded video and its declared mapping before catalog mutations."""
import math
import subprocess
from pathlib import Path


def validate_media(path,entry,clock):
    path=Path(path)
    if path.suffix.lower() not in ['.mp4','.webm']:raise ValueError('지원하지 않는 영상 형식입니다.')
    try:
        fps,duration,start,rate=[float(entry.get(k,default)) for k,default in [('fps',0),('duration',0),('start_time',0),('playback_rate',1)]]
        if not all(math.isfinite(v) for v in [fps,duration,start,rate]) or not 0<fps<=240 or not 0<duration<=86400 or not 0<rate<=16:raise ValueError()
    except (ValueError,TypeError):raise ValueError('영상 fps·길이·시작 시각·배율을 확인하세요.')
    frames=entry.get('frame_times') or []
    if not isinstance(frames,list) or any(not isinstance(t,(int,float)) or not math.isfinite(t) for t in frames) or any(b<=a for a,b in zip(frames,frames[1:])):raise ValueError('영상 프레임 시간은 유한하며 증가해야 합니다.')
    try:
        import imageio_ffmpeg
        reader=imageio_ffmpeg.read_frames(str(path));meta=next(reader);reader.close()
        result=subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),'-v','error','-xerror','-i',str(path),'-map','0:v:0','-an','-sn','-dn','-f','null','-','-progress','pipe:1'],capture_output=True,text=True,timeout=90)
        decoded=max([int(line.split('=',1)[1]) for line in result.stdout.splitlines() if line.startswith('frame=')],default=0)
        if result.returncode or not decoded:raise ValueError('영상 디코딩에 실패했습니다.')
    except ImportError:raise ValueError('영상 검증에 imageio-ffmpeg가 필요합니다. media 의존성을 설치하세요.')
    except (OSError,RuntimeError,StopIteration,subprocess.TimeoutExpired) as exc:raise ValueError('영상 디코딩을 확인할 수 없습니다.') from exc
    actual_fps=float(meta['fps']);actual_duration=decoded/actual_fps
    if abs(actual_fps-fps)>max(.02,fps*.001):raise ValueError('선언한 fps가 실제 영상과 다릅니다.')
    if abs(actual_duration-duration)>max(.025,1/fps+.001):raise ValueError('선언한 길이가 실제 영상과 다릅니다.')
    if frames and len(frames)!=decoded:raise ValueError('영상 프레임 시간 개수가 실제 디코딩 프레임 수와 다릅니다.')
    if frames and abs(frames[0]-start)>.001:raise ValueError('영상 시작 시각과 첫 프레임 시각이 다릅니다.')
    times=[t for _,t in clock if t is not None]
    if len(times)!=len(clock) or not times or any(b<=a for a,b in zip(times,times[1:])):raise ValueError('영상 연결에는 같은 에피소드의 증가하는 원본 시각이 필요합니다.')
    end=frames[-1] if frames else start+(decoded-1)/fps*rate
    # Each displayed frame must belong to this trace; partial clips are fine.
    if start<times[0]-.011 or end>times[-1]+.011:raise ValueError('영상의 원본 시각 구간이 신호 기록 범위를 벗어났습니다.')
    return {'status':'decoded_and_time_range_verified','decoded_frames':decoded,'fps':actual_fps,'duration':actual_duration,'source_start':start,'source_end':end}
