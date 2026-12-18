import pyarrow as pa
from fastapi.testclient import TestClient
from backend.availability import signal_availability
from backend.app import create_app
from backend.core import Store
from backend.sensor_context import policy_sensor_context


def test_availability_distinguishes_zero_gaps_empty_columns_and_derived_values():
    t=pa.table({'zero':[0.,0.,0.],'empty':[None,None,None],
                'gap':[None,float('nan'),3.],'nonfinite':[float('inf'),None,float('-inf')],
                'derived':[None,1.,2.],'flag':[False,True,None]})
    specs=[{'name':n,'provenance':'derived' if n=='derived' else 'measured'} for n in t.column_names]+[{'name':'absent'}]
    result=signal_availability(t,specs);by={c['name']:c for c in result['channels']}
    assert result['recorded']==3 and result['derived']==1 and result['empty']==2
    assert by['zero']['valid_count']==3 and by['gap']['valid_count']==1
    assert by['empty']['status']=='empty' and by['nonfinite']['status']=='empty'
    assert by['derived']['missing_count']==1 and by['flag']['valid_count']==2
    assert 'absent' not in by


def test_availability_respects_environment_and_episode_instead_of_global_field_presence(tmp_path):
    store=Store(tmp_path/'data');store.save_policy({'id':'p','root':str(tmp_path),'config':{}})
    run={'id':'r','policy_id':'p','kind':'telemetry','axis':'episode_step','signals':[{'name':'x'},{'name':'empty'}],
         'rows':3,'metadata':{},'episodes':[{'env':'0','episode':'0','count':2},{'env':'1','episode':'0','count':1}]}
    store.save_run(run,{'_step':[0,1,0],'_time':[0.,.02,0.],'_env':['0','0','1'],'_episode':['0']*3,'x':[0.,1.,None],'empty':[None]*3})
    client=TestClient(create_app(store.root))
    assert client.get('/api/runs/r/availability').status_code==400
    a=client.get('/api/runs/r/availability?env=0&episode=0').json()
    b=client.get('/api/runs/r/availability?env=1&episode=0').json()
    assert a['rows']==2 and a['recorded']==1 and a['empty']==1
    assert b['rows']==1 and b['recorded']==0 and b['empty']==2
    points=client.get('/api/runs/r/signals?env=0&episode=0&fields=x').json()['points']
    assert points[0][-1]==0 and points[1][-1]==1


def test_native_policy_contract_does_not_claim_a_real_lidar_or_recorded_capture():
    policy={'config':{'agent':{'obs_groups':{'policy':['actor']}}},'runtime_contract':{'height_grid':{
        'shape':[21,13],'cells':273,'scale':5,'source_type':'known_simulation_terrain','reference':'grid_maximum'}}}
    c=policy_sensor_context(policy)
    assert c['height_inputs'][0]['roles']==['actor'] and c['height_inputs'][0]['scale']==5
    assert c['basis']=='verified_native_deployment_contract' and c['recorded_values'] is False
