"""Read-only package checks and an optional CPU-only, temporary media round trip."""
from __future__ import annotations

import argparse
from importlib import metadata
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from .render_device import worker_environment

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ('rerun-sdk', 'mujoco', 'imageio', 'imageio-ffmpeg')


def packages():
    lock = ROOT/'requirements.lock'
    pins = {}
    if lock.exists():
        for line in lock.read_text().splitlines():
            key,_,value = line.partition('==')
            pins[key.lower()] = value
    for package in PACKAGES:
        try:
            dist = metadata.distribution(package)
            local = Path(dist.locate_file('')).resolve().is_relative_to(Path(sys.prefix).resolve())
            yield package, dist.version, pins.get(package), local
        except metadata.PackageNotFoundError:
            yield package, None, pins.get(package), False


def recording_check(folder):
    import rerun as rr
    from .rerun_compat import RrdReader
    path = folder/'sample.rrd'
    with rr.RecordingStream('dashboard-test') as stream:
        stream.save(path)
        stream.set_time('sample_frame',sequence=17)
        points = [[0.,0.,0.],[1.,2.,3.]]
        stream.log('sample', rr.Points3D(points))
    rows = []
    for chunk in RrdReader(path).stream().to_chunks():
        if chunk.entity_path.strip('/')!='sample':
            continue
        batch = chunk.to_record_batch()
        rows.extend(zip(batch['sample_frame'].to_pylist(), batch['Points3D:positions'].to_pylist()))
    if rows!=[(17,points)]:
        raise RuntimeError('저장 전후의 프레임 번호 또는 3D 좌표가 다릅니다.')
    return '합성 3D 기록 · 프레임 17과 점 2개의 좌표 일치'


def video_check(folder):
    """Use the dashboard worker with three recorded poses. No physics rollout."""
    import imageio_ffmpeg
    import numpy as np
    from .core import Store, digest
    store = Store(folder/'temporary-db')
    xml, state = folder/'sample.xml',folder/'poses.npz'
    xml.write_text('<mujoco><worldbody><body><freejoint/>'
                   '<geom type="box" size=".35 .12 .12" rgba=".1 .7 .8 1"/>'
                   '</body></worldbody></mujoco>')
    np.savez(state, steps=np.arange(3), times=np.array([0.,.1,.2]),
             root_wxyz=np.array([[0,0,h,1,0,0,0] for h in (.25,.5,.75)]),
             positions=np.empty((3,0)),joint_names=np.array([],dtype=str))
    replay = dict(asset_root=str(folder),scene=str(xml),scene_sha256=digest(xml),
                  state=str(state),state_sha256=digest(state))
    store.save_run(dict(id='sample',policy_id='sample',replay=replay))
    job = folder/'job.json'
    job.write_text(json.dumps(dict(id='test',run_id='sample',data_root=str(store.root),
        request=dict(env='0',episode='0',start_step=0,end_step=2,fps=10,width=640,height=360,
                     device='cpu',highlight_joints=[]))))
    env = worker_environment()
    env['POLICY_INSPECTOR_DATA'] = str(store.root)
    child = subprocess.run([sys.executable,'-B','-m','backend.render_worker',str(job)],
                           cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=45)
    result = json.loads(job.read_text())
    if child.returncode or result.get('status')!='complete':
        raise RuntimeError(result.get('error') or '영상 생성 프로세스를 확인하세요.')
    media = store.run('sample')['media'][0]
    path = Path(media['file']['path'])
    frames = imageio_ffmpeg.read_frames(str(path),input_params=['-threads','1'])
    header = next(frames)
    images = list(frames)
    if (header['size']!=(640,360) or len(images)!=3 or len(set(images))!=3
            or not header['codec'].startswith('h264') or 'llvmpipe' not in media['renderer'].lower()):
        raise RuntimeError('영상 형식, 프레임 또는 렌더링 장치를 확인하세요.')
    return (f"H.264 MP4 640×360 · 서로 다른 3프레임 확인 · CPU 전용 EGL 장치 {result['cpu_egl_index']}번"
            f" · {media['renderer']}")


def main():
    parser = argparse.ArgumentParser(description='로컬 시각화 환경 확인')
    parser.add_argument('--smoke',action='store_true',help='임시 합성 기록과 CPU 영상 저장·재생 검사')
    args = parser.parse_args()
    failed = False
    for name,installed,pin,local in packages():
        location = ('현재 환경' if local else '상속한 패키지') if installed else '미설치'
        difference = f' · 권장 버전 {pin}' if pin and pin!=installed else ''
        print(f'{name} {installed or ""} · {location}{difference}',flush=True)
        if name=='rerun-sdk' and installed and installed!='0.37.0':
            print('이 조합은 --smoke로 좌표와 프레임 번호 보존을 확인하세요.')
        failed |= not bool(installed)
    if args.smoke:
        with TemporaryDirectory(prefix='dashboard-media-') as temp:
            folder=Path(temp)
            # These apply only to this CLI process and its private child.
            os.environ.update(RERUN_ANALYTICS_ENABLED='false',RERUN_DISABLE_ANALYTICS='1',
                              XDG_CONFIG_HOME=str(folder/'config'),XDG_CACHE_HOME=str(folder/'cache'),
                              XDG_DATA_HOME=str(folder/'share'),CUDA_VISIBLE_DEVICES='',RAYON_NUM_THREADS='1')
            for name,check in [('Rerun',recording_check),('MuJoCo',video_check)]:
                try:
                    print(name,check(folder),flush=True)
                except Exception as exc:
                    failed=True
                    print(name,'검사 실패 ·',str(exc),file=sys.stderr)
    return int(failed)


if __name__=='__main__':
    sys.exit(main())
