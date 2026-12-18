import json
from fastapi.testclient import TestClient
from backend.app import create_app
from backend.core import Store,digest
from test_v4_analysis import fixture_session


def test_bookmark_focus_rename_restart_isolation_and_originals(tmp_path):
    store,run=fixture_session(tmp_path);before=digest(__import__('pathlib').Path(run['data_file']));client=TestClient(create_app(store.root));url=f'/api/runs/{run["id"]}/marks'
    focus={'joint':'hinge','fields':['p','t','e'],'range':[0.,.04],'axis':'time','reference_step':0,'smoothing':.3,'columns':'1'}
    response=client.post(url,json={'env':'0','episode':'0','step':1,'label':'착지','focus':focus});assert response.status_code==200
    mark=response.json();assert mark['focus']==focus
    assert client.patch(url+'/'+mark['id'],json={'label':'첫 접촉'}).status_code==200
    fresh=TestClient(create_app(store.root));saved=fresh.get(url+'?env=0&episode=0').json();assert saved[0]['label']=='첫 접촉' and saved[0]['focus']==focus
    assert fresh.get(url+'?env=0&episode=1').json()==[]
    assert client.post(url,json={'step':99,'label':'밖'}).status_code==400
    for bad in [{'joint':'not-a-joint'},{'fields':['absent']},{'fields':[{}]},{'range':[3,1]},{'reference_step':9},{'smoothing':2}]:
        assert client.post(url,json={'step':1,'label':'잘못된 표시','focus':focus|bad}).status_code==400
    assert client.patch(url+'/'+mark['id'],json={'label':' '}).status_code==400
    assert client.delete(url+'/'+mark['id']).status_code==200 and fresh.get(url+'?env=0&episode=0').json()==[]
    assert digest(__import__('pathlib').Path(run['data_file']))==before


def test_folder_tree_moves_cycles_order_and_non_destructive_delete(tmp_path):
    store,run=fixture_session(tmp_path);client=TestClient(create_app(store.root));url='/api/workspace/actions'
    def act(**body):
        r=client.post(url,json=body);assert r.status_code==200,r.text;return r.json()
    state=client.get('/api/workspace').json();assert len(state['nodes'])==1;original=state['nodes'][0]['id']
    folder=act(op='add_folder',name='분석')['last_created_id'];nested=act(op='add_folder',name='하강',parent_id=folder)['last_created_id']
    page=act(op='add_page',name='착지 장면',parent_id=nested,target={'policy_id':'p','view':'signals','run_id':run['id'],'env':'0','episode':'0','step':1})['last_created_id']
    state=act(op='move',id=original,parent_id=folder);assert next(n for n in state['nodes'] if n['id']==original)['parent_id']==folder
    assert client.post(url,json={'op':'move','id':folder,'parent_id':nested}).status_code==400
    assert client.post(url,json={'op':'move','id':folder,'parent_id':folder}).status_code==400
    state=act(op='move',id=original,parent_id=nested,before_id=page);siblings=[n['id'] for n in state['nodes'] if n['parent_id']==nested];assert siblings==[original,page]
    state=act(op='down',id=original);assert [n['id'] for n in state['nodes'] if n['parent_id']==nested]==[page,original]
    act(op='rename',id=folder,name='분석 자료');state=act(op='delete',id=nested)
    assert all(n['parent_id']==folder for n in state['nodes'] if n['id'] in [page,original])
    act(op='delete',id=folder);state=client.get('/api/workspace').json();assert all(n['parent_id'] is None for n in state['nodes'])
    fresh=TestClient(create_app(store.root));assert fresh.get('/api/workspace').json()==state
    act(op='delete',id=original);assert len(client.get('/api/workspace').json()['nodes'])==1
    assert store.policy('p')['name']=='fixture' and store.run(run['id'])['rows']==4
    assert client.post(url,json={'op':'add_page','name':'오류','target':{'policy_id':'p','view':'wrong'}}).status_code==400
    assert client.post(url,json={'op':'move','id':page,'parent_id':'missing'}).status_code==400
    assert client.post(url,json={'op':'rename','id':page,'name':'외부'},headers={'Origin':'https://external.invalid'}).status_code==403


def test_new_policy_is_added_once_without_restoring_removed_shortcut(tmp_path):
    store,run=fixture_session(tmp_path);client=TestClient(create_app(store.root));first=client.get('/api/workspace').json();node=first['nodes'][0]
    client.post('/api/workspace/actions',json={'op':'delete','id':node['id']});assert client.get('/api/workspace').json()['nodes']==[]
    store.save_policy(store.policy('p')|{'id':'new','root':str(tmp_path/'new'),'name':'new'})
    state=client.get('/api/workspace').json();assert len(state['nodes'])==1 and state['nodes'][0]['target']['policy_id']=='new'
    assert client.get('/api/workspace').json()==state
