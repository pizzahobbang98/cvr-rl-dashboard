import {lazy,Suspense,useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {createPortal} from 'react-dom';
import {Maximize2,Video} from 'lucide-react';
import {api,Dict,fmt} from '../api';
import {useViewState} from '../viewState';
import {qs,useApi} from '../workspace';
import Timeline,{TimelineProps} from '../components/Timeline';
import {Button,Dialog,Empty,ErrorMessage,JsonBlock,Loading,Notice,Section,Select} from '../components/ui';
import type {ReactNode,RefObject} from 'react';
import {clipRange,PlotView,ViewRange} from '../analysis';
import {mediaSources} from '../mediaSources';
const SensorViewer=lazy(()=>import('../SensorViewer'));

type Props={seekRevision:number,onVideoStep:(step:number)=>void,expanded:boolean,onExpanded:(v:boolean)=>void,navigation:ReactNode,run:Dict,env:string,episode:string,step:number,time:number|null,onStep:(step:number)=>void,jointName:string,onJoint:(name:string)=>void,timeline:TimelineProps,points:any[][],plotView?:PlotView,onClipRange?:(range:ViewRange|undefined)=>void,analysisMount?:HTMLDivElement,analysisHome?:RefObject<HTMLDivElement|null>};
export default function Replay({seekRevision,onVideoStep,run,env,episode,step,time,onStep,jointName,onJoint,timeline,points,plotView,onClipRange,analysisMount,analysisHome,expanded,onExpanded:setExpanded,navigation}:Props){
 const info=useApi(`/runs/${run.id}/robot?${qs({env,episode})}`);const robot=info.data;
 const media=useApi<Dict[]>(`/runs/${run.id}/media?${qs({env,episode})}`);
 const [graphsWide,setGraphsWide]=useState(false);const expandedAnalysis=useRef<HTMLDivElement>(null);
 const [source,setSource]=useViewState<string>(run.policy_id,'mediaSource',mediaSources.includes(run.metadata?.simulator)?run.metadata.simulator:'MuJoCo');const [render,setRender]=useState(false);const [attach,setAttach]=useState(false);
 const [sceneView,setSceneView]=useViewState<string>(run.policy_id,'recordedSceneView','robot'),[sceneFollow,setSceneFollow]=useViewState<boolean>(run.policy_id,'recordedSceneFollow',true);
 const inlineHost=useRef<HTMLDivElement>(null),expandedHost=useRef<HTMLDivElement>(null);const viewerMount=useMemo(()=>{const node=document.createElement('div');node.className='persistent-viewer-mount';return node;},[]);
 const joints:Dict[]=robot?.parts||robot?.joints||[];const joint=joints.find(j=>j.name===jointName);
 useLayoutEffect(()=>{const host=expanded?expandedHost.current:inlineHost.current;if(host)host.appendChild(viewerMount);},[expanded,robot?.available,viewerMount]);
 useEffect(()=>()=>viewerMount.remove(),[viewerMount]);
 useLayoutEffect(()=>{if(!analysisMount)return;const target=expanded?expandedAnalysis.current:analysisHome?.current;target?.appendChild(analysisMount);return ()=>{analysisHome?.current?.appendChild(analysisMount);};},[expanded,analysisMount,analysisHome]);
 const timeToStep=(value:number)=>{if(points.length)onStep(points.reduce((best,row)=>Math.abs(row[1]-value)<Math.abs(best[1]-value)?row:best,points[0])[0]);};
 const videoTimeToStep=(value:number)=>{if(points.length)onVideoStep(points.reduce((best,row)=>Math.abs(row[1]-value)<Math.abs(best[1]-value)?row:best,points[0])[0]);};
 const openedSource=useRef('');useEffect(()=>{const clip=media.data?.find(m=>m.source===source);if(clip&&points.length&&openedSource.current!==run.id+'|'+source){openedSource.current=run.id+'|'+source;const range=clipRange(clip);if(time==null||!range||time<range[0]-.011||time>range[1]+.011)timeToStep(clip.start_time);}},[media.data,points.length,source,time]);
 const jointSelector=<Select label="확인할 부위" value={jointName} onChange={e=>onJoint(e.target.value)}><option value="">몸통·관절을 클릭하거나 목록에서 선택</option>{jointName&&!joint&&<option value={jointName}>{jointName} · {info.loading?'부위 확인 중':'이 실행에 없음'}</option>}{joints.map(j=><option value={j.name} key={j.name}>{j.label}</option>)}</Select>;
 const portal=robot?.available?createPortal(<Suspense fallback={<Loading/>}><SensorViewer run={run} env={env} episode={episode} step={step} onStep={onStep} robot onJoint={onJoint} selectedJoint={joint?jointName:''} scene={robot.scene} mode={sceneView} onMode={setSceneView} follow={sceneFollow} onFollow={()=>setSceneFollow(v=>!v)}/></Suspense>,viewerMount):null;
 return <>
 <section className="replay-section section" hidden={expanded}><div className="replay-section-heading"><div><h2>자세와 영상</h2><p>같은 실행 · 같은 시각의 기록</p></div><div className="replay-source-controls"><Select label="영상 출처" value={source} onChange={e=>setSource(e.target.value)}>{mediaSources.map(name=><option key={name} value={name}>{name}{!(media.data||[]).some(m=>m.source===name)?' · 미수집':''}</option>)}</Select><Button kind="quiet" onClick={()=>setAttach(true)}><Video size={15}/>영상 연결</Button></div></div>
 <div className="replay-grid"><div className="robot-card"><header className="pane-heading"><strong>3D 기록 <span>Rerun</span></strong><Button kind="quiet" disabled={!robot?.available} onClick={()=>setExpanded(true)}><Maximize2 size={15}/>확대해서 분석</Button></header>{robot?.available?<div ref={inlineHost} className="inline-viewer-host"/>:info.loading?<Loading/>:<Empty title="로봇 모델이 연결되지 않았습니다">자세와 관절 매핑이 있는 실행을 선택하세요.</Empty>}</div><MediaSlot key={source+run.id+env+episode} seekRevision={seekRevision} policyId={run.policy_id} source={source} runId={run.id} entries={(media.data||[]).filter(m=>m.source===source)} time={time} onTime={videoTimeToStep} onAttach={()=>setAttach(true)} active={!expanded} playing={timeline.playing} onClipRange={onClipRange}/></div>
 {!expanded&&<Timeline {...timeline}/>}<div className="joint-toolbar">{robot?.available&&jointSelector}{joint?<span className="selected-joint-note"><i/>선택 부위 강조 · 연결된 신호 확인</span>:<span className="muted">몸통이나 관절을 선택하면 관련 신호를 표시합니다.</span>}{run.replay&&<Button kind="quiet" onClick={()=>setRender(true)}>구간 영상 만들기</Button>}</div><ErrorMessage error={info.error||media.error}/><details className="source-disclosure"><summary>자료의 범위 · 수집 상태</summary><p>{robot?.quality_note}</p><p>{run.metadata?.missing?.length?'미수집: '+run.metadata.missing.join(' · '):'실행에 연결된 자료만 표시합니다.'}</p></details>
 </section>
 {portal}
 {expanded&&<Dialog title="3D 확대 분석" onClose={()=>setExpanded(false)} className="simulation-dialog"><div className="simulation-topline">{navigation}<div className="simulation-analysis-controls"><Button aria-pressed={graphsWide} onClick={()=>setGraphsWide(v=>!v)}>{graphsWide?'장면 넓게':'그래프 넓게'}</Button>{jointSelector}</div></div><div className={`simulation-layout with-analysis ${graphsWide?'graphs-wide':''}`}><div className="simulation-scene"><div ref={expandedHost} className="expanded-viewer-host"/>{info.loading&&!robot&&<Loading/>}{!robot?.available&&!info.loading&&<div className="scene-empty"><Empty title="이 실행에는 3D 자세가 없습니다">페이지 선택 또는 실행을 바꿔주세요.</Empty></div>}{!joint&&<div className="scene-hint">부위를 클릭하며 옆의 여러 신호를 함께 확인하세요.</div>}</div><aside className="simulation-analysis" aria-label="확대 화면의 공통 신호 분석"><div className="simulation-analysis-heading"><strong>{joint?joint.label+' · 연결된 분석':'현재 분석'}</strong><span>기본 화면과 같은 신호·구간·기준점</span></div><div ref={expandedAnalysis} className="expanded-analysis-host"/></aside></div><Timeline {...timeline}/><div className="simulation-footer"><span>드래그로 회전 · 우클릭 드래그로 이동 · 휠로 확대</span><span>장면과 여러 그래프를 같은 시간으로 확인합니다.</span></div></Dialog>}

 {render&&<RenderDialog run={run} env={env} episode={episode} step={step} minStep={timeline.min} maxStep={timeline.max} jointName={jointName} onClose={()=>setRender(false)} onDone={media.reload}/>}
 {attach&&<AttachDialog source={source} runId={run.id} env={env} episode={episode} onClose={()=>setAttach(false)} onDone={()=>{media.reload();setAttach(false);}}/>}
 </>;
}
function MediaSlot({seekRevision,policyId,source,runId,entries,time,onTime,onAttach,active,playing,onClipRange}:{policyId:string,seekRevision:number,source:string,runId:string,entries:Dict[],time:number|null,onTime:(value:number)=>void,onAttach:()=>void,active:boolean,playing:boolean,onClipRange?:(range:ViewRange|undefined)=>void}){
 const [clips,setClips]=useViewState<Dict>(policyId,'mediaClips',{});const clipKey=runId+'|'+source,id=clips[clipKey]||'',setId=(id:string)=>setClips(old=>({...old,[clipKey]:id}));const entry=entries.find(m=>m.id===id)||entries[0];const video=useRef<HTMLVideoElement>(null);const currentTime=useRef(time);currentTime.current=time;const appliedRevision=useRef(seekRevision);const programmaticSeek=useRef<number|null>(null),silentPause=useRef(false);
 const pauseSilently=()=>{const v=video.current;if(v&&!v.paused){silentPause.current=true;v.pause();}};
 const clipCallback=useRef(onClipRange);clipCallback.current=onClipRange;
 useEffect(()=>clipCallback.current?.(clipRange(entry)),[entry?.id]);
 const rate=entry?.playback_rate||1;const frameTimes:number[]=entry?.frame_times||[];
 const sourceAt=(u:number)=>frameTimes.length?frameTimes[Math.max(0,Math.min(frameTimes.length-1,Math.round(u*entry.fps)))]:entry.start_time+u*rate;
 const videoAt=(t:number)=>frameTimes.length?frameTimes.reduce((best,value,index)=>Math.abs(value-t)<Math.abs(frameTimes[best]-t)?index:best,0)/entry.fps:(t-entry.start_time)/rate;
 const sourceEnd=entry?(frameTimes.at(-1)??entry.start_time+Math.max(0,entry.duration-1/entry.fps)*rate):0;
 const inside=entry&&time!=null&&time>=entry.start_time-.011&&time<=sourceEnd+.011;
 const seek=()=>{const external=appliedRevision.current!==seekRevision;appliedRevision.current=seekRevision;const element=video.current;if(!element||!entry||currentTime.current==null||!active)return;if(currentTime.current<entry.start_time-.011||currentTime.current>sourceEnd+.011){pauseSilently();return;}if(!element.paused){const fromVideo=!playing&&!external;if(fromVideo)return;pauseSilently();}const target=videoAt(currentTime.current);if(Math.abs(element.currentTime-target)>.025){programmaticSeek.current=target;element.currentTime=Math.max(0,Math.min(target,Math.max(0,entry.duration-1/entry.fps)));}};
 useEffect(seek,[time,entry?.id,active,playing,seekRevision]);useEffect(()=>{if(!active)pauseSilently();},[active]);
 const syncNative=()=>{const v=video.current;if(!v||!active||playing||programmaticSeek.current!=null||v.seeking)return;const t=v.ended?sourceEnd:sourceAt(v.currentTime);onTime(t);};
 const nativeCallback=useRef(syncNative);nativeCallback.current=syncNative;
 useEffect(()=>{const v=video.current;if(!v||!active||playing)return;let ticket=0,cancelled=false;const next=()=>{if(cancelled)return;if(!v.paused)nativeCallback.current();ticket=v.requestVideoFrameCallback(next);};if(v.requestVideoFrameCallback)ticket=v.requestVideoFrameCallback(next);return ()=>{cancelled=true;if(ticket)v.cancelVideoFrameCallback(ticket);};},[active,playing,entry?.id]);
 return <div className="media-card"><header className="pane-heading"><strong>{source}<span>{entry?'저장된 영상':'미수집'}</span></strong>{entries.length>1&&<select aria-label={`${source} 영상 선택`} value={entry?.id} onChange={e=>{setId(e.target.value);const clip=entries.find(m=>m.id===e.target.value),range=clipRange(clip);if(clip&&(time==null||!range||time<range[0]-.011||time>range[1]+.011))onTime(clip.start_time);}}>{entries.map(m=><option value={m.id} key={m.id}>{m.label}</option>)}</select>}{entry&&<a className="pane-download" href={`/api/runs/${runId}/media/${entry.id}`} download>저장</a>}</header>{entry?<div className="video-frame"><video ref={video} key={entry.id} src={`/api/runs/${runId}/media/${entry.id}`} controls preload="metadata" playsInline onLoadedMetadata={seek} onEnded={()=>{if(active){programmaticSeek.current=null;onTime(sourceEnd);}}} onPause={()=>{if(silentPause.current){silentPause.current=false;return;}syncNative();}} onSeeked={()=>{if(programmaticSeek.current!=null){programmaticSeek.current=null;return;}syncNative();}} onTimeUpdate={()=>{if(video.current&&!video.current.paused)syncNative();}}/>{!inside&&<div className="video-unavailable"><span>이 시점은 클립 범위 밖입니다.</span><Button onClick={()=>onTime(entry.start_time)}>클립 시작으로</Button></div>}<span className="clip-range">{fmt(entry.start_time,2)}–{fmt(sourceEnd,2)} s</span></div>:<div className="media-empty video-frame"><Video size={28}/><span>이 실행에 연결된 {source} 영상이 없습니다.</span><Button onClick={onAttach}>영상 파일 연결</Button></div>}</div>;
}
function RenderDialog({run,env,episode,step,minStep,maxStep,jointName,onClose,onDone}:{run:Dict,env:string,episode:string,step:number,minStep:number,maxStep:number,jointName:string,onClose:()=>void,onDone:()=>void}){
 const [device,selectDevice]=useState<'cpu'|'auto'>('cpu');
 const [start,setStart]=useState(Math.max(minStep,step-25));const [end,setEnd]=useState(Math.min(maxStep,step+100));const [highlight,setHighlight]=useState(!!jointName);const [job,setJob]=useState<Dict|null>(null);const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 useEffect(()=>{if(!job||['complete','failed'].includes(job.status))return;const timer=setInterval(async()=>{try{const next=await api(`/jobs/${job.id}`);setJob(next);if(next.status==='complete')onDone();}catch(e:any){setError(e.message);}},1000);return ()=>clearInterval(timer);},[job?.id,job?.status]);
 const submit=async()=>{setBusy(true);setError('');setJob(null);try{setJob(await api(`/runs/${run.id}/render${device==='cpu'?'/cpu':''}`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({env,episode,device,start_step:start,end_step:end,fps:25,width:960,height:540,highlight_joints:highlight&&jointName&&jointName!=='__body__'?[jointName]:[]})}));}catch(e:any){setError(e.message);}finally{setBusy(false);}};
 const pending=busy||!!job&&!['complete','failed'].includes(job.status);
 return <Dialog title="선택 구간 영상 만들기" onClose={onClose}>
  <p>MuJoCo에서 저장된 자세를 재생해 이 실행에 영상을 추가합니다.</p>
  <div className="form-stack">
   <label className="input-field">렌더링 장치
    <select value={device} disabled={pending} onChange={e=>selectDevice(e.target.value==='auto'?'auto':'cpu')}>
     <option value="cpu">CPU 전용</option><option value="auto">자동 선택 (GPU 사용 가능)</option>
    </select>
   </label>
   {device==='auto'&&<p role="alert">다른 학습과 GPU를 함께 사용할 수 있습니다.</p>}
   <label className="input-field">시작 스텝<input type="number" aria-label="영상 시작 step" value={start} min={minStep} max={maxStep-1} disabled={pending} onChange={e=>setStart(Number(e.target.value))}/></label>
   <label className="input-field">종료 스텝<input type="number" aria-label="영상 종료 step" value={end} min={start+1} max={maxStep} disabled={pending} onChange={e=>setEnd(Number(e.target.value))}/></label>
   {jointName&&jointName!=='__body__'&&<label className="check-control"><input type="checkbox" disabled={pending} checked={highlight} onChange={e=>setHighlight(e.target.checked)}/>선택 관절의 연결 부위를 주황색으로 강조</label>}
   <ErrorMessage error={error||job?.error||''}/>
   {job&&<p role="status">{job.status==='complete'?'저장 완료':job.status==='failed'?'생성 실패':`생성 중 · ${fmt((job.progress||0)*100,0)}%`}{job.renderer&&' · '+job.renderer}</p>}
   <Button kind="primary" disabled={pending||start>=end||start<minStep||end>maxStep} onClick={submit}>{job?.status==='complete'?'다시 생성':'영상 생성'}</Button>
  </div>
 </Dialog>;
}
function AttachDialog({runId,env,episode,source,onClose,onDone}:{runId:string,env:string,episode:string,source:string,onClose:()=>void,onDone:()=>void}){
 const [values,setValues]=useState({path:'',source,label:'직접 연결한 영상',start_time:0,duration:1,fps:30,playback_rate:1});const [error,setError]=useState('');const [busy,setBusy]=useState(false);
 return <Dialog title="영상 파일 연결" onClose={onClose}><form className="form-stack" onSubmit={async e=>{e.preventDefault();setBusy(true);try{await api(`/runs/${runId}/media`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({...values,env,episode})});onDone();}catch(e:any){setError(e.message);}finally{setBusy(false);}}}><Select label="영상 출처" value={values.source} onChange={e=>setValues({...values,source:e.target.value})}>{mediaSources.map(name=><option key={name}>{name}</option>)}</Select><label className="input-field">로컬 MP4 / WebM 경로<input required value={values.path} onChange={e=>setValues({...values,path:e.target.value})}/></label><div className="split-sections">{[['start_time','실행의 시작 시간 (s)'],['duration','영상 길이 (s)'],['fps','영상 fps'],['playback_rate','영상 1초당 실행 시간 (s)']].map(([key,label])=><label className="input-field" key={key}>{label}<input required type="number" step="any" value={values[key as keyof typeof values]} onChange={e=>setValues({...values,[key]:Number(e.target.value)})}/></label>)}</div><Notice>같은 정책·환경·에피소드인지 확인한 자료를 연결하세요. 여기서 입력한 시간 정렬은 사용자가 지정한 값으로 표시됩니다.</Notice><ErrorMessage error={error}/><Button type="submit" kind="primary" disabled={busy}>연결하기</Button></form></Dialog>;
}
