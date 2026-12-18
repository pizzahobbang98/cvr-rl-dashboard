"""Optional, non-destructive analysis channels computed from recorded samples."""
import numpy as np
import pyarrow as pa

DEFINITIONS = [
 ('analysis/body_speed','몸체 이동 속력','몸체·자세','m/s',['base/vx','base/vy','base/vz'],'norm','세계 좌표계 선형 속도 세 성분의 크기입니다.'),
 ('analysis/angular_speed','몸체 회전 속력','몸체·자세','rad/s',['base/wx','base/wy','base/wz'],'norm','기록된 각속도 세 성분의 크기입니다.'),
 ('analysis/body_tilt','몸체 수직축 기울기','몸체·자세','deg',['base/qx','base/qy','base/qz','base/qw'],'tilt','몸체 Z축과 세계 수직축 사이의 각도입니다. 목표 자세 오차는 아닙니다.'),
 ('analysis/front_load','앞발 접촉력 합','접촉·하중','N',['contact/FR','contact/FL'],'sum','양쪽 앞발에 기록된 접촉 normal force의 합입니다.'),
 ('analysis/rear_load','뒷발 접촉력 합','접촉·하중','N',['contact/RR','contact/RL'],'sum','양쪽 뒷발에 기록된 접촉 normal force의 합입니다.'),
 ('analysis/total_load','전체 발 접촉력 합','접촉·하중','N',['contact/FR','contact/FL','contact/RR','contact/RL'],'sum','네 발 normal force의 합입니다. 중량이나 충격량과는 다릅니다.'),
 ('analysis/front_balance','앞발 좌우 접촉력 차이 비율','접촉·하중','ratio',['contact/FL','contact/FR'],'balance','(왼쪽−오른쪽)/(양쪽 힘의 절댓값 합). 지지력이 없으면 결측입니다.'),
 ('analysis/vertical_acceleration','몸체 수직 가속도','몸체·자세','m/s²',['base/vz'],'derivative','세계 Z속도의 시간 변화로 계산합니다. IMU의 specific force와 다르며 첫 표본과 결측 경계는 비웁니다.'),
]

def available_specs(signals):
    names={s['name'] for s in signals};by_name={s['name']:s for s in signals};out=[]
    for name,label,category,unit,deps,operation,description in DEFINITIONS:
        expected='N' if deps[0].startswith('contact/') else 'm/s' if deps[0].startswith('base/v') else 'rad/s' if deps[0].startswith('base/w') else None
        units_match=expected is None or all(by_name.get(n,{}).get('unit')==expected for n in deps)
        if name not in names and set(deps)<=names and units_match:
            out.append({'name':name,'display_name':label,'short_name':label,'category':category,'unit':unit,'provenance':'derived','source_label':'계산값','description':description,'dependencies':deps,'operation':operation})
    return out

def augment(table,signals):
    if not table.num_rows:return table
    specs=available_specs(signals);raw=table.to_pydict()
    for spec in specs:
        if spec['name'] in table.column_names:continue
        deps=np.array([[np.nan if v is None else v for v in raw[n]] for n in spec['dependencies']],dtype=float).T
        valid=np.isfinite(deps).all(axis=1);values=np.full(len(deps),np.nan);op=spec['operation']
        if op=='norm':values[valid]=np.linalg.norm(deps[valid],axis=1)
        elif op=='sum':values[valid]=deps[valid].sum(axis=1)
        elif op=='balance':
            denominator=np.abs(deps).sum(axis=1);valid&=denominator>1e-9
            values[valid]=(deps[valid,0]-deps[valid,1])/denominator[valid]
        elif op=='tilt':
            norm=np.linalg.norm(deps,axis=1);valid&=norm>1e-9;q=deps[valid]/norm[valid,None]
            values[valid]=np.degrees(np.arccos(np.clip(1-2*(q[:,0]**2+q[:,1]**2),-1,1)))
        else:
            times=np.array([np.nan if v is None else v for v in raw['_time']]);dt=np.diff(times)
            same=np.array([raw['_env'][i]==raw['_env'][i-1] and raw['_episode'][i]==raw['_episode'][i-1] for i in range(1,len(deps))])
            okay=valid[1:]&valid[:-1]&np.isfinite(dt)&(dt>0)&same
            indexes=np.where(okay)[0]+1;values[indexes]=(deps[indexes,0]-deps[indexes-1,0])/dt[okay]
        table=table.append_column(spec['name'],pa.array([float(v) if np.isfinite(v) else None for v in values],type=pa.float64()))
    return table
