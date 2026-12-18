import {useEffect,useMemo,useRef,useState} from 'react'
import {CirclePlay,Pause,Play} from 'lucide-react'
import {useApi} from '../workspace'
import {D,label,qualified,Note,number,offline,Popup} from './ui'

type Props={p:D,a:D,b:D,c:string,v:D,asset:D,go:(s:string)=>void}
type Signal={name:string,unit:string,values:number[]}
type Track={start_time:number,end:number,fps:number,times:number[],signals:Signal[],path:string,title:string}

// The cursor samples the last measurement at or before the displayed source time.
function indexAt(times:number[],t:number){
 let lo=0,hi=times.length
 while(lo<hi){
   const mid=(lo+hi)>>>1
   if(times[mid]<=t)lo=mid+1
   else hi=mid
 }
 return Math.max(0,lo-1)
}
function SignalPlot({track,t,from,to}:{track:Track,t:number,from:number,to:number}){
 const [key,choose]=useState(0)
 const m=track.signals[key]
 const graph=useMemo(()=>{
   const first=indexAt(track.times,from),last=indexAt(track.times,to)
   const values=m.values.slice(first,last+1)
   const min=Math.min(...values),max=Math.max(...values)
   const points=values.map((v,i)=>{
     const x=60+408*Math.max(0,(track.times[first+i]-from)/(to-from))
     const y=min===max?67:109-88*(v-min)/(max-min)
     return (i?'H':'M')+x.toFixed(2)+(i?'V':' ')+y.toFixed(2)
   }).join(' ')+'H468'
   return {min,max,points}
 },[m,from,to,track])
 const idx=indexAt(track.times,t)
 return <>
   <div className="rx-between"><select aria-label={track.title+' 신호'} value={key} onChange={e=>choose(+e.target.value)}>
     {track.signals.map((s,i)=><option value={i} key={i}>{s.name} ({s.unit})</option>)}</select>
    <b>{number(m.values[idx],3)} {m.unit}</b></div>
   <svg viewBox="0 0 484 155" role="img" aria-label={m.name+' 변화 · '+m.unit+' · 시간(초)'}>
    <path d="M60 12V115H468" fill="none" stroke="#9aacb5"/>
    <text x="52" y="27" textAnchor="end">{number(graph.max)}</text>
    {graph.max!==graph.min&&<text x="52" y="112" textAnchor="end">{number(graph.min)}</text>}
    <path d={graph.points} fill="none" stroke="currentColor" strokeWidth="2"/>
    <line x1={60+408*(t-from)/(to-from)} x2={60+408*(t-from)/(to-from)} y1="10" y2="115" stroke="#172933" strokeDasharray="4 3"/>
    <text x="60" y="139">{number(from)}</text><text x="264" y="139" textAnchor="middle">경과 시간 (초)</text>
    <text x="468" y="139" textAnchor="end">{number(to)}</text>
   </svg>
   <span className="rx-small">신호 시각 {number(track.times[idx],3)}초 · 영상 끝 {number(track.end,3)}초</span>
 </>
}

function Timeline({tracks}:{tracks:Track[]}){
 const from=Math.max(...tracks.map(r=>r.start_time)),to=Math.min(...tracks.map(r=>r.end))
 const [time,set]=useState(from),[playing,run]=useState(false),[error,warn]=useState('')
 const videos=useRef<HTMLVideoElement[]>([])
 function pause(){
   run(false)
   videos.current.forEach(v=>v.pause())
 }
 function seek(t:number){
   pause()
   set(t)
   videos.current.forEach((v,i)=>{v.currentTime=Math.max(0,t-tracks[i].start_time)})
 }
 function play(){
   if(time>=to-.0001)seek(from)
   run(true)
   Promise.all(videos.current.map(v=>v.play())).catch(()=>{pause();warn('영상 재생을 시작할 수 없습니다. 파일과 형식을 확인하세요.')})
 }
 useEffect(()=>{
   if(!playing)return
   let id=0
   const tick=()=>{
     const master=videos.current[0]
     if(!master)return
     const t=Math.max(from,master.currentTime+tracks[0].start_time)
     if(t>=to||videos.current.some(v=>v.ended)){seek(to);return}
     videos.current.forEach((v,i)=>{
       if(i&&Math.abs(v.currentTime+tracks[i].start_time-t)>1/tracks[i].fps)v.currentTime=t-tracks[i].start_time
     })
     set(t);id=requestAnimationFrame(tick)
   }
   id=requestAnimationFrame(tick)
   return ()=>cancelAnimationFrame(id)
 },[playing,tracks])
 return <div className="rx-timeline">
  <div className="rx-replay-cols">{tracks.map((r,i)=><div key={r.path}>
   <h3>{r.title}</h3>
   <video ref={v=>{if(v)videos.current[i]=v}} preload="auto" playsInline muted src={r.path+'/video'}
     onLoadedMetadata={e=>{e.currentTarget.currentTime=time-r.start_time}}
     onError={()=>{pause();warn('영상 파일이 없거나 변경되었습니다. 원본을 확인하세요.')}}/>
   <SignalPlot track={r} t={time} from={from} to={to}/>
  </div>)}</div>
  <Note bad>{error}</Note>
  <div className="rx-controls">
   <button className="rx-btn" disabled={!!error} onClick={playing?pause:play}>{playing?<Pause size={16}/>:<Play size={16}/>}{playing?'일시 정지':'재생'}</button>
   <input aria-label="시행 경과 시간" type="range" min={from} max={to} value={time} step="any" onChange={e=>seek(+e.target.value)}/>
   <b>{number(time,3)}초</b>
  </div>
  <div className="rx-between rx-small"><span>{tracks.length>1?'공통 구간':'영상 구간'} {number(from,3)}~{number(to,3)}초 · 1배속</span>
   {to-from>3&&<button className="rx-link" onClick={()=>seek(to-3)}>끝나기 3초 전</button>}</div>
 </div>
}

function Viewer({p,a,b,c,v}:Props){
 const path=(id:string)=>id?'/research/'+encodeURIComponent(p.id)+'/replay/'+id:null
 const [x,y]=v.replays.map(path)
 const l=useApi(x),r=useApi(y)
 const tracks=useMemo(()=>[l.data&&{...l.data,path:x,title:'기준 · '+qualified(a)},r.data&&{...r.data,path:y,title:'비교 · '+qualified(b)}].filter(Boolean) as Track[],[l.data,r.data,x,y,a,b])
 const common=tracks.length===2&&Math.max(...tracks.map(t=>t.start_time))<Math.min(...tracks.map(t=>t.end))
 return <>
  <p>{label(c)} · {v.seed==null?'학습 시드 미기록':'학습 시드 '+v.seed} · 초기조건 {v.case}</p>
  <Note bad>{l.error||r.error}</Note>
  {l.loading||r.loading?<p>영상과 신호를 확인하는 중…</p>:common&&v.verified?<Timeline tracks={tracks}/>:<>
    <Note>{tracks.length<2?'연결된 영상만 표시합니다.':!v.verified?'초기 상태를 확인할 수 없어 따로 표시합니다.':'영상의 공통 시간이 없어 따로 표시합니다.'}</Note>
    {tracks.map(t=><Timeline key={t.path} tracks={[t]}/>)}
  </>}
 </>
}

export function ReplayLink(props:Props){
 const [open,show]=useState(false)
 const {p,v,c,a,b,asset,go}=props
 if(!offline&&v.replays?.some(Boolean))return <>
  <button className="rx-link" onClick={()=>show(true)}><CirclePlay size={16}/>영상과 신호</button>
  {open&&<Popup title="시행별 영상과 신호" close={()=>show(false)}><Viewer {...props}/></Popup>}
 </>
 const archive=asset.dev?.[a.id]&&asset.dev?.[b.id]
 if(archive&&p.id==='mapush'&&v.case===107011&&asset.movies?.includes('shift'))
  return <button className="rx-link" onClick={()=>go('shift')}>실패 영상 보기</button>
 if(archive&&p.adapter==='r1'&&v.case===0&&c==='anti'&&v.seed===42&&asset.movies?.includes('anti'))
  return <button className="rx-link" onClick={()=>go('media')}>기존 비교 영상</button>
 return <span className="rx-small">{offline&&v.replays?.some(Boolean)?'로컬 앱에서 재생':'연결 영상 없음'}</span>
}
