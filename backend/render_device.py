"""Graphics configuration for a single offline video worker, never the web server."""
import json
import os
from pathlib import Path

MESA_EGL = Path('/usr/share/glvnd/egl_vendor.d/50_mesa.json')


def worker_environment(device='cpu'):
    env = os.environ.copy()
    if device == 'auto':
        return {**env, 'MUJOCO_GL':'egl'}
    if device != 'cpu':
        raise ValueError('렌더링 장치를 확인하세요.')
    try:
        lib = json.loads(MESA_EGL.read_text())['ICD']['library_path']
        if Path(lib).name != 'libEGL_mesa.so.0':
            raise ValueError
    except (OSError, KeyError, ValueError, TypeError) as exc:
        raise RuntimeError('Mesa EGL을 찾지 못했습니다. CPU 영상 생성을 시작하지 않았습니다.') from exc
    for key in ('DISPLAY','WAYLAND_DISPLAY','MUJOCO_EGL_DEVICE_ID','DRI_PRIME','MESA_LOADER_DRIVER_OVERRIDE',
                '__NV_PRIME_RENDER_OFFLOAD','__EGL_VENDOR_LIBRARY_DIRS','__GLX_VENDOR_LIBRARY_NAME'):
        env.pop(key,None)
    env.update(
        MUJOCO_GL='egl', PYOPENGL_PLATFORM='egl', EGL_PLATFORM='surfaceless',
        __EGL_VENDOR_LIBRARY_FILENAMES=str(MESA_EGL), LIBGL_ALWAYS_SOFTWARE='1',
        GALLIUM_DRIVER='llvmpipe', LP_NUM_THREADS='1', CUDA_VISIBLE_DEVICES='',
        NVIDIA_VISIBLE_DEVICES='none', OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1',
        MKL_NUM_THREADS='1', NUMEXPR_MAX_THREADS='1',
    )
    return env


def _device_extensions():
    # Use MuJoCo's own device order. Query metadata without making a GL context.
    from mujoco.egl import egl_ext as egl
    from OpenGL.EGL.EXT.device_query import eglQueryDeviceStringEXT

    devices = egl.eglQueryDevicesEXT()
    return [eglQueryDeviceStringEXT(d, egl.EGL_EXTENSIONS) or b'' for d in devices]


def select_cpu_device():
    """Pin MuJoCo's first display initialization to a Mesa software device."""
    try:
        extensions = _device_extensions()
    except Exception as exc:
        raise RuntimeError('Mesa EGL 장치 정보를 읽지 못해 CPU 영상 생성을 중단했습니다. '
                           f'({type(exc).__name__})') from exc
    for index, flags in enumerate(extensions):
        if b'EGL_MESA_device_software' in flags.split():
            os.environ['MUJOCO_EGL_DEVICE_ID'] = str(index)
            return index
    raise RuntimeError(f'EGL 장치 {len(extensions)}개 중 CPU 전용 장치가 없습니다. '
                       'Mesa 소프트웨어 드라이버 설치를 확인하세요.')


def check_device(device, renderer):
    if device == 'cpu' and renderer.strip().lower().partition(' ')[0] != 'llvmpipe':
        detected = renderer.strip()[:120] or '응답 없음'
        raise RuntimeError(f'CPU 렌더러 llvmpipe를 확인할 수 없어 중단했습니다. 감지된 렌더러는 {detected}입니다.')
    return renderer


def verify_worker(device):
    """Reject stale or incorrectly launched CPU jobs before importing OpenGL."""
    if device == 'auto':
        return
    desired=worker_environment(device)
    if desired!=dict(os.environ):
        raise RuntimeError('CPU 전용 실행 설정이 적용되지 않았습니다. 대시보드에서 다시 시작하세요.')
