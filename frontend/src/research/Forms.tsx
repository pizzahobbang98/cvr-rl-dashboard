import {useState,FormEvent} from 'react'
import {ArrowLeft,ArrowRight,Check,FlaskConical,RotateCcw,Plus,Layers} from 'lucide-react'
import {D,Popup,post,Note,number,qualified,names,CopyLine} from './ui'
import {ProjectSource,type Picked} from './ProjectFolder'
import {RuleEditor,ruleText} from './Decision'
import {useApi} from '../workspace'

export function Command({batch,r1,mode,linked}:{batch:string,r1:boolean,mode:string,linked?:boolean}){
 const [wait,setWait]=useState(false)
 const cmd='./research.sh worker '+batch+(r1||linked?'':' --profile runner.json')
 return <details className="rx-command"><summary>대기 중인 작업을 시작하는 방법</summary>
 <p>저장소 터미널에서 먼저 설정을 검사하세요. 이 단계에서는 학습하지 않습니다.</p>
 <CopyLine text={cmd}/>
 <p>검사를 마친 뒤 두 번째 명령을 실행하세요. 이 묶음의 대기 작업만 차례로 진행합니다.</p>
 {(!r1||mode!=='evaluate')&&<label className="rx-wait"><input type="checkbox" checked={wait} onChange={e=>setWait(e.target.checked)}/>GPU가 사용 중이면 기다렸다가 시작</label>}
 {wait&&<p className="rx-small">터미널을 열어 두세요. GPU가 필요한 작업은 15초마다 확인합니다. 대기 중 Ctrl+C를 누르면 대기를 멈춥니다.</p>}
 <CopyLine text={cmd+' --execute'+(wait?' --wait-for-gpu':'')}/></details>
}

export function AddProject({close}:{close:()=>void}){
 const [error,warn]=useState(''),[busy,save]=useState(false)
 const [keys,change]=useState([0])
 const [picked,pick]=useState<Picked|null>(null),[waiting,wait]=useState(false)
 const [name,setName]=useState('')
 function source(v:Picked|null){
  if(!name||name===picked?.info.name.slice(0,80))setName(v?.info.name.slice(0,80)||'')
  pick(v);warn('')
 }
 const [preset,choose]=useState('success_rate')
 const policies=useApi<D[]>('/policies')
 const presets:D={complete:['완주율','%','max'],success_rate:['성공률','%','max'],error:['추종 오차','cm','min'],distance:['목표까지 거리','m','min'],custom:['','','max']}
 async function submit(e:FormEvent<HTMLFormElement>){
   e.preventDefault();if(busy||waiting||picked?.info.existing)return
   const f=new FormData(e.currentTarget)
   const v=(k:string)=>String(f.get(k)||'').trim()
   const metrics=keys.map(i=>({name:v('label'+i),key:v('key'+i),unit:v('unit'+i),goal:v('goal'+i),scope:v('scope'+i)||null}))
   if(new Set(metrics.map(m=>m.key)).size!==keys.length)return warn('지표마다 다른 결과 열 이름을 입력하세요.')
   if(metrics.some(m=>!m.name||!/^[a-zA-Z][a-zA-Z0-9_.-]{0,63}$/.test(m.key)))return warn('지표 이름과 결과 열 이름을 확인하세요. 열 이름은 영문자로 시작해야 합니다.')
   const conditions=v('conditions').split(',').map(s=>s.trim()).filter(Boolean)
   if(new Set(conditions).size!==conditions.length)return warn('평가 조건의 이름이 중복됐습니다.')
   save(true)
   const project={name:v('name'),task:v('task'),description:v('description'),protocol:v('protocol'),policy_id:picked?null:v('policy_id')||null,metrics,conditions}
   try{const result=picked?await post('/research-folders/create',{project,folder:picked.folder}):await post('/research',project)
     location.assign('?project='+result.id)
   }catch(e:any){warn(e.message);save(false)}
 }
 return <Popup title="프로젝트 추가" close={()=>{if(!busy)close()}}><form onSubmit={submit}>
   <ProjectSource value={picked} change={source} waiting={waiting} setWaiting={wait} disabled={busy}/>
   {picked?.info.existing?<p>이미 연결된 폴더입니다. 위 버튼으로 기존 프로젝트를 여세요.</p>:<>
   {!picked&&<span className="rx-small">빈 프로젝트로 시작하려면 아래 항목만 입력하세요.</span>}
   <div className="rx-form-row"><label>프로젝트 이름<input required autoFocus name="name" value={name} onChange={e=>setName(e.target.value)} maxLength={80} placeholder="예) R1 균형 회복"/></label>
   <label>로봇이 할 일<input required name="task" maxLength={100} placeholder="예) 외력을 받은 뒤 다시 서기"/></label></div>
   <label>평가 기준<input required name="protocol" maxLength={120} placeholder="예) 3초 안에 균형을 되찾고 5초 유지"/></label>
   <label>주요 지표<select value={preset} onChange={e=>choose(e.target.value)}><option value="success_rate">성공률 (%)</option><option value="complete">완주율 (%)</option><option value="error">추종 오차 (cm)</option><option value="distance">목표까지 거리 (m)</option><option value="custom">직접 입력</option></select></label>
   <details open={preset==='custom'||keys.length>1}><summary>지표 이름과 단위 설정 · 지표 추가</summary>
     {keys.map(i=><div className="rx-grp" key={i||preset}><div className="rx-form-row">
      <label>화면에 보일 이름<input name={'label'+i} defaultValue={i?'':presets[preset][0]}/></label>
      <label>결과 파일의 열 이름<input name={'key'+i} defaultValue={i||preset==='custom'?'':preset} placeholder="예) success_rate"/></label></div>
      <div className="rx-form-row"><label>단위<input name={'unit'+i} defaultValue={i?'':presets[preset][1]}/></label>
      <label>개선 방향<select name={'goal'+i} defaultValue={i?'max':presets[preset][2]}><option value="max">클수록 좋음</option><option value="min">작을수록 좋음</option></select></label>
      <label>집계 대상<select name={'scope'+i}><option value="">자동 선택</option><option value="all">전체 짝</option><option value="completed">둘 다 완주한 짝</option></select></label>
      {i>0&&<button type="button" className="rx-link" onClick={()=>change(keys.filter(k=>k!==i))}>삭제</button>}</div>
     </div>)}
     <p className="rx-small">완주 여부는 complete 열에 100 또는 0으로 기록하세요. 이 열(%)이 있으면 complete, passed, seconds, success, success_rate, delivered 외의 지표는 기본적으로 둘 다 완주한 짝에서 계산합니다. 모든 시도를 포함할 성공률 등은 ‘전체 짝’을 선택하세요.</p>
     <button className="rx-btn" type="button" disabled={keys.length>=32} onClick={()=>change([...keys,keys[keys.length-1]+1])}>지표 추가</button>
   </details>
   <details><summary>평가 조건, 연구 질문과 모델 (선택)</summary>
   <label>매번 평가할 조건 (쉼표로 구분)<input name="conditions" placeholder="예) 평지, 경사로"/></label>
   <p className="rx-small">등록한 조건을 시드마다 빠짐없이 평가했는지 검사합니다. 비워 두면 결과 파일의 조건을 사용합니다.</p>
   <label>연구 질문<input name="description" maxLength={300}/></label>
   {!picked&&<label>기존 정책<select name="policy_id"><option value="">모델 없이 시작</option>{policies.data?.map(v=><option value={v.id} key={v.id}>{v.name}</option>)}</select></label>}</details>
   <Note bad>{error}</Note><div className="rx-actions"><button className="rx-btn primary" disabled={busy||waiting}>프로젝트 만들기</button></div></>}
 </form></Popup>
}

const normal=[['finetune','기존 모델에서 추가 학습','저장한 가중치를 불러와 설정을 바꿔 봅니다.',Layers],
 ['evaluate','기존 모델 다시 평가','학습 없이 다른 시작 조건에서 성능을 확인합니다.',RotateCcw],
 ['train','처음부터 학습','새 가중치로 학습하고 같은 조건에서 평가합니다.',FlaskConical]] as const

function list(text:string){if(!text.trim())return []
 if(/(^|,)\s*(,|$)/.test(text))return [NaN]
 return text.trim().split(/[\s,]+/).map(Number)}
export const availableModels=(e:D)=>e.jobs.filter((j:D)=>j.checkpoint&&j.state==='done'&&j.seed!=null)
const seedKey=(ids:number[])=>[...ids].sort((a,b)=>a-b).join(',')
export function Plan({p,close,refresh,settings,source,initialMode,draft}:{p:D,draft?:D,close:()=>void,refresh:()=>void,settings?:D,source?:D,initialMode?:string}){
 const r1=p.adapter==='r1'
 const runner=useApi<D>('/research/'+encodeURIComponent(p.id)+'/environment')
 const [rule,setRule]=useState<D|null>(null)
 const criterion=rule?{...rule,gain:Number(rule.gain),loss:Number(rule.loss)}:null
 const parents:D[]=p.experiments.filter((e:D)=>availableModels(e).length)
 const [mode,select]=useState(initialMode||''),[parent,setParent]=useState(source?.id||parents[0]?.id||'')
 const [page,step]=useState(source||draft?2:1),[busy,save]=useState(false),[error,warn]=useState(''),[result,success]=useState<D|null>(null)
 const [seeds,seed]=useState<string>(()=>draft?.seeds?.join(', ')||(source?availableModels(source).map((j:D)=>j.seed).join(', '):'42, 43'))
 const [tests,test]=useState<string>(()=>draft?.tests?.join(', ')||(source?.protocol===p.protocol&&source?.eval_seeds?.length?
   source.eval_seeds.join(', '):r1?Array.from({length:17},(_,i)=>i).join(', '):'0, 1, 2'))
 const [steps,budget]=useState<string>(draft?.steps||''),[key,parameter]=useState<string>(draft?.parameter||''),[values,setValues]=useState<string>(draft?.values||'')
 const [question,ask]=useState<string>(draft?.question||''),[name,rename]=useState<string>(draft?.name||'')
 const baseline=rule&&p.experiments.find((v:D)=>v.id===rule.baseline)
 const start=parents.find(e=>e.id===parent)
 const param=mode==='evaluate'?'':key.trim()
 const vals=param?list(values):[],train=list(seeds),ev=list(tests)
 const amount=Math.max(1,vals.length)*train.length
 const suggested=param?(names[param]||param)+' 비교':mode==='train'?'기본 설정 학습':mode==='evaluate'?'시작 조건별 재평가':'저장 모델 추가 학습'
 const label=normal.find(m=>m[0]===mode)?.[1]
 const origin=draft?.origin
 const gap=!!origin?.target
 const plan={criterion,origin,expected_runner:runner.data?.revision,name:name.trim()||suggested,question:question.trim()||p.description||p.task,mode,seeds:train,eval_seeds:ev,
   steps:mode==='evaluate'?0:+steps,parent:mode==='train'?null:parent,parameter:param||null,values:vals}
 const chunk=settings?settings.envs*settings.horizon:0
 const rounded=chunk?Math.ceil(plan.steps/chunk)*chunk:0
 const combinations=page===3?(vals.length?vals:[null]).flatMap(value=>train.map(s=>{
   const matches=p.experiments.filter((e:D)=>e.mode===mode&&e.protocol===p.protocol&&
    (e.parent??null)===plan.parent&&e.steps===plan.steps&&(seedKey(e.eval_seeds||[])===seedKey(ev)||mode==='evaluate'&&e.jobs.some((j:D)=>['queued','evaluating','training'].includes(j.state)&&j.seed===s)&&(e.eval_seeds||[]).some((n:number)=>ev.includes(n)))&&
    Object.keys(e.changes||{}).length===(param?1:0)&&(!param||e.changes[param]===value))
   const runs=matches.flatMap((e:D)=>e.jobs).filter((j:D)=>j.seed===s)
   const active=runs.some((j:D)=>['queued','training','evaluating'].includes(j.state))
   const done=runs.some((j:D)=>j.state==='done')
   return {value,s,active,done}
 })):[]
 const conflicts=combinations.filter(t=>t.active)
 const completed=combinations.filter(t=>t.done)
 const base:D={learning_rate:.0003,'reward_weights.pose':.5,'reward_weights.path':.45,'reward_weights.velocity':.13,clip:.2,gamma:.99,gae:.95}
 const limits:D={learning_rate:[.00000001,.01],clip:[.01,.5],gamma:[.5,1],gae:[0,1]}
 function pickParent(id:string){
   setParent(id)
   const e=parents.find(e=>e.id===id)
   if(e)seed(availableModels(e).map((j:D)=>j.seed).join(', '))
 }
 function validate(){
  if(origin&&!train.includes(draft!.seeds[0]))return '연결한 학습 시드를 포함하세요. 다른 모델은 새 실험에서 선택하세요.'
  if(rule&&(!Number.isFinite(+rule.gain)||+rule.gain<=0||!Number.isFinite(+rule.loss)||+rule.loss<0))return '목표 변화 폭은 양수로, 허용 폭은 0 이상으로 입력하세요.'
  if(mode!=='evaluate'&&(!Number.isSafeInteger(+steps)||+steps<=0||+steps>1e12))return '작업마다 학습할 스텝 수를 양의 정수로 입력하세요.'
  if(mode!=='evaluate'&&values.trim()&&!param)return '바꿀 설정을 선택하거나 비교할 값을 지워 주세요.'
  if(param&&(!/^[a-zA-Z][a-zA-Z0-9_.-]{0,63}$/.test(param)||!vals.length||vals.some(v=>!Number.isFinite(v))||new Set(vals).size!==vals.length||vals.length>12))return '변경할 변수와 서로 다른 숫자 값을 확인하세요. 한 번에 최대 12개까지 가능합니다.'
  if(r1&&param){const [min,max]=limits[param]||[0,10];if(vals.some(v=>v<min||v>max))return '이 항목은 '+min+' 이상 '+max+' 이하로 입력하세요.'}
  if(!train.length||!ev.length||train.length>64||ev.length>1000||[...train,...ev].some(v=>!Number.isInteger(v)||v<0||v>=2**31))return '시드와 평가 조건에 0 이상의 정수를 입력하세요. 학습은 최대 64개, 평가는 1,000개까지입니다.'
  if(new Set(train).size!==train.length||new Set(ev).size!==ev.length)return '숫자가 중복됐어요. 각 번호는 한 번만 입력하세요.'
  if(r1&&ev.some((v,i)=>v!==i))return 'R1의 시작 자세 번호는 0부터 순서대로 입력하세요.'
  if(mode!=='train'&&train.some(v=>!start?.jobs.some((j:D)=>j.seed===v&&j.state==='done'&&j.checkpoint)))return '시작 모델이 있는 학습 시드만 선택할 수 있습니다.'
  if(amount>128)return '총 작업 수를 128개 이하로 줄여 주세요.'
  return ''
 }
 async function next(e:FormEvent){
   e.preventDefault();if(busy||conflicts.length)return
   const msg=validate();warn(msg);if(msg)return
   if(page===2){step(3);return}
   save(true)
   try{const res=await post('/research/'+encodeURIComponent(p.id)+'/plans?generation='+encodeURIComponent(p.generation||''),plan);success(res);refresh()}
   catch(e:any){warn(e.message)}finally{save(false)}
 }
 return <Popup title={result?'대기열에 등록했어요':p.name+' · 새 실험'} close={close}>
  {result?<><Note>{result.count}건이 대기 중입니다. 아직 학습이나 평가를 시작하지 않았습니다.</Note>
    <Command batch={result.batch} linked={runner.data?.state==='ready'} r1={r1} mode={mode}/><div className="rx-actions"><button className="rx-btn primary" onClick={close}>실험 기록으로 이동</button></div></>:
   <><ol className="rx-steps">{['목적 선택','조건 설정','계획 확인'].map((t,i)=><li key={t} aria-current={i+1===page?'step':undefined} data-past={page>i+1}><span>{page>i+1?<Check size={13}/>:i+1}</span>{t}</li>)}</ol>
   {origin&&<Note>실행 기록의 체크포인트 {origin.checkpoint.slice(0,12)} · 학습 시드 {draft!.seeds[0]}{gap?' · 평가 번호 '+draft!.tests.join(', ')+(draft!.repeated?' · 중복 평가 '+draft!.repeated+'회':''):' · 연결한 실행에서 시작'}</Note>}
   {draft&&!origin&&<Note>제안에서 연 초안입니다. 값을 수정하거나 닫아도 작업은 등록되지 않습니다.</Note>}
   {runner.data?.state==='ready'?<p className="rx-small">연결된 실행 환경 · {runner.data.revision.slice(0,12)}</p>:!r1&&<Note>실행하려면 로컬 설정이 필요합니다. 프로젝트의 실행 환경에서 연결할 수 있어요.</Note>}
   {page===1?<><h3>무엇을 해 볼까요?</h3>{normal.map(([k,t,desc,Icon])=>{
     const unavailable=k!=='train'&&!parents.length
     return <button className="rx-choice" key={k} disabled={unavailable} onClick={()=>{select(k);if(k!=='train')pickParent(parent);step(2);warn('')}}><Icon size={20}/><span><b>{t}</b><small>{unavailable?'먼저 이 프로젝트에서 모델을 학습해 저장하세요.':desc}</small></span><ArrowRight size={17}/></button>
   })}</>:<form onSubmit={next}>
   {page===2?<><h3>{label}</h3>
   {mode!=='train'&&<label>시작할 모델<select disabled={!!origin} value={parent} onChange={e=>pickParent(e.target.value)}>{parents.map(e=><option key={e.id} value={e.id}>{qualified(e)} · {number(e.jobs.find((j:D)=>j.steps)?.steps)} 스텝</option>)}</select></label>}
   {mode!=='train'&&start&&<details><summary>사용 가능한 모델 {availableModels(start).length}개 · 시드와 파일 확인</summary>
     {availableModels(start).map((j:D)=><p key={j.id}>시드 {j.seed} · {j.steps==null?'스텝 미기록':number(j.steps)+'스텝'} · SHA-256 <code>{j.checkpoint.slice(0,12)}</code></p>)}
     {start.protocol!==p.protocol&&<Note bad>시작 모델의 평가 기준과 다릅니다. 새 실험에는 현재 프로젝트의 기준을 사용합니다.</Note>}
   </details>}
   {mode==='finetune'&&<p className="rx-small">원본은 유지합니다. R1은 모델 가중치만 가져오고 학습 설정과 최적화 상태는 기본값에서 시작합니다.</p>}
   {mode!=='evaluate'&&<>
     <div className="rx-form-row"><label>{mode==='train'?'학습량':'추가 학습량'} (스텝)<input type="number" value={steps} min="1" required placeholder="예) 5000000" onChange={e=>budget(e.target.value)}/></label>
      <label>바꿀 설정{r1?<select value={param} onChange={e=>{parameter(e.target.value);setValues('')}}><option value="">기본 설정 유지</option>{Object.entries(base).map(([k,v])=><option key={k} value={k}>{names[k]} · 기본값 {v as number}</option>)}</select>:<input placeholder="설정 이름 (선택)" value={key} onChange={e=>parameter(e.target.value)}/>}</label></div>
      {param&&<label>비교할 값 (쉼표로 구분)<input value={values} placeholder={r1?String(base[param])+', …':'예) 0.0001, 0.0003'} onChange={e=>setValues(e.target.value)}/>
       {r1&&<button type="button" className="rx-link" onClick={()=>setValues([base[param],...list(values).filter(v=>v!==base[param]&&Number.isFinite(v))].join(', '))}>기본값 {base[param]}도 비교에 포함</button>}</label>}
   </>}
   {param&&<p className="rx-small">설정값 {vals.length}개 × 학습 시드 {train.length}개로 총 {train.length*vals.length}건을 계획합니다.</p>}
   <label>{mode==='evaluate'?'평가할 모델의 학습 시드':'학습 시드'}<input readOnly={gap} value={seeds} required onChange={e=>seed(e.target.value)}/></label>
   <p className="rx-small">{mode==='train'?'시드마다 별도로 한 번씩 학습합니다.':'각 번호에 맞는 체크포인트를 사용합니다.'} {r1?'개발곡 두 곡을 각각 '+ev.length+'가지 시작 자세로 평가합니다.':'작업마다 평가 조건 '+ev.length+'개를 적용합니다.'}</p>
   <details><summary>{r1?'시작 자세 변경':'평가 시드 변경'} · {ev.length}개</summary><label>{r1?'0은 원래 자세, 이후 번호는 교란한 자세입니다.':'평가 시드 번호'}<input readOnly={gap} value={tests} onChange={e=>test(e.target.value)}/></label></details>
   <label>실험 이름 (선택)<input value={name} maxLength={70} placeholder={suggested} onChange={e=>rename(e.target.value)}/></label>
   <label>연구 질문 (선택)<input value={question} maxLength={350} placeholder={p.description||p.task} onChange={e=>ask(e.target.value)}/></label>
   {!gap&&<RuleEditor p={p} value={rule} set={setRule}/>}
   {baseline&&<div>
     {baseline.jobs.some((j:D)=>j.seed==null)?<Note>기준 실험에 학습 시드가 없어 판정이 보류됩니다.</Note>:
      (seedKey(baseline.jobs.map((j:D)=>j.seed))!==seedKey(train)||seedKey(baseline.eval_seeds||[])!==seedKey(ev))&&<>
       <Note>기준 실험과 시드 또는 평가 번호가 다릅니다. 그대로 등록하면 판정이 보류됩니다.</Note>
       <button type="button" className="rx-link" disabled={!!origin} onClick={()=>{seed(baseline.jobs.map((j:D)=>j.seed).join(', '));test((baseline.eval_seeds||[]).join(', '))}}>기준 실험의 시드와 평가 번호 사용</button>
      </>}
   </div>}
   </>:<><h3>{plan.name}</h3><p>{plan.question}</p>
   <dl className="rx-terms">{[['실행 방식',label],['시작 모델',mode==='train'?(r1?'C · 새 가중치':'새 가중치'):start?qualified(start):"선택한 모델 없음"],['학습 시드',train.join(', ')],['평가 초기조건',ev.length<=20?ev.join(', '):ev.length+'개'],['변경 항목',param?(names[param]||param)+' · '+vals.join(', '):'변경 없음'],
    ['작업별 학습량',plan.steps?number(plan.steps)+' 스텝':'학습 없이 평가'],['예상 작업',amount+'건 · '+(r1?'개발곡 평가 '+amount*ev.length*2+'회':'작업당 평가 시드 '+ev.length+'개')]].map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    {rule&&<Note>성공 기준 · {ruleText(p,rule)}</Note>}
    {rounded>0&&<p className="rx-small">저장된 설정 기준으로 한 번에 {number(chunk)}스텝을 수집합니다. 예상 학습량은 작업당 {number(rounded)}스텝, 전체 {number(rounded*amount)}스텝입니다.</p>}
    <details open={!!conflicts.length}><summary>시드별 작업 {amount}건 확인</summary>
      {combinations.map(t=><div key={String(t.value)+'-'+t.s} className="rx-plan-row">
       <b>시드 {t.s}</b><span>{param?(names[param]||param)+' '+t.value:label}</span>
       <span className={t.active?'negative':''}>{t.active?'이미 대기·실행 중':t.done?'이전 실행 있음':'새 조건'}</span>
      </div>)}
    </details>
    {!!completed.length&&<Note>같은 입력으로 완료된 작업이 {completed.length}건입니다. 다시 등록하면 기존 결과는 유지됩니다.</Note>}
    {conflicts.length?<Note bad>같은 조건의 작업 {conflicts.length}건이 대기 또는 실행 중입니다. 이전 단계에서 해당 값이나 시드를 빼 주세요.</Note>:
     <Note>등록하면 실행을 기다립니다. 터미널에서 실행 명령을 내릴 때만 시작합니다.</Note>}</>}
   <Note bad>{error}</Note><div className="rx-actions">
    <button type="button" disabled={busy} className="rx-btn" onClick={()=>{if(origin&&page===2){close();return}step(page-1);warn('')}}><ArrowLeft size={15}/>{origin&&page===2?'닫기':'이전'}</button>
    <button type="submit" className="rx-btn primary" disabled={busy||!!conflicts.length}>{page===2?'계획 확인하기':amount+'건 대기열에 등록'}<ArrowRight size={15}/></button></div>
   </form>}</>}
 </Popup>
}
