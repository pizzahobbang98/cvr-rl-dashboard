"""Execution identity includes the entire configured policy, never just its base net."""
import hashlib
import json


def session_policy(policy, document):
    """A comparison page keeps independently verified model versions."""
    if policy.get('kind')!='comparison':return policy
    version_id=document.get('policy_version_id')
    variants=policy.get('policy_versions',[])
    variant=next((v for v in variants if v.get('id')==version_id),None)
    if variant is None:raise ValueError('비교 페이지에 등록된 정책 버전을 선택하세요.')
    if not variant.get('model_source',{}).get('sha256'):raise ValueError('정책 버전의 모델 SHA256이 필요합니다.')
    return {**policy,**variant,'kind':'policy','policy_versions':[]}


def source_identity(policy):
    """Keep learned model and conventional controller artifacts distinct."""
    field='controller' if policy.get('kind')=='controller' else 'model'
    return field+'_sha256',(policy.get(field+'_source') or {}).get('sha256')


def execution_identity(policy):
    components=[{'name':m['name'],'sha256':m.get('sha256')} for m in policy.get('execution_stack',[])]
    payload={'version':1,'model_sha256':(policy.get('model_source') or {}).get('sha256'),
             'components':components,'deployment':policy.get('config',{}).get('deployment',{}),
             'runtime_contract':policy.get('runtime_contract',{}),'control_dt':policy.get('control_dt'),
             'source_hashes':(policy.get('provenance',{}).get('single_drop_capture') or policy.get('provenance',{}).get('capture_plan') or {}).get('source_hashes',{})}
    if policy.get('kind')=='controller':
        payload.pop('model_sha256')
        payload['controller_sha256']=source_identity(policy)[1]
    canonical=json.dumps(payload,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    return {'fingerprint':hashlib.sha256(canonical.encode()).hexdigest(),**payload}


def verify_identity(policy,document):
    version_id=document.get('policy_version_id') if policy.get('kind')=='comparison' else None
    policy=session_policy(policy,document)
    field,expected=source_identity(policy)
    if expected and document.get(field)!=expected:raise ValueError('제어 코드 SHA256이 실행 명세와 다릅니다.' if field=='controller_sha256' else '정책 모델 SHA256이 실행 명세와 다릅니다.')
    identity=execution_identity(policy)
    if policy.get('execution_stack'):
        provided=document.get('execution_identity')
        fingerprint=provided.get('fingerprint') if isinstance(provided,dict) else provided
        if not all(c['sha256'] for c in identity['components']):raise ValueError('정책 구성별 SHA256이 필요합니다.')
        if fingerprint!=identity['fingerprint']:raise ValueError('복합 정책의 execution_identity가 다릅니다. 전체 구성과 실행 설정을 확인하세요.')
        return {'status':'full_stack_verified','fingerprint':identity['fingerprint'],**({'policy_version_id':version_id,'model_sha256':expected} if version_id else {})}
    return {'status':('controller_verified' if field=='controller_sha256' else 'model_verified') if expected else 'identity_unavailable',field:expected}
