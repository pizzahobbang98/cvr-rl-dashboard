"""The same verified URDF, recorded pose and terrain for replay and sensors."""
import numpy as np


def recorded_scene_camera(run,raw):
    """Frame a paired clip's full root trajectory without moving its geometry."""
    default={'position':[1.65,-1.1,.85],'look_target':[.55,0,.22],'eye_up':[0,0,1]}
    names=run.get('robot',{}).get('base_pose',{}).get('position',[])
    if not run.get('metadata',{}).get('paired_playback') or len(names)!=3:return default
    values=np.asarray([raw[name] for name in names],dtype=float).T
    values=values[np.isfinite(values).all(1)]
    if not len(values):return default
    low,high=values.min(0),values.max(0);target=(low+high)/2;target[2]+=.10
    distance=max(2.1,1.65*(float(np.max(high[:2]-low[:2]))+.75))
    direction=np.array([1.,-1.,.65]);direction/=np.linalg.norm(direction)
    return {'position':(target+direction*distance).tolist(),'look_target':target.tolist(),'eye_up':[0,0,1]}


def log_recorded_scene(rec,robot,raw):
    import rerun as rr
    from rerun.urdf import UrdfTree
    tree=UrdfTree.from_file_path(robot['urdf'],entity_path_prefix='robot',frame_prefix='robot/',static_transform_entity_path='robot/static_transforms')
    rec.log('/',rr.ViewCoordinates.RIGHT_HAND_Z_UP,rr.CoordinateFrame('world'),static=True)
    rec.log('environment',rr.CoordinateFrame('world'),static=True)
    tree.log_urdf_to_recording(rec)
    context=f'{raw["_env"][0]}|{raw["_episode"][0]}'
    boxes=robot.get('scene_boxes_by_episode',{}).get(context,robot.get('scene_boxes',[]))
    for box in boxes:
        color=([215,215,215] if box['name']=='ground_plane' else [185,185,185]) if robot.get('scene_color_mode')=='gray' else box.get('color',[215,220,230])
        rec.log(f'environment/{box["name"]}',rr.Boxes3D(centers=[box['center']],half_sizes=[box['half_size']],colors=[color],fill_mode='solid'),rr.CoordinateFrame('world'),static=True)
    for mesh in robot.get('scene_meshes',[]):
        with np.load(mesh['file']['path'],allow_pickle=False) as data:
            vertices=data['vertices'];triangles=data['triangles']
            normals=np.zeros_like(vertices)
            face_normals=np.cross(vertices[triangles[:,1]]-vertices[triangles[:,0]],vertices[triangles[:,2]]-vertices[triangles[:,0]])
            for corner in range(3):np.add.at(normals,triangles[:,corner],face_normals)
            normals/=np.maximum(np.linalg.norm(normals,axis=1,keepdims=True),1e-12)
            geometry=rr.Mesh3D(vertex_positions=vertices,triangle_indices=triangles,vertex_normals=normals,albedo_factor=mesh.get('color',[200,205,213,255]))
            dynamic_pose=mesh.get('pose')
            if dynamic_pose:
                names=dynamic_pose['position']+dynamic_pose['quaternion_xyzw']
                values=np.array([[raw[name][i] for name in names] for i in range(len(raw['_step']))],dtype=float)
                valid=np.isfinite(values).all(1)&(np.linalg.norm(values[:,3:],axis=1)>1e-9)
                if not valid.any():continue
                steps=np.asarray(raw['_step'])[valid];values=values[valid];frame='scene_'+mesh['name']
                rec.set_time('step',sequence=int(steps[0]))
                rec.log(f'environment/{mesh["name"]}',geometry,rr.CoordinateFrame(frame))
                rec.send_columns(f'environment/{mesh["name"]}_pose',indexes=[rr.TimeColumn('step',sequence=steps)],
                    columns=rr.Transform3D.columns(translation=values[:,:3],quaternion=values[:,3:]/np.linalg.norm(values[:,3:],axis=1)[:,None],
                        parent_frame=['world']*len(steps),child_frame=[frame]*len(steps)))
                rec.reset_time()
            else:
                rec.log(f'environment/{mesh["name"]}',geometry,rr.CoordinateFrame('world'),static=True)
    root=robot['root_link'];pose=robot.get('base_pose',{});count=len(raw['_step'])
    if pose:
        names=[*pose.get('position',[]),*pose.get('quaternion_xyzw',[])]
        mask=np.array([all(raw[name][i] is not None and np.isfinite(raw[name][i]) for name in names) for i in range(count)])
        steps=np.asarray(raw['_step'])[mask]
        positions=np.array([[raw[name][i] for name in pose['position']] for i in range(count)],dtype=float)[mask]
        quaternions=np.array([[raw[name][i] for name in pose['quaternion_xyzw']] for i in range(count)],dtype=float)[mask]
        norm=np.linalg.norm(quaternions,axis=1)
        if not np.all(np.isfinite(norm)&(norm>1e-9)):raise ValueError('유효하지 않은 몸체 quaternion입니다.')
        rec.send_columns('robot/base_pose',indexes=[rr.TimeColumn('step',sequence=steps)],columns=rr.Transform3D.columns(translation=positions,quaternion=quaternions/norm[:,None],parent_frame=['world']*len(steps),child_frame=[f'robot/{root}']*len(steps)))
    else:rec.log('robot/base_pose',rr.Transform3D(parent_frame='world',child_frame=f'robot/{root}'),static=True)
    for spec in robot['joints']:
        joint=tree.get_joint_by_name(spec['name']);values=raw[spec['position']]
        valid=[i for i,value in enumerate(values) if value is not None and np.isfinite(value)]
        if valid:rec.send_columns(f'robot/joints/{spec["name"]}',indexes=[rr.TimeColumn('step',sequence=[raw['_step'][i] for i in valid])],columns=joint.compute_transform_columns([values[i] for i in valid],clamp=False))


def aligned_height_points(values):
    """Reject an invented/misaligned world overlay, retain real relative input."""
    z=values['elevation_m'];xyz=values['world_xyz'];reference=values['reference_height_m']
    if xyz.shape!=(*z.shape,3) or np.asarray(reference).size!=1:raise ValueError('세계 높이 격자 형상이 다릅니다.')
    valid=np.isfinite(z)
    if not np.isfinite(xyz[valid]).all() or not np.isfinite(reference).all():raise ValueError('세계 좌표가 유효하지 않습니다.')
    if not np.allclose(xyz[:,:,2][valid]-float(np.asarray(reference).reshape(-1)[0]),z[valid],atol=2e-6,rtol=0):
        raise ValueError('정책의 상대 높이와 세계 좌표의 높이 기준이 일치하지 않습니다.')
    return xyz[valid]
