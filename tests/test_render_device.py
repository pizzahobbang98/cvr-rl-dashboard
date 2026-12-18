import os
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, HTTPException

from backend import experience, render_device
from backend.core import Store


def mesa(tmp_path, monkeypatch):
    path=tmp_path/'mesa.json'
    path.write_text(json.dumps({'ICD':{'library_path':'libEGL_mesa.so.0'}}))
    monkeypatch.setattr(render_device,'MESA_EGL',path)
    return path


def test_cpu_mode_is_child_only_and_checks_driver(monkeypatch,tmp_path):
    path=mesa(tmp_path,monkeypatch)
    monkeypatch.setenv('CUDA_VISIBLE_DEVICES','2')
    monkeypatch.setenv('MUJOCO_EGL_DEVICE_ID','1')
    original=dict(os.environ)
    cpu=render_device.worker_environment()
    assert cpu['__EGL_VENDOR_LIBRARY_FILENAMES']==str(path)
    assert cpu['LIBGL_ALWAYS_SOFTWARE']=='1' and cpu['CUDA_VISIBLE_DEVICES']==''
    assert cpu['GALLIUM_DRIVER']=='llvmpipe' and cpu['LP_NUM_THREADS']=='1'
    assert 'MUJOCO_EGL_DEVICE_ID' not in cpu
    with pytest.raises(RuntimeError):
        render_device.verify_worker('cpu')
    assert render_device.check_device('cpu','llvmpipe (LLVM)')=='llvmpipe (LLVM)'
    for unexpected in ['','GPU','unknown','not llvmpipe']:
        with pytest.raises(RuntimeError):
            render_device.check_device('cpu',unexpected)
    assert render_device.worker_environment('auto')['CUDA_VISIBLE_DEVICES']=='2'
    assert original==dict(os.environ)


@pytest.mark.parametrize('index', [0, 1, 3])
def test_software_device_is_selected_by_capability_not_position(tmp_path,monkeypatch,index):
    mesa(tmp_path,monkeypatch)
    monkeypatch.setenv('MUJOCO_EGL_DEVICE_ID','9')
    child=render_device.worker_environment('cpu')
    monkeypatch.setattr(render_device, 'os', SimpleNamespace(environ=child))
    flags=[b'EGL_EXT_device_drm', b'EGL_MESA_device_software_extra', b'']
    flags.insert(index,b'EGL_EXT_device_drm_render_node EGL_MESA_device_software')
    monkeypatch.setattr(render_device,'_device_extensions',lambda:flags)
    assert render_device.select_cpu_device()==index
    assert child['MUJOCO_EGL_DEVICE_ID']==str(index)
    assert os.environ['MUJOCO_EGL_DEVICE_ID']=='9'


@pytest.mark.parametrize('flags', [[], [b'EGL_EXT_device_drm',b''], [b'EGL_MESA_device_software_extra']])
def test_never_fall_back_to_hardware(monkeypatch,flags):
    monkeypatch.delenv('MUJOCO_EGL_DEVICE_ID',raising=False)
    monkeypatch.setattr(render_device,'_device_extensions',lambda:flags)
    with pytest.raises(RuntimeError,match='CPU 전용 장치'):
        render_device.select_cpu_device()
    assert 'MUJOCO_EGL_DEVICE_ID' not in os.environ


def test_unavailable_device_query_fails_before_rendering(monkeypatch):
    def unavailable():
        raise OSError('no EGL')
    monkeypatch.setattr(render_device,'_device_extensions',unavailable)
    with pytest.raises(RuntimeError,match='장치 정보'):
        render_device.select_cpu_device()
    with pytest.raises(RuntimeError,match='응답 없음'):
        render_device.check_device('cpu','')


def test_missing_or_wrong_mesa_never_enables_auto_mode(monkeypatch,tmp_path):
    path=mesa(tmp_path,monkeypatch)
    path.unlink()
    with pytest.raises(RuntimeError):
        render_device.worker_environment()
    path.write_text(json.dumps({'ICD':{'library_path':'other.so'}}))
    with pytest.raises(RuntimeError):
        render_device.worker_environment()


def test_cpu_route_never_starts_an_automatic_job(tmp_path,monkeypatch):
    path=mesa(tmp_path,monkeypatch)
    store=Store(tmp_path/'demo')
    store.save_run(dict(id='sample',policy_id='sample',replay={'env':'0','episode':'0'}),
                   {'_step':[0,1], '_time':[0.,.02], '_env':['0','0'], '_episode':['0','0']})
    app=FastAPI()
    experience.install(app,store,None,lambda run,env,episode:(env,episode))
    routes={route.path:route.endpoint for route in app.routes}
    post=routes['/api/runs/{run_id}/render/cpu']
    spawns=[]
    def launch(command,**opts):
        spawns.append(opts['env'])
        return SimpleNamespace(poll=lambda:0)
    monkeypatch.setattr(experience.subprocess,'Popen',launch)
    with pytest.raises(HTTPException) as error:
        post('sample',experience.Render(end_step=1,device='auto'))
    assert error.value.status_code==400 and not spawns
    req=experience.Render(end_step=1)
    assert req.device=='cpu'
    assert post('sample',req)['status']=='queued'
    assert spawns[0]['GALLIUM_DRIVER']=='llvmpipe'
    path.unlink()
    with pytest.raises(HTTPException) as error:
        post('sample',req)
    assert error.value.status_code==503 and len(spawns)==1


def test_saved_state_mp4_uses_software_renderer(tmp_path):
    if not render_device.MESA_EGL.is_file():
        pytest.skip('Mesa EGL is not available')
    from importlib.util import find_spec
    if find_spec('mujoco') is None:
        pytest.skip('MuJoCo is not installed')
    pytest.importorskip('imageio_ffmpeg')
    from backend.lab_doctor import video_check
    assert 'llvmpipe' in video_check(tmp_path).lower()
    job=json.loads((tmp_path/'job.json').read_text())
    assert isinstance(job['cpu_egl_index'],int) and job['cpu_egl_index']>=0
    assert job['media']['device']=='cpu'
    assert job['media']['frame_times']==[0.,.1,.2]
    assert Path(job['media']['file']['path']).is_relative_to(tmp_path)


def test_rrd_points_and_timeline_roundtrip(tmp_path):
    pytest.importorskip('rerun')
    from backend.lab_doctor import recording_check
    assert '프레임 17' in recording_check(tmp_path)
