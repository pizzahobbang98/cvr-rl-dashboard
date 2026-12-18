import {alignedMeasure} from './report'
import {ReportPanel} from './ReportPanel'
import {useState} from 'react'
import {ArrowRight, GitFork} from 'lucide-react'
import {D,dated,number,sign,scale,label,Note} from './ui'

const groups=['C6','C12','C','E','F']
const variants=['C0',...groups]
const config:D={C0:'추가 학습 전',C6:'동작 6개',C12:'동작 12개',C:'종료 판정 유예',E:'관절 속도 보상 추가',F:'관절 속도 + 손발 보상'}
const basis:D={C6:'C0',C12:'C6',C:'C12',E:'C',F:'E'}
const changes:D={C6:'기존 설정으로 추가 학습',C12:'학습 동작 6개 → 12개',C:'깊이 숙이는 동작에서 종료 판정 유예',E:'관절 속도 보상 추가',F:'손발 위치 보상 추가'}
const metrics=[
 ['joint_speed_rad_s','관절 속도 오차','rad/s'],['joint_deg','관절 각도 오차','°'],['path_cm','골반 경로 오차','cm'],
 ['key_cm','손발 위치 오차','cm'],['slip_cm_s','발 미끄러짐','cm/s'],['complete','완주율','%'],['passed','전체 통과율','%'],
 ['seconds','동작 유지 시간','초'],['wrist_cm','손목 오차','cm'],['ankle_cm','발목 오차','cm'],['pelvis_speed_m_s','골반 속도 오차','m/s']]
const bigger=(key:string)=>['passed','complete','seconds'].includes(key)
const quality=(change:number,key:string)=>Math.abs(change)<1e-9?'':(change>0)===bigger(key)?'positive':'negative'
const format=(x:number,unit:string)=>(Math.abs(x)<1e-9?'0':sign(x,3))+' '+scale(unit)
const clipName=(s:string)=>s==='wannabe'?'WANNABE':label(s)
const digits=(v:number)=>number(v,3)
const mean=(rows:D[],side:string,key:string)=>rows.reduce((n,t)=>n+t.results[side][key],0)/rows.length
const roundId=(r:D)=>[r.update,r.suite,r.starts].join('-')

function differences(rows:D[],a:string,b:string,key:string){
 const valid=rows.filter(t=>bigger(key)||t.n>0)
 if(!valid.length)return null
 const left=mean(valid,a,key),right=mean(valid,b,key)
 const change=right-left
 const improved=valid.filter(t=>quality(t.results[b][key]-t.results[a][key],key)==='positive').length
 const worse=valid.filter(t=>quality(t.results[b][key]-t.results[a][key],key)==='negative').length
 return {left,right,change,valid,improved,worse}
}

function ModelChart({rows,metric,group,reference,choose}:{rows:D[],metric:string,group:string,reference:string,choose:(v:string)=>void}){
 const valid=rows.filter(t=>bigger(metric)||t.n>0)
 if(!valid.length)return null
 const [,title,unit]=metrics.find(m=>m[0]===metric)!
 const seeds=[...new Set<number>(valid.map(t=>t.seed))]
 const values=variants.map(id=>({id,avg:mean(valid,id,metric),
   points:seeds.map(seed=>({seed,x:mean(valid.filter(t=>t.seed===seed),id,metric)}))}))
 const all=values.flatMap(v=>v.points.map(s=>s.x))
 const range=Math.max(...all)-Math.min(...all)
 const pad=range>0?range*.12:Math.max(.1,Math.max(...all)*.1)
 const low=unit==='%'?0:Math.max(0,Math.min(...all)-pad)
 const high=unit==='%'?100:Math.max(...all)+pad
 const pos=(x:number)=>(x-low)/(high-low)*100+'%'
 return <section className="rx-panel rx-model-chart">
  <div className="rx-between"><h2>여섯 모델의 {title}</h2>
   <select value={metric} aria-label="모델 그래프 지표" onChange={e=>choose(e.target.value)}>{metrics.map(([key,name])=><option key={key} value={key}>{name}</option>)}</select>
  </div>
  <div className="rx-row rx-chart-key"><b>{title} ({unit})</b><span>{bigger(metric)?'클수록 좋음':'작을수록 좋음'} · 모델당 {valid.length}회</span>
    {seeds.map(seed=><span key={seed}><i className={'rx-dot seed-'+seed}/>시드 {seed}</span>)}
  </div>
  <div className="rx-score-line rx-score-axis"><span>모델</span><span><span>{digits(low)}</span><span>{digits((low+high)/2)}</span><span>{digits(high)}</span></span><span>시행 평균</span></div>
  {values.map(({id,avg,points})=><div key={id} className={'rx-score-line'+(id===group?' selected':'')}>
    <b>{id} <small>{id===reference?'기준':id===group?'비교':''}</small></b>
    <div className="rx-rail">
      {points.map(t=><i key={t.seed} title={'시드 '+t.seed+' · '+digits(t.x)+' '+unit}
        aria-label={'시드 '+t.seed+' · '+digits(t.x)+' '+unit} role="img" className={'rx-dot seed-'+t.seed} style={{left:pos(t.x)}}/>)}
    </div><b>{digits(avg)} {unit}</b>
   </div>)}
 </section>
}

export function BranchResults({data}:{data:D}){
 const [round,setRound]=useState(()=>data.rounds[0]?roundId(data.rounds[0]):''),[clip,select]=useState(''),[group,pick]=useState('E'),[reference,base]=useState('C')
 const [metric,choose]=useState('joint_speed_rad_s'),[more,show]=useState(false),[seed,focus]=useState(0)
 const [expand,toggle]=useState(false)
 const active=data.rounds.find((v:D)=>roundId(v)===round)||data.rounds[0]
 const roots:D[]=data.roots,branches:D[]=data.branches
 const chosen=branches.filter(v=>v.group===group&&(!seed||v.seed===seed))
 const cases:D[]=active?.cases||[]
 const clips=[...new Set(cases.map(t=>String(t.clip)))]
 const activeClip=clips.includes(clip)?clip:''
 const rows=cases.filter(t=>(!activeClip||activeClip===t.clip)&&(!seed||seed===t.seed))
 const bySeed=roots.filter(t=>!seed||t.seed===seed)
 const selected=metrics.find(x=>x[0]===metric)!
 const detail=differences(rows,reference,group,metric)
 const sorted=(detail?.valid||[]).map(t=>({...t,diff:t.results[group][metric]-t.results[reference][metric]} as D))
   .sort((x,y)=>(bigger(metric)?1:-1)*(x.diff-y.diff))
 const limit=Math.max(.000001,...sorted.map(t=>Math.abs(t.diff)))
 const warnings=['path_cm','slip_cm_s'].flatMap(key=>{
  const d=differences(rows,reference,group,key)
  return !d||!d.left||d.change/d.left<=.05?[]:[(key==='path_cm'?'골반 경로 오차':'발 미끄러짐')+' '+number(100*d.change/d.left,1)+'% 증가']
 })
 const latest=branches.flatMap(b=>b.checkpoints)
 const high=latest.length?Math.max(...latest):0
 const ready=branches.filter(t=>t.checkpoints.includes(high)).length
 const common=rows.filter(t=>t.n>0).map(t=>t.n)
 const trials=(id:string)=>branches.filter(t=>t.group===id&&(!seed||t.seed===seed))
 return <>
  <section className="rx-panel rx-tree-panel">
   <div className="rx-between"><h2>어떤 모델에서 시작했나요?</h2><span className="rx-muted">{data.snapshot?'저장본':'기록 확인'} · {dated(data.at)}</span></div>
   <p className="rx-small">각 시드의 원본 C에서 따로 학습했습니다. C6·C12는 기존 종료 판정, C·E·F는 깊이 숙이는 동작에서 판정을 유예합니다. 모델을 선택하면 아래 비교가 바뀝니다.</p>
   {data.missing>0&&<Note bad>시작 모델이나 설정을 확인하지 못한 {data.missing}개 실행은 연결에서 제외했습니다.</Note>}
   {branches.length>0&&<div className="rx-branches">
    <div className="rx-tree-origin"><GitFork size={18}/><b>C0</b> 기존 C · {number(data.steps)}스텝</div>
    <div className="rx-children">
     {groups.map(id=>{
       const parts=trials(id)
       return <div key={id} className={parts.length?'':'rx-detached'}><button disabled={!parts.length} aria-pressed={group===id}
        onClick={()=>{pick(id);base(basis[id]);choose(id==='F'?'key_cm':id==='E'?'joint_speed_rad_s':id==='C'?'complete':'path_cm');toggle(false)}}>
        <b>{id}</b><span>{config[id]}</span>
        {!parts.length?<small>연결 미확인</small>:parts.map(t=><small key={t.seed}>시드 {t.seed} · {t.checkpoints.length?number(t.checkpoints.at(-1))+'회 저장':'기록 없음'}</small>)}
       </button></div>
     })}
    </div>
   </div>}
   {high>0&&<p className="rx-small">{number(high)}회 학습 모델 {ready}/10개 저장 · {active?'화면에 표시한 성능은 '+number(active.update)+'회 평가 기준입니다.':'평가 대기 중입니다.'}</p>}
   <details><summary>모델 파일과 시작점 확인</summary>
    {bySeed.map(r=><div key={r.seed} className="rx-proof"><b>시드 {r.seed}</b><span>C0 학습 파일 <code>{r.checkpoint.slice(0,12)}</code></span><span>C0 실행 모델 <code>{r.actor.slice(0,12)}</code></span></div>)}
    {chosen.map(t=><div className="rx-proof" key={t.seed}><b>{group} · 시드 {t.seed}</b><span>시작 파일 <code>{t.parent.slice(0,12)}</code></span>
     {active&&<span>{number(active.update)}회 실행 모델 <code>{active.actors[group+'_'+t.seed].slice(0,12)}</code></span>}
     <span>{t.actions}개 동작 · 종료 판정 {t.termination==='grace'?'유예 적용':'기존 방식'} · 보상 {t.reward}</span>
     <span>저장된 반복 수　{t.checkpoints.map((v:number)=>number(v)).join(', ')}</span></div>)}
    <p className="rx-small">SHA-256의 앞 12자리입니다. 시작 파일은 원본과 학습 기록, 평가 모델은 실행 파일과 평가 기록의 전체 해시를 대조했습니다. 저장된 반복 수는 파일 목록 기준입니다.</p>
   </details>
  </section>
  {data.skipped>0&&<Note bad>아직 집계 중이거나 모델·시작 조건을 확인할 수 없는 평가 묶음 {data.skipped}개를 제외했습니다.</Note>}
  {!active?<Note>모델과 평가 기록의 연결이 확인되면 성능 변화가 표시됩니다.</Note>:<>
  <section className="rx-panel">
   <div className="rx-between"><h2>학습 조건에 따라 무엇이 달라졌나요?</h2>
    <span className="rx-tag">{active.update===24?'예비 평가 · ':''}{number(active.update)}회 · {number(active.update*4096)}스텝 추가</span></div>
   <div className="rx-form-row rx-branch-options">
    <label>평가 시점과 곡<select aria-label="평가 묶음" value={roundId(active)} onChange={e=>{setRound(e.target.value);select('');toggle(false)}}>
     {data.rounds.map((v:D)=><option key={roundId(v)} value={roundId(v)}>{number(v.update)}회 · {v.suite==='dev'?'개발곡':'깊이 숙이는 동작'} · 자세 {v.starts}개</option>)}
    </select></label>
    <label>동작<select value={activeClip} aria-label="동작 선택" onChange={e=>{select(e.target.value);toggle(false)}}>
     <option value="">두 곡 함께 보기</option>{clips.map(x=><option key={x} value={x}>{clipName(x)}</option>)}
    </select></label>
    <label>학습 시드<select value={seed} aria-label="학습 시드 선택" onChange={e=>{focus(+e.target.value);toggle(false)}}>
      <option value={0}>두 시드 함께 보기</option>{roots.map(r=><option key={r.seed} value={r.seed}>{r.seed}</option>)}
    </select></label>
    <label>비교 기준<select value={reference} aria-label="비교 기준 선택" onChange={e=>base(e.target.value)}>
     {variants.filter(k=>k!==group).map(k=><option key={k} value={k}>{k} · {config[k]}</option>)}
    </select></label>
   </div>
   <div className="rx-contrast"><b>{reference}</b><ArrowRight size={17}/><b>{group}</b>
    <span>{basis[group]===reference?changes[group]:reference==='C0'?'추가 학습 전후의 전체 차이':'여러 설정을 함께 비교'}</span>
    <span className="rx-muted">같은 시작 조건 {rows.length}쌍</span>
   </div>
   {warnings.length>0&&<Note bad>{warnings.join(' · ')}　{!activeClip&&!seed&&active.suite==='dev'?'개발곡 점검 기준 5%를 넘었습니다.':'선택한 범위에서 5% 넘게 증가했습니다.'}</Note>}
  </section>
  <ReportPanel metric={metric} report={{
    left:reference+' · '+config[reference],right:group+' · '+config[group],
    context:number(active.update)+'회 학습 · '+(active.suite==='dev'?'개발곡':'진단용')+' · '+(activeClip?clipName(activeClip):clips.map(clipName).join(', '))+' · 초기조건 '+active.starts+'개',
    changes:[basis[group]===reference?changes[group]:'여러 설정의 전체 차이'],
    total:rows.length,metrics:metrics.map(m=>alignedMeasure(rows,reference,group,m,bigger(m[0]))),
    method:'시행별 값에 같은 가중치를 줬습니다. 오차와 미끄러짐은 여섯 모델의 공통 구간, 완주율·통과율·유지 시간은 전체 시행 기준입니다.',
    limits:['공통 구간 '+common.length+'/'+rows.length+'쌍. 제외한 프레임은 기준 '+rows.reduce((s,t)=>s+t.results[reference].excluded,0)+'개, 비교 '+rows.reduce((s,t)=>s+t.results[group].excluded,0)+'개입니다.',
      '선택한 조건에서의 비교입니다. 독립 평가 여부를 확인하세요.',
      ...(data.skipped?['검증되지 않은 평가 묶음 '+data.skipped+'개를 제외했습니다.']:[])]
  }}/>
  <section className="rx-panel">
   <div className="rx-matrix rx-changes">
   <table><caption>지표를 누르면 시행별 변화가 보입니다. 시드 열에는 {group}에서 {reference}를 뺀 차이를 표시합니다.</caption>
    <thead><tr><th>평가 항목</th><th>{reference} 기준</th><th>{group} 비교</th><th>변화</th>
     {bySeed.length>1&&bySeed.map(s=><th key={s.seed}>시드 {s.seed}</th>)}</tr></thead>
    <tbody>{metrics.slice(0,more?metrics.length:7).map(([k,title,u])=>{
     const d=differences(rows,reference,group,k)
     return <tr key={k} className={metric===k?'rx-current':''}><th><button type="button" aria-pressed={metric===k} onClick={()=>{choose(k);toggle(false)}}>{title} <small>{u}</small></button></th>
      {d?<><td>{digits(d.left)}</td><td>{digits(d.right)}</td><td className={quality(d.change,k)}><b>{format(d.change,u)}</b></td>
      {bySeed.length>1&&bySeed.map(s=>{
       const v=differences(rows.filter(t=>t.seed===s.seed),reference,group,k)
       return <td key={s.seed} className={v?quality(v.change,k):''}>{v?format(v.change,u):'—'}</td>
      })}</>:<td colSpan={bySeed.length+3}>공통 구간 없음</td>}
     </tr>
    })}</tbody>
   </table></div>
   <button className="rx-link" onClick={()=>{if(more&&metrics.slice(7).includes(selected))choose('joint_speed_rad_s');show(!more)}}>{more?'주요 지표만 보기':'유지 시간과 손목·발목·골반 속도 보기'}</button>
   <p className="rx-small">오차와 미끄러짐은 작을수록, 완주율·통과율·유지 시간은 클수록 좋습니다. 비율의 변화는 %p입니다.</p>
   <details><summary>비교 구간과 분모 확인</summary>
    <p>시드·곡·초기 자세와 시작 상태가 같은 여섯 모델 중 가장 먼저 끝난 시점까지 잘라 각 시행의 오차를 구하고 시행별 값에 같은 가중치를 줬습니다. 완주·통과·유지 시간은 전체 시도를 사용합니다.</p>
    <p>공통 구간이 있는 {common.length}/{rows.length}쌍{common.length>0?' · '+Math.min(...common)+'~'+Math.max(...common)+'프레임':''} · 잘라낸 구간은 {reference}에서 {number(rows.reduce((s,t)=>s+t.results[reference].excluded,0))}프레임, {group}에서 {number(rows.reduce((s,t)=>s+t.results[group].excluded,0))}프레임입니다.</p>
    <p>기준 모델은 {rows.filter(t=>t.results[reference].complete===100).length}회 완주, {rows.filter(t=>t.results[reference].passed===100).length}회 통과했습니다. 비교 모델은 {rows.filter(t=>t.results[group].complete===100).length}회 완주, {rows.filter(t=>t.results[group].passed===100).length}회 통과했습니다.</p>
   </details>
  </section>
  <ModelChart rows={rows} group={group} reference={reference} metric={metric} choose={k=>{choose(k);toggle(false);if(metrics.findIndex(m=>m[0]===k)>6)show(true)}}/>
  <section className="rx-panel">
   <div className="rx-between"><h2>{selected[1]} · 시행별 변화</h2>
    {detail&&<span className="rx-tag">개선 {detail.improved} · 악화 {detail.worse} · 동일 {detail.valid.length-detail.improved-detail.worse}</span>}</div>
   <p className="rx-small">왼쪽은 감소, 오른쪽은 증가입니다. 악화가 큰 순서대로 표시됩니다. 단위는 {scale(selected[2])}입니다.</p>
   {sorted.slice(0,expand?sorted.length:8).map(t=>{
     const color=quality(t.diff,metric)
     return <div className="rx-case" key={t.seed+t.clip+t.start}><b>{clipName(t.clip)} · 시드 {t.seed} · 자세 {t.start}</b>
      <span>{digits(t.results[reference][metric])} → {digits(t.results[group][metric])}</span>
      <div><i style={{background:color==='negative'?'var(--bad)':'var(--accent)',width:50*Math.abs(t.diff)/limit+'%',left:(t.diff<0?50+50*t.diff/limit:50)+'%'}}/></div>
      <strong className={color}>{color==='negative'?'악화 ':color==='positive'?'개선 ':''}{format(t.diff,selected[2])}</strong>
     </div>
   })}
   {sorted.length>8&&<button className="rx-link rx-more" onClick={()=>toggle(!expand)}>{expand?'접기':(sorted.length-8)+'건 더 보기'}</button>}
  </section>
  </>}
 </>
}
