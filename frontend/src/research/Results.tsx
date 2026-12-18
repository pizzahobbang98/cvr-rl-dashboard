import {ReplayLink} from './Replay'
import {Decision} from './Decision'
import type {Idea} from './advice'
import {ReportPanel,experimentReport} from './ReportPanel'
import {useState} from 'react'
import {ArrowRight, ChevronDown, CirclePlay, ArrowDownRight, ArrowUpRight} from 'lucide-react'
import {D,display,title,qualified,conditions,label,number,sign,scale,direction,niceMetric,Note,LinkTo,outcomes,modes,names} from './ui'

export function headline(m:D){
 const better=m.delta*(m.goal==='min'?-1:1)
 const up=m.delta>0
 const Arrow=up?ArrowUpRight:ArrowDownRight
 return <strong className={'rx-delta '+(better>0?'positive':better<0?'negative':'')}>
  {m.delta!==0&&<Arrow size={16}/>}{m.delta===0?'변화 없음':number(Math.abs(m.delta))+' '+scale(m.unit)+(up?' 증가':' 감소')}</strong>
}
function Bar({name,value,max,unit,active}:{name:string,value:number,max:number,unit:string,active?:boolean}){
 const width=100*Math.abs(value)/(max||1)
 return <div className={'rx-bar'+(active?' second':'')}><span>{name}</span><div><i style={{width:width+'%'}}/></div><b>{number(value)} {unit}</b></div>
}
const onlyJoint=(v:D)=>v.right.path_cm<=15&&v.right.joint_deg>10&&v.right.points_cm<=10&&v.right.complete===100
export function Overview({p,a,b,c,d,go,asset,openPairs}:{p:D,a:D,b:D,c:string,d:D,go:(v:string)=>void,asset:D,openPairs:(s:string)=>void}){
 const r1=p.adapter==='r1',map=p.id==='mapush'&&p.metrics[0]?.key==='delivered'
 const recorded=map&&asset.dev?.[a.id]&&asset.dev?.[b.id]
 const first=d.rows[0],both=d.early>0&&first.scope==='completed'
 const [lo,hi]=[first.left,first.right]
 const max=first.unit==='%'?100:Math.max(Math.abs(lo),Math.abs(hi))
 const bothText=both?'둘 다 완주한 '+first.n+'쌍의 평균':'비교 가능한 '+d.n+'쌍'
 const counts=map?outcomes(d,'delivered'):null
 const passes=d.diagnostics.find((v:D)=>v.name==='전체 통과')
 const three=d.diagnostics.slice(0,3)
 const misses=d.cases.filter(onlyJoint).length
 const fall=d.cases.filter((v:D)=>v.right.complete===0).length
 const sample=r1&&c==='anti'?'ANTIFRAGILE 비교 영상':map?'배송 경로 비교 영상':'곡별 오차 그래프'
 return <>
 <div className="rx-split">
  <section className="rx-panel">
   <div className="rx-between"><h2>{niceMetric(first)}</h2><span className="rx-muted">{direction(first)}</span></div>
   <p className="rx-small">{label(c)} · {bothText}{d.verified<d.n?' · 초기 상태 미확인 '+(d.n-d.verified)+'쌍':''}</p>
   {!first.n?<Note bad>두 정책이 함께 완주한 경우가 없어 오차를 비교하지 않았어요.</Note>:
    <><div className="rx-value"><b>{number(hi)}<small> {first.unit}</small></b>{headline({...first,delta:hi-lo})}</div>
     {lo>=0&&hi>=0?<><Bar name={display(a)} value={lo} max={max} unit={first.unit}/>
      <Bar name={display(b)} value={hi} max={max} unit={first.unit} active/></>:<p>{display(a)} {number(lo)} → {display(b)} {number(hi)}</p>}</>}
   {d.early>0&&<p className="rx-small rx-caution">조기 종료 {d.early}쌍 · 지표별로 집계한 쌍의 수를 확인하세요.</p>}
   <div className="rx-bottom"><LinkTo text="지표별로 비교하기" go={()=>go('compare')}/></div>
  </section>
  {r1&&passes?<section className="rx-panel">
   <div className="rx-between"><h2>어떤 기준을 통과했나요?</h2><span className="rx-tag">{display(b)}</span></div>
   <div className="rx-totals"><span>완주 <b>{d.diagnostics[3].right}/{d.unique[1]}회</b></span><span>모든 기준 통과 <b>{passes.right}/{d.unique[1]}회</b></span></div>
   {three.map((v:D)=><div className="rx-rule" key={v.name}><span>{v.name}</span><div><i style={{width:100*v.right/d.unique[1]+'%'}}/></div><b>{v.right}/{d.unique[1]}</b></div>)}
   <div className="rx-bottom">{fall>0?<p>비교한 {fall}쌍에서 {display(b)}의 동작이 일찍 끝났어요. 그 뒤의 오차는 기록되지 않았습니다.</p>:
    misses>0&&d.unique[1]===d.n?<button className="rx-link rx-diagnosis" onClick={()=>openPairs('joint')}>관절 오차만 기준을 넘은 {misses}회 보기<ArrowRight size={16}/></button>:<p>기준을 하나씩 통과한 횟수입니다. 한 시행이 여러 기준에서 탈락할 수 있습니다.</p>}</div>
  </section>:map&&counts?<section className="rx-panel">
    <h2>어떤 배송 결과가 바뀌었나요?</h2>
    <p className="rx-small">배송 성공 {counts[2]+counts[3]}/{d.n}회 → {counts[1]+counts[3]}/{d.n}회</p>
    <div className="rx-groups">{[['새로 성공',1,'better'],['성공에서 실패',2,'worse'],['모두 성공',3,'yes'],['모두 실패',0,'no']].map(([t,i,k]:any)=>
      <button key={t} onClick={()=>openPairs(k)}><span>{t}</span><b className={i===1?'positive':i===2?'negative':''}>{counts[i]}건</b><ArrowRight size={15}/></button>)}</div>
    <p className="rx-small">항목을 선택하면 해당 레인만 모아서 볼 수 있어요.</p>
  </section>:<section className="rx-panel"><h2>같은 초기조건에서 비교한 결과</h2>
    <div className="rx-groups">{[['개선',first.better,'better'],['악화',first.worse,'worse'],['동일',first.n-first.better-first.worse,'same']].map(([t,n,k]:any)=>
     <button key={t} onClick={()=>openPairs(k)}><span>{t}</span><b>{n}건</b><ArrowRight size={16}/></button>)}</div></section>}
 </div>
 <section className="rx-panel rx-next"><div><h3>{recorded?'기존에는 성공했지만 보정 후 실패한 장면':r1?'두 정책의 차이':'비교한 설정'}</h3>
  <p>{recorded?'평가 시드 107 · 11번 레인에서 상자의 회전각과 중심 위치를 함께 확인하세요. 일부 시행은 보정 전부터 움직임이 달라서 원인을 단정하기 어렵습니다.':
     r1&&a.arm==='B'&&b.arm==='C'?'B는 골반 위치·속도 오차를 0으로 가렸고 C는 실제 오차를 입력받았어요. 두 정책 모두 SONIC이 만든 관절 명령을 보정합니다.':
     display(a)+' → '+display(b)+' · '+b.question}</p></div>
  {asset?.movies&&(recorded||r1&&a.mode==='archive'&&b.mode==='archive')?<button className="rx-btn" onClick={()=>go(map?'shift':c==='anti'?'media':'trace')}><CirclePlay size={17}/>{map?'실패 장면 보기':sample}</button>:<LinkTo text="실험 기록 보기" go={()=>go('runs')}/>}</section>
 </>
}

export function CompareSelect({list,a,b,c,choose}:{list:D[],a:D,b:D,c:string,choose:(x:D,y:D,z:string)=>void}){
 const choices=(x:D)=>list.filter(e=>x.id!==e.id&&e.protocol===x.protocol&&conditions(x).some(v=>conditions(e).includes(v)))
 const pick=(v:D[])=>v.map(e=><option key={e.id} value={e.id}>{qualified(e)}</option>)
 const one=(id:string)=>list.find(e=>e.id===id)!
 return <div className="rx-form-row">
  <label>기준 실험<select value={a.id} onChange={e=>{
    const x=one(e.target.value),ys=choices(x)
    choose(x,ys.find(v=>v.id===b.id)||ys.find(v=>v.arm==='C')||ys[0],c)
  }}>{pick(list.filter(v=>choices(v).length))}</select></label>
  <label>비교 실험<select value={b.id} onChange={e=>choose(a,one(e.target.value),c)}>{pick(choices(a))}</select></label>
  <label>평가 조건<select value={c} onChange={e=>choose(a,b,e.target.value)}>{conditions(a).filter(t=>conditions(b).includes(t)).map(t=><option key={t} value={t}>{label(t)}</option>)}</select></label>
 </div>
}
const formatDiff=(k:string,v:any,list:D[]):string=>{
 if(v==null)return '기록 없음'
 if(k==='changes')return Object.entries(v).map(([field,value])=>(names[field]||field)+' '+(typeof value==='boolean'?(value?'사용':'해제'):value)).join(', ')||'기본 설정'
 if(k==='parent')return list.find(e=>e.id===v)?.name||v
 if(k==='arm')return title({arm:v,mode:'archive'})
 if(k==='mode')return modes[v]||v
 if(k==='runner_revision')return String(v).slice(0,12)
 if(Array.isArray(v))return v.join(', ')
 return String(v)
}
export function Comparison({d,p,a,b,c,initial,go,draft,match,asset}:{draft:(idea:Idea)=>void,match:()=>void,asset:D,d:D,p:D,a:D,b:D,c:string,initial:string,go:(s:string)=>void}){
 const [metric,setMetric]=useState(initial==='joint'?'joint_deg':d.rows[0].key), [filter,setFilter]=useState(initial)
 const [expanded,more]=useState(false)
 const m=d.rows.find((r:D)=>r.key===metric)||d.rows[0]
 const isMap=p.id==='mapush'&&p.metrics[0]?.key==='delivered',unit=scale(m.unit)
 const binary=m.unit==='%'&&d.cases.every((v:D)=>[v.left[m.key],v.right[m.key]].every(x=>x===0||x===100))
 const asLabel=(v:number)=>binary?(v===100?(m.key==='complete'?'완주':m.key==='passed'?'통과':'성공'):(m.key==='complete'?'조기 종료':m.key==='passed'?'탈락':'실패')):number(v)+' '+m.unit
 const rows=d.cases.filter((v:D)=>m.scope!=='completed'||v.both_done).map((v:D)=>{
   const x=v.left[m.key],y=v.right[m.key],delta=y-x
   return {...v,x,y,delta,score:delta*(m.goal==='min'?-1:1)}
 }).sort((x:D,y:D)=>x.score-y.score)
 const matches=(v:D,f:string)=>({joint:onlyJoint(v),better:v.score>0,worse:v.score<0,same:v.score===0,yes:v.x===100&&v.y===100,no:v.x===0&&v.y===0,all:true} as D)[f]
 const shown=rows.filter((r:D)=>matches(r,filter))
 const width=rows.reduce((v:number,r:D)=>Math.max(v,Math.abs(r.delta)),.000001)
 const mapCase=(v:D)=>isMap?'평가 시드 '+Math.floor(v.case/1000)+' · '+v.case%1000+'번 레인':(v.seed!=null?'시드 '+v.seed+' · ':'')+'초기조건 '+v.case
 const report=experimentReport(d,a,b,c)
 const fields:D={mode:'실행 방식',arm:'정책 입력',parent:'부모 실험',changes:'바꾼 설정',eval_seeds:'평가 초기조건',steps:'학습 스텝',runner_revision:'실행 환경 버전',profile:'실행기 버전',base_config:'기본 설정 버전',code:'코드 버전'}
 return <>
 <ReportPanel report={report} metric={m.key}/>
 <Decision p={p} a={a} b={b} d={d} report={report} draft={draft} match={match}/>
 <section className="rx-panel">
  <div className="rx-between"><h2>지표별 결과</h2><span className="rx-tag">{d.n}쌍 비교</span></div>
  <p className="rx-small">{display(a)} → {display(b)} · 중복을 뺀 평가 횟수는 기준 {d.unique[0]}회, 비교 {d.unique[1]}회입니다. {d.excluded[0]+d.excluded[1]>0&&'같은 조건이 없어 기준 '+d.excluded[0]+'회, 비교 '+d.excluded[1]+'회를 제외했어요.'}</p>
  {d.early>0&&<Note bad>{d.early}쌍에서 한쪽 이상이 조기 종료됐어요. 완주율은 수집한 짝으로 계산합니다. 두 실험이 함께 완주한 경우에만 계산한 지표는 따로 표시했습니다.</Note>}
  <p className="rx-small">항목을 누르면 아래에서 시행별 차이를 확인할 수 있어요.</p>
  <div className="rx-metric-list"><div className="rx-metric-head"><span>평가 항목</span><span>기준</span><span>비교</span><span>변화</span></div>
  {d.rows.map((r:D)=>{
    const change=r.delta*(r.goal==='min'?-1:1)
    return <button key={r.key} className="rx-metric-row" aria-pressed={r.key===m.key} onClick={()=>{setMetric(r.key);setFilter('all');more(false)}}>
     <span>{niceMetric(r)} <small>{r.unit}</small><small className="rx-hint">{direction(r)} · {r.n<d.n?'둘 다 완주 ':''}{r.n}쌍</small></span>
     <span>{number(r.left)}</span><span>{number(r.right)}</span>
     <span className={change>0?'positive':change<0?'negative':''}>{r.n?sign(r.delta)+' '+scale(r.unit):'—'}<small>{!r.n?'비교 불가':change>0?'개선':change<0?'악화':'동일'}</small></span></button>
  })}</div>
  <details><summary>같은 조건을 어떻게 맞췄나요?</summary>
   {isMap?<p>평가 시드와 레인 번호가 일치하는 시행을 짝지었습니다. 학습 시드는 기록되지 않았습니다.</p>:<p>학습 시드가 같고 평가 초기조건이 같은 시행끼리 비교합니다. 학습 시드가 없는 기준 정책은 시드별로 다시 짝지을 수 있습니다. 시드 안에서 먼저 평균을 내고 각 시드에 같은 가중치를 줍니다.</p>}
   <p>비율의 차이는 퍼센트포인트(%p)로 표시합니다. 평가 반복은 독립적으로 학습한 횟수에 포함하지 않습니다.</p>
  </details>
 </section>
 <section className="rx-panel" id="case-list">
  <div className="rx-between"><h2>{niceMetric(m)} 상세</h2><select aria-label="비교 지표" value={m.key} onChange={e=>{setMetric(e.target.value);setFilter('all');more(false)}}>
   {d.rows.map((v:D)=><option value={v.key} key={v.key}>{niceMetric(v)}</option>)}</select></div>
  {m.n<d.n&&<details><summary>조기 종료로 제외한 {d.n-m.n}쌍</summary>
    {d.cases.filter((v:D)=>!v.both_done).map((v:D)=><div className="rx-between" key={mapCase(v)}>{mapCase(v)} · 기준 {v.left.complete?'완주':'조기 종료'} → 비교 {v.right.complete?'완주':'조기 종료'}　<ReplayLink p={p} a={a} b={b} c={c} v={v} asset={asset} go={go}/></div>)}
  </details>}
  {m.by_seed.length>1&&<details><summary>학습 시드별 결과 보기</summary>
    {m.by_seed.map((s:D)=><p key={s.seed}>시드 {s.seed} · {s.n}쌍　{number(s.left)} → {number(s.right)} {m.unit}　({sign(s.delta)} {unit})</p>)}
    <p>시드별 변화량의 표본 표준편차 {number(m.sd)} {unit}</p></details>}
  <div className="rx-switch">{[['all','전체'],['worse','악화'],['better','개선'],...(p.adapter==='r1'&&m.key==='joint_deg'&&d.n===d.unique[1]?[['joint','관절 오차만 탈락']]:[]),...(isMap&&binary?[['yes','모두 성공'],['no','모두 실패']]:[['same','동일']])].map(([k,t])=>
    <button key={k} aria-pressed={filter===k} onClick={()=>{setFilter(k);more(false)}}>{t} {rows.filter((r:D)=>matches(r,k)).length}</button>)}</div>
  {filter==='joint'&&<p className="rx-small">{display(b)}에서 완주하고 골반과 손발 기준을 만족했지만 관절 오차가 10°를 넘은 시행입니다.</p>}
  {shown.length===0&&<p>이 조건에 해당하는 시행이 없습니다.</p>}
  {shown.slice(0,expanded?shown.length:7).map((v:D)=>
    <div className="rx-case" key={String(v.seed)+'/'+v.case}>
      <b>{mapCase(v)}</b><span>{asLabel(v.x)} → {asLabel(v.y)}</span>
      {!binary&&<div><i style={{left:(v.delta>=0?50:50+50*v.delta/width)+'%',width:50*Math.abs(v.delta)/width+'%',background:v.score<0?'var(--bad)':'var(--accent)'}}/></div>}
      <strong className={v.score>0?'positive':v.score<0?'negative':''}>{binary?(v.score>0?'개선':v.score<0?'악화':'동일'):sign(v.delta)+' '+unit}</strong>
      {v.replays?.some(Boolean)||isMap||p.adapter==='r1'?<ReplayLink p={p} a={a} b={b} c={c} v={v} asset={asset} go={go}/>:null}
    </div>)}
  {shown.length>7&&<button className="rx-link rx-more" onClick={()=>more(!expanded)}>{expanded?'접기':(shown.length-7)+'건 더 보기'}<ChevronDown size={15}/></button>}
 </section>
 <section className="rx-panel"><h2>두 실험에서 달라진 조건</h2>
  {Object.entries(d.diff as Record<string,any[]>).map(([k,[x,y]])=>
   <div className="rx-diff" key={k}><b>{fields[k]||k}</b><span>{formatDiff(k,x,p.experiments)}</span><ArrowRight size={15}/><span>{formatDiff(k,y,p.experiments)}</span></div>)}
  <p className="rx-small">{isMap?'보정이 적용되기 전부터 움직임이 달랐던 시행도 포함되어 있습니다.':'기록된 설정만 대조합니다. 여러 변수가 바뀌면 한 변수만의 효과를 판단하기 어렵습니다.'}</p></section>
 </>
}
