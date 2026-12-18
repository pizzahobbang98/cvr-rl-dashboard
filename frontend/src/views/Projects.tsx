import {useEffect,useState} from 'react'
import {ArrowRight,BookOpen,ChevronRight,ChartNoAxesCombined,GitBranch,ScanSearch,ClipboardList,GitCompareArrows,LayoutGrid,Orbit,Play,Plus,Search,Trash2,Video} from 'lucide-react'
import {useApi} from '../workspace'
import {D,offline,options,conditions,label,media,useComparison,niceMetric,number,display,Note,Terms} from '../research/ui'
import {headline,Overview,CompareSelect,Comparison} from '../research/Results'
import {Training,Motion} from '../research/Evidence'
import {Records} from '../research/Records'
import {ProjectFolder} from '../research/ProjectFolder'
import {Plan,AddProject} from '../research/Forms'
import {Breakdown} from '../research/Breakdown'
import {Lineage} from '../research/Lineage'
import {Environment} from '../research/Environment'
import {Activity} from '../research/Activity'
import {ConfirmDelete,DeleteButton,Trash} from '../research/ProjectTrash'
import {Baseline,MissingCases} from '../research/Followup'
import {linkedForm} from '../research/workflow'
import './projects.css'

const params=()=>new URLSearchParams(location.search)
const url=(id:string)=>'?project='+encodeURIComponent(id)
const shared=(a?:D,b?:D)=>conditions(a).filter(x=>conditions(b).includes(x))
function duplicateNames(list:D[]){
 const seen=new Set<string>(),duplicates=new Set<string>()
 for(const p of list){
   if(seen.has(p.name))duplicates.add(p.name)
   seen.add(p.name)
 }
 return duplicates
}
function status(p:D){
 const s=p.states||p.experiments.flatMap((e:D)=>e.jobs).reduce((counts:D,j:D)=>{counts[j.state]=(counts[j.state]||0)+1;return counts},{})
 return [[(s.training||0)+(s.evaluating||0),'실행 중'],[s.queued,'대기'],[s.failed,'오류']].filter(([n])=>n>0).map(([n,t])=>
 <span key={t} className={'rx-tag'+(t==='오류'?' negative':'')}>{t} {n}건</span>)
}
function ProjectCard({p,asset,duplicate,remove}:{p:D,asset:D,duplicate:boolean,remove:(p:D)=>void}){
 const q=useApi<D>('/research/'+encodeURIComponent(p.id))
 const {a,b,done}=options(q.data||{})
 const c=shared(a,b)[0],href=url(p.id)
 const pair=useComparison(p.id,a,b,c), d=pair.data,m=d?.rows?.[0]
 const complete=m?.scope==='completed'&&d?.early>0,values=m?.n?[m.left,m.right]:null
 const r1=p.adapter==='r1'
 const running=status(p)
 const mediaVerified=asset&&q.data&&Object.keys({...asset.dev,...asset.new}).every(id=>q.data?.experiments.some((e:D)=>e.id===id))
 return <article className="rx-card">
   {mediaVerified&&asset?.movies?.length>0&&<a href={href+'&tab=media'} className={'rx-poster '+(r1?'robot':'box')} aria-label={p.name+' 영상 보기'}>
    <img src={media(r1?'anti.jpg':'rack.png')} alt={r1?'목표 자세와 R1 동작 비교':'두 로봇의 상자 운반'}/>
    <span><Play size={14} fill="currentColor"/>영상 보기</span></a>}
   <div className="rx-card-body">
    <div className="rx-between rx-card-heading"><a href={href}><h2>{p.name}</h2></a><DeleteButton p={p} open={remove}/></div>
    <div className="rx-row rx-small">{p.task} · 실험 {p.count}개{running}</div>
    {duplicate&&<div className="rx-small">프로젝트 ID <code>{p.id}</code></div>}
    <p>{p.description}</p>
    <div className="rx-card-result">
     {m&&values&&b?<><div className="rx-between"><b>{niceMetric(m)}</b><span className="rx-muted">{label(c)} · {complete?'둘 다 완주한 '+m.n+'쌍':d.n+'쌍'}</span></div>
       <div className="rx-card-value"><span>{number(values[0])}</span><ArrowRight size={20}/><b>{number(values[1])} <small>{m.unit}</small></b>{headline({...m,delta:values[1]-values[0]})}</div>
       <div className="rx-small">{display(a)} → {display(b)}{d.verified<d.n?' · 초기 상태 미확인 포함':''}</div></>:<p>{q.error||pair.error||(q.loading||pair.loading?'평가 기록을 불러오는 중…':m?'함께 완주한 쌍이 없습니다. 완주율을 확인하세요.':done.length?'평가 결과가 있는 실험 '+done.length+'개':'아직 평가 기록이 없어요.')}</p>}
    </div>
    <div className="rx-between"><a className="rx-link" href={href+'&tab=runs'}>실험 기록</a>
     <a className="rx-btn" href={href}>{m?'결과 보기':'프로젝트 열기'}<ArrowRight size={16}/></a></div>
   </div>
 </article>
}
function Home({list,assets,duplicates,refresh}:{list:D[],assets:D,duplicates:Set<string>,refresh:()=>void}){
 const [selected,remove]=useState<D|null>(null),[trash,showTrash]=useState(false)
 const [notice,notify]=useState('')
 const [query,search]=useState(''),[form,set]=useState(()=>!offline&&params().get('add')==='project')
 const filtered=list.filter(p=>[p.name,p.description,p.task].join(' ').toLowerCase().includes(query.trim().toLowerCase()))
 return <>
  <div className="rx-between rx-heading"><h1>연구 프로젝트 <small>{list.length}</small></h1>
    <div className="rx-row">{list.length>0&&<label className="rx-search"><Search size={17}/><input aria-label="프로젝트 검색" value={query} placeholder="프로젝트 검색" type="search" onChange={e=>search(e.target.value)}/></label>}
    {!offline&&<button className="rx-btn" onClick={()=>showTrash(true)}><Trash2 size={16}/>휴지통</button>}
    {!offline&&<button className="rx-btn primary" onClick={()=>set(true)}><Plus size={17}/>프로젝트 추가</button>}</div>
  </div>
  {notice&&<p role="status">{notice}</p>}
  {!query.trim()&&<Activity/>}
  <div className="rx-grid">{filtered.map(p=><ProjectCard key={p.id+'-'+(p.revision||p.updated)} p={p} asset={assets[p.id]} duplicate={duplicates.has(p.name)} remove={remove}/>)}</div>
  {!filtered.length&&<section className="rx-panel"><h2>{list.length?'검색 결과가 없어요.':offline?'저장된 프로젝트가 없어요.':'첫 프로젝트를 추가해 보세요.'}</h2>
   {list.length?<button className="rx-link" onClick={()=>search('')}>전체 프로젝트 보기</button>:<p>하나의 프로젝트에 같은 과업의 여러 실험을 모아 비교할 수 있습니다.</p>}</section>}
  {!offline&&<details className="rx-extra"><summary>모델 파일 분석</summary><p>모델 하나를 분석할 때 사용하세요. 프로젝트 전체를 등록하려면 위의 프로젝트 추가에서 폴더를 선택하세요.</p>
   <a className="rx-link" href="?view=model&connect=local">모델 폴더 연결<ArrowRight size={15}/></a></details>}
  {selected&&<ConfirmDelete p={selected} close={()=>remove(null)} removed={()=>{
    remove(null);notify('프로젝트를 휴지통으로 옮겼습니다.');refresh()
  }}/>}
  {trash&&<Trash close={()=>showTrash(false)} restored={()=>{
    showTrash(false);search('');notify('프로젝트를 복원했습니다.');refresh()
  }}/>}
  {form&&<AddProject close={()=>{
    set(false)
    if(params().has('add')){const url=new URL(location.href);url.searchParams.delete('add');history.replaceState(null,'',url)}
  }}/>}
 </>
}

function Project({p,asset,refresh}:{p:D,asset:D,refresh:()=>void}){
 const {done,a:base,b:other}=options(p)
 const [selected,remove]=useState<D|null>(null)
 const [modelDraft]=useState(()=>linkedForm(p,params()))
 const [lostLink]=useState(()=>!!params().get('fromModel')&&!modelDraft)
 const [form,set]=useState<{source?:D,mode?:string,draft?:D}|null>(modelDraft)
 const [tab,activate]=useState(params().get('tab')||'overview')
 const [filter,filterBy]=useState('all')
 const [movie,play]=useState(params().get('movie')||'')
 const [selection,pick]=useState([params().get('a'),params().get('b'),params().get('clip')])
 const [x,y,z]=selection
 const a=done.find(e=>e.id===x)||base
 const b=done.find(e=>e.id===y&&e.id!==a?.id&&e.protocol===a?.protocol&&shared(a,e).length)|| (a===base?other:done.find(e=>e.id!==a.id&&e.protocol===a.protocol&&shared(a,e).length))
 const common=shared(a,b),c=z&&common.includes(z)?z:common[0]
 const {data:d,error,loading}=useComparison(p.id,a,b,c)
 const comparisonKey=a?.id+'-'+b?.id+'-'+c
 const r1=p.adapter==='r1'
 const nav:[string,string,typeof LayoutGrid][]=[['overview','개요',LayoutGrid],['compare','실험 비교',GitCompareArrows],['analysis',r1||p.id==='mapush'?'실패 분석':'시드별 분석',ScanSearch],['lineage','계보와 성능',GitBranch],['runs','실험 기록',ClipboardList]]
 if(asset.curves)nav.push(['training','학습 과정',ChartNoAxesCombined])
 if(asset.movies?.length)nav.push(['media',r1?'동작과 오차':'동작 영상',Video])
 const visible=nav.some(([key])=>key===tab)?tab:'overview'
 const firstMovie=asset.movies?.includes(movie)?movie:asset.movies?.[0]
 function go(key:string,f='all'){
   activate(['shift','trace'].includes(key)?'media':key);play(key==='shift'?'shift':'');filterBy(key==='trace'?'trace':f)
   window.scrollTo(0,0)
 }
 useEffect(()=>{
   if(tab==='media'&&filter==='trace')document.getElementById('trace')?.scrollIntoView({block:'start'})
   if(tab==='compare'&&d&&filter!=='all')document.getElementById('case-list')?.scrollIntoView({block:'start'})
 },[tab,filter,!!d,comparisonKey])
 useEffect(()=>{
   const q=new URLSearchParams({project:p.id})
   if(tab!=='overview')q.set('tab',tab)
   const exp=params().get('experiment')
   if(tab==='runs'&&exp&&p.experiments.some((e:D)=>e.id===exp))q.set('experiment',exp)
   if(movie)q.set('movie',movie)
   if(c)q.set('clip',c)
   if(a&&b&&(a!==base||b!==other)){q.set('a',a.id);q.set('b',b.id)}
   try{history.replaceState(null,'','?'+q)}catch{/* Local file previews may not permit a new URL. */}
 },[tab,c,a,b,movie])
 function choose(left:D,right:D,clip:string){
   filterBy('all')
   const valid=shared(left,right)
   pick([left.id,right.id,valid.includes(clip)?clip:valid[0]])
 }
 function changeSong(clip:string){
   const matches=(e:D)=>e.mode==='archive'&&conditions(e).includes(clip)
   const arm=(v:D|undefined,f:string)=>done.find(e=>matches(e)&&e.arm===v?.arm)||done.find(e=>matches(e)&&e.arm===f)
   const left=arm(a,'B'),right=arm(b,'C')
   if(left&&right&&left!==right)choose(left,right,clip)
 }
 const songs=['anti','bad','super-shy','whiplash','super'].filter(t=>done.some(e=>e.arm==='C'&&conditions(e).includes(t)))
 const archived=r1&&a?.mode==='archive'&&b?.mode==='archive'
 const hasPair=!!(a&&b&&c)
 return <>
  <div className="rx-between rx-heading">
   <div><div className="rx-row"><h1>{p.name}</h1>{status(p)}</div><p>{visible==='lineage'?'어떤 모델에서 출발했고 실험 조건에 따라 성능이 어떻게 달라졌나요?':p.description||p.task}</p></div>
   <div className="rx-row"><DeleteButton p={p} open={remove}/>{!offline&&<Environment p={p}/>}{!offline&&p.policy_id&&<a className="rx-btn" href={'?view=model&policy='+encodeURIComponent(p.policy_id)+'&project='+encodeURIComponent(p.id)}>정책 분석</a>}
    {!offline&&<button className="rx-btn primary" onClick={()=>set({})}><Plus size={17}/>새 실험</button>}</div>
  </div>
  <nav className="rx-nav" aria-label="프로젝트 메뉴">{nav.map(([key,v,Icon])=>
    <button key={key} aria-current={visible===key?'page':undefined} onClick={()=>go(key)}><Icon size={17}/>{v}</button>)}</nav>
  {!offline&&<div hidden={!['overview','runs'].includes(visible)}><div className="rx-row rx-model-links">
    <ProjectFolder key={p.folder_version||'unset'} p={p} refresh={refresh}/>
    <a className="rx-link" href={'?view=model&connect=local&project='+encodeURIComponent(p.id)}>모델 폴더 연결<ArrowRight size={15}/></a>
    {(p.model_links||[]).map((l:D)=><a key={l.policy_id} className="rx-btn" href={'?view=model&policy='+encodeURIComponent(l.policy_id)+'&project='+encodeURIComponent(p.id)}>
      {l.name}{l.experiment_name&&' · '+l.experiment_name}{l.seed!=null&&' · 시드 '+l.seed}
    </a>)}
  </div></div>}
  {lostLink&&<Note bad>모델 연결이 바뀌었거나 시작할 체크포인트가 없습니다. 모델에서 다시 확인하세요.</Note>}
  {['overview','compare','analysis'].includes(visible)&&<Baseline p={p} a={a} b={b} d={d} reset={()=>pick([null,null,null])} refresh={refresh}/>}
  {visible==='runs'&&<MissingCases p={p} open={set}/>}
  {['overview','compare','analysis'].includes(visible)&&(!hasPair?<section className="rx-panel">
    <h2>{done.length?'같은 평가 조건의 실험 두 개가 필요합니다.':'첫 평가 결과를 기다리고 있어요.'}</h2>
    <p>{p.experiments.length?'실험 기록에서 개별 결과와 진행 상태를 확인하세요.':'실험 기록에서 기존 결과를 가져오거나 새 실험을 등록하세요.'}</p>
    <button className="rx-btn" onClick={()=>go('runs')}>실험 기록 보기<ArrowRight size={15}/></button>
   </section>:<>
    {visible==='overview'&&archived&&songs.length>1?<div className="rx-songs">
     {['개발곡','새 안무'].map((group,i)=><div key={group}><span>{group}</span>{songs.filter(t=>Number(!['anti','bad'].includes(t))===i).map(t=>
       <button key={t} aria-pressed={c===t} onClick={()=>changeSong(t)}>{label(t)}</button>)}</div>)}</div>:
     (visible!=='overview'||done.length>2||common.length>1)&&<section className="rx-panel rx-pickers"><CompareSelect list={done} a={a} b={b} c={c} choose={choose}/></section>}
    <Note bad>{error}</Note>{!d&&loading&&<p role="status">같은 조건으로 비교하는 중…</p>}
    {d&&(visible==='overview'?<Overview p={p} a={a} b={b} c={c} d={d} go={go} asset={asset} openPairs={v=>go('compare',v)}/>:
     visible==='analysis'?<Breakdown key={comparisonKey} p={p} a={a} b={b} c={c} d={d} go={go} asset={asset}/>:
     <Comparison draft={idea=>{
       const train=idea.action==='train'
       const [k]=Object.keys(b.changes||{})
       set({source:train?undefined:b,mode:idea.action,draft:{...idea,name:train?'추가 시드 확인':'시작 조건 재평가',
        question:b.question,steps:train?String(b.steps):'',parameter:train?k:'',values:train&&k?String(b.changes[k]):''}})
     }} match={()=>{const base=done.find(x=>x.id===b.criterion.baseline);if(base)choose(base,b,b.criterion.condition)}}
      asset={asset} key={a.id+b.id+c+filter} d={d} p={p} a={a} b={b} c={c} initial={filter} go={go}/>)}
   </>)}
  {visible==='lineage'&&<Lineage p={p} compare={(x,y,t)=>{choose(x,y,t);go('compare')}}/>}
  {visible==='runs'&&<Records p={p} refresh={refresh} launch={(source,mode)=>set({source,mode})}/>}
  {visible==='training'&&<Training asset={asset}/>}
  {visible==='media'&&<Motion key={firstMovie+c} asset={asset} initial={firstMovie} clip={c}/>}
  {selected&&<ConfirmDelete p={selected} close={()=>remove(null)} removed={()=>location.replace('?')}/>}
  {form&&<Plan p={p} settings={asset.settings} draft={form.draft} source={form.source} initialMode={form.mode} close={()=>set(null)} refresh={()=>{refresh();go('runs')}}/>}
 </>
}

export default function Projects(){
 const id=params().get('project')
 const all=useApi<D[]>('/research'),evidence=useApi<D>('/lab-evidence')
 const detail=useApi<D>(id?'/research/'+encodeURIComponent(id):null)
 const [help,show]=useState(false)
 const p=detail.data
 const duplicates=duplicateNames(all.data||[])
 const assets:D={}
 for(const [key,item] of Object.entries(evidence.data||{}) as [string,D][]){
   const registered=p?.id===key?p.experiments:null
   const ids=Object.keys({...item.dev,...item.new})
   if(ids.length&&(!registered||ids.every(k=>registered.some((e:D)=>e.id===k))))assets[key]=item
 }
 const refresh=()=>{all.reload();detail.reload()}
 useEffect(()=>{
   if(offline)return
   const timer=setInterval(()=>{if(!document.hidden)refresh()},15000)
   return ()=>clearInterval(timer)
 },[id])
 useEffect(()=>{document.title=(p?.name||'연구 프로젝트')+' · CVR Lab'},[p?.name])
 return <div className="rx">
  <header className="rx-head"><div className="rx-wrap">
   <a href="?" className="rx-brand"><Orbit size={24}/>CVR Lab</a>
   {id&&<><ChevronRight size={15}/><a className="rx-home" href="?">프로젝트</a>
    <select aria-label="프로젝트 전환" value={id} onChange={e=>location.assign(url(e.target.value))}>{!all.data?.some(v=>v.id===id)&&<option value={id}>프로젝트 선택</option>}
     {all.data?.map(v=><option key={v.id} value={v.id}>{v.name}{duplicates.has(v.name)?' · '+v.id:''}</option>)}</select></>}
   <div className="rx-row">{offline&&<span className="rx-muted">읽기 전용</span>}
    <button className="rx-link" onClick={()=>show(true)}><BookOpen size={17}/>사용법 · 용어</button></div>
  </div></header>
  <main className="rx-wrap">
   <Note bad>{all.error||detail.error}</Note>
   {id?p?<Project key={p.id+'-'+p.generation} p={p} asset={assets[p.id]||{}} refresh={refresh}/>:detail.loading?<p>프로젝트를 여는 중…</p>:<a className="rx-btn" href="?">프로젝트 목록으로</a>:
    all.data?<Home list={all.data} assets={assets} duplicates={duplicates} refresh={refresh}/>:all.loading&&<p>기록을 불러오는 중…</p>}
  </main>
  {help&&<Terms close={()=>show(false)}/>}
 </div>
}
