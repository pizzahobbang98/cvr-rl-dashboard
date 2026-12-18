"""Persistent navigation references; never move or delete research files."""
import json,uuid
import math
from fastapi import HTTPException
from pydantic import BaseModel,Field

VIEWS={'model','io','signals','rewards','sensors','training','evaluation','figures','live'}

def validate_view_state(store,pid,state):
    if not isinstance(state,dict) or len(json.dumps(state))>32768:raise ValueError('페이지의 보기 설정을 확인하세요.')
    allowed={'analysis','joint','replayOpen','sensor','sensorDisplay','trainingRun','trainingMetrics','evalCondition','evalMetric','rangeState','reference','mediaSource','mediaClips','liveSource','liveJoint','liveView'}
    if set(state)-allowed:raise ValueError('지원하지 않는 보기 설정입니다.')
    span=state.get('rangeState')
    if span is not None:
        if not isinstance(span,dict) or set(span)-{'key','mode','range'} or not isinstance(span.get('key',''),str) or span.get('mode') not in ['all','custom','focus','clip','bookmark','recording']:raise ValueError('분석 구간을 확인하세요.')
        values=span.get('range')
        if values is not None and (not isinstance(values,list) or len(values)!=2 or any(not isinstance(v,(int,float)) or not math.isfinite(v) for v in values) or values[1]<=values[0]):raise ValueError('분석 구간을 확인하세요.')
    reference=state.get('reference')
    if reference is not None and (not isinstance(reference,dict) or set(reference)-{'key','step'} or not isinstance(reference.get('key',''),str) or reference.get('step') is not None and not isinstance(reference['step'],int)):raise ValueError('비교 기준점을 확인하세요.')
    if 'mediaSource' in state and state['mediaSource'] not in ['MuJoCo','Isaac Sim','Gazebo']:raise ValueError('영상 출처를 확인하세요.')
    clips=state.get('mediaClips',{})
    if not isinstance(clips,dict) or len(clips)>100 or any(not isinstance(v,str) for v in clips.values()):raise ValueError('영상 선택을 확인하세요.')
    analysis=state.get('analysis',{})
    if not isinstance(analysis,dict) or set(analysis)-{'questionId','custom','smoothing','columns'}:raise ValueError('분석 설정을 확인하세요.')
    fields=analysis.get('custom')
    if fields is not None and (not isinstance(fields,list) or len(fields)>16 or any(not isinstance(n,str) for n in fields)):raise ValueError('선택 신호를 확인하세요.')
    if analysis.get('columns','2') not in ['1','2','3'] or not isinstance(analysis.get('smoothing',0),(int,float)) or not math.isfinite(analysis.get('smoothing',0)) or not 0<=analysis.get('smoothing',0)<=.95:raise ValueError('그래프 표시 설정을 확인하세요.')
    if not isinstance(analysis.get('questionId',''),str):raise ValueError('분석 주제를 확인하세요.')
    for key in ['joint','trainingRun','evalCondition','evalMetric','liveSource','liveJoint']:
        if key in state and not isinstance(state[key],str):raise ValueError('보기 선택을 확인하세요.')
    if 'sensorDisplay' in state and state['sensorDisplay'] not in ['scene','points']:raise ValueError('센서 표시 방식을 확인하세요.')
    if 'liveView' in state and state['liveView'] not in ['robot','points','coordinates','combined','camera']:raise ValueError('실시간 보기 방식을 확인하세요.')
    if 'replayOpen' in state and not isinstance(state['replayOpen'],bool):raise ValueError('실행 표시를 확인하세요.')
    sensor=state.get('sensor')
    if sensor is not None:
        if not isinstance(sensor,dict) or set(sensor)-{'key','step','kind','sensor','context'}:raise ValueError('센서 선택을 확인하세요.')
        run=store.run(sensor.get('key'))
        if run['policy_id']!=pid:raise ValueError('다른 정책의 센서입니다.')
        if not isinstance(sensor.get('step',0),(int,float)) or not math.isfinite(sensor.get('step',0)):raise ValueError('센서 시점을 확인하세요.')
        for key in ['kind','sensor','context']:
            if not isinstance(sensor.get(key,''),str):raise ValueError('센서 선택을 확인하세요.')
        if not any(f.get('kind')==sensor.get('kind') and str(f.get('id') or f.get('kind'))==sensor.get('sensor') and f"{f.get('env','0')}|{f.get('episode','0')}"==sensor.get('context') for f in run.get('sensor_frames',[])):raise ValueError('센서 종류·환경을 확인하세요.')
    training=state.get('trainingRun')
    if training:
        run=store.run(training)
        if run['policy_id']!=pid or run['kind']!='training':raise ValueError('학습 로그 선택을 확인하세요.')
    metrics=state.get('trainingMetrics')
    if metrics is not None:
        if not isinstance(metrics,dict) or set(metrics)-{'run','names'} or not isinstance(metrics.get('names'),list) or len(metrics['names'])>16:raise ValueError('학습 지표를 확인하세요.')
        if metrics.get('run'):
            run=store.run(metrics['run'])
            if run['policy_id']!=pid or run['kind']!='training' or any(n not in {s['name'] for s in run['signals']} for n in metrics['names']):raise ValueError('학습 지표를 확인하세요.')
    return state

def _read(store,connection):
    connection.execute('CREATE TABLE IF NOT EXISTS workspace_tree(id INTEGER PRIMARY KEY,document TEXT NOT NULL)')
    row=connection.execute('SELECT document FROM workspace_tree WHERE id=1').fetchone()
    state=json.loads(row[0]) if row else {'nodes':[],'known_policy_ids':[],'revision':0}
    added=False
    for policy in store.policies():
        if policy['id'] not in state['known_policy_ids']:
            state['nodes'].append({'id':'policy-'+policy['id'],'kind':'page','name':policy['name'],'parent_id':None,'target':{'policy_id':policy['id'],'view':'model'}})
            state['known_policy_ids'].append(policy['id']);added=True
    if added:state['revision']+=1
    return state

def _save(connection,state):
    connection.execute('INSERT INTO workspace_tree VALUES(1,?) ON CONFLICT(id) DO UPDATE SET document=excluded.document',(json.dumps(state,ensure_ascii=False),))
    return state

def get_workspace(store):
    with store.lock,store.connect() as connection:return _save(connection,_read(store,connection))

def apply_action(store,body):
    with store.lock,store.connect() as connection:
        state=_read(store,connection);nodes=state['nodes'];byid={n['id']:n for n in nodes};op=body['op'];node=byid.get(body.get('id'))
        def name():
            value=str(body.get('name') or '').strip()
            if not value or len(value)>100:raise ValueError('이름은 1~100자로 입력하세요.')
            return value
        def parent():
            pid=body.get('parent_id') or None
            if pid and (pid not in byid or byid[pid]['kind']!='folder'):raise ValueError('대상 폴더가 없습니다.')
            cursor=pid
            while cursor:
                if node and cursor==node['id']:raise ValueError('자기 자신이나 하위 폴더로 이동할 수 없습니다.')
                cursor=byid[cursor].get('parent_id')
            return pid
        if op in ['add_folder','add_page']:
            if len(nodes)>=1000:raise ValueError('페이지가 너무 많습니다.')
            entry={'id':uuid.uuid4().hex[:20],'kind':'folder' if op=='add_folder' else 'page','name':name(),'parent_id':parent()}
            if op=='add_page':
                target=body.get('target') or {};pid=target.get('policy_id');store.policy(pid)
                if target.get('view') not in VIEWS:raise ValueError('대시보드 보기를 선택하세요.')
                entry['target']={k:target[k] for k in ['policy_id','view','run_id','env','episode','step','sensor_id'] if k in target}
                if 'state' in target:entry['target']['state']=validate_view_state(store,pid,target['state'])
                if target.get('sensor_id'):
                    sensor=store.run(target['sensor_id'])
                    if sensor['policy_id']!=pid or not sensor.get('sensor_frames'):raise ValueError('정책의 센서 자료를 선택하세요.')
                if target.get('run_id'):
                    run=store.run(target['run_id'])
                    if run['policy_id']!=pid:raise ValueError('정책과 실행이 다릅니다.')
                    env=str(target.get('env','0'));episode=str(target.get('episode','0'))
                    if not any(str(e['env'])==env and str(e['episode'])==episode for e in run.get('episodes',[])):raise ValueError('실행의 환경·에피소드가 없습니다.')
                    if 'step' in target:
                        steps=store.table(run['id'],env,episode,[])['_step'].to_pylist()
                        if target['step'] not in steps:raise ValueError('시점이 실행 범위 밖입니다.')
            nodes.append(entry);state['last_created_id']=entry['id']
        else:
            if node is None:raise ValueError('폴더 또는 페이지가 없습니다.')
            if op=='rename':node['name']=name()
            elif op=='delete':
                for child in nodes:
                    if child.get('parent_id')==node['id']:child['parent_id']=node.get('parent_id')
                nodes.remove(node)
            elif op=='move':
                pid=parent();before=byid.get(body.get('before_id'))
                if body.get('before_id') and (before is None or before.get('parent_id')!=pid):raise ValueError('정렬 대상이 같은 폴더에 없습니다.')
                if before is not node:
                    nodes.remove(node);node['parent_id']=pid
                    nodes.insert(nodes.index(before) if before else len(nodes),node)
            elif op in ['up','down']:
                siblings=[n for n in nodes if n.get('parent_id')==node.get('parent_id')];i=siblings.index(node);j=i+(-1 if op=='up' else 1)
                if 0<=j<len(siblings):
                    a,b=nodes.index(node),nodes.index(siblings[j]);nodes[a],nodes[b]=nodes[b],nodes[a]
            else:raise ValueError('지원하지 않는 정리 작업입니다.')
        state['revision']+=1
        return _save(connection,state)

class TreeAction(BaseModel):
    op:str
    id:str|None=None
    parent_id:str|None=None
    before_id:str|None=None
    name:str|None=None
    target:dict|None=None

def install(app,store):
    @app.get('/api/workspace')
    def workspace():return get_workspace(store)
    @app.post('/api/workspace/actions')
    def mutate(body:TreeAction):
        try:return apply_action(store,body.model_dump(exclude_none=True))
        except ValueError as exc:raise HTTPException(400,str(exc)) from exc
