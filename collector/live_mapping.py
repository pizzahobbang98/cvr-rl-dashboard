"""Pure ROS message-to-telemetry conversions; no ROS/robot imports or commands."""
import math


def stamp(message):
    header=getattr(message,'header',None);value=getattr(header,'stamp',None)
    if value is None:return None,'unspecified'
    result=float(value.sec)+float(value.nanosec)*1e-9
    return (result,'ros_header') if result>0 else (None,'unspecified')


def sample(stream,message,sequence):
    t,clock=stamp(message)
    return {'stream':stream,'source_time':t,'clock_id':clock,'sequence':sequence,'signals':{},'joints':{}}


def _value(value):
    number=float(value)
    if not math.isfinite(number):raise ValueError('유효하지 않은 센서 값입니다.')
    return number


def lowstate(message,config,sequence):
    if not config.get('mapping_confirmed'):raise ValueError('LowState SDK 관절 순서를 확인한 뒤 mapping_confirmed를 설정하세요.')
    row=sample('lowstate',message,sequence);order=config['motor_order'];motors=message.motor_state
    if len(motors)<len(order):raise ValueError('수신한 모터 수가 설정한 관절 수보다 적습니다.')
    if hasattr(message,'tick'):row.update(source_time=float(message.tick)/1000,clock_id='unitree_tick_ms')
    for index,name in enumerate(order):
        motor=motors[index]
        for attr,quantity in [('q','position'),('dq','velocity'),('tau_est','torque'),('temperature','temperature')]:
            if hasattr(motor,attr):row['signals'][f'joint/{name}/{quantity}']=_value(getattr(motor,attr))
        if hasattr(motor,'q'):row['joints'][name]=_value(motor.q)
    imu=getattr(message,'imu_state',None)
    if imu is not None:
        for group,prefix in [('gyroscope','base/w'),('accelerometer','imu/acc/')]:
            for axis,value in zip('xyz',getattr(imu,group,[])):row['signals'][prefix+axis]=_value(value)
        q=getattr(imu,'quaternion',[])
        if len(q)==4:
            if sum(float(v)**2 for v in q)<1e-12:raise ValueError('IMU quaternion이 유효하지 않습니다.')
            values=[_value(q[1]),_value(q[2]),_value(q[3]),_value(q[0])]
            from .live_pose import gravity
            row['signals'].update({'imu/body_q'+a:v for a,v in zip('xyzw',values)})
            row['signals'].update({'imu/gravity_'+a:float(v) for a,v in zip('xyz',gravity(values))})
            if config.get('pose_source','imu_relative')=='imu_relative':
                row['base_pose']={'quaternion_xyzw':values,'frame_id':config.get('world_frame','odom')}
    for index,value in enumerate(getattr(message,'foot_force',[])):row['signals'][f'foot_force_raw/{index}']=_value(value)
    for attr in ['power_v','power_a']:
        if hasattr(message,attr):row['signals'][attr]=_value(getattr(message,attr))
    return row


def joint_state(message,config,sequence):
    row=sample('joint_states',message,sequence);known=set(config['motor_order'])
    if len(message.name)!=len(set(message.name)):raise ValueError('JointState 이름이 중복됐습니다.')
    for i,name in enumerate(message.name):
        if name not in known:continue
        for attr,quantity in [('position','position'),('velocity','velocity'),('effort','torque')]:
            values=getattr(message,attr,[])
            if i<len(values):row['signals'][f'joint/{name}/{quantity}']=_value(values[i])
        if i<len(message.position):row['joints'][name]=_value(message.position[i])
    if not row['joints']:raise ValueError('JointState와 URDF의 관절 이름이 맞지 않습니다.')
    return row


def imu(message,config,sequence):
    row=sample('imu',message,sequence)
    for axis in 'xyz':
        row['signals']['base/w'+axis]=_value(getattr(message.angular_velocity,axis));row['signals']['imu/acc/'+axis]=_value(getattr(message.linear_acceleration,axis))
    if config.get('pose_source','imu_relative')=='imu_relative' and (not getattr(message,'orientation_covariance',[]) or message.orientation_covariance[0]!=-1):
        row['base_pose']={'quaternion_xyzw':[_value(getattr(message.orientation,a)) for a in ['x','y','z','w']],'frame_id':config.get('world_frame','odom')}
    return row


def odometry(message,config,sequence):
    row=sample('odom',message,sequence);pose=message.pose.pose
    position=[_value(getattr(pose.position,a)) for a in 'xyz'];quaternion=[_value(getattr(pose.orientation,a)) for a in 'xyzw']
    offset=config.get('odom_to_base_translation');rotation=config.get('odom_to_base_quaternion_xyzw')
    if offset is not None:
        if message.child_frame_id!=config.get('odom_child_frame'):raise ValueError('Odometry child_frame_id와 확인된 장착 변환이 다릅니다.')
        import numpy as np
        def multiply(a,b):
            va=np.asarray(a[:3]);vb=np.asarray(b[:3]);return np.r_[a[3]*vb+b[3]*va+np.cross(va,vb),a[3]*b[3]-va@vb]
        q=np.asarray(quaternion,dtype=float);norm=np.linalg.norm(q)
        if norm<1e-9:raise ValueError('Odometry quaternion이 유효하지 않습니다.')
        q/=norm;local=np.asarray(rotation,dtype=float);local/=np.linalg.norm(local)
        conjugate=np.r_[-q[:3],q[3]];delta=multiply(multiply(q,[*offset,0.]),conjugate)[:3]
        for i,axis in enumerate('xyz'):row['signals']['odom/source_position_'+axis]=position[i]
        position=(np.asarray(position)+delta).tolist();quaternion=multiply(q,local).tolist()
    for axis in 'xyz':
        row['signals']['base/'+axis]=position['xyz'.index(axis)]
        # nav_msgs/Odometry twist is in child_frame_id, not the header/world frame.
        row['signals'][('odom/source_v' if offset is not None else 'odom/body_v')+axis]=_value(getattr(message.twist.twist.linear,axis))
    from .live_pose import gravity
    row['signals'].update({'odom/body_q'+a:v for a,v in zip('xyzw',quaternion)})
    row['signals'].update({'odom/gravity_'+a:float(v) for a,v in zip('xyz',gravity(quaternion))})
    if config.get('pose_source') in ['odometry','imu_with_odometry']:
        frame=message.header.frame_id
        if frame!=config.get('world_frame','odom'):raise ValueError('Odometry frame_id와 world_frame 설정이 다릅니다.')
        row['base_pose']={'position':position,'quaternion_xyzw':quaternion,'frame_id':frame}
    return row


def transforms(message,config,sequence):
    row=sample('tf',message,sequence);row['transforms']=[]
    for value in message.transforms:
        row['transforms'].append({'parent':value.header.frame_id,'child':value.child_frame_id,'translation':[_value(getattr(value.transform.translation,a)) for a in 'xyz'],'quaternion_xyzw':[_value(getattr(value.transform.rotation,a)) for a in ['x','y','z','w']]})
    return row


def policy(message,config,sequence):
    """Explicit std_msgs/String JSON from the policy runner; never executes it."""
    import json
    value=json.loads(message.data)
    if not isinstance(value,dict) or not isinstance(value.get('signals'),dict):raise ValueError('정책 상태 JSON에 signals가 필요합니다.')
    row=sample('policy',message,sequence);row['signals']={str(k):None if v is None else _value(v) for k,v in value['signals'].items()}
    row['clock_id']=str(value.get('clock_id','unspecified'));row['source_time']=value.get('source_time')
    return row
