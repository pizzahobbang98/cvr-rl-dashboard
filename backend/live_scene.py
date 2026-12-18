"""Small display helpers; source URDF, robot state and point data stay untouched."""
import math
from xml.etree import ElementTree as ET
import numpy as np
from collector.live_pose import matrix, quaternion

VIEWS = {'robot': 'Go2 자세', 'points': '점군', 'coordinates': '센서 좌표', 'combined': '로봇 + 센서', 'camera': '카메라'}


def reference_floor(urdf, joints, pose):
    """Lowest URDF foot collision point of the first complete received posture.

    This is a visual reference, not inferred contact or a measured floor/map.
    """
    if not pose or 'position' not in pose:
        return None
    root = ET.parse(urdf)
    base = np.eye(4)
    base[:3, :3] = matrix(pose['quaternion_xyzw'])
    base[:3, 3] = pose['position']
    entries = root.findall('joint')
    child_names = {j.find('child').get('link') for j in entries}
    roots = [l.get('name') for l in root.findall('link') if l.get('name') not in child_names]
    if len(roots) != 1:
        return None
    transforms = {roots[0]: base}
    for _ in range(len(entries)+1):
        changed = False
        for j in entries:
            parent, child = j.find('parent').get('link'), j.find('child').get('link')
            if child in transforms or parent not in transforms:
                continue
            if j.get('type') != 'fixed' and j.get('name') not in joints:
                continue
            origin = j.find('origin')
            xyz = [float(v) for v in (origin.get('xyz', '0 0 0') if origin is not None else '0 0 0').split()]
            roll, pitch, yaw = [float(v) for v in (origin.get('rpy', '0 0 0') if origin is not None else '0 0 0').split()]
            def rot(axis, angle):
                axis = np.asarray(axis, dtype=float)
                axis /= np.linalg.norm(axis)
                return matrix([*(axis*math.sin(angle/2)), math.cos(angle/2)])
            local = np.eye(4)
            local[:3, :3] = rot([0,0,1], yaw) @ rot([0,1,0], pitch) @ rot([1,0,0], roll)
            local[:3, 3] = xyz
            if j.get('type') in ['revolute', 'continuous']:
                axis = j.find('axis')
                local[:3, :3] = local[:3, :3] @ rot([float(v) for v in (axis.get('xyz', '1 0 0') if axis is not None else '1 0 0').split()], joints[j.get('name')])
            elif j.get('type') == 'prismatic':
                axis = j.find('axis')
                local[:3, 3] += local[:3, :3] @ np.array([float(v) for v in axis.get('xyz', '1 0 0').split()])*joints[j.get('name')]
            transforms[child] = transforms[parent] @ local
            changed = True
        if not changed:
            break
    bottoms = []
    for link in root.findall('link'):
        name = link.get('name', '')
        if 'foot' not in name.lower() or name not in transforms:
            continue
        for collision in link.findall('collision'):
            sphere = collision.find('geometry/sphere')
            if sphere is None:
                continue
            origin = collision.find('origin')
            offset = [float(v) for v in (origin.get('xyz', '0 0 0') if origin is not None else '0 0 0').split()]
            bottom = transforms[name] @ np.r_[offset, 1.]
            bottoms.append(float(bottom[2])-float(sphere.get('radius')))
    return min(bottoms) if bottoms else None


def log_frames(rec, config, root_link):
    import rerun as rr
    body = 'robot/'+root_link
    def axes(path, frame, size):
        rec.log(path, rr.Arrows3D(origins=[[0,0,0]]*3, vectors=(np.eye(3)*size).tolist(),
                 colors=[[218,83,76],[65,151,102],[64,117,204]], labels=['X','Y','Z'], show_labels=True), rr.CoordinateFrame(frame), static=True)
    axes('coordinates/world', config['world_frame'], .45)
    axes('coordinates/body', body, .3)
    if config.get('odom_to_base_translation') is not None:
        # Config is T_imu_base, so the inverse is T_base_imu.
        r = matrix(config['odom_to_base_quaternion_xyzw'])
        q = quaternion(config['odom_to_base_quaternion_xyzw'])
        rec.log('tf/display_imu_mount', rr.Transform3D(translation=(-r.T @ np.array(config['odom_to_base_translation'])).tolist(),
                 quaternion=[-q[0],-q[1],-q[2],q[3]], parent_frame=body, child_frame=config['odom_child_frame']), static=True)
        axes('coordinates/lidar_imu', config['odom_child_frame'], .2)
    if config.get('points_transform_confirmed'):
        rec.log('tf/display_lidar_mount', rr.Transform3D(translation=config['points_to_base_translation'], quaternion=config['points_to_base_quaternion_xyzw'],
                 parent_frame=body, child_frame=config['points_frame']), static=True)
        axes('coordinates/lidar', config['points_frame'], .25)


def log_floor(rec, z, center, world_frame):
    import rerun as rr
    x, y = center[:2]
    lines = []
    for v in np.arange(-3, 3.01, .5):
        lines.extend([[[x-3,y+v,z],[x+3,y+v,z]], [[x+v,y-3,z],[x+v,y+3,z]]])
    rec.log('reference/floor', rr.Boxes3D(centers=[[x,y,z-.009]], sizes=[[6,6,.015]], colors=[[221,230,237]]), rr.CoordinateFrame(world_frame), static=True)
    rec.log('reference/grid', rr.LineStrips3D(lines, colors=[173,190,207], radii=.001), rr.CoordinateFrame(world_frame), static=True)
