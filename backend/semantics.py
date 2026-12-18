"""Reviewed display names. Preserve raw IDs, values and source semantics."""
import re

# Short labels describe quantities, not an unverified causal explanation.
TERMS = {
 'mujoco_fixed_stair_forward_command':('계단 이동 명령','목표','현재 자세·배포 규칙에 따라 생성된 계단 이동 명령입니다.'),
 'mujoco_one_tread_phase':('동작 주기 위치','목표','MuJoCo 제어기가 전달하는 현재 동작 주기의 sin/cos 입력입니다. 단계 번호와는 다릅니다.'),
 'mujoco_fixed_stair_height_grid':('주변 지형 높이 격자','주변 인식','알려진 시뮬 계단에서 계산한273개 높이 입력입니다. 실물 LiDAR 측정값은 아닙니다.'),
 'mujoco_repeated_stair_catch':('착지·접촉 전환 정보','접촉','배포 제어기가 접촉을 확인하며 전달하는 착지 관련 입력입니다.'),
 'mujoco_event_safe_two_tread_state':('계단 회복·출발 상태','동작 단계','지지 확인·회복·출발을 연결하기 위한 배포 제어기의 상태 입력입니다.'),
 'base_ang_vel':('몸체 회전 속도','몸 상태','몸체가 각 축을 중심으로 회전하는 속도입니다.'),
 'handstand_base_ang_vel':('몸체 회전','자세·균형','몸체 회전과 관련된 보상 항목입니다. 정확한 계산은 정의에서 확인합니다.'),
 'base_lin_vel':('몸체 이동 속도','몸 상태','정의된 좌표계에서의 선형 속도입니다. 실측·추정·시뮬 값을 구분합니다.'),
 'projected_gravity':('몸체 기준 중력 방향','몸 상태','몸체 좌표계로 표현한 중력 방향으로 기울기를 나타냅니다.'),
 'velocity_commands':('목표 이동 명령','목표','환경 또는 외부 제어기가 요청한 이동 명령입니다.'),
 'joint_pos_rel':('기준 자세 대비 관절 각도','관절','기준 관절 자세와 현재 각도의 차이입니다.'),
 'joint_vel_rel':('기준 대비 관절 속도','관절','설정된 기준 관절 속도 대비 값입니다.'),
 'joint_vel':('관절 속도','관절','관절이 움직이는 속도입니다.'),
 'last_action':('이전 정책 출력','과거 입력','이전 제어 시점의 행동입니다. 적용 명령과는 다를 수 있습니다.'),
 'gait_phase':('동작 주기 위치','목표','작업에서 정의한 동작 주기의 진행 상태입니다.'),
 'height_scan':('주변 높이 정보','주변 인식','설정된 센서 또는 시뮬레이터의 높이 관측입니다. 물리 라이다인지 출처를 확인합니다.'),
 'terrain_height':('지형 높이','주변 인식','설정된 지형 높이 값입니다.'),
 'reward_total':('전체 보상','보상','이 전이에 기록된 보상의 합계입니다.'),
 'joint_torques':('관절 토크 항목','구동·제약','관절 토크에 대한 보상 항목입니다. 토크 센서값 자체와 구분합니다.'),
 'dof_pos_limits':('관절 각도 제한','구동·제약','관절 가동 범위와 관련된 항목입니다.'),
 'energy':('에너지 항목','구동·제약','구동 에너지와 관련된 보상입니다. 정확한 식은 원본 함수 기준입니다.'),
 'undesired_contacts':('원치 않는 접촉','접촉','설정에서 지정한 부위의 접촉 항목입니다.'),
 'handstand_feet_air_time':('발이 떠 있는 시간','접촉','발의 공중 시간과 관련된 항목입니다.'),
 'handstand_air_time_at_landing':('착지 전 공중 시간','접촉','착지 시점에서 집계한 공중 시간 관련 항목입니다.'),
 'handstand_rear_height_floor':('뒷부분 높이 유지','자세·균형','작업에서 정의한 뒷부분 높이 기준과 관련됩니다.'),
 'handstand_forward_down_target':('앞쪽 하강 목표','작업 목표','작업의 앞쪽 하강 목표 관련 항목입니다.'),
 'handstand_forward_down_safety':('앞쪽 하강 제약','구동·제약','작업의 앞쪽 하강 제약 관련 항목입니다.'),
 'handstand_lateral_balance_curriculum':('좌우 균형','자세·균형','학습 단계에 따라 정의된 좌우 균형 항목입니다.'),
 'handstand_pre_orientation_l2':('진입 전 자세 오차','자세·균형','작업의 진입 전 기준 자세와 관련된 오차 항목입니다.'),
 'handstand_front_load_transfer':('앞다리 하중 이동','접촉','앞다리 사이 하중 분배와 관련된 항목입니다.'),
 'handstand_front_swing_trajectory':('앞다리 이동 경로','작업 목표','작업에서 정의한 앞다리 이동 경로 항목입니다.'),
 'handstand_rear_joint_vel':('뒷다리 관절 속도','동작 품질','뒷다리 관절 속도와 관련된 보상 항목입니다.'),
 'front_joint_acc':('앞다리 관절 가속도','동작 품질','앞다리 관절 속도 변화와 관련됩니다.'),
 'rear_joint_acc':('뒷다리 관절 가속도','동작 품질','뒷다리 관절 속도 변화와 관련됩니다.'),
 'front_action_rate':('앞다리 명령 변화','동작 품질','앞다리 행동의 시점 간 변화와 관련됩니다.'),
 'rear_action_rate':('뒷다리 명령 변화','동작 품질','뒷다리 행동의 시점 간 변화와 관련됩니다.'),
 'handstand_rear_action_authority':('뒷다리 행동 범위','구동·제약','뒷다리 행동의 허용 범위와 관련된 작업 항목입니다.'),
 'handstand_entry_joint_velocity_excess':('진입 시 관절 속도 초과','구동·제약','진입 단계의 관절 속도 초과와 관련됩니다.'),
 'handstand_joint_velocity_guard_margin':('관절 속도 여유','구동·제약','작업에서 정의한 관절 속도 여유 항목입니다.'),
 'handstand_front_hip_width':('앞다리 벌림 폭','자세·균형','앞다리 벌림 폭과 관련된 항목입니다.'),
 'handstand_forward_front_hip_width':('전진 시 앞다리 벌림','자세·균형','전진 단계의 앞다리 벌림과 관련됩니다.'),
 'platform_hold':('플랫폼 위 유지','작업 목표','플랫폼 위 유지 조건과 관련된 항목입니다.'),
 'platform_failure':('플랫폼 실패 항목','작업 목표','실패 정의에 따른 보상 항목이며 원인 판정 자체는 아닙니다.'),
 'platform_tangent_drift':('플랫폼 접선 방향 이탈','자세·균형','플랫폼의 접선 방향 이동과 관련됩니다.'),
 'platform_outward_drift':('플랫폼 바깥 방향 이탈','자세·균형','플랫폼 바깥 방향 이동과 관련됩니다.'),
 'platform_yaw_spin':('플랫폼 위 몸체 회전','자세·균형','플랫폼 위 수평 회전과 관련됩니다.'),
 'platform_inner_margin':('플랫폼 안쪽 여유','구동·제약','플랫폼 안쪽 경계와 관련된 작업 항목입니다.'),
 'platform_loaded_slip':('하중을 받는 발의 미끄럼','접촉','하중이 실린 발의 미끄럼 관련 항목입니다.'),
 'platform_edge_margin':('플랫폼 가장자리 여유','구동·제약','플랫폼 가장자리와의 여유 관련 항목입니다.'),
 'gx':('중력 방향 X','몸 상태','몸체 좌표계의 중력 방향 성분입니다.'),
 'gy':('중력 방향 Y','몸 상태','몸체 좌표계의 중력 방향 성분입니다.'),
 'gz':('중력 방향 Z','몸 상태','몸체 좌표계의 중력 방향 성분입니다.'),
 'wx':('몸체 회전 속도 X','몸 상태','기록된 각속도입니다.'),'wy':('몸체 회전 속도 Y','몸 상태','기록된 각속도입니다.'),'wz':('몸체 회전 속도 Z','몸 상태','기록된 각속도입니다.'),
 'ax':('가속도 X','몸 상태','IMU의 가속도 기록입니다.'),'ay':('가속도 Y','몸 상태','IMU의 가속도 기록입니다.'),'az':('가속도 Z','몸 상태','IMU의 가속도 기록입니다.'),
 'x':('몸체 위치 X','몸 상태','기록된 위치입니다.'),'y':('몸체 위치 Y','몸 상태','기록된 위치입니다.'),'z':('몸체 높이','몸 상태','기록 좌표계의 몸체 높이입니다.'),
 'vx_body':('몸체 기준 전후 속도','몸 상태','몸체 좌표계의 전후 속도입니다.'),'vy_body':('몸체 기준 좌우 속도','몸 상태','몸체 좌표계의 좌우 속도입니다.'),
 'vx_world':('세계 기준 속도 X','몸 상태','세계 좌표계의 속도입니다.'),'vy_world':('세계 기준 속도 Y','몸 상태','세계 좌표계의 속도입니다.'),
 'yaw_rad':('몸체 수평 방향','몸 상태','기록된 yaw 각도입니다.'),
 'terminated':('종료 조건 발생','사건','환경이 종료 조건을 반환했습니다.'),'truncated':('시간·외부 제한 종료','사건','환경이 truncation을 반환했습니다.'),'transition_done':('기록된 전이 종료','사건','종료 원인은 원본 정의를 확인합니다.'),
 'Train/mean_reward':('평균 학습 보상','학습','학습 logger가 집계한 값이며 한 시점의 보상과 다릅니다.'),
 'Train/mean_episode_length':('평균 에피소드 길이','학습','학습 logger가 집계한 에피소드 길이입니다. 길이의 단위는 원본 logger 명세에서 확인합니다.'),
 'Loss/value_function':('가치 예측 손실','학습','가치 함수 학습의 기록된 손실입니다.'),
 'Loss/surrogate':('정책 학습 손실','학습','정책 목적함수의 기록된 손실입니다.'),
 'Loss/entropy':('행동 분포 엔트로피','학습','분포의 퍼짐과 관련된 logger 값입니다.'),
 'Loss/learning_rate':('학습률','학습','학습 logger의 learning rate입니다.'),
 'Policy/mean_noise_std':('행동 분포 표준편차','학습','정책의 행동 분포 퍼짐과 관련됩니다.'),
 'settled':('안정화 비율','평가','원본 평가에서 정의한 settled 결과입니다.'),
 'relaunch_success':('재출발 성공 비율','평가','원본 평가의 재출발 성공 정의를 따릅니다.'),
 'entered':('진입 비율','평가','원본 평가의 진입 정의를 따릅니다.'),
 'stage_failure':('단계 실패 비율','평가','원본 평가의 단계 실패 정의를 따릅니다.'),
}
# Reviewed against archived reward implementations and their docstrings.
TERMS.update({
 'track_lin_vel_xy':('진입 전 이동 속도 추종','작업 목표','기립 진입에 따라 줄어드는 평면 이동 명령 추종 항목입니다.'),
 'track_ang_vel_z':('진입 전 회전 속도 추종','작업 목표','기립 진입에 따라 줄어드는 수평 회전 명령 추종 항목입니다.'),
 'handstand_base_lin_vel_xy':('기립 후 이동 명령 오차','작업 목표','진입 후 평면 이동 명령과 실제 속도의 차이 항목입니다.'),
 'handstand_velocity_tracking':('평균 이동 속도 추종','작업 목표','저역 통과 처리한 속도로 명령 추종을 평가합니다.'),
 'handstand_command_cycle_tracking':('한 걸음 주기의 이동 추종','작업 목표','앞발 동작 주기 전체의 평면 이동량·회전량을 확인하는 항목입니다.'),
 'handstand_alternating_landing_progress':('앞발 교대 착지 진행','접촉','한쪽 앞발의 지지·들림·착지 진행과 관련된 항목입니다.'),
 'handstand_front_contact_anchor':('앞발 지지점 미끄럼','접촉','접촉 때 저장한 세계 좌표의 기준점에서 발이 이동한 정도와 관련됩니다.'),
 'handstand_anchored_heading':('이동 중 방향 이탈','자세·균형','이동 명령 중 누적된 수평 방향 이탈과 관련된 항목입니다.'),
 'handstand_commanded_front_step':('명령 방향의 앞발 착지','작업 목표','지지를 유지하며 명령 방향으로 진행한 앞발 착지 관련 항목입니다.'),
 'handstand_commanded_yaw_rate_tracking':('회전 명령 추종','작업 목표','명시적인 회전 명령이 있을 때의 각속도 추종 항목입니다.'),
 'event_gated_sequence':('단계별 과제 보상','작업 목표','원본 상태 기계의 진입·양발 지지·안정·재출발 단계로 계산합니다.'),
 'relaunch_yaw_rate_excess':('양발 착지 후 회전 속도 초과','구동·제약','양 앞발 착지 이후 수평 회전 속도의 초과분에 대한 항목입니다.'),
})
LEGS={'FR':'오른쪽 앞다리','FL':'왼쪽 앞다리','RR':'오른쪽 뒷다리','RL':'왼쪽 뒷다리'}
PARTS={'hip':'벌림 관절','thigh':'위쪽 관절','calf':'무릎','foot':'발'}


def joint_label(name):
    parts=name.split('_')
    return f'{LEGS[parts[0]]} {PARTS.get(parts[1],parts[1])}' if len(parts)>1 and parts[0] in LEGS else name


def meaning(name):
    key=name.removeprefix('reward_')
    if key in TERMS:
        label,category,description=TERMS[key]
        return {'display_name':label,'category':category,'description':description,'meaning_status':'reviewed'}
    match=re.fullmatch(r'joint/([^/]+)/(position|velocity|target|torque|error)',name)
    if match:
        joint,quantity=match.groups();label={'position':'실제 위치','velocity':'실제 속도','target':'목표 위치','torque':'기록된 토크','error':'추종 오차'}[quantity]
        return {'display_name':f'{joint_label(joint)} · {label}','category':'관절','description':{'error':'목표 각도 − 실제 각도입니다. 같은 관절·단위로 계산합니다.'}.get(quantity,'실행에서 기록한 해당 관절 값입니다.'),'meaning_status':'mapped'}
    match=re.fullmatch(r'(q_art_|dq_art_|target_art_|tau_est_art_|raw_action_policy_)(\d+)',name)
    if match:
        prefix,index=match.groups();label={'q_art_':'관절 각도','dq_art_':'관절 속도','target_art_':'목표 관절 각도','tau_est_art_':'토크 추정','raw_action_policy_':'정책 원본 출력'}[prefix]
        return {'display_name':f'{label} [{index}]','category':'관절' if prefix!='raw_action_policy_' else '정책 출력','description':'배열 순서입니다. 관절 이름과 정책/구동기 순서의 매핑은 실행 설정을 확인합니다.','meaning_status':'quantity_only'}
    for prefix in ['Episode_Reward/','Episode_Termination/']:
        if name.startswith(prefix):
            result=meaning(name[len(prefix):]);return {**result,'display_name':('학습 보상 · ' if 'Reward' in prefix else '종료 집계 · ')+result['display_name'],'category':'학습'}
    if name.endswith('/time'):
        base=meaning(name[:-5]);return {**base,'display_name':base['display_name']+' · 시간 기준'}
    return {'display_name':name,'category':'기타','description':'의미 설명이 등록되지 않았습니다. 원본 이름·정의로 확인하세요.','meaning_status':'unregistered'}


def enrich_run(run):
    from .signal_schema import describe_signals
    from .analysis_signals import available_specs
    signals=[{**signal,**meaning(signal['name']),**{k:v for k,v in signal.items() if k in ['display_name','description','category','joint','quantity','provenance']}} for signal in run.get('signals',[])]
    signals+=available_specs(signals)
    robot=run.get('robot')
    if robot:
        from .robot import selection_parts
        robot={**robot,'parts':selection_parts(run)}
    source='simulation' if any(s.get('provenance')=='recorded_sim_state' for s in signals) else 'real_recording' if '실기' in run.get('metadata',{}).get('name','') else 'recording'
    return {**run,'robot':robot,'signals':describe_signals({**run,'signals':signals}),'analysis_context':{'mode':'recorded','source':source,'clock':'recorded_samples','live_connected':False}}


def enrich_policy(policy):
    from .identity import execution_identity
    policy={**policy,'execution_identity':execution_identity(policy)}
    from .sensor_context import group_roles,role_label,policy_sensor_context
    env=policy.get('config',{}).get('environment',{});groups=env.get('observations') or {}
    observations=[]
    for spec in policy.get('observation_specs',[]):
        group=groups.get(spec['group'],{})
        observations.append({**spec,**meaning(spec['name']),'group_history':group.get('history_length'),'effective_history':spec.get('history_length') or group.get('history_length') or 0,
                             'roles':group_roles(policy,spec['group']),'role':role_label(group_roles(policy,spec['group']))})
    inputs=policy.get('inputs') or [];outputs=policy.get('outputs') or []
    stages=[
        {'id':'input','title':'관측 입력','detail':f'{len(observations)}개 설정 항목','description':'정책/학습에 제공하는 정보입니다. 실제 기록값은 실행 기록에서 확인합니다.','data':observations},
        {'id':'preprocess','title':'전처리·과거 입력','detail':'배율 · 제한 · 이력','description':'관측을 정리해 모델에 넣는 단계입니다. 항목과 그룹 설정을 함께 확인합니다.','data':groups},
        {'id':'model','title':'정책 모델','detail':' → '.join([' / '.join(' × '.join(map(str,v.get('shape',[]))) for v in values) or '미수집' for values in [inputs,outputs]]),'description':'내보낸 모델의 실제 연산을 상세에서 확인합니다. 외부 모듈은 별도 단계입니다.','data':(policy.get('config',{}).get('agent') or {}).get('policy',{})},
        {'id':'action','title':'행동 변환','detail':'배율 · 관절 순서','description':'정책 출력과 실제 제어 명령의 관계를 정의합니다.','data':{'actions':env.get('actions'),'deployment':policy.get('config',{}).get('deployment')}},
        {'id':'environment','title':'환경·구동기','detail':'실행 결과','description':'구동기·환경의 응답과 보상은 실행 기록으로 확인합니다.','data':{'control_dt':policy.get('control_dt'),'terminations':env.get('terminations')}},
    ]
    return {**policy,'sensor_context':policy_sensor_context(policy),'observation_specs':observations,'reward_specs':[{**spec,**meaning(spec['name'])} for spec in policy.get('reward_specs',[])],'flow':stages}
