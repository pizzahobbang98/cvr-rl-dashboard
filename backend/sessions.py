"""Explicit session association: model digest, trace, named robot and timed media."""
from pathlib import Path
import csv
import json
import math
import time
from .core import digest,read_config,uid
from .importer import import_csv


def within(root,relative):
    path=(root/relative).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():raise ValueError('실행 자료의 경로가 범위를 벗어나거나 없습니다.')
    return path


def import_session(store,root):
    root=Path(root).resolve();doc=read_config(root/'session.json')
    if doc.get('schema_version')!=1:raise ValueError('지원하지 않는 실행 명세입니다.')
    policy=store.policy(doc['policy_id'])
    from .identity import source_identity,verify_identity,session_policy
    field,expected=source_identity(session_policy(policy,doc))
    if not expected or doc.get(field)!=expected:raise ValueError('제어 코드 SHA256이 실행 명세와 다릅니다.' if field=='controller_sha256' else '정책 모델 SHA256이 실행 명세와 다릅니다.')
    identity=verify_identity(policy,doc)
    trace=within(root,doc['trace'])
    # Check all source relationships before adding the run to the catalogue.
    with trace.open(newline='',encoding='utf-8-sig') as stream:
        reader=csv.DictReader(stream);headers=set(reader.fieldnames or []);ranges={};clocks={}
        for index,row in enumerate(reader):
            key=(str(row.get('env_id',row.get('env','0'))),str(row.get('episode_id',row.get('episode','0'))))
            step=int(row.get('step_id',row.get('episode_step',row.get('step',index))))
            if key in ranges and step<=ranges[key][1]:raise ValueError('같은 환경·에피소드의 step은 중복 없이 증가해야 합니다.')
            value=next((row[k] for k in ['time_s','elapsed_s','time','timestamp'] if row.get(k) not in [None,'']),None)
            stamp=float(value) if value is not None else None
            if stamp is not None and (not math.isfinite(stamp) or clocks.get(key) and clocks[key][-1][1] is not None and stamp<=clocks[key][-1][1]):raise ValueError('같은 환경·에피소드의 시각은 유한하며 증가해야 합니다.')
            clocks.setdefault(key,[]).append((step,stamp))
            ranges[key]=(ranges.get(key,(step,step))[0],step)
    if not ranges:raise ValueError('실행 기록이 비어 있습니다.')
    allowed_specs={'display_name','description','category','unit','joint','quantity','frame_id','source','provenance'}
    if any(set(spec)-allowed_specs for spec in doc.get('signal_specs',{}).values()):raise ValueError('신호 명세에서는 원본 이름·범위를 바꿀 수 없습니다.')
    if set(doc.get('signal_specs',{}))-headers:raise ValueError('CSV에 없는 신호 명세가 있습니다.')
    from .media_validation import validate_media
    media_checks=[]
    for entry in doc.get('media',[]):
        key=(str(entry.get('env','0')),str(entry.get('episode','0')))
        if key not in ranges:raise ValueError('영상과 실행의 환경·에피소드가 다릅니다.')
        media_checks.append(validate_media(within(root,entry['path']),entry,clocks[key]))
    for event in doc.get('events',[]):
        key=(str(event.get('env','0')),str(event.get('episode','0')))
        if key not in ranges or int(event['step']) not in {step for step,_ in clocks[key]}:raise ValueError('사건 시점이 기록 범위 밖입니다.')
    sensor_assets=[]
    sensor_steps={key:{step for step,_ in values} for key,values in clocks.items()}
    for frame in doc.get('sensor_frames',[]):
        key=(str(frame.get('env','0')),str(frame.get('episode','0')))
        if frame.get('kind') not in ['image','depth','pointcloud','scan','elevation']:
            raise ValueError('지원하지 않는 센서 종류입니다.')
        if key not in sensor_steps or frame.get('step') not in sensor_steps[key]:
            raise ValueError('센서 시점이 실행 기록 범위 밖입니다.')
        if 'time_s' in frame and (not isinstance(frame['time_s'],(int,float)) or not math.isfinite(frame['time_s'])):
            raise ValueError('센서 시각이 유효하지 않습니다.')
        sensor_assets.append((frame,within(root,frame['path'])))
    robot=doc.get('robot')
    if robot:
        from .robot import prepare_robot
        robot=prepare_robot(store,policy['id'],root,robot,headers)
    replay=None
    if doc.get('replay'):
        spec=doc['replay'];state=within(root,spec['state']);scene=within(root,spec['scene'])
        replay={**spec,'state':str(state),'scene':str(scene),'asset_root':str(root),'state_sha256':digest(state),'scene_sha256':digest(scene),'asset_hashes':{str(path.relative_to(root)):digest(path) for path in scene.parent.rglob('*') if path.is_file()}}
    with store.lock:
        try:previous=store.run(uid(policy['id'],str(trace),digest(trace)))
        except KeyError:previous={}
        run=import_csv(store,policy['id'],trace,doc.get('metadata',{}))
        specs=doc.get('signal_specs',{});run['signals']=[signal|specs.get(signal['name'],{}) for signal in run['signals']]
        media=[]
        for entry,check in zip(doc.get('media',[]),media_checks):
            path=within(root,entry['path'])
            media.append({**entry,'validation':check,'id':uid(run['id'],path,digest(path)),'file':store.register_file(policy['id'],path),'time_mapping':entry.get('time_mapping','source_seconds')})
        media=list({m['id']:m for m in previous.get('media',[])+media}.values())
        run.update({'identity_validation':identity,'execution_identity':doc.get('execution_identity'),'robot':robot,'media':media,'named_events':doc.get('events',[]),'session_root':str(root),'session_manifest':store.register_file(policy['id'],root/'session.json')})
        if doc.get('policy_version_id'):run['policy_version_id']=doc['policy_version_id']
        if 'sensor_frames' in doc:
            run['sensor_frames']=[{k:v for k,v in frame.items() if k!='path'}|
                {'file':store.register_file(policy['id'],path)} for frame,path in sensor_assets]
        if replay:run['replay']=replay
        store.save_run(run)
    return run


def annotations(store,run_id,env,episode):
    store.run(run_id)
    with store.connect() as connection:
        connection.execute('CREATE TABLE IF NOT EXISTS annotations(id TEXT PRIMARY KEY,run_id TEXT NOT NULL,document TEXT NOT NULL)')
        records=[json.loads(row[0]) for row in connection.execute('SELECT document FROM annotations WHERE run_id=?',(run_id,))]
    return [record for record in records if record['env']==str(env) and record['episode']==str(episode)]


def save_annotation(store,run_id,body):
    run=store.run(run_id)
    env=str(body.get('env','0'));episode=str(body.get('episode','0'))
    rows=store.table(run_id,env,episode,[])
    if not rows.num_rows:raise ValueError('해당 환경·에피소드에 기록이 없습니다.')
    step=int(body['step']);end=int(body.get('end_step',step));low=min(rows['_step'].to_pylist());high=max(rows['_step'].to_pylist())
    if step not in set(rows['_step'].to_pylist()) or end not in set(rows['_step'].to_pylist()) or step>end:raise ValueError('구간이 기록 범위를 벗어났습니다.')
    label=str(body.get('label','관심 시점')).strip()[:100]
    if not label:raise ValueError('시점 이름을 입력하세요.')
    record={'id':uid(run_id,env,episode,time.time_ns()),'env':env,'episode':episode,'step':step,'end_step':end,'label':label,'created_at':time.time(),'origin':'user_mark'}
    focus=body.get('focus')
    if focus is not None:
        from .analysis_signals import available_specs
        names={s['name'] for s in run['signals']}|{s['name'] for s in available_specs(run['signals'])}
        fields=focus.get('fields',[])
        if not isinstance(fields,list) or len(fields)>16 or any(not isinstance(n,str) or n not in names for n in fields):raise ValueError('북마크에 저장할 신호를 확인하세요.')
        joint=focus.get('joint','')
        if not isinstance(joint,str):raise ValueError('관절 이름을 확인하세요.')
        if joint and joint!='__body__' and joint not in {j['name'] for j in (run.get('robot') or {}).get('joints',[])}:raise ValueError('이 실행에 없는 관절입니다.')
        saved={'joint':joint,'fields':fields}
        span=focus.get('range')
        if span is not None:
            if not isinstance(span,list) or len(span)!=2 or any(not isinstance(v,(int,float)) or not math.isfinite(v) for v in span) or span[1]<=span[0]:raise ValueError('북마크의 표시 구간을 확인하세요.')
            saved.update(range=span,axis=focus.get('axis','time'))
            if saved['axis'] not in ['time','step']:raise ValueError('표시 축을 확인하세요.')
            raw=rows.to_pydict();axis_values=raw['_time'] if saved['axis']=='time' else raw['_step']
            at=axis_values[raw['_step'].index(step)]
            if at is None:raise ValueError('해당 북마크에 원본 시각이 없습니다.')
            valid=[v for v in axis_values if v is not None]
            lower,upper=min(valid),max(valid)
            saved['range']=[max(lower,min(span[0],at)),min(upper,max(span[1],at))]
            if upper<=lower:saved.pop('range',None);saved.pop('axis',None)
        if focus.get('reference_step') is not None:
            ref=focus['reference_step']
            if not isinstance(ref,int) or ref not in set(rows['_step'].to_pylist()):raise ValueError('비교 기준점이 기록 범위 밖입니다.')
            saved['reference_step']=ref
        smoothing=focus.get('smoothing',0)
        if not isinstance(smoothing,(int,float)) or not math.isfinite(smoothing) or not 0<=smoothing<=.95:raise ValueError('평활 계수를 확인하세요.')
        saved['smoothing']=smoothing
        saved['columns']=str(focus.get('columns','2'))
        if saved['columns'] not in ['1','2','3']:raise ValueError('그래프 배치를 확인하세요.')
        record['focus']=saved
    annotations(store,run_id,env,episode)
    with store.connect() as connection:connection.execute('INSERT INTO annotations VALUES(?,?,?)',(record['id'],run_id,json.dumps(record,ensure_ascii=False)))
    return record


def rename_annotation(store,run_id,mark_id,label):
    store.run(run_id);label=label.strip()
    if not label or len(label)>100:raise ValueError('이름은 1~100자로 입력하세요.')
    annotations(store,run_id,'0','0')
    with store.lock,store.connect() as connection:
        row=connection.execute('SELECT document FROM annotations WHERE id=? AND run_id=?',(mark_id,run_id)).fetchone()
        if row is None:raise ValueError('저장한 북마크가 없습니다. 자동 사건은 이름을 바꿀 수 없습니다.')
        record=json.loads(row[0]);record['label']=label
        connection.execute('UPDATE annotations SET document=? WHERE id=? AND run_id=?',(json.dumps(record,ensure_ascii=False),mark_id,run_id))
    return record
