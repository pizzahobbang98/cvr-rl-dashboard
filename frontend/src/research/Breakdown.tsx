import {ReplayLink} from './Replay'
import {useState} from 'react'
import {D,display,label,number,niceMetric,direction,Note} from './ui'

export function category(v:D){
 if(v.complete!==100)return '조기 종료'
 const reasons=[v.path_cm>15?'골반':'',v.joint_deg>10?'관절':'',v.points_cm>10?'손발':''].filter(Boolean)
 if((v.passed===100)!==(reasons.length===0))return '판정 재확인'
 return !reasons.length?'전체 통과':reasons.join(' + ')+(reasons.length===1?'만 초과':' 초과')
}

type Trial={key:string,seed:string,group:string,condition:string,v:D}
export function Breakdown({p,a,b,d,c,go,asset}:{p:D,a:D,b:D,d:D,c:string,go:(s:string)=>void,asset:D}){
 const r1=p.adapter==='r1',map=p.id==='mapush'&&d.rows[0]?.key==='delivered'
 const [selected,set]=useState(['','']),[expanded,more]=useState(false),[key,metric]=useState(d.rows[0].key)
 const [chosen,seed]=selected
 const m=d.rows.find((s:D)=>s.key===key)||d.rows[0]
 const reference=r1&&b.jobs.every((j:D)=>j.seed==null)
 const seen=new Set<string>(),cases:Trial[]=[]
 for(const v of d.cases as D[]){
  const id=(reference?'':String(v.seed))+'-'+v.case
  if(seen.has(id))continue
  seen.add(id)
  const k=map?'평가 시드 '+Math.floor(v.case/1000):reference||v.seed==null?'시드 없음':'학습 시드 '+v.seed
  const [x,y]=[v.left[m.key],v.right[m.key]]
  const score=(y-x)*(m.goal==='min'?-1:1)
  const group=r1?category(v.right):map?x===100?(y===100?'모두 성공':'성공에서 실패'):(y===100?'새로 성공':'모두 실패'):
      m.scope==='completed'&&!v.both_done?'조기 종료':score>0?'개선':score<0?'악화':'동일'
  cases.push({key:id,seed:k,group,condition:map?v.case%1000+'번 레인':'초기조건 '+v.case,v})
 }
 const columns=Array.from(new Set(cases.map(t=>t.seed)))
 const ranked=(r1?['전체 통과','조기 종료','관절만 초과','골반만 초과','손발만 초과']:map?['새로 성공','성공에서 실패','모두 실패','모두 성공']:['개선','악화','동일'])
 const groups=[...new Set([...ranked,...cases.map(t=>t.group)])].filter(g=>cases.some(v=>v.group===g))
 const subset=(g:string,s:string)=>cases.filter(t=>(!g||t.group===g)&&(!s||s===t.seed))
 const focus=subset(chosen,seed)
 const main=r1?'전체 통과':map?'성공에서 실패':'악화'
 const cell=(g:string,s:string)=>{
   const n=subset(g,s).length
   return <td key={s}><button type="button" aria-pressed={g===chosen&&s===seed}
     aria-label={(s||'전체')+' '+(g||'모든 결과')+' '+n+'건'}
     disabled={!n} onClick={()=>{set([g,s]);more(false)}}>
     {n}{g===main&&<small> / {subset('',s).length}</small>}
   </button></td>
 }
 return <>
  <section className="rx-panel">
   <div className="rx-between"><h2>{r1?'어떤 기준에서 탈락했나요?':map?'어느 조건에서 배송 결과가 달라졌나요?':'어느 시드에서 성능이 달라졌나요?'}</h2>
   <span className="rx-tag">{label(c)} · {cases.length}{r1?'회':'쌍'}</span></div>
   <p>{r1?display(b)+'의 평가 결과입니다. 조기 종료를 먼저 분류하고, 완주한 시행은 기준을 넘은 항목별로 한 번씩 셌어요.':
    display(a)+' → '+display(b)+' · 같은 시작 조건끼리 비교했습니다.'}</p>
   {r1&&<p className="rx-small">골반 15 cm 이하 · 관절 10° 이하 · 손발 10 cm 이하{reference?' · 공통 기준 정책을 한 번씩만 셌습니다.':''}</p>}
   {!r1&&!map&&<div className="rx-row"><select aria-label="분석 지표" value={m.key} onChange={e=>{metric(e.target.value);set(['','']);more(false)}}>
    {d.rows.map((v:D)=><option key={v.key} value={v.key}>{niceMetric(v)}</option>)}</select><span className="rx-muted">{direction(m)}</span></div>}
   <div className="rx-matrix"><table>
    <caption>숫자를 누르면 아래에서 해당 기록을 확인할 수 있어요.</caption>
    <thead><tr><th scope="col">판정</th>{columns.map(k=><th scope="col" key={k}>{k}</th>)}<th scope="col">전체</th></tr></thead>
    <tbody>{[...groups,''].map(g=><tr key={g} className={g===main?'rx-important':''}>
     <th scope="row">{g||'합계'}</th>{[...columns,''].map(s=>cell(g,s))}
    </tr>)}</tbody>
   </table></div>
   <p className="rx-small">{r1?'각 항목은 관찰한 탈락 조건입니다. 오차가 커진 원인은 별도 실험으로 확인해야 합니다.':
      map?'평가 시드는 환경을 구분합니다. 학습 시드는 기록되지 않았어요.':'시행 수는 학습한 모델 수와 다릅니다.'}</p>
  </section>
  <section className="rx-panel">
    <div className="rx-between"><h2>{[chosen,seed].filter(Boolean).join(' · ')||'전체 기록'}　{focus.length}건</h2>
      {(chosen||seed)&&<button className="rx-link" onClick={()=>{set(['','']);more(false)}}>전체 보기</button>}</div>
    {r1&&focus.some(t=>t.group==='조기 종료')&&<Note>조기 종료된 시행은 끝난 시각까지만 측정했어요. 완주한 경우와 오차의 크기를 직접 비교하기 어렵습니다.</Note>}
    {focus.slice(0,expanded?focus.length:8).map(t=><div key={t.key} className="rx-trial">
      <div><b>{t.seed} · {t.condition}</b><span className="rx-small">{t.group}</span></div>
      {r1?<div className="rx-readings">{[['골반','path_cm',15,'cm'],['관절','joint_deg',10,'°'],['손발','points_cm',10,'cm'],['유지','seconds',Infinity,'초']].map(([name,key,limit,unit]:any)=>
         <span key={key}>{name} <b className={t.v.right[key]>limit?'negative':''}>{number(t.v.right[key])} {unit}{t.v.right[key]>limit?' 초과':''}</b></span>)}</div>:
       <div>{map?(t.v.left.delivered===100?'성공':'실패')+' → '+(t.v.right.delivered===100?'성공':'실패'):
        number(t.v.left[m.key])+' → '+number(t.v.right[m.key])+' '+m.unit}
        </div>}
      <ReplayLink p={p} a={a} b={b} c={c} v={reference?{...t.v,seed:null,replays:[null,t.v.replays?.[1]]}:t.v} asset={asset} go={go}/>
    </div>)}
    {focus.length>8&&<button className="rx-link rx-more" onClick={()=>more(!expanded)}>{expanded?'접기':(focus.length-8)+'건 더 보기'}</button>}
  </section>
 </>
}
