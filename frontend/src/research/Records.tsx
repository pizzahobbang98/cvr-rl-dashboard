import {useEffect,useState} from 'react'
import {ChevronDown,FileDown,Search} from 'lucide-react'
import {useApi} from '../workspace'
import {D,Popup,post,Note,number,dated,qualified,offline,jobs,conditions,label,modes,niceMetric,CopyLine} from './ui'
import {ruleText} from './Decision'
import {Command,availableModels} from './Forms'

function trialPath(p:D,id:string,action=''){
 const scope=new URLSearchParams({project_id:p.id})
 if(action)scope.set('generation',p.generation||'')
 return '/research-trials/'+encodeURIComponent(id)+action+'?'+scope
}

export function Records({p,refresh,launch}:{p:D,refresh:()=>void,launch:(source:D,mode:string)=>void}){
 const [busy,setBusy]=useState(''),[receipt,show]=useState<D|null>(null)
 const [selected]=useState(()=>new URLSearchParams(location.search).get('experiment'))
 useEffect(()=>{
   if(selected)document.getElementById('run-'+selected)?.scrollIntoView({block:'start'})
 },[selected])
 const attempts=new Map<string,D>()
 for(const e of p.experiments)if(e.retry_of&&e.jobs.some((j:D)=>j.state!=='cancelled'))attempts.set(e.retry_of,e)
 async function retry(j:D,e:D){
   if(busy)return
   setBusy(j.id);warn('');show(null)
   try{
     const result=await post(trialPath(p,j.id,'/retry'))
     show({batch:result.batch,mode:e.mode,linked:!!e.runner_revision,seed:j.seed});refresh()
   }catch(e:any){warn(e.message)}finally{setBusy('')}
 }
 const [text,search]=useState(''),[filter,setFilter]=useState(''),[trial,open]=useState(''),[error,warn]=useState('')
 const conditionsList=[...new Set<string>(p.experiments.flatMap(conditions))]
 const filtered=p.experiments.filter((e:D)=>(!filter||conditions(e).includes(filter))&&[qualified(e),e.name,e.question,JSON.stringify(e.changes)].join(' ').toLowerCase().includes(text.toLowerCase()))
 async function cancel(id:string){
   try{await post(trialPath(p,id,'/cancel'));warn('');refresh()}catch(e:any){warn(e.message)}
 }
 return <section className="rx-panel">
  <div className="rx-between"><h2>실험 기록 {p.experiments.length}개</h2>
    <div className="rx-row"><label className="rx-search"><Search size={16}/><input value={text} placeholder="실험명이나 질문 검색" aria-label="실험 검색" onChange={e=>search(e.target.value)}/></label>
    <select aria-label="평가 조건 필터" value={filter} onChange={e=>setFilter(e.target.value)}>
     <option value="">모든 조건</option>{conditionsList.map(t=><option key={t} value={t}>{label(t)}</option>)}</select></div></div>
  <p className="rx-small">실험을 펼치면 각 시드와 조건별 결과를 볼 수 있어요. ‘완료’는 계산이 끝났다는 뜻입니다.</p>
  <Note bad>{error}</Note>
  {receipt&&<div role="status"><Note>시드 {receipt.seed} 한 건을 별도 작업으로 등록했습니다. 원래 오류 기록은 유지됩니다.</Note>
   <Command linked={receipt.linked} batch={receipt.batch} r1={p.adapter==='r1'} mode={receipt.mode}/></div>}
  {!filtered.length&&<p>해당하는 실험이 없습니다.</p>}
  {filtered.map((e:D)=>{
    const queued=e.jobs.filter((j:D)=>j.state==='queued').length
    const cases=e.jobs.reduce((n:number,j:D)=>n+Object.values(j.summary).reduce<number>((a,s:any)=>a+s.n,0),0)
    const running=e.jobs.filter((j:D)=>['training','evaluating'].includes(j.state)).length
    const failed=e.jobs.filter((j:D)=>j.state==='failed').length
    const seeds=e.jobs.filter((j:D)=>j.seed!=null).map((j:D)=>j.seed)
    return <details className="rx-record" id={'run-'+e.id} open={selected===e.id||undefined} key={e.id}>
     <summary><span className="rx-record-title"><b>{qualified(e)}</b><span>{modes[e.mode]} · {dated(e.added)} 등록 {seeds.length?' · 학습 시드 '+seeds.join(', '):''}</span></span>
       {running>0&&<span className="rx-tag">실행 {running}건</span>}{queued>0&&<span className="rx-tag">대기 {queued}건</span>}{failed>0&&<b className="negative">오류 {failed}건</b>}
       <strong>평가 {cases}회</strong><ChevronDown size={17}/></summary>
     <div className="rx-record-body"><p>{e.question}</p><p className="rx-small">{e.protocol}{e.parent?' · 시작 모델 '+(p.experiments.find((t:D)=>t.id===e.parent)?.name||e.parent):''}</p>
       {!offline&&(p.model_links||[]).filter((l:D)=>l.experiment===e.id).map((l:D)=>
         <a key={l.policy_id} className="rx-btn" href={'?view=model&project='+encodeURIComponent(p.id)+'&policy='+encodeURIComponent(l.policy_id)}>
           모델 보기 · {l.name}{l.seed!=null&&' · 시드 '+l.seed}
         </a>)}
       {e.criterion&&<Note>성공 기준 · {ruleText(p,e.criterion)}</Note>}
       {e.runner_revision&&<p className="rx-small">실행 환경 · <code>{e.runner_revision.slice(0,12)}</code></p>}
       {!offline&&cases>0&&<details><summary>시행별 영상 연결</summary>
        <p>아래 명령으로 이 실험의 시행 목록과 해시를 확인하세요. 영상과 시각별 신호를 추가한 후 연결합니다.</p>
        <CopyLine text={'./research.sh replay '+p.id+' '+e.id}/>
        <CopyLine text={'./research.sh replay '+p.id+' '+e.id+' --attach replays.json'}/>
       </details>}
       {!offline&&availableModels(e).length>0&&<div className="rx-row">
         <button className="rx-btn" onClick={()=>launch(e,'finetune')}>이 모델로 추가 학습 계획</button>
         <button className="rx-btn" onClick={()=>launch(e,'evaluate')}>이 모델로 재평가 계획</button>
       </div>}
       {e.retry_of&&<button className="rx-link" onClick={()=>open(e.retry_of)}>이전 시도의 오류 확인</button>}
       {queued>0&&!offline&&<Command linked={!!e.runner_revision} batch={e.batch} r1={p.adapter==='r1'} mode={e.mode}/>}
       {e.jobs.map((j:D)=><div key={j.id} className="rx-job"><div className="rx-between">
         <b>{j.seed==null?'평가 기록':'학습 시드 '+j.seed} · {jobs[j.state]} {j.steps?' · '+number(j.steps)+'스텝':''}</b>
         <span className="rx-row"><button className="rx-link" onClick={()=>open(j.id)}>전체 지표와 설정</button>
         {j.state==='failed'&&(attempts.has(j.id)?
           <button className="rx-link" onClick={()=>open(attempts.get(j.id)!.jobs[0].id)}>재시도 결과 · {jobs[attempts.get(j.id)!.jobs[0].state]}</button>:
           !offline&&e.mode!=='archive'&&<button className="rx-btn" disabled={!!busy} onClick={()=>retry(j,e)}>{busy===j.id?'등록 중…':'이 시드만 다시 대기열에 추가'}</button>)}
         {!offline&&j.state==='queued'&&<button className="rx-btn" onClick={()=>cancel(j.id)}>대기 취소</button>}</span>
       </div>
       <Note bad>{j.error}</Note>
       {!offline&&['training','evaluating'].includes(j.state)&&<details>
        <summary>실행기가 종료됐는데 상태가 그대로라면</summary>
        <p>실행기와 연결한 프로그램이 모두 종료됐는지 먼저 확인하세요. 아래 명령은 중단된 작업만 오류로 기록합니다. 이후 이 시드만 다시 등록할 수 있습니다.</p>
        <CopyLine text={'./research.sh worker '+e.batch+' --recover-interrupted '+j.id}/>
       </details>}
       {Object.values(j.summary).some((v:any)=>v.metrics.complete<100)&&<p className="rx-small">이 기록의 평균에는 조기 종료가 포함됩니다. 두 모델의 오차는 실험 비교에서 확인하세요.</p>}
       {Object.entries(j.summary).filter(([c])=>!filter||filter===c).map(([c,v]:[string,any])=>
        <div className="rx-case-summary" key={c}><b>{label(c)} · {v.n}회</b>
          {p.metrics.filter((m:D,i:number)=>!i||['complete','passed'].includes(m.key)).map((m:D)=>
           <span key={m.key}>{m.name} <b>{number(v.metrics[m.key])} {m.unit}</b></span>)}</div>)}
       </div>)}
     </div>
    </details>
  })}
  {!offline&&<details><summary>다른 학습 프로그램의 결과 가져오기</summary>
    <p>프로젝트 ID <code>{p.id}</code> · 평가 기준 {p.protocol}</p>
    {p.has_folder?<p>이 프로젝트의 results 또는 eval 폴더에 평가 JSON을 저장하세요. 자동 수집을 켜거나 지금 수집을 누르면 됩니다.</p>:
    <p>위의 프로젝트 폴더 연결에서 연구 폴더를 선택하세요. 기존 공용 수집기를 사용하는 경우에만 data/research-inbox에 저장하세요.</p>}
    <p>자세한 파일 형식은 저장소의 docs/RESEARCH.md에서 확인할 수 있어요.</p></details>}
  {trial&&<Trial id={trial} p={p} close={()=>open('')}/>}
 </section>
}

function Trial({id,p,close}:{id:string,p:D,close:()=>void}){
 const q=useApi(trialPath(p,id)),t=q.data
 const item=p.experiments.flatMap((e:D)=>e.jobs).find((j:D)=>j.id===id)
 return <Popup title="실행 결과와 설정" close={close}><Note bad>{q.error}</Note>
  {t&&<><h3>{qualified(t.plan)}</h3>
   <p>{jobs[t.state]} {t.seed!=null?' · 학습 시드 '+t.seed:''} {t.metadata.steps?' · '+number(t.metadata.steps)+'스텝':''}</p>
   <Note bad>{t.metadata.error}</Note>
   {Object.entries(item.summary).map(([k,v]:[string,any])=><div key={k}><h3>{label(k)} · {v.n}회 평균</h3>
    <dl className="rx-settings">{p.metrics.map((m:D)=><div key={m.key}><dt>{niceMetric(m)}</dt><dd>{number(v.metrics[m.key],3)} {m.unit}</dd></div>)}</dl></div>)}
   {Object.entries({'실험 계획':t.plan,'실행 조건과 체크포인트':t.metadata,'개별 평가 원본':t.episodes}).map(([k,v])=>
    <details key={k}><summary>{k}</summary><pre>{JSON.stringify(v,null,2)}</pre></details>)}
    {!offline&&<a download={id+'.json'} className="rx-btn" href={'/api'+trialPath(p,id)}><FileDown size={16}/>기록 내려받기</a>}</>}
 </Popup>
}
