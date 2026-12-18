import {useEffect,useState} from 'react'
import {ArrowRight,GitBranch} from 'lucide-react'
import {useApi} from '../workspace'
import {D,conditions,dated,direction,display,jobs,label,modes,names,niceMetric,Note,number,offline,options,qualified,scale,sign,useComparison} from './ui'
import {BranchResults} from './BranchResults'

type Props={p:D,compare:(a:D,b:D,c:string)=>void}
type Node={exp:D,job:D,parent?:Node,children:Node[],warning?:string}
const compatible=(a:D,b:D)=>a.id!==b.id&&a.protocol===b.protocol
const applicable=(a:D,b:D)=>conditions(a).filter(c=>conditions(b).includes(c))
const hash=(s?:string)=>!!s&&/^[a-f0-9]{64}$/.test(s)
function buildTree(experiments:D[]){
 const nodes:Node[]=experiments.flatMap(exp=>exp.jobs.map((job:D)=>({exp,job,children:[]})))
 const index=new Map(nodes.map(n=>[n.exp.id+'-'+n.job.seed,n]))
 for(const node of nodes){
  const {exp,job}=node
  if(!exp.parent)continue
  const from=index.get(exp.parent+'-'+job.seed)
  if(!from||job.seed==null||!hash(job.parent_sha)||!hash(from.job.checkpoint)){
   node.warning='시작 모델 확인 불가';continue
  }
  if(from.job.checkpoint!==job.parent_sha){
   node.warning='시작 파일 불일치';continue
  }
  if(from.job.state!=='done'||from.exp.added>exp.added){
   node.warning='실행 순서 확인 필요';continue
  }
  let current:Node|undefined=from
  while(current&&current!==node)current=current.parent
  if(current){node.warning='연결 순서 오류';continue}
  node.parent=from
  from.children.push(node)
 }
 return nodes
}

function TreeItem({node,active,select}:{node:Node,active:string,select:(n:Node)=>void}){
 const {exp,job,children,warning}=node
 return <li>
  <button className="rx-model" onClick={()=>select(node)} aria-pressed={job.id===active}>
   <span><b>{qualified(exp)}</b><span className="rx-small">{modes[exp.mode]} · {jobs[job.state]}</span></span>
   <span className="rx-small">{job.steps!=null&&number(job.steps)+'스텝'} {warning||''}
    {hash(job.checkpoint)&&<code>{job.checkpoint.slice(0,10)}</code>}</span>
  </button>
  {children.length>0&&<ul>{children.map(t=><TreeItem node={t} key={t.job.id} select={select} active={active}/>)}</ul>}
 </li>
}

function TrialTree({p,compare}:Props){
 const nodes=buildTree([...p.experiments].reverse()).filter(n=>n.exp.parent||n.job.checkpoint||n.exp.mode!=='archive')
 const seeds=[...new Set(nodes.map(n=>n.job.seed))].sort((x,y)=>x-y)
 const [id,choose]=useState('')
 const chosen=nodes.find(n=>n.job.id===id)||nodes.find(n=>n.parent)||nodes[0]
 if(!chosen)return <Note>이 프로젝트에는 시작 체크포인트가 기록된 실행이 없습니다. 아래에서 같은 평가 조건의 실험을 비교할 수 있어요.</Note>
 const {exp,job,parent}=chosen
 const selected=nodes.filter(n=>n.job.seed===job.seed)
 const shared=parent&&compatible(parent.exp,exp)?applicable(parent.exp,exp):[]
 return <section className="rx-panel">
  <div className="rx-between"><h2>체크포인트 계보</h2>
   <select value={String(job.seed)} aria-label="모델 시드" onChange={e=>choose(nodes.find(n=>String(n.job.seed)===e.target.value)!.job.id)}>
    {seeds.map(seed=><option key={String(seed)} value={String(seed)}>{seed==null?'시드 없음':'학습 시드 '+seed}</option>)}</select></div>
  <p className="rx-small">시드와 시작 파일 해시가 일치할 때만 선으로 이어집니다. 재평가는 같은 모델로 진행한 시험입니다.</p>
  <div className="rx-forest"><ul>{selected.filter(n=>!n.parent).map(n=><TreeItem node={n} key={n.job.id} active={job.id} select={t=>choose(t.job.id)}/>)}</ul>
   <div className="rx-node-info"><h3>{qualified(exp)}</h3><p>{exp.question}</p>
    {chosen.warning&&<Note bad>{chosen.warning} · 이전 모델과 연결하지 않았습니다.</Note>}
    <dl className="rx-settings">
     <div><dt>시작 모델</dt><dd>{parent?display(parent.exp):exp.mode==='train'?'새 가중치':'이전 기록 없음'}</dd></div>
     <div><dt>등록 시각</dt><dd>{dated(exp.added)}</dd></div>
     <div><dt>작업 상태</dt><dd>{jobs[job.state]}</dd></div>
     {Object.entries(exp.changes||{}).map(([k,v])=><div key={k}><dt>{names[k]||k}</dt><dd>{typeof v==='boolean'?(v?'사용':'해제'):String(v)}</dd></div>)}
    </dl>
    {job.state==='queued'&&<p className="rx-small">계획에 지정한 시작 파일입니다. 실제 학습은 시작되지 않았어요.</p>}
    {shared.length>0&&<button className="rx-link" onClick={()=>compare(parent!.exp,exp,shared[0])}>시작 실험과 비교<ArrowRight size={15}/></button>}
    {(job.checkpoint||job.parent_sha)&&<details><summary>기록된 파일 해시</summary>
      {job.parent_sha&&<p>시작 파일 <code>{job.parent_sha}</code></p>}
      {job.checkpoint&&<p>저장 파일 <code>{job.checkpoint}</code></p>}
    </details>}
   </div>
  </div>
 </section>
}

function Candidate({pid,a,b,c,keyName,compare}:{pid:string,a:D,b:D,c:string,keyName:string,compare:Props['compare']}){
 const {data:d,loading,error}=useComparison(pid,a,b,c)
 const m=d?.rows.find((v:D)=>v.key===keyName)
 if(error||!m)return <div className="rx-trend"><b>{qualified(b)}</b><span>{loading?'비교 중…':error||'비교할 수 없습니다.'}</span></div>
 const cut=d!.early>0&&m.scope==='completed'
 const values=m.n?[m.left,m.right]:null
 const change=values?values[1]-values[0]:0
 const gain=change*(m.goal==='min'?-1:1)
 const denominator=Math.max(Math.abs(change),Math.abs(values?.[0]||0),1e-9)
 const width=values?.[0]!==0?50*Math.abs(change)/denominator:0
 return <div className="rx-trend">
  <div><b>{qualified(b)}</b><div className="rx-small">{cut?'둘 다 완주한 '+m.n+' / '+d!.n+'쌍':'초기조건 '+d!.n+'쌍 · '+m.by_seed.length+(m.by_seed[0]?.seed==null?'개 비교군':'개 학습 시드')}{d!.verified<d!.n?' · 초기 상태 미확인 포함':''}</div></div>
  {values?<><span>{number(values[0],3)} → {number(values[1],3)} {m.unit}</span>
    <div className="rx-trend-bar"><i style={{left:(change<0?50-width:50)+'%',width:width+'%',background:gain<0?'var(--bad)':'var(--accent)'}}/></div>
    <b className={gain>0?'positive':gain<0?'negative':''}>{gain>0?'개선 ':gain<0?'악화 ':''}{sign(change,3)} {scale(m.unit)}</b></>:<span>함께 완주한 경우 없음</span>}
  <button className="rx-link" onClick={()=>compare(a,b,c)}>상세 비교<ArrowRight size={15}/></button>
 </div>
}

function Trends({p,compare}:Props){
 const {done,a}=options(p)
 const [start,set]=useState(''),[clip,select]=useState(''),[metric,choose]=useState(''),[size,limit]=useState(8)
 const left=done.find(t=>t.id===start)||a
 const item=p.metrics.find((v:D)=>v.key===metric)||p.metrics[0]
 if(!left)return <Note>평가 결과가 등록되면 성능 변화를 확인할 수 있어요.</Note>
 const candidates=done.filter(b=>compatible(left,b))
 const optionsList=conditions(left).filter(c=>candidates.some(b=>conditions(b).includes(c)))
 const active=optionsList.includes(clip)?clip:optionsList[0]
 const list=candidates.filter(b=>conditions(b).includes(active))
 return <section className="rx-panel">
  <h2>한 기준으로 여러 실험 비교</h2>
  <p className="rx-small">동일한 평가 기준과 시작 조건만 비교합니다. 각 행의 비교 대상이 다르면 표본 수도 달라질 수 있어요.</p>
  <div className="rx-form-row rx-branch-options">
   <label>기준 실험<select aria-label="성능 변화 기준" value={left.id} onChange={e=>{set(e.target.value);select('');limit(8)}}>
    {done.map(t=><option key={t.id} value={t.id}>{qualified(t)}</option>)}</select></label>
   {!!active&&<label>평가 조건<select value={active} onChange={e=>select(e.target.value)}>{optionsList.map(k=><option key={k} value={k}>{label(k)}</option>)}</select></label>}
   <label>지표 · {direction(item)}<select aria-label="성능 변화 지표" value={item.key} onChange={e=>choose(e.target.value)}>{p.metrics.map((v:D)=><option key={v.key} value={v.key}>{niceMetric(v)} ({v.unit})</option>)}</select></label>
  </div>
  {list.length>0?<p className="rx-small">{display(left)} 기준 · 막대는 기준값 대비 변화율입니다. 왼쪽은 감소, 오른쪽은 증가이며 최대 100%까지 표시합니다. 기준값이 0이면 수치만 표시합니다.</p>:<Note>같은 평가 기준과 동작을 공유하는 다른 실험이 필요합니다.</Note>}
  {list.slice(0,size).map(b=><Candidate pid={p.id} key={left.id+b.id+active} a={left} b={b} c={active} keyName={item.key} compare={compare}/>)}
  {list.length>size&&<button className="rx-link rx-more" onClick={()=>limit(size+8)}>실험 더 보기</button>}
 </section>
}

export function Lineage({p,compare}:Props){
 const external=p.adapter==='r1'&&p.id==='r1-motion'
 const q=useApi<D>(external?'/research-lineage':null)
 const [source,select]=useState('')
 useEffect(()=>{
  if(!external||offline)return
  const timer=setInterval(()=>{if(!document.hidden)q.reload()},60000)
  return ()=>clearInterval(timer)
 },[external])
 const exists=q.data?.roots?.length>0
 const campaign=exists&&source!=='registered'
 return <>
  {exists&&<div className="rx-between rx-line-tabs"><div className="rx-switch">
    <button aria-pressed={campaign} onClick={()=>select('r1')}>R1 보상 비교</button>
    <button aria-pressed={!campaign} onClick={()=>select('registered')}>등록한 실험</button>
   </div><span className="rx-muted"><GitBranch size={16}/> 같은 시작 모델 · 서로 다른 학습 조건</span></div>}
  {q.error&&<Note bad>추가 학습 기록을 읽지 못했어요. 등록한 실험은 아래에서 볼 수 있습니다.</Note>}
  {!exists&&q.data?.missing>0&&<Note bad>원본 체크포인트를 확인할 수 없어 추가 학습 계보를 표시하지 않았습니다.</Note>}
  {campaign?<BranchResults data={q.data!}/>:q.loading&&!q.data?<p role="status">모델과 평가 기록을 확인하는 중…</p>:
    <><TrialTree p={p} compare={compare}/><Trends p={p} compare={compare}/></>}
 </>
}
