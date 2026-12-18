import numpy as np
import pyarrow as pa
from fastapi.testclient import TestClient
from backend.analysis_signals import augment,available_specs
from backend.app import create_app
from backend.robot import selection_parts
from backend.recordings import import_sensor_asset
from test_v4_analysis import fixture_session


def test_derived_channels_preserve_gaps_orientation_sign_and_episode_boundaries():
    q=2**-.5
    raw=pa.table({'_step':[0,1,2,0],'_time':[0.,.02,.04,0.],'_env':['0','0','0','1'],'_episode':['0']*4,
      'base/vz':[0.,2.,None,7.],'base/qx':[0.,q,-q,0.],'base/qy':[0.]*4,'base/qz':[0.]*4,'base/qw':[1.,q,-q,1.],
      'contact/FR':[20.,0.,None,4.],'contact/FL':[30.,0.,1.,6.]})
    specs=[{'name':n,'unit':'N' if n.startswith('contact/') else 'm/s' if n=='base/vz' else ''} for n in raw.column_names]
    out=augment(raw,specs).to_pydict()
    assert out['analysis/front_load']==[50.,0.,None,10.]
    assert out['analysis/front_balance']==[.2,None,None,.2]
    assert np.allclose(out['analysis/body_tilt'],[0,90,90,0])
    assert out['analysis/vertical_acceleration']==[None,100.,None,None]
    assert 'analysis/body_speed' not in out
    assert raw.column_names==['_step','_time','_env','_episode','base/vz','base/qx','base/qy','base/qz','base/qw','contact/FR','contact/FL']
    assert all(s['provenance']=='derived' for s in available_specs(specs))
    assert augment(augment(raw,specs),specs).column_names==augment(raw,specs).column_names
    unknown=[{**s,'unit':''} for s in specs]
    assert not any(s['name']=='analysis/front_load' for s in available_specs(unknown))
    assert not any(s['name']=='analysis/vertical_acceleration' for s in available_specs([{**s,'unit':'mm/s'} for s in specs]))


def test_body_selection_contract_and_sensor_kind_filter(tmp_path):
    store,run=fixture_session(tmp_path);parts=selection_parts(run)
    assert parts[0]['name']=='__body__' and parts[0]['kind']=='body'
    assert parts[1]['kind']=='joint'
    client=TestClient(create_app(store.root))
    response=client.post(f'/api/runs/{run["id"]}/robot/selection',json={'joint':'__body__'})
    assert response.status_code==200 and response.content
    path=tmp_path/'elevation.npz';np.savez(path,x=np.array([0.,1.]),y=np.array([0.,1.]),elevation_m=np.array([[0.,1.],[np.nan,2.]]))
    sensor=import_sensor_asset(store,run['policy_id'],path,{'role':'reference','time_alignment':'not_aligned'})
    url=f'/api/runs/{sensor["id"]}/recording.rrd'
    assert client.get(url+'?kind=elevation').status_code==200
    assert client.get(url+'?kind=image').status_code==400
    import imageio.v2 as imageio
    image=tmp_path/'camera.png';imageio.imwrite(image,np.zeros((2,3,3),dtype=np.uint8))
    sensor['sensor_frames'].append({'id':'front','kind':'image','role':'policy_input','file':store.register_file(run['policy_id'],image),'step':0,'env':'0','episode':'0','frame_id':'camera_front','resolution':[3,2]})
    store.save_run(sensor)
    assert client.get(url+'?kind=image&sensor_id=front').status_code==200
    assert client.get(url+'?kind=image&sensor_id=rear').status_code==400
