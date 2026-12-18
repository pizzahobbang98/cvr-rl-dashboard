from types import SimpleNamespace as NS
import math
from pathlib import Path
import numpy as np
import pytest
from collector.live_pose import PoseComposer,gravity,matrix,multiply
from collector import live_mapping
from backend.live import LiveManager
from backend.live_scene import reference_floor
from test_v17_live_figures import live_config
from test_v4_analysis import fixture_session


def test_display_pose_keeps_real_imu_tilt_and_lio_position_and_expires():
    cfg={'pose_source':'imu_with_odometry','world_frame':'map'}
    composer=PoseComposer(cfg)
    # 20-degree roll from the body IMU; the odometry has a different yaw and tilt.
    q=[math.sin(math.radians(10)),0,0,math.cos(math.radians(10))]
    imu={'stream':'lowstate','signals':{'imu/body_q'+a:v for a,v in zip('xyzw',q)}}
    assert 'base_pose' not in composer.apply(imu,now=1)
    oq=[0,0,math.sin(.4),math.cos(.4)]
    pose={'position':[1,2,3],'quaternion_xyzw':oq,'frame_id':'map'}
    odom={'stream':'odom','signals':{},'base_pose':dict(pose)}
    fused=composer.apply(odom,now=1.05)['base_pose']
    assert fused['position']==[1,2,3]
    assert gravity(fused['quaternion_xyzw'])==pytest.approx(gravity(q))
    assert not np.allclose(gravity(fused['quaternion_xyzw']),[0,0,-1])
    assert odom['signals']['pose/gravity_disagreement_deg']==pytest.approx(20)
    stale={'stream':'lowstate','signals':dict(imu['signals'])}
    assert 'base_pose' not in composer.apply(stale,now=1.5)
    assert stale['signals']['pose/position_age_s']==pytest.approx(.45)


def test_lowstate_records_original_imu_quaternion_with_odometry_mode():
    msg=NS(tick=12,motor_state=[NS(q=.1)],imu_state=NS(quaternion=[1.,0.,0.,0.],gyroscope=[],accelerometer=[]))
    cfg={'motor_order':['a'],'mapping_confirmed':True,'pose_source':'odometry'}
    row=live_mapping.lowstate(msg,cfg,1)
    assert 'base_pose' not in row
    assert [row['signals']['imu/body_q'+a] for a in 'xyzw']==[0,0,0,1]
    assert [row['signals']['imu/gravity_'+a] for a in 'xyz']==[0,0,-1]


def test_reference_floor_is_first_pose_geometry_not_robot_adjustment(tmp_path):
    path=tmp_path/'feet.urdf'
    path.write_text('''<robot name="r"><link name="body"/><link name="foot"><collision><geometry><sphere radius="0.02"/></geometry></collision></link><joint name="leg" type="revolute"><parent link="body"/><child link="foot"/><origin xyz="0 0 -0.3"/><axis xyz="0 1 0"/></joint></robot>''')
    pose={'position':[1,2,.5],'quaternion_xyzw':[0,0,0,1]}
    assert reference_floor(path,{'leg':0},pose)==pytest.approx(.18)
    assert pose['position']==[1,2,.5]
    assert reference_floor(path,{},pose) is None
    assert reference_floor(path,{'leg':0},{'quaternion_xyzw':[0,0,0,1]}) is None


def test_four_scene_modes_require_verified_mount_and_matching_sensor_frame(tmp_path):
    store,run=fixture_session(tmp_path);m=LiveManager(store);cfg=live_config(run)
    s=m.start(m.save(cfg)['id'])
    try:
        for mode in ['robot','points','coordinates','camera']:assert s.fit_view(mode=mode)
        with pytest.raises(ValueError,match='장착'):s.fit_view(mode='combined')
    finally:s.close()
    cfg.update(points_transform_confirmed=True,points_frame='lidar',points_to_base_translation=[.2,0,.1],points_to_base_quaternion_xyzw=[0,0,0,1])
    s=m.start(m.save(cfg)['id'])
    try:
        assert s.fit_view(mode='combined')
        p=np.array([[1,2,3]],dtype='<f4').tobytes()
        with pytest.raises(ValueError,match='frame_id'):s.sensor('points',p,'wrong',0.,'test')
        assert s.sensor('points',p,'lidar',0.,'test')['accepted']
        assert s.status()['streams']['points']['alignment']=='awaiting_matching_pose'
    finally:s.close()


def test_saved_real_snapshot_demonstrates_lio_body_imu_disagreement():
    # One simultaneous diagnostic sample, not a fabricated quaternion history.
    import json
    root=Path(__file__).resolve().parents[1]
    if not (root/'artifacts/go2-v54-live-snapshot.json').is_file() and not (root/'data/live-captures/go2-v54-v19/source.json').is_file():
        pytest.skip('Requires the local Go2 snapshot and its matching capture configuration')
    value=json.loads((root/'artifacts/go2-v54-live-snapshot.json').read_text())
    config=json.loads((root/'data/live-captures/go2-v54-v19/source.json').read_text())
    samples=value['samples'];q=samples['lowstate']['quaternion_wxyz'];q=[q[1],q[2],q[3],q[0]]
    odom=multiply(samples['odom']['quaternion_xyzw'],config['odom_to_base_quaternion_xyzw'])
    angle=math.degrees(math.acos(float(gravity(q)@gravity(odom))))
    assert 10<angle<14
    mount=config['odom_to_base_quaternion_xyzw'];inverse=[-v for v in mount[:3]]+[mount[3]]
    corrected=multiply(samples['odom']['quaternion_xyzw'],inverse)
    corrected_angle=math.degrees(math.acos(float(gravity(q)@gravity(corrected))))
    assert corrected_angle<1.5
