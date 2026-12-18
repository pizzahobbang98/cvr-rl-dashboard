"""Saved, reproducible research figures. Never infer population rates from clips."""
from pathlib import Path
import json,math,threading,time,uuid
from fastapi import HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel,Field
from .core import digest

_plot_lock=threading.Lock()

class FigureSpec(BaseModel):
    title:str=Field(min_length=1,max_length=120)
    kind:str='signals'
    caption:str=Field(default='',max_length=2000)
    condition:str=Field(default='',max_length=1000)
    source_note:str=Field(default='',max_length=2000)
    success_definition:str=Field(default='',max_length=1000)
    curves:list[dict]=Field(default_factory=list,max_length=12)
    groups:list[dict]=Field(default_factory=list,max_length=30)
    image_path:str|None=None

def list_figures(store,pid):
    store.policy(pid)
    with store.connect() as c:
        c.execute('CREATE TABLE IF NOT EXISTS figures(id TEXT PRIMARY KEY,policy_id TEXT NOT NULL,document TEXT NOT NULL)')
        return [json.loads(row[0]) for row in c.execute('SELECT document FROM figures WHERE policy_id=? ORDER BY rowid DESC',(pid,))]

def _local_file(path,allowed):
    p=Path(path).expanduser().resolve()
    if not p.is_file() or not any(p.is_relative_to(root.resolve()) for root in allowed):raise ValueError('허용 폴더의 원본 파일을 선택하세요.')
    return p

def create_figure(store,pid,spec,allowed):
    policy=store.policy(pid);spec=FigureSpec.model_validate(spec).model_dump()
    if not spec['title'].strip():raise ValueError('그래프 이름을 입력하세요.')
    if spec['kind'] not in ['signals','success_rate','image']:raise ValueError('그래프 종류를 확인하세요.')
    curves=[];origins=[];axes=set();units=set()
    if spec['kind']=='signals':
        if not spec['curves']:raise ValueError('그릴 실행과 신호가 필요합니다.')
        for source in spec['curves']:
            run=store.run(source.get('run_id'))
            if run['policy_id']!=pid:raise ValueError('다른 정책의 실행은 이 그래프에 연결할 수 없습니다.')
            from .semantics import enrich_run
            run=enrich_run(run);field=source.get('field');signal=next((s for s in run['signals'] if s['name']==field),None)
            if not signal:raise ValueError('기록에 없는 신호입니다.')
            env=str(source.get('env','learner' if run['kind']=='training' else '0'));episode=str(source.get('episode','0'))
            table=store.table(run['id'],env,episode,[field]);raw=table.to_pydict()
            if not table.num_rows:raise ValueError('해당 환경·에피소드에 자료가 없습니다.')
            start=source.get('start_step',min(raw['_step']));end=source.get('end_step',max(raw['_step']))
            if not all(isinstance(v,(int,float)) and math.isfinite(v) for v in [start,end]) or end<start:raise ValueError('그래프 구간을 확인하세요.')
            timed=run['kind']!='training' and all(t is not None for t in raw['_time'])
            axis='time' if timed else run['axis'];anchor=source.get('anchor_step')
            if anchor is not None and anchor not in raw['_step']:raise ValueError('기준 사건이 실제 표본에 없습니다.')
            origin=(raw['_time'][raw['_step'].index(anchor)] if timed else anchor) if anchor is not None else 0
            values=[(step,(stamp if timed else step)-origin,v) for step,stamp,v in zip(raw['_step'],raw['_time'],raw[field]) if start<=step<=end]
            if not values or not any(v is not None and math.isfinite(v) for _,_,v in values):raise ValueError('선택 구간에 유효한 신호가 없습니다.')
            curves.append({'label':str(source.get('label') or signal.get('display_name') or field)[:120],
                           'run_id':run['id'],'field':field,'unit':signal.get('unit',''),'x':[v[1] for v in values],
                           'y':[v[2] for v in values],'steps':[v[0] for v in values],'anchor_step':anchor})
            axes.add(axis);units.add(signal.get('unit',''))
            origins.append({'run_id':run['id'],'run_name':run['name'],'env':env,'episode':episode,'field':field,'start_step':start,'end_step':end,
                            'source_sha256':run.get('source',{}).get('sha256'),'execution_identity':run.get('identity_validation'),
                            'state_timing':run.get('metadata',{}).get('state_timing'),'frame_id':signal.get('frame_id'),'unit':signal.get('unit','')})
        if len(axes)>1:raise ValueError('서로 다른 학습/실행 시간축은 같은 그림에 합치지 않습니다.')
        if len(units)>1:raise ValueError('다른 단위의 신호는 그림을 나누어 등록하세요.')
        frames={v['frame_id'] for v in origins if v['frame_id']}
        timings={v['state_timing'] for v in origins if v['state_timing']}
        if len(frames)>1 or len(timings)>1:raise ValueError('좌표계·기록 시점 기준이 다른 신호는 별도 그림으로 등록하세요.')
    if spec['kind']=='success_rate':
        if not spec['groups'] or not all(spec[k].strip() for k in ['condition','success_definition','source_note']):raise ValueError('성공 횟수·전체 평가 횟수·조건·성공 기준·출처를 입력하세요.')
        for group in spec['groups']:
            a,b=group.get('successes'),group.get('trials')
            if type(a) is not int or type(b) is not int or not 0<=a<=b or b<=0:raise ValueError('성공 횟수는 0~평가 횟수, 전체 평가 횟수는 양의 정수여야 합니다.')
            if not isinstance(group.get('label'),str) or not group['label'].strip():raise ValueError('평가 조건 이름이 필요합니다.')
    if spec['kind']=='image':
        if not spec['image_path'] or not spec['source_note'].strip():raise ValueError('PNG 경로와 그림 출처를 입력하세요.')
        image=_local_file(spec['image_path'],allowed)
        if image.suffix.lower()!='.png' or image.stat().st_size>16*1024**2:raise ValueError('16MiB 이하 PNG를 선택하세요.')
        from PIL import Image
        with Image.open(image) as im:
            if im.format!='PNG' or im.width*im.height>25000000:raise ValueError('PNG 크기를 확인하세요.')
            im.verify()
        origins=[{'path':str(image),'sha256':digest(image),'verification':'provided_image; values are not reconstructed from pixels'}]
    fid=uuid.uuid4().hex[:20];folder=store.root/'figures'/fid;folder.mkdir(parents=True)
    record={'id':fid,'policy_id':pid,'title':spec['title'].strip(),'kind':spec['kind'],'caption':spec['caption'],
            'condition':spec['condition'],'source_note':spec['source_note'],'success_definition':spec['success_definition'],
            'created_at':time.time(),'sources':origins,'formats':['png','json'] if spec['kind']=='image' else ['png','svg','pdf','json'],
            'provenance':'original_recorded_values' if spec['kind']=='signals' else 'provided_counts' if spec['kind']=='success_rate' else 'provided_image'}
    data={'figure':record,'spec':spec,'curves':curves,'groups':spec['groups'] if spec['kind']=='success_rate' else [],'raw_unsmoothed':True}
    (folder/'data.json').write_text(json.dumps(data,ensure_ascii=False,allow_nan=False,indent=2))
    if spec['kind']=='image':(folder/'figure.png').write_bytes(image.read_bytes())
    else:_render(folder,data,next(iter(axes),'time'),next(iter(units),''))
    list_figures(store,pid)
    with store.connect() as c:c.execute('INSERT INTO figures VALUES(?,?,?)',(fid,pid,json.dumps(record,ensure_ascii=False)))
    return record

def _render(folder,data,axis,unit):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    import numpy as np
    font=next((p for p in [Path('/usr/share/fonts/truetype/nanum/NanumGothic.ttf'),Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')] if p.exists()),None)
    if font:font_manager.fontManager.addfont(str(font))
    with _plot_lock,plt.rc_context({'font.family':font_manager.FontProperties(fname=font).get_name() if font else 'DejaVu Sans','axes.unicode_minus':False,'svg.fonttype':'none','font.size':11,'axes.spines.top':False,'axes.spines.right':False}):
        fig,ax=plt.subplots(figsize=(11,5.4),layout='constrained');colors=['#2f6fbc','#ed8c23','#15978d','#8970c8']
        if data['figure']['kind']=='success_rate':
            groups=data['groups'];rates=[g['successes']/g['trials']*100 for g in groups];bars=ax.bar([g['label'] for g in groups],rates,color=[colors[i%len(colors)] for i in range(len(groups))],width=.55)
            for bar,g,rate in zip(bars,groups,rates):ax.annotate(f'{rate:.1f}%\n{g["successes"]}/{g["trials"]}',(bar.get_x()+bar.get_width()/2,bar.get_height()),xytext=(0,7),textcoords='offset points',ha='center')
            ax.set_ylim(0,115);ax.set_ylabel('성공률 (%)');ax.set_xlabel(data['figure']['condition'])
        else:
            for i,curve in enumerate(data['curves']):ax.plot(curve['x'],[np.nan if v is None else v for v in curve['y']],label=curve['label'],color=colors[i%len(colors)],linewidth=1.4,linestyle='--' if i>=4 else '-')
            ax.legend(loc='best',frameon=False,fontsize=10);anchored=any(c['anchor_step'] is not None for c in data['curves'])
            ax.set_xlabel(('기준 사건부터 ' if anchored else '')+'시간 (s)' if axis=='time' else '학습 업데이트' if axis=='update' else '경과 초' if axis=='elapsed_seconds' else 'Step')
            ax.set_ylabel(unit or '원본 값')
            if anchored:ax.axvline(0,color='#9ba9ba',lw=.8,ls=':')
        ax.set_title(data['figure']['title'],loc='left',pad=15,fontweight='bold');ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
        for fmt in ['png','svg','pdf']:fig.savefig(folder/f'figure.{fmt}',format=fmt,dpi=160)
        plt.close(fig)

def install(app,store,allowed):
    @app.get('/api/policies/{pid}/figures')
    def figures(pid:str):return list_figures(store,pid)
    @app.post('/api/policies/{pid}/figures')
    def add(pid:str,body:FigureSpec):
        try:return create_figure(store,pid,body.model_dump(),allowed)
        except (ValueError,OSError) as exc:raise HTTPException(400,str(exc)) from exc
    @app.delete('/api/policies/{pid}/figures/{fid}')
    def remove(pid:str,fid:str):
        list_figures(store,pid)
        with store.connect() as c:c.execute('DELETE FROM figures WHERE id=? AND policy_id=?',(fid,pid))
        return {'removed':True,'original_files_preserved':True}
    @app.get('/api/policies/{pid}/figures/{fid}/{fmt}')
    def file(pid:str,fid:str,fmt:str):
        figure=next((f for f in list_figures(store,pid) if f['id']==fid),None)
        if not figure or fmt not in figure['formats']:raise HTTPException(404,'그림 자료가 없습니다.')
        path=store.root/'figures'/fid/('data.json' if fmt=='json' else f'figure.{fmt}')
        if not path.is_file():raise HTTPException(404,'파일이 없습니다.')
        return FileResponse(path,media_type={'png':'image/png','svg':'image/svg+xml','pdf':'application/pdf','json':'application/json'}[fmt],filename=None if fmt=='png' else f'{fid}.{fmt}')
