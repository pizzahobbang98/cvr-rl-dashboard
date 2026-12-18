"""All fixtures are synthetic. Reading an ONNX graph must never run it."""
import json
import onnx
import pytest
from onnx import TensorProto, helper
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.core import digest
from backend.model_channels import channel_map
from backend.research import catalogue, change_project
from test_project_lifecycle import pair, confirm


def example(root):
    (root/'exported').mkdir(parents=True)
    x=helper.make_tensor_value_info('obs',TensorProto.FLOAT,['batch',4])
    y=helper.make_tensor_value_info('action',TensorProto.FLOAT,['batch',2])
    nodes=[helper.make_node('Gemm',['obs','W'],['z']),
           helper.make_node('Relu',['z'],['hidden']),
           helper.make_node('Gemm',['hidden','A'],['left']),
           helper.make_node('Gemm',['hidden','B'],['right']),
           helper.make_node('Add',['left','right'],['sum']),
           helper.make_node('Tanh',['sum'],['action'])]
    params=[helper.make_tensor(k,TensorProto.FLOAT,[i,j],[0.1]*(i*j))
            for k,i,j in [('W',4,8),('A',8,2),('B',8,2)]]
    model=helper.make_model(helper.make_graph(nodes,'example',[x],[y],params))
    path=root/'exported'/'actor.onnx'
    onnx.save(model,path)
    (root/'second.onnx').write_bytes(path.read_bytes())
    (root/'model.pt').write_bytes(b'synthetic')
    (root/'log.jsonl').write_text('{}')
    (root/'agent.yaml').write_text('algorithm: {class_name: PPO}')
    spec=dict(model_sha256=digest(path),inputs=dict(obs=[
        dict(name='몸통 각속도',components=['x','y','z'],unit='rad/s',transform='standardized'),
        dict(name='몸통 높이',unit='m',transform='identity')]),
        outputs=dict(action=[dict(name='목표 각도',components=['왼쪽','오른쪽'],unit='rad')]))
    (root/'model_io.json').write_text(json.dumps(spec))
    return path


@pytest.fixture
def setup(tmp_path,monkeypatch):
    from backend import lab_activity
    monkeypatch.setattr(lab_activity,'gpu_status',lambda: [])
    app=create_app(tmp_path/'db')
    store=app.state.store
    pair(store)
    root=store.root/'demo'
    path=example(root)
    with TestClient(app) as client:
        yield client,store,root,path


def test_inventory_and_choice(setup,tmp_path):
    c,store,root,path=setup
    (root/'linked.onnx').symlink_to(path)
    url='/api/import'
    body=dict(path=str(root))
    assert c.post(url+'/folders',json={'path':str(tmp_path)}).status_code==403
    assert c.post(url+'/folders',json=body).json()['folders']==['exported']
    view=c.post(url+'/preview',json=body).json()
    assert [i['name'] for i in view['models']]==['exported/actor.onnx','second.onnx']
    assert len(view['settings'])==2 and len(view['other_logs'])==1
    assert not store.policies()
    assert c.post(url,json=body).status_code==400
    assert c.post(url,json=dict(body,model='linked.onnx')).status_code==400
    body.update(model='exported/actor.onnx',revision=view['revision'])
    (root/'env.yaml').write_text('{}')
    assert c.post(url,json=body).status_code==400
    body.pop('revision')
    a=c.post(url,json=body).json()
    b=c.post(url,json=dict(body,model='second.onnx')).json()
    assert a['id']!=b['id'] and c.post(url,json=dict(body,model='second.onnx')).json()['id']==b['id']
    assert len(store.policies())==2
    doc=c.get('/api/policies/'+a['id']).json()
    assert doc['model']['nodes'][1]['output_shapes']==[['batch',8]]
    assert len(doc['model']['edges'])==8
    rows=doc['channels']['inputs'][0]['rows']
    assert rows[2]['component']=='z' and rows[2]['unit']=='rad/s' and rows[2]['tensor_unit']=='무차원'
    assert rows[3]['tensor_unit']=='m'
    assert doc['channels']['outputs'][0]['rows'][0]['tensor_unit']=='미확인'
    path.write_bytes(b'bad')
    new=c.post(url,json=body).json()
    assert new['id']!=a['id'] and not new['model'] and new['warnings']
    assert store.policy(a['id'])['model']==a['model']


def test_unverified_axes_do_not_borrow_units():
    p=dict(inputs=[dict(name='x',shape=[1,3])],model_source=dict(sha256='match'))
    spec=dict(model_sha256='match',inputs={'x':[dict(name='position',unit='m',size=3)]})
    for bad in (None,dict(spec,model_sha256='other'),dict(spec,inputs={}),dict(spec,inputs={'x':[dict(name='a',size=2)]})):
        assert not channel_map(p,bad)['inputs'][0]['rows']
    for shape in ([1,'n'],[3,3,3],[4097],[]):
        assert not channel_map(dict(p,inputs=[dict(name='x',shape=shape)]),spec)['inputs'][0]['rows']


def test_model_links_are_explicit_and_scoped(setup):
    c,store,root,path=setup
    doc=c.post('/api/import',json=dict(path=str(root),model='second.onnx')).json()
    first=catalogue(store,'first')
    other=catalogue(store,'second')
    job=next(e for e in first['experiments'] if e['id']=='first1')['jobs'][0]
    body=dict(policy_id=doc['id'],model_sha256=digest(path),revision=first['revision'],experiment='first1',trial=job['id'],checkpoint='model.pt')
    def send(**updates):
        return c.post('/api/research/first/models',json=dict(body,**updates))
    assert send(model_sha256='stale').status_code==409
    assert send(experiment='second1').status_code==400
    assert send(trial=other['experiments'][0]['jobs'][0]['id']).status_code==404
    assert send(checkpoint='../common.bin').status_code==400
    assert send(experiment='first2').status_code==400
    (root/'model.pt').write_bytes(b'different')
    assert send().status_code==400
    (root/'model.pt').write_bytes(b'synthetic')
    link=send().json()['model_links'][0]
    assert link['matched_to']=='checkpoint' and link['checkpoint_sha256']==job['checkpoint']
    assert link['model_sha256']!=job['checkpoint'] and link['seed']==7
    assert send().status_code==409 and catalogue(store,'second')==other
    assert not send(unlink=True,revision=catalogue(store,'first')['revision']).json()['model_links']
    assert store.policy(doc['id']) and path.exists()
    change_project(store,'first',confirm(catalogue(store,'first')))
    assert send().status_code==404


def test_checkpoint_only_and_untrusted_side_files(setup):
    c,store,root,path=setup
    folder=root/'weights'
    folder.mkdir()
    (folder/'last.pt').write_bytes(b'not a serialized model')
    (folder/'config.json').write_text('{}')
    doc=c.post('/api/import',json=dict(path=str(folder))).json()
    policy=c.get('/api/policies/'+doc['id']).json()
    assert policy['model'] is None and not policy['channels']['inputs']
    assert not policy['execution_identity']['model_sha256']
    (folder/'env.yaml').write_text('observations: [')
    assert c.post('/api/import',json=dict(path=str(folder))).status_code==400
    (folder/'env.yaml').write_text('observations: [1,2]')
    assert c.post('/api/import',json=dict(path=str(folder))).status_code==400


def test_manifest_hash_cannot_be_used_as_a_local_checkpoint(setup):
    c,store,root,path=setup
    doc=c.post('/api/import',json=dict(path=str(root),model='second.onnx')).json()
    first=catalogue(store,'first')
    exp=first['experiments'][0]
    tid=exp['jobs'][0]['id']
    with store.connect() as db:
        db.execute('UPDATE research_trials SET meta=? WHERE id=?',
                   (json.dumps(dict(reported_checkpoint_sha256=digest(root/'model.pt'))),tid))
    first=catalogue(store,'first')
    assert not first['experiments'][0]['jobs'][0]['checkpoint']
    body=dict(policy_id=doc['id'],model_sha256=digest(path),revision=first['revision'],
              experiment=exp['id'],trial=tid,checkpoint='model.pt')
    reply=c.post('/api/research/first/models',json=body)
    assert reply.json()['model_links'][0]['matched_to']=='reported'
    assert not catalogue(store,'first')['experiments'][0]['jobs'][0]['checkpoint']


def test_multiple_tensors_and_dynamic_axes_are_checked_independently():
    p=dict(inputs=[dict(name='obs',shape=['batch',3]),dict(name='history',shape=['batch','n'])],
           outputs=[dict(name='obs',shape=[1,3])],model_source=dict(sha256='match'))
    fields=[dict(name='angle',unit='rad',size=3,transform='scaled')]
    spec=dict(model_sha256='match',inputs={'obs':fields,'history':fields})
    info=channel_map(p,spec)
    assert info['inputs'][0]['rows'][0]['unit']=='rad'
    assert info['inputs'][0]['rows'][0]['tensor_unit']=='미확인'
    assert not info['inputs'][1]['rows'] and not info['outputs'][0]['rows']
    fields[0]['size']=4
    assert not channel_map(p,spec)['inputs'][0]['rows']


def test_multiple_exports_do_not_inherit_folder_evaluation(setup):
    c,store,root,path=setup
    folder=root/'evaluation'
    folder.mkdir()
    (folder/'metrics.json').write_text(json.dumps(dict(seed=1,num_episodes=2,success=1)))
    body=dict(path=str(root),model='second.onnx')
    doc=c.post('/api/import',json=body).json()
    assert doc['bundle']['evaluation_candidates']==1
    assert doc['evaluation_count']==0 and doc['warnings']
    path.unlink()
    only=c.post('/api/import',json=body).json()
    assert only['evaluation_count']==1
