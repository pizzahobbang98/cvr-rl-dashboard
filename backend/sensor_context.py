"""Explain configured policy inputs without inventing recorded sensor values."""
from __future__ import annotations
import math


def group_roles(policy,group):
    configured=policy.get('config',{}).get('agent',{}).get('obs_groups') or {}
    actor=set(configured.get('policy',[]))|set(configured.get('actor',[]))
    critic=set(configured.get('critic',[]))
    roles=[role for role,groups in [('actor',actor),('critic',critic)] if group in groups]
    if not configured:roles=['critic' if 'critic' in group else 'actor']
    return roles


def role_label(roles):
    if roles==['actor','critic']:return '정책·가치망 공통'
    if roles==['critic']:return '학습용 가치 판단'
    if roles==['actor']:return '정책 입력'
    return '사용 그룹 미확정'


def policy_sensor_context(policy):
    config=policy.get('config',{});groups=config.get('agent',{}).get('obs_groups') or {}
    native=(policy.get('runtime_contract') or {}).get('height_grid')
    if native:
        return {'actor_groups':groups.get('policy',[]),'critic_groups':groups.get('critic',[]),
                'height_inputs':[native|{'name':'height_grid','roles':['actor'],'source_type':native.get('source_type','configured_sensor')}],
                'basis':'verified_native_deployment_contract','recorded_values':False}
    scene=config.get('environment',{}).get('scene') or {}
    height=[]
    for spec in policy.get('observation_specs',[]):
        if not any(token in spec.get('name','').lower() for token in ['height_grid','height_scan','terrain_height']):continue
        params=spec.get('params') or {};sensor_name=(params.get('sensor_cfg') or {}).get('name')
        sensor=scene.get(sensor_name) or {};pattern=sensor.get('pattern_cfg') or {}
        resolution=pattern.get('resolution');size=pattern.get('size');shape=None
        if isinstance(resolution,(int,float)) and math.isfinite(resolution) and resolution>0 and isinstance(size,(list,tuple)) and len(size)==2:
            if all(isinstance(v,(int,float)) and math.isfinite(v) and v>=0 for v in size):shape=[int(round(v/resolution))+1 for v in size]
        source_type='simulation_raycast' if 'ray_caster' in str(sensor.get('class_type','')).lower() else 'configured_sensor'
        normalizes_max='terrain_relative_height_grid' in str(spec.get('func',''))
        height.append({'group':spec['group'],'name':spec['name'],'roles':group_roles(policy,spec['group']),
                       'sensor_name':sensor_name,'source_type':source_type,'shape':shape,'cells':math.prod(shape) if shape else None,
                       'resolution_m':resolution,'update_period':sensor.get('update_period'),
                       'scale':params.get('scale') if normalizes_max else spec.get('scale'),
                       'clip_height_m':params.get('clip_height') if normalizes_max else None,
                       'reference':'grid_maximum' if normalizes_max else 'not_declared'})
    return {'actor_groups':groups.get('policy',groups.get('actor',[])),'critic_groups':groups.get('critic',[]),'height_inputs':height,
            'basis':'saved_training_configuration','recorded_values':False}
