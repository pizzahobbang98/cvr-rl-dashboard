"""Display-only pose composition. Never sends a robot command or levels a pose."""
import math
import time
import numpy as np


def quaternion(value):
    q = np.asarray(value, dtype=float)
    if q.shape != (4,) or not np.isfinite(q).all() or np.linalg.norm(q) < 1e-9:
        raise ValueError('유효한 quaternion xyzw가 필요합니다.')
    return q / np.linalg.norm(q)


def multiply(a, b):
    a, b = quaternion(a), quaternion(b)
    return np.r_[a[3]*b[:3] + b[3]*a[:3] + np.cross(a[:3], b[:3]), a[3]*b[3] - a[:3]@b[:3]]


def matrix(value):
    x, y, z, w = quaternion(value)
    return np.array([[1-2*(y*y+z*z), 2*(x*y-z*w), 2*(x*z+y*w)],
                     [2*(x*y+z*w), 1-2*(x*x+z*z), 2*(y*z-x*w)],
                     [2*(x*z-y*w), 2*(y*z+x*w), 1-2*(x*x+y*y)]])


def gravity(value):
    return matrix(value).T @ np.array([0., 0., -1.])


def heading(value):
    r = matrix(value)
    # The lateral axis stays horizontal during a sagittal handstand.
    if np.linalg.norm(r[:2, 1]) > .1:
        return math.atan2(-r[0, 1], r[1, 1])
    return math.atan2(r[1, 0], r[0, 0])


class PoseComposer:
    """Register heading once; preserve actual body IMU tilt and LIO position.

    Registration is for display. This is not a state estimator/calibration.
    Inputs must arrive within max_age seconds on the collector monotonic clock.
    """
    def __init__(self, config, max_age=.25):
        self.config = config
        self.max_age = max_age
        self.body = self.odom = None
        self.offset = None

    def apply(self, row, now=None):
        mode=self.config.get('pose_source')
        if mode not in ['imu_with_odometry','odometry']:
            return row
        now = time.monotonic() if now is None else now
        signals = row['signals']
        if all('imu/body_q'+a in signals for a in 'xyzw'):
            self.body = (now, quaternion([signals['imu/body_q'+a] for a in 'xyzw']))
        if row['stream'] == 'odom' and row.get('base_pose'):
            self.odom = (now, row.pop('base_pose') if mode=='imu_with_odometry' else row['base_pose'])
        if not self.body or not self.odom:
            return row
        ti, q = self.body
        to, odom = self.odom
        signals['pose/position_age_s'] = max(0., now-to)
        if max(now-ti, now-to) > self.max_age:
            return row
        disagreement = math.degrees(math.acos(float(np.clip(gravity(q) @ gravity(odom['quaternion_xyzw']), -1., 1.))))
        signals['pose/gravity_disagreement_deg'] = disagreement
        if mode=='odometry':
            return row
        if self.offset is None:
            angle = heading(odom['quaternion_xyzw']) - heading(q)
            self.offset = [0., 0., math.sin(angle/2), math.cos(angle/2)]
        composed = multiply(self.offset, q)
        row['base_pose'] = {'position': odom['position'], 'quaternion_xyzw': composed.tolist(),
                            'frame_id': self.config['world_frame'], 'orientation_source': 'body_imu_heading_registered',
                            'position_source': 'pointlio_odometry', 'position_age_s': max(0., now-to),
                            'imu_age_s': max(0., now-ti)}
        return row
