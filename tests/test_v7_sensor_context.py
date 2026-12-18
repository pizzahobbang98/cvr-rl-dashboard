from backend.sensor_context import group_roles,policy_sensor_context
from backend.semantics import enrich_policy


def configured_policy():
    return {'config':{'agent':{'obs_groups':{'policy':['history','terrain','handoff'],
                       'critic':['state','terrain_value','handoff']}},
              'environment':{'scene':{'scanner':{'class_type':'isaaclab.sensors.ray_caster.ray_caster:RayCaster',
                      'update_period':.02,'pattern_cfg':{'size':[1.,.6],'resolution':.05}}}}},
            'observation_specs':[
                {'group':'terrain','name':'height_grid','func':'terrain_relative_height_grid',
                 'params':{'sensor_cfg':{'name':'scanner'},'clip_height':.2,'scale':5.}},
                {'group':'terrain_value','name':'height_grid','func':'terrain_relative_height_grid',
                 'params':{'sensor_cfg':{'name':'scanner'},'clip_height':.2,'scale':1.}},
                {'group':'handoff','name':'state_transition','params':{}},
                {'group':'history','name':'base_height','params':{}}],
            'inputs':[{'shape':[1,547]}],'outputs':[{'shape':[1,12]}]}


def test_actor_critic_roles_follow_saved_group_mapping_and_shared_groups():
    p=configured_policy()
    assert group_roles(p,'terrain')==['actor']
    assert group_roles(p,'terrain_value')==['critic']
    assert group_roles(p,'handoff')==['actor','critic']
    assert group_roles(p,'unused')==[]
    p['config']['agent']['obs_groups']['policy'].append('critic_named_actor_group')
    assert group_roles(p,'critic_named_actor_group')==['actor']
    enriched=enrich_policy(p)
    shared=next(s for s in enriched['observation_specs'] if s['group']=='handoff')
    assert shared['role']=='정책·가치망 공통'


def test_height_grid_configuration_is_not_a_recorded_real_sensor_capture():
    context=policy_sensor_context(configured_policy());actor,critic=context['height_inputs']
    assert len(context['height_inputs'])==2  # Body height is not a terrain grid.
    assert actor['shape']==[21,13] and actor['cells']==273
    assert actor['scale']==5 and critic['scale']==1
    assert actor['reference']=='grid_maximum' and actor['clip_height_m']==.2
    assert actor['source_type']=='simulation_raycast'
    assert context['recorded_values'] is False
    assert context['basis']=='saved_training_configuration'
    assert not policy_sensor_context({'config':{},'observation_specs':[]})['height_inputs']


def test_unknown_grid_geometry_does_not_invent_a_shape():
    p=configured_policy();p['config']['environment']['scene']['scanner']['pattern_cfg']['resolution']=0
    assert policy_sensor_context(p)['height_inputs'][0]['shape'] is None
