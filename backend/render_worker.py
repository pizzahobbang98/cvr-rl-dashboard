"""Offline rendering of saved joint states. Never loads or calls a learned policy."""
from pathlib import Path
import json
import sys
import time
import traceback
import xml.etree.ElementTree as ET
import numpy as np
from .core import Store,digest,uid
from .render_device import check_device, select_cpu_device, verify_worker


def render_job(job_path):
    job_path=Path(job_path);job=json.loads(job_path.read_text());started=time.perf_counter()
    def update(**values):
        job.update(values);temporary=job_path.with_suffix('.tmp');temporary.write_text(json.dumps(job,ensure_ascii=False));temporary.replace(job_path)
    try:
        device=job['request'].get('device','cpu')
        verify_worker(device)
        # With multiple Mesa devices MUJOCO_GL=egl alone can select hardware first.
        cpu_index=select_cpu_device() if device=='cpu' else None
        import mujoco as mj
        from OpenGL import GL
        import imageio.v2 as imageio
        store=Store(Path(job['data_root']));run=store.run(job['run_id']);source=run['replay'];request=job['request']
        for key in ['scene','state']:
            path=Path(source[key]).resolve()
            if not path.is_relative_to(Path(source['asset_root']).resolve()) or digest(path)!=source[key+'_sha256']:raise ValueError('재생 원본 경로 또는 SHA256이 바뀌었습니다.')
        for relative,sha in source.get('asset_hashes',{}).items():
            path=(Path(source['asset_root'])/relative).resolve()
            if not path.is_relative_to(Path(source['asset_root']).resolve()) or digest(path)!=sha:raise ValueError('장면 자산 SHA256이 바뀌었습니다.')
        # Only a self-contained MJCF copy is allowed: no includes/plugins/external assets.
        xml=ET.parse(source['scene'])
        if xml.findall('.//include') or xml.findall('.//plugin'):raise ValueError('외부 include/plugin을 포함한 장면은 허용하지 않습니다.')
        for element in xml.iter():
            for name in ['file','meshdir','texturedir']:
                if element.get(name):
                    candidate=(Path(source['scene']).parent/element.get(name)).resolve()
                    compiler=xml.find('compiler')
                    if name=='file' and element.tag=='mesh' and compiler is not None:candidate=(Path(source['scene']).parent/compiler.get('meshdir','')/element.get(name)).resolve()
                    if not candidate.is_relative_to(Path(source['asset_root']).resolve()):raise ValueError('장면 자산이 실행 폴더 밖입니다.')
        with np.load(source['state'],allow_pickle=False) as archive:
            steps=archive['steps'];times=archive['times'];root=archive['root_wxyz'];positions=archive['positions'];joint_names=archive['joint_names'].tolist()
        selected=np.flatnonzero((steps>=request['start_step'])&(steps<=request['end_step']))
        if len(selected)<2:raise ValueError('재생할 상태 표본이 부족합니다.')
        # Sample recorded poses at the requested playback cadence, preserving source times.
        timeline=np.arange(times[selected[0]],times[selected[-1]]+1e-8,1/request['fps'])
        indices=np.searchsorted(times,timeline);indices=np.clip(indices,selected[0],selected[-1])
        model=mj.MjModel.from_xml_path(source['scene']);data=mj.MjData(model)
        if model.nq<7:raise ValueError('이 adapter는 free-root + named joints 상태를 사용합니다.')
        model.vis.global_.offwidth=max(model.vis.global_.offwidth,request['width']);model.vis.global_.offheight=max(model.vis.global_.offheight,request['height'])
        addresses={name:model.jnt_qposadr[mj.mj_name2id(model,mj.mjtObj.mjOBJ_JOINT,name)] for name in joint_names if mj.mj_name2id(model,mj.mjtObj.mjOBJ_JOINT,name)>=0}
        if len(addresses)!=len(joint_names):raise ValueError('기록의 관절과 MJCF 관절 이름이 다릅니다.')
        highlighted=set(request['highlight_joints'])
        for geom_id in range(model.ngeom):
            body_id=model.geom_bodyid[geom_id]
            # Highlight each selected joint's child body; do not recolor the floor.
            if any(model.jnt_bodyid[mj.mj_name2id(model,mj.mjtObj.mjOBJ_JOINT,name)]==body_id for name in highlighted):
                model.geom_matid[geom_id]=-1;model.geom_rgba[geom_id]=[1,.45,.12,1]
        camera=mj.MjvCamera();camera.distance=2.8;camera.azimuth=135;camera.elevation=-18
        output=store.root/'exports'/f'replay-{job["id"]}.mp4'
        encoder_args=['-threads','1'] if device=='cpu' else []
        with mj.Renderer(model,request['height'],request['width']) as renderer:
            driver=check_device(device,(GL.glGetString(GL.GL_RENDERER) or b'').decode('ascii','replace'))
            update(status='rendering',progress=0,renderer=driver,cpu_egl_index=cpu_index)
            with imageio.get_writer(output,fps=request['fps'],codec='libx264',quality=8,
                                    output_params=encoder_args,macro_block_size=2) as writer:
                for counter,index in enumerate(indices):
                    data.qpos[:7]=root[index]
                    for column,name in enumerate(joint_names):data.qpos[addresses[name]]=positions[index,column]
                    mj.mj_forward(model,data)
                    camera.lookat[:]=data.qpos[:3];camera.lookat[2]=.5
                    renderer.update_scene(data,camera);writer.append_data(renderer.render())
                    if counter%25==0:update(progress=counter/len(indices))
        media={'id':uid(run['id'],output,digest(output)),'source':'MuJoCo','label':'선택 구간 · 다시 렌더한 영상','env':request['env'],'episode':request['episode'],'start_time':float(times[selected[0]]),'duration':len(indices)/request['fps'],'fps':request['fps'],'playback_rate':1,'alignment':'recorded_state','frame_times':[float(times[index]) for index in indices],'file':store.register_file(run['policy_id'],output),'highlight_joints':list(highlighted)}
        media.update(renderer=driver,device=device)
        store.add_media(run['id'],media)
        update(status='complete',progress=1,media=media,elapsed_seconds=time.perf_counter()-started)
    except BaseException as exc:
        traceback.print_exc();update(status='failed',error=str(exc),elapsed_seconds=time.perf_counter()-started)

if __name__=='__main__':render_job(sys.argv[1])
