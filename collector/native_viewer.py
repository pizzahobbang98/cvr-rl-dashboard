"""Native MuJoCo / Isaac Sim windows that only mirror received robot state."""
import argparse,json,os,signal,threading,time,urllib.error,urllib.parse,urllib.request
from pathlib import Path
import numpy as np


def quality(frame,expected,extra_age=0):
    if not frame or frame.get('state')=='stopped':return 'stopped' if frame else 'waiting'
    if not set(expected)<=set(frame.get('joints',{})) or not frame.get('base_pose'):return 'waiting'
    ages=[frame.get('joint_age_s',{}).get(name,999)+extra_age for name in expected]
    ages.append((frame.get('pose_age_s') if frame.get('pose_age_s') is not None else 999)+extra_age)
    return 'stale' if max(ages)>1 else 'receiving'


class Reader:
    def __init__(self,url,frame_file=None):
        parsed=urllib.parse.urlparse(url)
        if parsed.scheme!='http' or parsed.hostname!='127.0.0.1' or not parsed.port:raise ValueError('Only the local dashboard can supply native poses')
        self.url=url;self.frame_file=frame_file;self.stop=threading.Event();self.lock=threading.Lock();self.frame=None;self.received=None;self.last_error='';self.started=time.monotonic();self.display_started=None
        self.thread=threading.Thread(target=self.run,name='cvr-native-state',daemon=True);self.thread.start()

    def run(self):
        while not self.stop.is_set():
            started=time.monotonic()
            try:
                if self.frame_file:frame=json.loads(Path(self.frame_file).read_text())
                else:
                    with urllib.request.urlopen(self.url,timeout=1) as response:
                        raw=response.read(128*1024+1)
                        if len(raw)>128*1024:raise ValueError('Pose packet too large')
                        frame=json.loads(raw)
                with self.lock:self.frame=frame;self.received=time.monotonic();self.last_error=''
            except Exception as exc:
                with self.lock:self.last_error=str(exc)[:300]
            self.stop.wait(max(.005,1/25-(time.monotonic()-started)))

    def snapshot(self):
        with self.lock:return self.frame,0 if self.received is None else time.monotonic()-self.received,self.last_error

    def disconnected(self):return time.monotonic()-max(self.received or self.started,self.display_started or self.started)>15
    def close(self):self.stop.set();self.thread.join(timeout=2)


class Status:
    def __init__(self,path):self.path=Path(path);self.last=0
    def write(self,state,**fields):
        if time.monotonic()-self.last<.4 and state not in ['failed','closed']:return
        self.last=time.monotonic();temp=self.path.with_suffix('.tmp')
        temp.write_text(json.dumps({'state':state,'updated_at':time.time(),'pid':os.getpid(),**fields},ensure_ascii=False));temp.replace(self.path)


def run_mujoco(descriptor,scene,reader,status,stop,max_seconds=0):
    import mujoco,mujoco.viewer
    from collector.twin_model import apply_mujoco
    model=mujoco.MjModel.from_xml_path(descriptor['model']);data=mujoco.MjData(model);mujoco.mj_forward(model,data)
    started=time.monotonic();last_tick=None;follow=[True];count=0;captured=False;floor_z=None
    def key(code):
        if code in [70,102]:follow[0]=not follow[0]
    with mujoco.viewer.launch_passive(model,data,key_callback=key,show_left_ui=False,show_right_ui=False) as viewer:
        reader.display_started=time.monotonic()
        viewer.cam.distance=2.3;viewer.cam.azimuth=135;viewer.cam.elevation=-22;viewer.opt.geomgroup[2]=0
        while viewer.is_running() and not stop.is_set() and not reader.disconnected():
            began=time.monotonic();frame,age,error=reader.snapshot();state=quality(frame,scene['expected_joints'],age);full_sync=False
            if frame and frame.get('state')=='stopped':break
            if state in ['receiving','stale']:
                tick=(frame.get('recording_id'),frame.get('tick'))
                if tick!=last_tick:
                    with viewer.lock():
                        apply_mujoco(model,data,scene,frame);viewer.opt.geomgroup[2]=1
                        if frame.get('floor_z') is not None and frame['floor_z']!=floor_z:
                            floor_z=frame['floor_z'];model.geom_pos[0,2]=floor_z;full_sync=True
                        if follow[0]:viewer.cam.lookat[:]=data.qpos[:3]
                    last_tick=tick;count+=1
            source='SAVED RECORDING' if descriptor.get('preview') else 'ROBOT TELEMETRY'
            position='POSITION UNKNOWN (origin reference)' if not frame or not (frame.get('base_pose') or {}).get('position') else 'Measured / estimated world pose'
            viewer.set_texts((mujoco.mjtFontScale.mjFONTSCALE_150,mujoco.mjtGridPos.mjGRID_TOPLEFT,'CVR | READ ONLY\n'+source+'\n'+state.upper(),position+'\nNo dynamics or robot commands\nF: follow camera on/off'))
            viewer.sync(state_only=not full_sync);status.write(state,applied_frames=count,tick=last_tick,error=error,position_known=bool(frame and (frame.get('base_pose') or {}).get('position')))
            if count and descriptor.get('diagnostic_capture') and not captured:
                from PIL import Image
                with mujoco.Renderer(model,height=640,width=960) as renderer:
                    renderer.update_scene(data,camera=viewer.cam);Image.fromarray(renderer.render()).save(descriptor['diagnostic_capture'])
                captured=True
            if max_seconds and time.monotonic()-started>=max_seconds:break
            stop.wait(max(.001,1/25-(time.monotonic()-began)))
    return count


def run_isaac(descriptor,scene,reader,status,stop,headless=False,max_seconds=0):
    # The dashboard uses its own environment; Isaac uses the installed SDK interpreter.
    from isaacsim import SimulationApp
    app=SimulationApp({'headless':headless,'width':960,'height':640,'window_width':1120,'window_height':780,'renderer':'RaytracedLighting','anti_aliasing':2,'sync_loads':True,'fast_shutdown':True})
    try:
        import carb,omni.usd,omni.ui as ui
        from pxr import Gf,UsdGeom,UsdLux,UsdShade,Sdf,Vt
        from collector.twin_model import transform,local_transforms
        settings=carb.settings.get_settings();settings.set('/app/runLoops/main/rateLimitEnabled',True);settings.set('/app/runLoops/main/rateLimitFrequency',25)
        stage=omni.usd.get_context().get_stage()
        if stage is None:omni.usd.get_context().new_stage();stage=omni.usd.get_context().get_stage()
        UsdGeom.SetStageUpAxis(stage,UsdGeom.Tokens.z);UsdGeom.SetStageMetersPerUnit(stage,1.)
        root=UsdGeom.Xform.Define(stage,'/World/Twin');imageable=UsdGeom.Imageable(root);imageable.MakeInvisible()
        light=UsdLux.DomeLight.Define(stage,'/World/Light');light.CreateIntensityAttr(800)
        def usd_matrix(t):return Gf.Matrix4d(*np.asarray(t).T.reshape(-1).tolist())
        paths={0:'/World/Twin'};ops={}
        for body in scene['bodies']:
            path=paths[body['parent']]+'/link_'+str(body['id']);paths[body['id']]=path
            ops[body['id']]=UsdGeom.Xform.Define(stage,path).AddTransformOp()
        buffers=np.load(scene['meshes'],allow_pickle=False);materials={}
        def material(rgba):
            key=tuple(round(x,5) for x in rgba)
            if key not in materials:
                path='/World/Materials/m'+str(len(materials));mat=UsdShade.Material.Define(stage,path);shader=UsdShade.Shader.Define(stage,path+'/Shader');shader.CreateIdAttr('UsdPreviewSurface')
                shader.CreateInput('diffuseColor',Sdf.ValueTypeNames.Color3f).Set(Gf.Vec3f(*rgba[:3]));shader.CreateInput('roughness',Sdf.ValueTypeNames.Float).Set(.65);shader.CreateInput('opacity',Sdf.ValueTypeNames.Float).Set(rgba[3]);mat.CreateSurfaceOutput().ConnectToSource(shader.ConnectableAPI(),'surface');materials[key]=mat
            return materials[key]
        for index,shape in enumerate(scene['shapes']):
            path=paths[shape['body']]+'/visual_'+str(index);kind=shape['type'];size=shape['size'];t=transform(shape['position'],shape['quaternion_wxyz'])
            if kind=='mesh':
                geom=UsdGeom.Mesh.Define(stage,path);mid=str(shape['mesh']);vertices=buffers['vertices_'+mid];faces=buffers['faces_'+mid]
                geom.CreatePointsAttr(Vt.Vec3fArray.FromNumpy(vertices.astype(np.float32)));geom.CreateFaceVertexCountsAttr(Vt.IntArray.FromNumpy(np.full(len(faces),3,dtype=np.int32)));geom.CreateFaceVertexIndicesAttr(Vt.IntArray.FromNumpy(faces.astype(np.int32).reshape(-1)));geom.CreateSubdivisionSchemeAttr('none')
            elif kind=='box':geom=UsdGeom.Cube.Define(stage,path);geom.CreateSizeAttr(2.);t[:3,:3]=t[:3,:3]@np.diag(size)
            elif kind=='sphere':geom=UsdGeom.Sphere.Define(stage,path);geom.CreateRadiusAttr(size[0])
            elif kind=='cylinder':geom=UsdGeom.Cylinder.Define(stage,path);geom.CreateRadiusAttr(size[0]);geom.CreateHeightAttr(2*size[1]);geom.CreateAxisAttr('Z')
            else:raise ValueError('Unsupported compiled visual: '+kind)
            UsdGeom.Xformable(geom).AddTransformOp().Set(usd_matrix(t));UsdShade.MaterialBindingAPI.Apply(geom.GetPrim()).Bind(material(shape['rgba']))
        floor=UsdGeom.Cube.Define(stage,'/World/ReferenceFloor');floor.CreateSizeAttr(2.);floor_op=floor.AddTransformOp();floor_t=np.diag([20.,20.,.005,1.]);floor_t[2,3]=-.005;floor_op.Set(usd_matrix(floor_t));UsdShade.MaterialBindingAPI.Apply(floor.GetPrim()).Bind(material([.65,.71,.77,1]))
        camera=UsdGeom.Camera.Define(stage,'/World/Camera');camera.CreateClippingRangeAttr(Gf.Vec2f(.01,1000.));camera.CreateFocalLengthAttr(28.);camera_op=camera.AddTransformOp()
        def camera_at(position):
            p=np.array(position,dtype=float);camera_op.Set(Gf.Matrix4d().SetLookAt(Gf.Vec3d(*(p+[1.8,-2.2,1.3]).tolist()),Gf.Vec3d(*p.tolist()),Gf.Vec3d(0,0,1)).GetInverse())
        camera_at([0,0,0])
        from omni.kit.viewport.utility import get_active_viewport
        viewport=get_active_viewport()
        if viewport:viewport.camera_path='/World/Camera'
        window=ui.Window('CVR · Read-only telemetry',width=390,height=120)
        with window.frame:
            with ui.VStack(spacing=3):
                label=ui.Label('Waiting for measured joints and pose')
                note=ui.Label('No physics stepping or robot commands')
                with ui.HStack(height=22):
                    follow=ui.CheckBox(width=22);follow.model.set_value(True);ui.Label('Follow position · camera angle stays free')
        started=time.monotonic();reader.display_started=started;last_tick=None;count=0;framed=False;last_position=None;updates=0;capture=None
        while app.is_running() and not stop.is_set() and not reader.disconnected():
            began=time.monotonic();frame,age,error=reader.snapshot();state=quality(frame,scene['expected_joints'],age)
            if frame and frame.get('state')=='stopped':break
            if state in ['receiving','stale']:
                tick=(frame.get('recording_id'),frame.get('tick'))
                if tick!=last_tick:
                    for bid,t in local_transforms(scene,frame).items():ops[bid].Set(usd_matrix(t))
                    imageable.MakeVisible();last_tick=tick;count+=1
                    if frame.get('floor_z') is not None:floor_t[2,3]=frame['floor_z']-.005;floor_op.Set(usd_matrix(floor_t))
                    position=np.asarray(frame['base_pose'].get('position') or [0,0,0],dtype=float)
                    if not framed:camera_at(position);framed=True
                    elif follow.model.get_value_as_bool() and last_position is not None:
                        current=Gf.Matrix4d(camera_op.Get());current.SetTranslateOnly(current.ExtractTranslation()+Gf.Vec3d(*(position-last_position).tolist()));camera_op.Set(current)
                    last_position=position
            label.text=('SAVED RECORDING' if descriptor.get('preview') else 'ROBOT TELEMETRY')+' | '+state.upper()
            note.text='World pose' if frame and (frame.get('base_pose') or {}).get('position') else 'Position unknown · origin reference'
            app.update();updates+=1;status.write(state,applied_frames=count,tick=last_tick,error=error)
            if count and updates>=10 and descriptor.get('diagnostic_capture') and capture is None and viewport:
                from omni.kit.viewport.utility import capture_viewport_to_file
                capture=capture_viewport_to_file(viewport,descriptor['diagnostic_capture'])
            if max_seconds and time.monotonic()-started>=max_seconds:break
            stop.wait(max(.001,1/25-(time.monotonic()-began)))
        buffers.close();status.write('closed',applied_frames=count);return count
    except BaseException as exc:
        status.write('failed',error=str(exc)[:700]);raise
    finally:app.close()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--launch',required=True);parser.add_argument('--headless',action='store_true');parser.add_argument('--max-seconds',type=float,default=0);parser.add_argument('--frame-file');args=parser.parse_args()
    import faulthandler
    faulthandler.enable()
    if hasattr(signal,'SIGUSR1'):faulthandler.register(signal.SIGUSR1,all_threads=True)
    descriptor=json.loads(Path(args.launch).read_text());scene=json.loads(Path(descriptor['scene']).read_text());status=Status(descriptor['status_file']);stop=threading.Event()
    signal.signal(signal.SIGTERM,lambda *_:stop.set());signal.signal(signal.SIGINT,lambda *_:stop.set())
    reader=Reader(descriptor['pose_url'],args.frame_file);status.write('starting')
    try:
        if descriptor['engine']=='mujoco':count=run_mujoco(descriptor,scene,reader,status,stop,args.max_seconds)
        elif descriptor['engine']=='isaac':count=run_isaac(descriptor,scene,reader,status,stop,args.headless,args.max_seconds)
        else:raise ValueError('Unknown native viewer')
        status.write('closed',applied_frames=count)
    except BaseException as exc:
        status.write('failed',error=str(exc)[:700]);raise
    finally:reader.close()


if __name__=='__main__':main()
