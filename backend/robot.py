"""Display-only URDF loading and measured-state replay with Rerun 0.39."""
from pathlib import Path
from xml.etree import ElementTree as ET
import threading
import time

import numpy as np

from .core import digest,uid
from .semantics import joint_label

_rrd_lock=threading.Lock()


def prepare_robot(store,policy_id,root,spec,signals):
    from .sessions import within
    if spec.get('scene_color_mode','source') not in ['source','gray']:raise ValueError('3D 환경 색상 모드를 확인하세요.')
    source=within(root,spec['urdf'])
    if source.stat().st_size>8*1024**2:raise ValueError('로봇 명세 크기 한도 초과')
    try:xml=ET.parse(source)
    except ET.ParseError as exc:raise ValueError('URDF XML을 읽을 수 없습니다.') from exc
    if xml.getroot().tag!='robot':raise ValueError('URDF robot root가 필요합니다.')
    warnings=[]
    for visual in xml.findall('.//visual'):
        materials=visual.findall('material')
        if len(materials)>1:
            for extra in materials[1:]:visual.remove(extra)
            warnings.append('중복 material은 표시용 복사본에서 첫 값만 사용했습니다.')
    assets=[]
    for mesh in xml.findall('.//mesh'):
        filename=mesh.get('filename','')
        if filename.startswith('package://'):
            package,relative=filename.removeprefix('package://').split('/',1)
            prefix=spec.get('packages',{}).get(package)
            if prefix is None:raise ValueError('URDF package 경로 매핑이 필요합니다.')
            filename=str(Path(prefix)/relative)
        candidate=(source.parent/filename).resolve() if not Path(filename).is_absolute() else Path(filename).resolve()
        if not candidate.is_relative_to(root) or not candidate.is_file():raise ValueError('로봇 mesh가 실행 자료 폴더 밖이거나 없습니다.')
        assets.append(store.register_file(policy_id,candidate));mesh.set('filename',str(candidate))
    signature=uid(source,digest(source),*[asset['sha256'] for asset in assets]);target=store.root/'blobs'/f'{signature}.urdf'
    xml.write(target,encoding='utf-8',xml_declaration=True)
    from rerun.urdf import UrdfTree
    tree=UrdfTree.from_file_path(target,entity_path_prefix='robot',frame_prefix='robot/',static_transform_entity_path='robot/static_transforms')
    joints=[]
    entries=spec.get('joints',[])
    if len({entry['name'] for entry in entries})!=len(entries):raise ValueError('관절 이름이 중복되었습니다.')
    for entry in entries:
        joint=tree.get_joint_by_name(entry['name'])
        if joint is None:raise ValueError(f'URDF에 관절이 없습니다: {entry["name"]}')
        if entry.get('position') not in signals:raise ValueError('관절 위치 신호가 없습니다.')
        fields={key:entry[key] for key in ['position','target','velocity','torque','error'] if entry.get(key) in signals}
        joints.append({**entry,'fields':fields,'label':entry.get('label') or joint_label(entry['name']),
                       'entity_paths':tree.get_visual_geometry_paths(joint.child_link),'child_link':joint.child_link})
    pose=spec.get('base_pose') or {}
    if pose and (len(pose.get('position',[]))!=3 or len(pose.get('quaternion_xyzw',[]))!=4):raise ValueError('몸체 위치3개·xyzw quaternion4개가 필요합니다.')
    for group in ['position','quaternion_xyzw']:
        if pose.get(group) and any(name not in signals for name in pose[group]):raise ValueError('몸체 자세 신호가 없습니다.')
    scene_meshes=[]
    for entry in spec.get('scene_meshes',[]):
        dynamic_pose=entry.get('pose')
        if dynamic_pose:
            if len(dynamic_pose.get('position',[]))!=3 or len(dynamic_pose.get('quaternion_xyzw',[]))!=4:
                raise ValueError('동적 장면 메시의 위치3개·자세4개가 필요합니다.')
            if any(name not in signals for values in dynamic_pose.values() for name in values):
                raise ValueError('동적 장면 메시의 자세 신호가 없습니다.')
        source_mesh=within(root,entry['file'])
        if source_mesh.stat().st_size>32*1024**2:raise ValueError('장면 메시 크기 한도 초과')
        with np.load(source_mesh,allow_pickle=False) as data:
            vertices=data['vertices'];triangles=data['triangles']
            if vertices.ndim!=2 or vertices.shape[1]!=3 or not np.isfinite(vertices).all():raise ValueError('장면 메시 꼭짓점 오류')
            if triangles.ndim!=2 or triangles.shape[1]!=3 or triangles.dtype.kind not in 'iu' or not len(triangles) or triangles.min()<0 or triangles.max()>=len(vertices):raise ValueError('장면 메시 삼각형 오류')
        scene_meshes.append({**entry,'file':store.register_file(policy_id,source_mesh)})
    return {**spec,'urdf':str(target),'source':store.register_file(policy_id,source),'assets':assets,'joints':joints,'base_pose':pose,
            'scene_meshes':scene_meshes,'root_link':tree.root_link().name,'warnings':sorted(set(warnings)),'kind':'recorded_pose_visualization','model_signature':signature}


def robot_info(run,env=None,episode=None):
    robot=run.get('robot')
    if not robot:return {'available':False,'reason':'이 실행에는 로봇 모델·관절 매핑이 연결되지 않았습니다.'}
    result={'available':True,'joints':robot['joints'],'parts':selection_parts(run),'base_pose_available':bool(robot['base_pose']),'warnings':robot['warnings'],
            'kind':robot['kind'],'label':robot.get('label','기록된 자세 재생'),'quality_note':'원본 메시를 사용한 상태 시각화입니다. 물리 예측·실물 통신 지연 검증은 아닙니다.'}
    if env is not None and episode is not None:
        from .replay_scene import scene_info
        result['scene']=scene_info(run,env,episode)
    return result


def selection_parts(run):
    robot=run.get('robot')
    if not robot:return []
    parts=[{**j,'kind':'joint','entity_paths':list(j['entity_paths'])} for j in robot['joints']]
    xml=ET.parse(robot['urdf']);fixed={j.find('child').get('link'):j.find('parent').get('link') for j in xml.findall('joint') if j.get('type')=='fixed'}
    paths=[]
    by_link={part['child_link']:part['entity_paths'] for part in parts}
    by_link[robot['root_link']]=paths
    for path in _original_materials(robot['urdf'],robot['model_signature']):
        # Rerun may pick either visual or collision geometry. Both paths
        # end with the URDF link and its indexed geometry.
        link=path.rsplit('/',2)[-2]
        # A fixed accessory moves with the nearest selectable ancestor.
        while link in fixed and link not in by_link:
            link=fixed[link]
        if link in by_link and path not in by_link[link]:
            by_link[link].append(path)
    names={s['name'] for s in run['signals']}
    body_fields=[n for n in ['base/z','analysis/body_speed','analysis/body_tilt','base/vx','base/vy','base/vz','base/wx','base/wy','base/wz','analysis/angular_speed','analysis/vertical_acceleration'] if n in names or n.startswith('analysis/')]
    from .analysis_signals import available_specs
    actual=names|{s['name'] for s in available_specs(run['signals'])};body_fields=[n for n in body_fields if n in actual]
    if not body_fields:
        for group in ['position','quaternion_xyzw']:
            body_fields.extend(n for n in robot.get('base_pose',{}).get(group,[]) if n in actual and n not in body_fields)
    body_fields=body_fields[:16]
    parts.insert(0,{'name':'__body__','label':'몸통','kind':'body','fields':{},'signal_names':body_fields,'entity_paths':paths})
    return parts


def build_robot_rrd(store,run_id,env,episode,*,retry=False):
    import rerun as rr
    import rerun.blueprint as rrb
    from rerun.urdf import UrdfTree
    run=store.run(run_id);robot=run.get('robot')
    if not robot:raise ValueError('로봇 모델이 연결되지 않았습니다.')
    with _rrd_lock:
        signature=uid('unified-scene-v24-finalized',run_id,env,episode,robot['model_signature'],robot.get('scene_boxes_by_episode',{}),run.get('revision'),run['rows'],run.get('sensor_frames',[]),run.get('metadata',{}).get('sensor_world_overlay'),run.get('metadata',{}).get('time_alignment'))
        if robot.get('scene_color_mode')=='gray':signature=uid(signature,'gray-environment-v1')
        output=store.root/'rrd'/f'robot-{signature}.rrd'
        if output.exists():
            metrics=output.with_suffix('.metrics.json')
            failed=metrics.exists() and __import__('json').loads(metrics.read_text()).get('sensor_errors')
            if not retry or not failed:return output
            if time.time()-output.stat().st_mtime<2:raise ValueError('자료 재시도는 2초 뒤 가능합니다.')
            output.unlink();metrics.unlink(missing_ok=True)
        table=store.table(run_id,env,episode)
        if not table.num_rows:raise ValueError('선택한 환경·에피소드에 자세 기록이 없습니다.')
        start=time.perf_counter();raw=table.to_pydict()
        from .scene_logging import log_recorded_scene
        from .replay_scene import log_scene_extras,scene_blueprint
        from .display_assets import display_urdf
        urdf,_=display_urdf(robot['urdf'],robot['model_signature'],str(store.root))
        temporary=output.with_suffix('.building.rrd')
        try:
            # flush() alone leaves the footer open until garbage collection.
            # Publish only after the SDK has finalized the file sink.
            with rr.RecordingStream('CVR Lab-RL DashBoard',recording_id=signature) as rec:
                rec.save(temporary)
                log_recorded_scene(rec,robot|{'urdf':urdf},raw)
                sensor_status=log_scene_extras(rec,run,raw)
                rec.send_blueprint(scene_blueprint(run,raw))
            from backend.rerun_compat import RrdReader
            RrdReader(temporary).store()  # Requires a complete footer/manifest.
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        temporary.replace(output)
        (output.with_suffix('.metrics.json')).write_text(__import__('json').dumps({'generation_seconds':time.perf_counter()-start,'rows':table.num_rows,'size':output.stat().st_size,'source':'recorded state; no physics step',**sensor_status}))
        return output


from functools import lru_cache

@lru_cache(maxsize=8)
def _original_materials(urdf_path,signature):
    from rerun.urdf import UrdfTree
    tree=UrdfTree.from_file_path(urdf_path,entity_path_prefix='robot',frame_prefix='robot/',static_transform_entity_path='robot/static_transforms')
    originals={}
    for chunk in tree.stream().to_chunks():
        if '/visual_geometries/' not in chunk.entity_path and '/collision_geometries/' not in chunk.entity_path:continue
        batch=chunk.to_record_batch();field='Asset3D:albedo_factor'
        for descriptor in batch.schema.names:
            if ':' not in descriptor:continue
            archetype,field=descriptor.split(':',1)
            if archetype not in ['Asset3D','Mesh3D','Boxes3D','Ellipsoids3D','Capsules3D','Cylinders3D']:continue
            expected='albedo_factor' if archetype in ['Asset3D','Mesh3D'] else 'colors'
            current=originals.setdefault(chunk.entity_path,{'archetype':archetype,'field':expected,'original':[]})
            if field==expected:
                for row in batch.column(descriptor).to_pylist():
                    if row:current['original']=row
    return originals


def robot_selection_patch(store,run_id,env,episode,joint_name=None,*,previous_joint=None,incremental=False):
    """A fresh material-only RRD. Never resends geometry, poses or a blueprint."""
    import rerun as rr
    from backend.rerun_compat import RrdReader
    run=store.run(run_id);robot=run.get('robot')
    if not robot:raise ValueError('로봇 모델이 연결되지 않았습니다.')
    parts=selection_parts(run)
    selected=next((joint for joint in parts if joint['name']==joint_name),None)
    if joint_name and selected is None:raise ValueError('알 수 없는 관절입니다.')
    previous=next((joint for joint in parts if joint['name']==previous_joint),None)
    if incremental and previous_joint and previous is None:raise ValueError('이전에 선택한 관절이 없습니다.')
    base=build_robot_rrd(store,run_id,env,episode);entry=RrdReader(base).recordings()[0]
    original=_original_materials(robot['urdf'],robot['model_signature']);paths=set(selected['entity_paths']) if selected else set()
    changed=paths|set(previous['entity_paths'] if previous else []) if incremental else set(original)
    rec=rr.RecordingStream(entry.application_id,recording_id=entry.recording_id,send_properties=False);memory=rec.memory_recording()
    for path,material in original.items():
        if path not in changed:continue
        value=[255,136,38,255] if path in paths else material['original']
        archetype=getattr(rr,material['archetype'])
        rec.log(path,archetype.from_fields(**{material['field']:value}),static=True)
    return memory.drain_as_bytes()
