import {useState} from 'react'
import {NotebookPen,Lightbulb,Download} from 'lucide-react'
import {D,conditions,label,qualified,scale,offline,Popup} from './ui'
import {assessment,recommendations,researchNote,type Idea} from './advice'
import {download} from './ReportPanel'
import type {Report} from './report'

export function candidates(p:D){
 return p.experiments.filter((e:D)=>e.protocol===p.protocol&&e.jobs.length&&e.jobs.every((j:D)=>j.state==='done')&&
   conditions(e).some(c=>e.jobs.every((j:D)=>j.summary[c])))
}

export function ruleText(p:D,r:D){
 const base=p.experiments.find((e:D)=>e.id===r.baseline)
 const m=p.metrics.find((m:D)=>m.key===r.metric), g=p.metrics.find((m:D)=>m.key===r.guard)
 return [base?qualified(base):'기준 실험 미확인',label(r.condition),
  m.name+' 평균 '+r.gain+' '+scale(m.unit)+' 이상 '+(m.goal==='min'?'감소':'증가'),
  g?g.name+' 시드별 악화 허용 폭 '+r.loss+' '+scale(g.unit):''].filter(Boolean).join(' · ')
}

export function RuleEditor({p,value,set}:{p:D,value:D|null,set:(v:D|null)=>void}){
 const bases=candidates(p)
 const common=(e:D)=>conditions(e).filter(c=>e.jobs.every((j:D)=>j.summary[c]))
 const baseline=bases.find((e:D)=>e.id===value?.baseline)
 const m=p.metrics.find((v:D)=>v.key===value?.metric)
 const g=p.metrics.find((v:D)=>v.key===value?.guard)
 const options=(metrics:D[])=>metrics.map(k=><option value={k.key} key={k.key}>{k.name}</option>)
 return <details open={!!value||undefined}><summary>성공 기준 정하기 (선택)</summary>
  {!bases.length?<p>같은 평가 기준으로 완료한 실험이 있으면 목표를 정할 수 있습니다.</p>:
   !value?<button type="button" className="rx-btn" onClick={()=>set({baseline:bases[0].id,condition:common(bases[0])[0],metric:p.metrics[0].key,gain:'',guard:null,loss:'0'})}>기준 실험과 목표 선택</button>:<>
    <div className="rx-form-row">
     <label>기준 실험<select value={value.baseline} onChange={e=>{
       const base=bases.find((v:D)=>v.id===e.target.value)
       set({...value,baseline:base.id,condition:common(base)[0]})
     }}>{bases.map((e:D)=><option key={e.id} value={e.id}>{qualified(e)}</option>)}</select></label>
     <label>판정할 조건<select value={value.condition} onChange={e=>set({...value,condition:e.target.value})}>
       {baseline&&common(baseline).map(c=><option key={c} value={c}>{label(c)}</option>)}</select></label>
     <label>목표 지표<select value={value.metric} onChange={e=>set({...value,metric:e.target.value,gain:'',guard:null,loss:'0'})}>{options(p.metrics)}</select></label>
     <label>최소 {m.goal==='min'?'감소':'증가'} 폭 {scale(m.unit)}<input required type="number" min="0" step="any" max={m.unit==='%'?100:undefined} value={value.gain} onChange={e=>set({...value,gain:e.target.value})}/></label>
     <label>보호할 지표<select value={value.guard||''} onChange={e=>set({...value,guard:e.target.value||null,loss:'0'})}>
       <option value="">선택 안 함</option>{options(p.metrics.filter((k:D)=>k.key!==value.metric))}</select></label>
     {g&&<label>시드별 악화 허용 폭 {scale(g.unit)}<input required type="number" min="0" step="any" max={g.unit==='%'?100:undefined} value={value.loss} onChange={e=>set({...value,loss:e.target.value})}/></label>}
    </div>
    <p className="rx-small">등록 후에는 기준을 바꿀 수 없습니다. 같은 초기 상태가 확인된 학습 시드 2개 이상이 필요합니다. 시드별 평균에 같은 비중을 줍니다.</p>
    <button type="button" className="rx-link" onClick={()=>set(null)}>기준 지우기</button>
   </>}
 </details>
}

type Props={p:D,a:D,b:D,d:D,report:Report,draft:(idea:Idea)=>void,match:()=>void}
export function Decision({p,a,b,d,report,draft,match}:Props){
 const [note,edit]=useState<string|null>(null)
 const [hidden,hide]=useState(false)
 const result=assessment(d,report)
 const ideas=recommendations(d,a,b,report,p.protocol)
 const details=[...(b.criterion?[ruleText(p,b.criterion)]:[]),...result.details]
 function generate(){
   edit(researchNote(report,b.question,result.title,details,ideas,new Date().toLocaleString('ko-KR')))
 }
 return <section className="rx-panel rx-decision">
  <div className="rx-between">
   <h2 className={result.status==='met'?'positive':result.status==='miss'?'negative':''}>{result.title}</h2>
   <button className="rx-btn" onClick={generate}><NotebookPen size={17}/>연구 노트 만들기</button>
  </div>
  {details.map((v,i)=><p key={i} className="rx-small">{v}</p>)}
  {b.criterion&&result.status==='explore'&&<button className="rx-link" onClick={match}>사전에 정한 조건으로 보기</button>}
  {b.criterion&&result.status!=='explore'&&<p className="rx-small">수집한 결과가 미리 정한 수치에 도달했는지 확인합니다. 통계적 유의성은 검정하지 않습니다.</p>}
  <div className="rx-between rx-ideas"><b><Lightbulb size={17}/> 다음 실험 제안</b>
   <button className="rx-link" onClick={()=>hide(!hidden)}>{hidden?'제안 보기':'접기'}</button></div>
  {!hidden&&ideas.map((t,i)=><div key={i} className="rx-between rx-idea">
   <div><b>{t.title}</b><p className="rx-small">{t.why}</p></div>
   {t.action&&!offline&&<button className="rx-btn" onClick={()=>draft(t)}>비교 모델 {t.action==='evaluate'?'재평가':'학습'} 초안</button>}
  </div>)}
  {note!==null&&<Popup title="연구 노트" close={()=>edit(null)}>
    <p>선택한 비교 결과로 만든 초안입니다. 닫으면 내용이 사라집니다.</p>
    <textarea className="rx-notebook" aria-label="연구 노트 편집" value={note} onChange={e=>edit(e.target.value)}/>
    <div className="rx-actions"><button className="rx-btn" onClick={()=>edit(null)}>닫기</button>
     <button className="rx-btn primary" onClick={()=>download(new Blob([note],{type:'text/markdown;charset=utf-8'}),'research-note.md')}><Download size={16}/>Markdown 저장</button></div>
  </Popup>}
 </section>
}
