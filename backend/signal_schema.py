"""Human-readable analysis metadata; never changes recorded values or joint order."""
import re

QUANTITIES={'position':'관절 위치','target':'적용 목표','error':'추종 오차','velocity':'관절 속도','torque':'토크'}
SOURCE_LABELS={'recorded_sim_state':'시뮬레이션 상태','derived':'계산값','estimated':'추정값','command':'명령값','measured':'기록값'}


def describe_signals(run):
    robot=run.get('robot') or {};joint_fields={}
    joint_labels={j['name']:j.get('label',j['name']) for j in robot.get('joints',[])}
    for joint in robot.get('joints',[]):
        for quantity,name in joint.get('fields',{}).items():joint_fields[name]=(joint['name'],joint.get('label',joint['name']),quantity)
    result=[]
    for original in run.get('signals',[]):
        signal=dict(original);name=signal['name'];aliases=[signal.get('display_name',''),signal.get('category','')]
        quantity=signal.get('quantity');joint=signal.get('joint');joint_name=signal.get('joint_label') or (signal.get('display_name','').split(' · ')[0] if joint else joint)
        if name in joint_fields:joint,joint_name,quantity=joint_fields[name]
        match=re.fullmatch(r'joint/([^/]+)/(position|target|error|velocity|torque)',name)
        if match and not joint:joint,quantity=match.groups();joint_name=joint
        legacy=re.fullmatch(r'(q_art_|dq_art_|target_art_|tau_est_art_)(\d+)',name)
        if legacy and not joint:
            quantity={'q_art_':'position','dq_art_':'velocity','target_art_':'target','tau_est_art_':'torque'}[legacy[1]]
            joint='art_'+legacy[2];joint_name=f'관절 [{legacy[2]}] · 이름 미명시'
            # The *_art channel contract uses articulation order. Do not mix with raw_action_policy.
            signal['unit']=signal.get('unit') or {'position':'rad','target':'rad','velocity':'rad/s','torque':'N·m'}[quantity]
            aliases+=['관절',joint_name]
            if legacy[1]=='tau_est_art_':signal['source_label']='토크 추정값'
        if joint:
            signal.update(joint=joint,joint_label=joint_labels.get(joint,joint_name),quantity=quantity,short_name=QUANTITIES.get(quantity,signal.get('display_name',name)))
            aliases += [joint,joint_name,QUANTITIES.get(quantity,''),'모터','추종','명령' if quantity=='target' else '']
            if quantity=='target':signal['source_label']='적용 명령'
        if name=='base/z':
            signal.update(display_name='몸체 수직 위치',short_name='몸체 수직 위치',description='세계 좌표계의 몸체 Z 위치입니다. 지면과의 거리는 아닙니다.')
            aliases+=['높이','고도','수직','base_z']
        if name.startswith('base/q'):
            signal['short_name']='자세 원본 · '+name.split('/')[-1].upper();aliases+=['기울기','자세','방향','쿼터니언','quaternion']
            signal['description']='세계 좌표계의 자세 quaternion 성분입니다. 각도 단위의 기울기 값은 아닙니다.'
        if name in ['base/vx','base/vy','base/vz']:
            world=signal.get('frame_id') in ['world','map'] or '세계' in signal.get('display_name','')
            label={'base/vx':'몸체 X방향 속도','base/vy':'몸체 Y방향 속도','base/vz':'몸체 수직 속도' if world else '몸체 Z방향 속도'}[name]
            signal.update(display_name=label,short_name=label)
            if name=='base/vz':signal['description']='세계 Z방향의 이동 속도입니다. 양수는 위로, 음수는 아래로 움직임을 뜻합니다. 목표 속도 오차와는 다릅니다.' if world else '등록된 좌표계의 Z방향 속도입니다. 세계 수직 방향인지 확인한 뒤 해석하세요.'
        if name.startswith('base/v'):aliases+=['이동','속도','몸체','선속도','수직' if name=='base/vz' else '']
        if name.startswith('base/w'):aliases+=['회전','속도','몸체','각속도']
        if name in ['contact/FR','contact/FL','contact/RR','contact/RL']:
            label={'contact/FR':'오른쪽 앞발 접촉력','contact/FL':'왼쪽 앞발 접촉력','contact/RR':'오른쪽 뒷발 접촉력','contact/RL':'왼쪽 뒷발 접촉력'}[name]
            signal.update(display_name=label,short_name=label)
        if name.startswith('contact/') or signal.get('category')=='접촉':aliases+=['발','지지','접촉','하중','힘']
        if name.startswith('reward_'):aliases+=['보상','reward']
        signal['short_name']=signal.get('short_name') or signal.get('display_name',name)
        signal['source_label']=signal.get('source_label') or SOURCE_LABELS.get(signal.get('provenance'),'기록값')
        signal['aliases']=sorted({str(a) for a in aliases if a})
        result.append(signal)
    return result
