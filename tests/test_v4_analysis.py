import json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.core import Store,digest
from backend.importer import import_csv
from backend.semantics import enrich_run
from backend.sessions import import_session
from backend.robot import build_robot_rrd,robot_selection_patch


def fixture_session(tmp_path):
    store=Store(tmp_path/'data');root=store.root/'sample';root.mkdir()
    model=root/'policy.onnx';model.write_bytes(b'inert fixture')
    store.save_policy({'id':'p','name':'fixture','root':str(root),'model_source':{'sha256':digest(model)},'config':{}})
    (root/'trace.csv').write_text('env_id,episode_id,step,time_s,base/z,p,t,e\n0,0,0,0,.4,.1,.2,.1\n0,0,1,.02,.3,.2,.3,.1\n0,0,2,.04,.2,.3,.4,.1\n0,1,0,0,.1,.7,.8,.1\n')
    (root/'robot.urdf').write_text('<robot name="arm"><link name="base"/><link name="arm"><visual><geometry><box size=".1 .1 .5"/></geometry><material name="m"><color rgba=".3 .4 .6 1"/></material></visual></link><joint name="hinge" type="revolute"><parent link="base"/><child link="arm"/><axis xyz="0 1 0"/><limit lower="-1" upper="1" effort="5" velocity="2"/></joint></robot>')
    doc={'schema_version':1,'policy_id':'p','model_sha256':digest(model),'trace':'trace.csv','robot':{'urdf':'robot.urdf','joints':[{'name':'hinge','position':'p','target':'t','error':'e'}]},'signal_specs':{n:{'unit':'rad'} for n in ['p','t','e']}}
    (root/'session.json').write_text(json.dumps(doc));return store,import_session(store,root)


def test_purpose_metadata_preserves_raw_values_and_missing_torque(tmp_path):
    store,run=fixture_session(tmp_path);before=store.table(run['id']).to_pydict();view=enrich_run(run)
    height=next(s for s in view['signals'] if s['name']=='base/z');assert '높이' in height['aliases'] and '지면과의 거리' in height['description']
    p=next(s for s in view['signals'] if s['name']=='p');assert p['joint']=='hinge' and p['quantity']=='position' and p['unit']=='rad'
    assert not any(s.get('quantity')=='torque' for s in view['signals'])
    assert store.table(run['id']).to_pydict()==before


def test_interval_export_filters_exact_steps_and_keeps_original(tmp_path):
    store,run=fixture_session(tmp_path);client=TestClient(create_app(store.root));url=f'/api/runs/{run["id"]}/export?env=0&episode=0&fields=p,t&'
    response=client.get(url+'format=json&start_step=1&end_step=2');assert response.status_code==200
    doc=response.json();assert doc['data']['_step']==[1,2] and doc['rows']==2 and doc['raw_unsmoothed']
    assert doc['selection']['start_step']==1 and doc['signal_specs']
    assert len(client.get(url+'format=csv&start_step=1&end_step=1').text.splitlines())==2
    assert client.get(url+'format=json').json()['rows']==3
    assert client.get(url+'format=json&start_step=2&end_step=0').status_code==400
    assert store.table(run['id']).num_rows==4


def test_material_patch_changes_only_color_and_uses_existing_recording(tmp_path):
    from backend.rerun_compat import RrdReader
    store,run=fixture_session(tmp_path);base=build_robot_rrd(store,run['id'],'0','0');base_entry=RrdReader(base).recordings()[0]
    colors=[]
    for index,joint in enumerate(['hinge',None,'hinge']):
        data=robot_selection_patch(store,run['id'],'0','0',joint);assert len(data)<60000
        path=tmp_path/f'{index}.rrd';path.write_bytes(data);reader=RrdReader(path);entry=reader.recordings()[0]
        assert entry.recording_id==base_entry.recording_id and entry.application_id==base_entry.application_id
        values=[]
        for chunk in reader.stream().to_chunks():
            batch=chunk.to_record_batch();assert not any('blob' in field or 'positions' in field or 'half_sizes' in field for field in batch.schema.names)
            if 'Boxes3D:colors' in batch.schema.names:values.extend(batch.column('Boxes3D:colors').to_pylist())
        colors.append(values)
    assert colors[0]==colors[2] and colors[0]!=colors[1]
    with pytest.raises(ValueError,match='관절'):robot_selection_patch(store,run['id'],'0','0','bad')
    client=TestClient(create_app(store.root));url=f'/api/runs/{run["id"]}/robot/selection'
    assert client.post(url,json={'joint':'bad'}).status_code==400
    assert client.post(url,json={'joint':'hinge'},headers={'Origin':'https://external.invalid'}).status_code==403
