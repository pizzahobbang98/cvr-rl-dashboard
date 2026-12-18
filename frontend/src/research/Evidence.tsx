import {useState} from 'react'
import {D,media,number,Note,label} from './ui'

const colors:D={A:'#526175',B42:'#ae5629',B43:'#ae5629',C42:'#007d71',C43:'#007d71'}
type Serie={key:string,values:number[][],name:string}
function Plot({lines,y,x,index}:{lines:Serie[],y:string,x:string,index:number}){
 const [position,setPosition]=useState(100)
 const [hidden,toggle]=useState<string[]>([])
 const active=lines.filter(s=>!hidden.includes(s.key))
 if(!lines.length)return <Note>이 조건의 시계열 기록이 없습니다.</Note>
 const visible=active.length?active:lines
 const series=visible.flatMap(s=>s.values)
 const limit=Math.max(...series.map(v=>v[0]))
 const high=Math.max(...series.map(v=>v[index]),1)
 const step=Math.pow(10,Math.floor(Math.log10(high/4)))
 const top=4*step*Math.ceil(high/4/step)
 const X=(v:number)=>64+v/limit*808
 const Y=(v:number)=>242-v/top*214
 const cursor=limit*position/100
 const nearest=(v:number[][])=>v.reduce((a,b)=>Math.abs(a[0]-cursor)<Math.abs(b[0]-cursor)?a:b)
 return <div className="rx-plot">
  <div className="rx-between"><b>{y}</b><span className="rx-muted">{x}</span></div>
  <svg viewBox="0 0 910 288" role="img" aria-label={x+'에 따른 '+y}
    onPointerMove={e=>{if(e.pointerType!=='mouse')return;const r=e.currentTarget.getBoundingClientRect();setPosition(Math.max(0,Math.min(100,((e.clientX-r.left)/r.width*910-64)/8.08)))}}>
   {[0,1,2,3,4].map(n=><g key={n}><line x1="64" y1={Y(n*top/4)} x2="872" y2={Y(n*top/4)} stroke="#dce4eb" strokeDasharray={n?'4 4':''}/>
    <text x="52" y={Y(n*top/4)+5} textAnchor="end">{number(n*top/4,1)}</text>
    <text x={X(limit*n/4)} y="271" textAnchor="middle">{number(limit*n/4,1)}</text></g>)}
   {visible.map(s=><polyline key={s.key} points={s.values.map(v=>X(v[0])+','+Y(v[index])).join(' ')}
    fill="none" stroke={colors[s.key]} strokeWidth="2.7" strokeLinejoin="round" strokeDasharray={s.key.endsWith('43')?'6 5':''}/>)}
   <line x1={X(cursor)} y1={22} x2={X(cursor)} y2={242} stroke="#7c8a98" strokeDasharray="3 4"/>
   {visible.map(s=>{const v=nearest(s.values);return cursor>s.values[s.values.length-1][0]?null:
      <circle key={s.key} cx={X(v[0])} cy={Y(v[index])} r={5} fill={colors[s.key]} stroke="#fff" strokeWidth={2}/>})}
  </svg>
  <div className="rx-line-key">
   {lines.map(s=><button key={s.key} aria-pressed={visible.includes(s)} title="곡선 표시 또는 숨기기"
     onClick={()=>{const n=hidden.includes(s.key)?hidden.filter(t=>t!==s.key):[...hidden,s.key];toggle(n.length===lines.length?[]:n)}}>
     <i style={{borderColor:colors[s.key],borderTopStyle:s.key.endsWith('43')?'dashed':'solid'}}/>
     {s.name} <b>{cursor>s.values[s.values.length-1][0]?'기록 끝':number(nearest(s.values)[index],1)}</b></button>)}
  </div>
  <label className="rx-slider"><input type="range" min="0" max="100" step=".1" value={position} aria-label={x} onChange={e=>setPosition(+e.target.value)}/><span>{number(cursor)} {x.includes('백만')?'백만 스텝':'초'}</span></label>
 </div>
}
export function Training({asset}:{asset:D}){
 const [split,select]=useState('dev'),[metric,choose]=useState('path')
 const settings=asset.settings
 const lines:Serie[]=Object.entries(asset.curves).map(([key,arr])=>({key,name:key[0]+' · 시드 '+key.slice(1),
    values:(arr as number[][]).map(v=>[v[0]/1e6,...v.slice(1)])}))
 return <>
  <section className="rx-panel"><div className="rx-between"><h2>학습하면서 오차가 줄었나요?</h2><span className="rx-tag">저장된 학습 기록</span></div>
   <p className="rx-small">B는 골반 위치·속도 오차를 가리고 C는 입력으로 사용했어요. 같은 색의 실선은 시드 42, 점선은 시드 43입니다.</p>
   <div className="rx-between rx-tools">
    <div className="rx-switch">{[['dev','개발곡 2개'],['train','학습 동작 6개']].map(([k,t])=><button key={k} onClick={()=>select(k)} aria-pressed={split===k}>{t}</button>)}</div>
    <select aria-label="학습 지표" value={metric} onChange={e=>choose(e.target.value)}><option value="path">골반 경로 오차</option><option value="joint">관절 오차</option></select>
   </div>
   <Plot lines={lines} y={metric==='path'?'골반 경로 오차 (cm)':'관절 오차 (°)'} x="누적 학습 스텝 (백만)" index={(split==='train'?1:3)+(metric==='joint'?1:0)}/>
   <p className="rx-small">학습 중 동작마다 4가지 시작 조건으로 점검한 기록입니다. 마지막 모델의 17가지 시작 조건 평가와 구분합니다. 점검 시점의 원본 값을 연결했습니다.</p>
  </section>
  <section className="rx-panel"><h2>정책이 하는 일</h2>
   <div className="rx-flow">{['목표 동작','SONIC 기본 명령','보정 정책 B 또는 C','관절 명령','R1 로봇'].map(x=><span key={x}>{x}</span>)}</div>
   <p>SONIC이 만든 관절 명령에 보정 정책이 관절별 수정량을 더합니다. A는 SONIC만 사용합니다.</p>
   <details><summary>모델에 적용한 학습 설정 보기</summary><dl className="rx-settings">{[['병렬 환경',settings.envs+'개'],['환경별 수집 길이',settings.horizon+'스텝'],['한 번에 수집한 전이',number(settings.envs*settings.horizon)+'개'],['제어 주파수',settings.hz+' Hz'],['학습률',settings.learning_rate],['관절 자세 보상 가중치',settings.reward_weights.pose],['골반 위치 보상 가중치',settings.reward_weights.path]].map(([k,v])=><div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
   <p className="rx-small">장기 학습 폴더에 보관된 설정 기준입니다. 학습 당시 코드 전체의 일치 여부는 확인되지 않았습니다.</p></details>
  </section>
 </>
}
export function Motion({asset,initial,clip}:{asset:D,initial:string,clip:string}){
 const [movie,set]=useState(initial),[c,choose]=useState(clip||'anti')
 const r1=!!asset.traces
 const info:D={
  anti:['ANTIFRAGILE · 원래 시작 자세','왼쪽부터 SONIC 단독, B, C입니다. 8초에서 멈추고 각 로봇과 초록색 목표 사이의 거리를 비교하세요. B와 C는 학습 시드 42입니다.'],
  rack:['전진 속도 보정 전후','평가 시드 101 · 46번 레인. 위는 기존 방식, 아래는 보정 적용입니다. 위치 로그로 재구성한 8배속 영상이며 다리 동작은 예시입니다.'],
  shift:['기존에 성공했던 배송을 놓친 장면','평가 시드 107 · 11번 레인. 실행 28.46~33.46초의 위치 기록을 1배속으로 재구성했습니다.']}
 const item=info[movie]||info[asset.movies[0]]
 const points=asset.points||[]
 const trace:Serie[]=r1?['A','B42','B43','C42','C43'].map(k=>({key:k,name:k==='A'?'A · SONIC':k[0]+' · 시드 '+k.slice(1),values:asset.traces[k+'-'+c]})).filter(s=>s.values?.length):[]
 return <>
  <section className="rx-panel">
    {!r1&&<div className="rx-switch"><button aria-pressed={movie==='rack'} onClick={()=>set('rack')}>배송 경로 비교</button>
     <button aria-pressed={movie==='shift'} onClick={()=>set('shift')}>실패 장면 분석</button></div>}
    <h2>{item[0]}</h2><p>{item[1]}</p>
    <video key={movie} controls playsInline preload="none" poster={media(movie+(r1?'.jpg':'.png'))} src={media(movie+'.mp4')} aria-label={item[0]}/>
    {movie==='shift'&&points.length>1&&<><h3>상자의 각도는 줄었지만 중심이 더 벗어졌어요.</h3><div className="rx-stats">
     {['중심 이탈','회전각','예상 통과 여유'].map((k,i)=><div key={k}><span>{k}</span><strong>{number(points[0][i+1])} → {number(points[points.length-1][i+1])} {i===1?'°':'mm'}</strong></div>)}</div>
     <p className="rx-small">통과 여유가 음수면 상자 외곽이 통로 폭을 벗어날 것으로 예상됩니다. 한 장면에서 관찰한 변화입니다.</p></>}
  </section>
  {r1&&<section id="trace" className="rx-panel"><div className="rx-between"><h2>곡별 골반 오차</h2><select aria-label="곡별 골반 오차" value={c} onChange={e=>choose(e.target.value)}>{['anti','bad','super-shy','whiplash','super'].map(k=><option key={k} value={k}>{label(k)}</option>)}</select></div>
   <p>각 곡에서 원래 자세로 시작한 한 번의 실행입니다. 영상은 ANTIFRAGILE로 고정되고, 아래 그래프만 선택한 곡으로 바뀝니다.</p>
   <Plot key={c} lines={trace} y="순간 골반 위치 오차 (cm)" x="경과 시간 (초)" index={1}/>
   <p className="rx-small">곡선이 먼저 끊기면 해당 시점에 실행이 끝났습니다. 준비 동작 1초를 제외한 50 Hz 기록입니다. 원본 시계열로 계산한 경로 오차를 평가표와 대조했습니다.</p>
  </section>}
 </>
}
