"""Compile the registered URDF into a display-only native scene.

No controller, DDS, ROS publisher, physics stepping, or policy inference lives here.
Both native viewers use the same geometry and joint frames as this compiler.
"""
from pathlib import Path
from xml.etree import ElementTree as ET
import hashlib,json,math,threading
import numpy as np

_prepare_lock=threading.RLock()


def numbers(text,default):
    value=np.fromstring(text,sep=' ') if text else np.array(default,dtype=float)
    if value.shape!=np.shape(default) or not np.isfinite(value).all():raise ValueError('Invalid URDF transform or geometry')
    return value


def quat_rpy(rpy):
    r,p,y=np.asarray(rpy)/2;cr,cp,cy=np.cos([r,p,y]);sr,sp,sy=np.sin([r,p,y])
    return [cr*cp*cy+sr*sp*sy,sr*cp*cy-cr*sp*sy,cr*sp*cy+sr*cp*sy,cr*cp*sy-sr*sp*cy]


def text(values):return ' '.join(format(float(v),'.12g') for v in values)


def origin(node):
    o=node.find('origin')
    return numbers(o.get('xyz') if o is not None else None,[0,0,0]),quat_rpy(numbers(o.get('rpy') if o is not None else None,[0,0,0]))


def obj_mesh(source,cache):
    """Assimp preserves Collada node transforms; all generated files are disposable."""
    source=Path(source)
    if source.suffix.lower() in ['.stl','.msh']:return source
    from backend.core import digest
    from backend.display_assets import assimp
    target=cache/(digest(source)+'.flat.obj')
    if target.exists():return target
    if source.suffix.lower()=='.obj':raw=source
    else:
        raw=cache/(digest(source)+'.source.obj')
        lib=assimp();props=lib.aiCreatePropertyStore();scene=None
        try:
            lib.aiSetImportPropertyInteger(props,b'IMPORT_COLLADA_IGNORE_UP_DIRECTION',1)
            scene=lib.aiImportFileExWithProperties(str(source).encode(),8,None,props)
            if not scene or lib.aiExportScene(scene,b'obj',str(raw).encode(),0)!=0:raise ValueError('Native mesh conversion failed: '+source.name)
        finally:
            if scene:lib.aiReleaseImport(scene)
            lib.aiReleasePropertyStore(props)
    # MuJoCo's OBJ loader selects one material group. Flatten all groups into
    # one mesh so a multi-material leg cannot lose its long structural parts.
    with raw.open() as inp,target.open('w') as out:
        for line in inp:
            if line.split(maxsplit=1)[:1] not in [['o'],['g'],['usemtl'],['mtllib']]:out.write(line)
    return target


def prepare(urdf,cache,expected_joints):
    """Produce MJCF plus a canonical scene consumed by Isaac Sim's USD renderer."""
    import mujoco
    from backend.core import digest
    with _prepare_lock:
        urdf=Path(urdf).resolve();xml=ET.parse(urdf).getroot()
        if xml.tag!='robot':raise ValueError('A registered URDF is required')
        paths=[]
        for mesh in xml.findall('.//visual/geometry/mesh'):
            path=(urdf.parent/mesh.get('filename','')).resolve()
            if not path.is_file():raise ValueError('Robot mesh is missing: '+path.name)
            paths.append(path)
        signature=hashlib.sha256(('v2-flat-groups|'+digest(urdf)+'|'+json.dumps(sorted(expected_joints))+'|'+ '|'.join(digest(p) for p in paths)).encode()).hexdigest()[:24]
        out=Path(cache).resolve()/signature;out.mkdir(parents=True,exist_ok=True)
        model_path=out/'robot.xml';scene_path=out/'scene.json'
        if scene_path.exists() and model_path.exists():return model_path,scene_path
        model=ET.Element('mujoco',model='CVR read-only mirror')
        ET.SubElement(model,'compiler',angle='radian',fusestatic='false',balanceinertia='true')
        ET.SubElement(model,'option',gravity='0 0 0')
        visual=ET.SubElement(model,'visual');ET.SubElement(visual,'global',offwidth='960',offheight='640')
        ET.SubElement(visual,'headlight',ambient='.5 .5 .5',diffuse='.7 .7 .7')
        assets=ET.SubElement(model,'asset');world=ET.SubElement(model,'worldbody')
        ET.SubElement(world,'light',pos='0 -2 4',dir='0 0 -1',directional='true')
        ET.SubElement(world,'geom',name='cvr_reference_floor',type='plane',size='0 0 .01',rgba='.65 .71 .77 1',contype='0',conaffinity='0')
        links={n.get('name'):n for n in xml.findall('link')};children={};joint_specs={}
        child_names=set()
        for joint in xml.findall('joint'):
            name=joint.get('name');kind=joint.get('type');parent=joint.find('parent').get('link');child=joint.find('child').get('link')
            if kind not in ['fixed','revolute','continuous','prismatic']:raise ValueError('Unsupported URDF joint: '+str(kind))
            if parent not in links or child not in links or child in child_names:raise ValueError('Invalid URDF tree')
            child_names.add(child);children.setdefault(parent,[]).append((joint,child))
            if kind!='fixed':
                mimic=joint.find('mimic')
                derive=mimic is not None and name not in expected_joints
                joint_specs[name]={'source':mimic.get('joint') if derive else name,'multiplier':float(mimic.get('multiplier','1')) if derive else 1.,'offset':float(mimic.get('offset','0')) if derive else 0.}
                if not all(math.isfinite(joint_specs[name][k]) for k in ['multiplier','offset']):raise ValueError('Invalid URDF mimic coefficients')
        roots=set(links)-child_names
        if len(roots)!=1 or set(expected_joints)-set(joint_specs):raise ValueError('URDF root or recorded joint mapping does not match')
        for name,spec in joint_specs.items():
            if spec['source'] not in expected_joints:raise ValueError('A movable URDF joint has no measured mapping: '+name)
        materials={n.get('name'):n for n in xml.findall('material')};visited=set()
        def body(parent,link,joint=None):
            if link in visited:raise ValueError('Cyclic URDF')
            visited.add(link);pos,quat=origin(joint) if joint is not None else ([0,0,0],[1,0,0,0])
            node=ET.SubElement(parent,'body',name=link,pos=text(pos),quat=text(quat))
            ET.SubElement(node,'inertial',mass='1',pos='0 0 0',diaginertia='1 1 1')
            if joint is None:ET.SubElement(node,'freejoint',name='cvr_root')
            elif joint.get('type')!='fixed':
                axis=numbers(joint.find('axis').get('xyz') if joint.find('axis') is not None else None,[1,0,0])
                if np.linalg.norm(axis)<1e-9:raise ValueError('Zero joint axis')
                ET.SubElement(node,'joint',name=joint.get('name'),type='slide' if joint.get('type')=='prismatic' else 'hinge',axis=text(axis),limited='false')
            for index,v in enumerate(links[link].findall('visual')):
                geometry=v.find('geometry')
                if geometry is None:continue
                pos,q=origin(v);attrs={'pos':text(pos),'quat':text(q),'contype':'0','conaffinity':'0','group':'2'}
                material=v.find('material');color=material.find('color') if material is not None else None
                if material is not None and color is None and material.get('name') in materials:color=materials[material.get('name')].find('color')
                attrs['rgba']=text(numbers(color.get('rgba') if color is not None else None,[.45,.52,.61,1]))
                if geometry.find('mesh') is not None:
                    mesh=geometry.find('mesh');path=(urdf.parent/mesh.get('filename')).resolve();name='mesh'+str(len(assets))
                    scale=numbers(mesh.get('scale'),[1,1,1])
                    if np.any(scale<=0):raise ValueError('Native mesh scale must be positive')
                    ET.SubElement(assets,'mesh',name=name,file=str(obj_mesh(path,out)),scale=text(scale));attrs.update(type='mesh',mesh=name)
                elif geometry.find('box') is not None:attrs.update(type='box',size=text(numbers(geometry.find('box').get('size'),[1,1,1])/2))
                elif geometry.find('sphere') is not None:attrs.update(type='sphere',size=geometry.find('sphere').get('radius'))
                elif geometry.find('cylinder') is not None:
                    cylinder=geometry.find('cylinder');attrs.update(type='cylinder',size=text([float(cylinder.get('radius')),float(cylinder.get('length'))/2]))
                else:raise ValueError('Unsupported URDF visual geometry')
                ET.SubElement(node,'geom',**attrs)
            for child_joint,child in children.get(link,[]):body(node,child,child_joint)
        body(world,next(iter(roots)))
        if visited!=set(links):raise ValueError('Disconnected URDF tree')
        ET.ElementTree(model).write(model_path,encoding='utf-8',xml_declaration=True)
        m=mujoco.MjModel.from_xml_path(str(model_path));buffers={};bodies=[];shapes=[]
        for i in range(1,m.nbody):
            joints=[]
            for jid in range(m.njnt):
                if m.jnt_bodyid[jid]!=i or m.jnt_type[jid]==mujoco.mjtJoint.mjJNT_FREE:continue
                name=mujoco.mj_id2name(m,mujoco.mjtObj.mjOBJ_JOINT,jid)
                joints.append({'name':name,'type':'slide' if m.jnt_type[jid]==mujoco.mjtJoint.mjJNT_SLIDE else 'hinge','axis':m.jnt_axis[jid].tolist(),**joint_specs[name]})
            bodies.append({'id':i,'parent':int(m.body_parentid[i]),'name':mujoco.mj_id2name(m,mujoco.mjtObj.mjOBJ_BODY,i),'position':m.body_pos[i].tolist(),'quaternion_wxyz':m.body_quat[i].tolist(),'joints':joints})
        for i in range(m.ngeom):
            if not m.geom_bodyid[i]:continue
            kind=mujoco.mjtGeom(int(m.geom_type[i])).name.removeprefix('mjGEOM_').lower()
            shape={'body':int(m.geom_bodyid[i]),'type':kind,'position':m.geom_pos[i].tolist(),'quaternion_wxyz':m.geom_quat[i].tolist(),'size':m.geom_size[i].tolist(),'rgba':m.geom_rgba[i].tolist()}
            if kind=='mesh':
                mid=int(m.geom_dataid[i]);shape['mesh']=mid
                start,count=int(m.mesh_vertadr[mid]),int(m.mesh_vertnum[mid]);buffers['vertices_'+str(mid)]=m.mesh_vert[start:start+count].copy()
                start,count=int(m.mesh_faceadr[mid]),int(m.mesh_facenum[mid]);buffers['faces_'+str(mid)]=m.mesh_face[start:start+count].copy()
            shapes.append(shape)
        np.savez_compressed(out/'meshes.npz',**buffers)
        doc={'urdf':str(urdf),'model':str(model_path),'meshes':str(out/'meshes.npz'),'expected_joints':list(expected_joints),'joint_specs':joint_specs,'bodies':bodies,'shapes':shapes,'root_link':next(iter(roots)),'note':'Measured pose visualization; no dynamics, reconstructed map or robot commands.'}
        scene_path.write_text(json.dumps(doc,ensure_ascii=False))
        return model_path,scene_path


def transform(position,quaternion_wxyz):
    from collector.live_pose import matrix
    w,x,y,z=quaternion_wxyz;t=np.eye(4);t[:3,:3]=matrix([x,y,z,w]);t[:3,3]=position;return t


def local_transforms(scene,frame):
    pose=frame['base_pose'];q=pose['quaternion_xyzw'];result={}
    for body in scene['bodies']:
        if body['parent']==0:
            result[body['id']]=transform(pose.get('position') or [0,0,0],[q[3],*q[:3]])
            continue
        local=transform(body['position'],body['quaternion_wxyz'])
        for joint in body['joints']:
            value=frame['joints'][joint['source']]*joint['multiplier']+joint['offset'];axis=np.asarray(joint['axis']);axis/=np.linalg.norm(axis);motion=np.eye(4)
            if joint['type']=='slide':motion[:3,3]=axis*value
            else:
                x,y,z=axis;k=np.array([[0,-z,y],[z,0,-x],[-y,x,0]])
                motion[:3,:3]=np.eye(3)+math.sin(value)*k+(1-math.cos(value))*(k@k)
            local=local@motion
        result[body['id']]=local
    return result


def apply_mujoco(model,data,scene,frame):
    import mujoco
    pose=frame['base_pose'];q=pose['quaternion_xyzw'];data.qpos[:3]=pose.get('position') or [0,0,0];data.qpos[3:7]=[q[3],*q[:3]]
    for name,spec in scene['joint_specs'].items():
        jid=mujoco.mj_name2id(model,mujoco.mjtObj.mjOBJ_JOINT,name)
        data.qpos[model.jnt_qposadr[jid]]=frame['joints'][spec['source']]*spec['multiplier']+spec['offset']
    data.qvel[:]=0
    mujoco.mj_forward(model,data)
