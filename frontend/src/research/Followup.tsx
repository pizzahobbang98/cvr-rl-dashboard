import {useState,useEffect} from 'react'
import {D,post,offline,Note,number,label,qualified} from './ui'
import {finished,parseTarget,ranges} from './workflow'

export function Baseline({p,a,b,d,refresh,reset}:{p:D,a?:D,b?:D,d?:D|null,refresh:()=>void,reset:()=>void}){
  const [busy,setBusy]=useState(false),[error,warn]=useState('')
  const completed=p.experiments.filter(finished)
  const pinned=completed.find((e:D)=>e.id===p.pinned_baseline)
  if(offline||!completed.length)return null
  async function pin(id:string){
    setBusy(true);warn('')
    try{
      await post('/research/'+encodeURIComponent(p.id)+'/baseline',{experiment:id||null,revision:p.revision})
      reset();refresh()
    }catch(e:any){warn(e.message);refresh()}finally{setBusy(false)}
  }
  const selected=pinned&&pinned.id===a?.id
  const known=d?.rows[0]?.verified_only
  return <div className="rx-baseline">
    <div className="rx-row">
      <label>기준 모델 고정 <select disabled={busy} value={pinned?.id||''} onChange={e=>pin(e.target.value)}>
        <option value="">고정 안 함</option>
        {completed.map((e:D)=><option key={e.id} value={e.id}>{qualified(e)} · {e.id.slice(0,7)}</option>)}
      </select></label>
      {pinned&&<button type="button" className="rx-link" onClick={reset}>최신 실험과 비교</button>}
    </div>
    {pinned&&<div className="rx-small">
      {selected&&b?<>{qualified(pinned)} → {qualified(b)}
        {d&&<> · {d.n}쌍 중 초기 상태 확인 {d.verified}쌍 · 학습 시드 {d.rows[0].by_seed.filter((s:D)=>s.seed!=null).length||'미기록'} · 제외 {d.excluded.join(' / ')}회 (기준 / 비교)</>}
        {d&&d.verified<d.n&&<div>전체 비교는 초기 상태 미확인 쌍을 포함합니다. {known?.n?
          '확인된 쌍만 계산한 '+d.rows[0].name+' '+number(known.left)+' → '+number(known.right)+' '+d.rows[0].unit+' ('+known.n+'쌍)':'확인된 쌍으로 집계할 수 없습니다.'}</div>}
        {d&&['code','runner_revision','base_config','profile'].some(k=>d.diff[k])&&<div className="rx-caution">코드 또는 실행 설정이 다릅니다. 실험 비교에서 변경 내용을 확인하세요.</div>}
      </>:selected?'같은 평가 기준과 공통 조건을 갖춘 완료 실험이 없습니다.':'지금은 직접 선택한 실험을 비교하고 있습니다.'}
    </div>}
    <Note bad>{error}</Note>
  </div>
}

export function MissingCases({p,open}:{p:D,open:(draft:D)=>void}){
  const choices:D[]=p.experiments.filter((e:D)=>e.jobs.some((j:D)=>j.state==='done'))
  const baseline=choices.find(e=>e.id===p.pinned_baseline)
  const [id,set]=useState(()=>new URLSearchParams(location.search).get('experiment')||'')
  const source=choices.find(e=>e.id===id)||choices.find(e=>e.jobs.some((j:D)=>j.checkpoint))||choices[0]
  const [text,edit]=useState(''),[enabled,toggle]=useState(false)
  const [report,show]=useState<D|null>(null),[error,warn]=useState('')
  const initial=source?.eval_seeds||[]
  const goal=[...new Set<number>([...initial,...(baseline?.protocol===source?.protocol?baseline?.eval_seeds||[]:[])])].sort((a,b)=>a-b)
  const input=text||ranges(goal)
  const path='/research/'+encodeURIComponent(p.id)+'/coverage'
  const key=[p.revision,source?.id,input].join(':')
  useEffect(()=>{
    show(null);warn('')
    if(!enabled||!source)return
    const target=parseTarget(input)
    if(!target){warn('평가 번호를 중복 없이 입력하세요. 예) 0-16 또는 0, 2, 5');return}
    let active=true
    const timer=setTimeout(()=>post(path,{experiment:source.id,target})
      .then(data=>{if(active)show({...data,key})}).catch(e=>{if(active)warn(e.message)}),180)
    return ()=>{active=false;clearTimeout(timer)}
  },[enabled,key,path])
  if(!source||offline)return null
  return <details className="rx-panel rx-gaps" onToggle={e=>toggle(e.currentTarget.open)}>
    <summary>빠진 평가 조건 확인</summary>
    <div className="rx-row">
      <label>확인할 실험<select value={source.id} onChange={e=>{set(e.target.value);edit('')}}>
        {choices.map(e=><option key={e.id} value={e.id}>{qualified(e)} · {e.id.slice(0,7)}</option>)}
      </select></label>
      <label>목표 평가 번호<input placeholder={ranges(goal)} value={text||''} onChange={e=>edit(e.target.value)}/></label>
      <button type="button" className="rx-btn" onClick={()=>edit('')}>기본 범위로 되돌리기</button>
    </div>
    <Note bad>{error}</Note>
    {report?.key===key&&<>
      <p className="rx-small">목표 {ranges(report.target)} · 조건마다 {report.target.length}회. 추가 결과는 같은 체크포인트의 별도 실험입니다. 원래 평균에는 합치지 않습니다.</p>
      {report.rows.map((r:D)=><article key={r.trial}>
        <div className="rx-between"><b>{r.seed==null?'학습 시드 미기록':'학습 시드 '+r.seed}</b>
          {r.schedule.length>0?<button type="button" className="rx-btn" onClick={()=>open({source,mode:'evaluate',
            draft:{name:'추가 평가 · 시드 '+r.seed,question:source.question,seeds:[r.seed],tests:r.schedule,repeated:r.repeated,
              origin:{trial:r.trial,checkpoint:r.checkpoint,target:report.target}}})}>추가 평가 계획 · {ranges(r.schedule)}</button>:
          <span className="rx-small">{r.reason}</span>}
        </div>
        <div className="rx-gap-table"><table><thead><tr>{['조건','원래 기록','추가 완료','대기·실행 중','누락'].map(n=><th key={n}>{n}</th>)}</tr></thead>
          <tbody>{r.conditions.map((s:D)=><tr key={s.condition}><th>{label(s.condition)}</th>
            {[s.recorded,s.extra,s.pending,s.missing].map((ids,i)=><td key={i}>{ranges(ids)}</td>)}</tr>)}</tbody>
        </table></div>
        {!!r.repeated&&!!r.schedule.length&&<p className="rx-caution">{report.prefix?'R1은 0번부터 연속으로 평가합니다. ':''}모든 조건에 같은 번호를 적용하므로 {r.repeated}회는 다시 평가합니다.</p>}
      </article>)}
    </>}
  </details>
}
