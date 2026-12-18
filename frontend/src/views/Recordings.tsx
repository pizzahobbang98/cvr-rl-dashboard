import type {ReactNode} from 'react';
import {useCallback,useEffect,useLayoutEffect,useMemo,useRef,useState} from 'react';
import {Plus} from 'lucide-react';
import {createPortal} from 'react-dom';
import katex from 'katex';
import {api,Dict,fmt} from '../api';
import {sceneLabel,sceneRun} from '../scenes';
import {qs,RecordSelection,useApi} from '../workspace';
import {useViewState} from '../viewState';
import {nearestPoint} from '../signals';
import {Button,Dialog,Downloads,Empty,ErrorMessage,Notice,Section,Select} from '../components/ui';
import Timeline,{TimelineProps} from '../components/Timeline';
import RunAnalysis from '../components/RunAnalysis';
import {axisBounds,boundedRange,nearestAxis,PlotView,rangeQuery,ViewRange} from '../analysis';
import {Facts} from '../components/Readable';
import Sensors from './Sensors';
import Replay from './Replay';
import {MarkDialog,RunComparison} from './AnalysisTools';
type Props={policy:Dict,view:'signals'|'rewards'|'sensors',selection:RecordSelection,onSelection:(value:RecordSelection)=>void,connect:()=>void,showSignals?:()=>void,expanded:boolean,onExpanded:(v:boolean)=>void,presentationJoint:string,onPresentationJoint:(name:string)=>void,presentationPages:ReactNode};
type RecordingProject = {id:string, name:string, records:{runId:string,name:string}[]};

function ProjectSelectors({projects,runs,selection,onRecord}:{
 projects:RecordingProject[],runs:Dict[],selection:RecordSelection,
 onRecord:(id:string,env:string,episode:string)=>void
}){
 const byId=new Map(runs.map(run=>[run.id,run]));
 const entries=projects.map(project=>({...project,records:project.records.filter(record=>byId.has(record.runId))}));
 const assigned=new Set(entries.flatMap(project=>project.records.map(record=>record.runId)));
 const other=runs.filter(run=>!assigned.has(run.id));
 if(other.length)entries.push({id:'unassigned',name:'기타 기록',records:other.map(run=>({runId:run.id,name:run.name}))});
 const active=entries.find(project=>project.records.some(record=>record.runId===selection.runId))||entries[0];
 function records(project:RecordingProject){
  return project.records.flatMap(record=>{
   const run=byId.get(record.runId)!;
   const episodes:Dict[]=run.episodes?.length?run.episodes:[{env:'0',episode:'0'}];
   return episodes.map(ep=>({key:JSON.stringify([run.id,String(ep.env),String(ep.episode)]),
    name:episodes.length===1?record.name:record.name+' · '+sceneLabel(run,ep.env,ep.episode)}));
  });
 }
 function choose(key:string){
  const [id,env,episode]=JSON.parse(key);onRecord(id,env,episode);
 }
 return <><Select label="프로젝트" value={active.id} onChange={e=>{
  const project=entries.find(item=>item.id===e.target.value);
  if(project?.records.length)choose(records(project)[0].key);
 }}>{entries.map(project=><option value={project.id} key={project.id} disabled={!project.records.length}>{project.name}</option>)}</Select>
 <Select label="기록" value={JSON.stringify([selection.runId,selection.env,selection.episode])} onChange={e=>choose(e.target.value)}>
 {records(active).map(record=><option key={record.key} value={record.key}>{record.name}</option>)}</Select></>;
}

export default function Recordings({policy,view,selection,onSelection,connect,showSignals,expanded,onExpanded,presentationJoint,onPresentationJoint,presentationPages}:Props){
 const analysisHome=useRef<HTMLDivElement>(null);
 const analysisMount=useMemo(()=>{const node=document.createElement('div');node.className='persistent-analysis-mount';return node;},[]);
  useEffect(()=>()=>analysisMount.remove(),[analysisMount]);
 const selectionRef=useRef(selection);selectionRef.current=selection;const selectionCallback=useRef(onSelection);selectionCallback.current=onSelection;
 const [savedReplay,setReplayOpen]=useViewState<boolean>(policy.id,'replayOpen',expanded);const replayOpen=expanded||savedReplay;
 const [markOpen,setMarkOpen]=useState(false),[compareOpen,setCompareOpen]=useState(false);
 const [seekRevision,setSeekRevision]=useState(0);
 const [follow,setFollow]=useState(false),[playing,setPlaying]=useState(false);
 const [rangeState,setRangeState]=useViewState<{key:string,mode:string,range?:ViewRange}>(policy.id,'rangeState',{key:'',mode:'all'});
 const [clipState,setClipState]=useState<{key:string,range?:ViewRange}>({key:''});
 const [reference,setReference]=useViewState<{key:string,step?:number}>(policy.id,'reference',{key:''});
 const [analysisInfo,setAnalysisInfo]=useState<{key:string,fields:string[],inspection:Dict|null,display?:Dict}>({key:'',fields:[],inspection:null});
 const [restored,setRestored]=useState<{key:string,id:number,focus:Dict}|null>(null);
 const [selectedJoint,setSelectedJoint]=useViewState<string>(policy.id,'joint','');
 const [showZero,setShowZero]=useState(false),[rewardSearch,setRewardSearch]=useState(''),[rewardMode,setRewardMode]=useState<'values'|'definitions'>(policy.runs?.find((r:Dict)=>r.id===selection.runId)?.reward_fields?.length?'values':'definitions'),[rewardDetail,setRewardDetail]=useState<Dict|null>(null);
 const runs:Dict[]=policy.runs?.filter((run:Dict)=>run.kind!=='training'&&run.axis!=='static')||[];
 const runInfo=useApi(selection.runId?`/runs/${selection.runId}`:null);const rawRun=runInfo.data||runs.find(r=>r.id===selection.runId)||null;
 const run=useMemo(()=>sceneRun(rawRun,selection.env,selection.episode),[rawRun,selection.env,selection.episode]);
 useLayoutEffect(()=>{if(!analysisMount.closest('.expanded-analysis-host'))analysisHome.current?.appendChild(analysisMount);},[view,selection.runId,!!run,analysisMount]);
 const current={joint:expanded?presentationJoint||selectedJoint:selectedJoint};
 const selected:string[]=run?.signals?.length?[run.signals.find((s:Dict)=>s.name==='time_s')?.name||run.signals[0].name]:[];
 const context=qs({env:selection.env,episode:selection.episode});const episodeCount=run?.episodes?.find((e:Dict)=>String(e.env)===selection.env&&String(e.episode)===selection.episode)?.count;
 const data=useApi(run?`/runs/${run.id}/clock?${context}&revision=${run.revision||0}`:null,{retainKey:`clock|${run?.id}|${selection.env}|${selection.episode}`});
 const snapshot=useApi(run&&view==='rewards'?`/runs/${run.id}/snapshot?${context}&step=${selection.step}&revision=${run.revision||0}`:null);
 const events=useApi<Dict[]>(run?`/runs/${run.id}/events?${context}`:null),marks=useApi<Dict[]>(run?`/runs/${run.id}/marks?${context}`:null,{retainKey:`${run?.id}|${selection.env}|${selection.episode}`});
 const timelineCache=useRef<{key:string,data:Dict}|null>(null);const contextKey=`${run?.id}|${selection.env}|${selection.episode}`;if(data.data)timelineCache.current={key:contextKey,data:data.data};const clockData=data.data||(timelineCache.current?.key===contextKey?timelineCache.current.data:null);
 const points:any[][]=data.data?.points||[];const clockPoints:any[][]=clockData?.points||[];const row=nearestPoint(points,selection.step);const step=selection.step;
 const analysisAxis=clockData?.time_valid?'time':'step';
 const bounds=useMemo(()=>axisBounds(clockPoints,analysisAxis),[clockData,analysisAxis]);
 const suggested=run?.metadata?.analysis_window_s as ViewRange|undefined;
 const mode=rangeState.key===contextKey?rangeState.mode:suggested&&analysisAxis==='time'?'recording':'all';const clip=clipState.key===contextKey?clipState.range:undefined;
 const viewRange=boundedRange(mode==='all'?bounds:mode==='clip'&&clip?clip:rangeState.key===contextKey&&rangeState.range?rangeState.range:suggested&&analysisAxis==='time'?suggested:bounds,bounds);
 const onAll=useCallback(()=>setRangeState({key:contextKey,mode:'all'}),[contextKey]);
 const onRange=(range:ViewRange)=>setRangeState({key:contextKey,mode:'custom',range:boundedRange(range,bounds)});
 const onClipChanged=useCallback((range:ViewRange|undefined)=>{setClipState({key:contextKey,range});setRangeState(old=>old.key===contextKey&&['custom','bookmark','focus'].includes(old.mode)?old:{key:contextKey,mode:range?'clip':'all',range});},[contextKey]);
 const onFocus=()=>{const center=nearestPoint(clockPoints,step)?.[analysisAxis==='time'?1:0]??bounds[0],radius=analysisAxis==='time'?1:50;setRangeState({key:contextKey,mode:'focus',range:boundedRange([center-radius,center+radius],bounds)});};
 const referenceStep=reference.key===contextKey?reference.step:undefined;
 const activeAnalysis=analysisInfo.key===contextKey?analysisInfo:undefined;
 const analysisFields=activeAnalysis?activeAnalysis.fields:selected;
 const plotView:PlotView={range:viewRange,onRange,onReset:onAll,referenceStep};
 const playPoints=useMemo(()=>points.filter(p=>{const x=p[analysisAxis==='time'?1:0];return x!=null&&x>=viewRange[0]-1e-8&&x<=viewRange[1]+1e-8;}),[data.data,analysisAxis,viewRange[0],viewRange[1]]);
 const canPlay=clockData?.time_valid||Number(clockData?.control_dt)>0;
 const playMin=playPoints[0]?.[0],playMax=playPoints.at(-1)?.[0];
 const min=Number(clockData?.min_step??0),max=Number(clockData?.max_step??0);const time=snapshot.data?.step===step?snapshot.data.time:nearestPoint(clockPoints,step)?.[1]??null;
 const setJoint=(name:string)=>{setSelectedJoint(name);onPresentationJoint(name);};
 const changeStep=(value:number)=>{if(!Number.isFinite(value))return;value=nearestPoint(clockPoints,Math.round(value))?.[0]??Math.round(value);setPlaying(false);setFollow(false);setSeekRevision(n=>n+1);onSelection({...selection,step:Math.max(min,Math.min(value,max))});};
 const videoStep=(value:number)=>{if(!Number.isFinite(value))return;setPlaying(false);setFollow(false);onSelection({...selection,step:nearestPoint(clockPoints,value)?.[0]??value});};
 const togglePlay=()=>{setFollow(false);if(!clockPoints.length||!canPlay)return;const x=nearestPoint(clockPoints,step)?.[analysisAxis==='time'?1:0];if(x!=null&&(x<viewRange[0]||x>viewRange[1])){setRangeState({key:contextKey,mode:'all'});}else if(step>=playMax&&playMax<max)setRangeState({key:contextKey,mode:'all'});else if(step>=playMax)onSelection({...selection,step:playMin});setPlaying(p=>!p);};
 useEffect(()=>{if(data.data&&(step<min||step>max||follow&&step!==max))onSelection({...selection,step:follow?max:Math.max(min,Math.min(step,max))});},[data.data]);
 useEffect(()=>{if(!follow)return;const timer=setInterval(runInfo.reload,1500);return ()=>clearInterval(timer);},[follow,selection.runId]);
 useEffect(()=>{
  if(!playing)return;if(!playPoints.length){setPlaying(false);return;}const initial=nearestPoint(playPoints,selectionRef.current.step)!;const start=performance.now();
  const timer=setInterval(()=>{const elapsed=(performance.now()-start)/1000;const next=analysisAxis==='time'?playPoints.find(p=>p[1]!=null&&p[1]>=initial[1]+elapsed):playPoints.find(p=>p[0]>=initial[0]+elapsed/(clockData?.control_dt||.1));if(!next){selectionCallback.current({...selectionRef.current,step:playMax});setPlaying(false);}else if(next[0]!==selectionRef.current.step)selectionCallback.current({...selectionRef.current,step:next[0]});},33);
  return ()=>clearInterval(timer);
 },[playing,selection.runId,selection.env,selection.episode,data.data,playMin,playMax]);
 useEffect(()=>{setPlaying(false);setFollow(false);setRestored(null);},[selection.runId,selection.env,selection.episode]);
 const changeRun=(id:string,envId?:string,episodeId?:string)=>{const next=runs.find(r=>r.id===id),episode=next?.episodes?.[0];if(!next?.robot&&!next?.media?.length){setReplayOpen(false);onExpanded(false);}onSelection({...selection,runId:id,sensorId:next?.sensor_frames?.length?id:selection.sensorId,env:envId??String(episode?.env||'0'),episode:episodeId??String(episode?.episode||'0'),step:Number(next?.metadata?.default_step||0)});};
 const bookmarkJump=(mark:Dict)=>{changeStep(mark.step);if(mark.focus){const focus=mark.focus;setJoint(focus.joint||'');if(focus.range&&focus.axis===analysisAxis){const x=nearestPoint(clockPoints,mark.step)?.[analysisAxis==='time'?1:0]??mark.step;setRangeState({key:contextKey,mode:'bookmark',range:boundedRange([Math.min(focus.range[0],x),Math.max(focus.range[1],x)],bounds)});}setReference({key:contextKey,step:focus.reference_step});setRestored({key:contextKey,id:performance.now(),focus});}};
 const addBookmark=async(label:string,atStep:number)=>{const focus={joint:current.joint,fields:analysisFields,...(viewRange[1]>viewRange[0]?{range:viewRange,axis:analysisAxis}:{}),reference_step:referenceStep,...activeAnalysis?.display};await api(`/runs/${run!.id}/marks`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({env:selection.env,episode:selection.episode,step:atStep,label,focus})});marks.reload();};
 const renameBookmark=async(id:string,label:string)=>{await api(`/runs/${run!.id}/marks/${id}`,{method:'PATCH',headers:{'Content-Type':'application/json'},body:JSON.stringify({label})});marks.reload();};
 const deleteBookmark=async(id:string)=>{await api(`/runs/${run!.id}/marks/${id}`,{method:'DELETE'});marks.reload();};
 useEffect(()=>{if(expanded)setReplayOpen(true);},[expanded]);
 const projectSelectors=policy.recording_projects?.length?<><ProjectSelectors projects={policy.recording_projects} runs={runs} selection={selection} onRecord={changeRun}/>{run?.metadata?.course_files && <span style={{display:'inline-flex',gap:6,alignItems:'center',whiteSpace:'nowrap'}}>
  <a className="btn secondary" href={`/api/files/${run.metadata.course_files.stage}`} download>맵 USD</a>
  <a className="btn secondary" href={`/api/files/${run.metadata.course_files.download}`} download>텍스처 포함 ZIP</a>
 </span>}</>:null;
 const presentationNavigation=<div className="presentation-navigation">{presentationPages}{projectSelectors||<><Select label={policy.kind==='comparison'?'정책 버전':'자료 묶음'} value={selection.runId} onChange={e=>changeRun(e.target.value)}>{runs.map(r=><option key={r.id} value={r.id}>{r.name}</option>)}</Select>{run?.episodes?.length>1&&<Select label="조건·장면" value={`${selection.env}|${selection.episode}`} onChange={e=>{const [env,episode]=e.target.value.split('|');onSelection({...selection,env,episode,step:0});}}>{run?.episodes?.map((e:Dict)=><option key={e.env+'|'+e.episode} value={e.env+'|'+e.episode}>{sceneLabel(run,e.env,e.episode)}</option>)}</Select>}</>}</div>;
 const clockIndex=clockPoints.findIndex(p=>p[0]===step);
 const timelineProps:TimelineProps={step,min,max,time,playing,previousStep:clockPoints[clockIndex-1]?.[0],nextStep:clockPoints[clockIndex+1]?.[0],playable:playPoints.length>0&&!!canPlay,onToggle:togglePlay,onStep:changeStep,onTime:analysisAxis==='time'?(n=>{const row=nearestAxis(clockPoints,n,'time');if(row)changeStep(row[0]);}):undefined,events:[...(marks.data||[]).filter(m=>m.origin!=='user_mark'),...(events.data||[])],bookmarks:(marks.data||[]).filter(m=>m.origin==='user_mark'),onBookmark:bookmarkJump,onAddBookmark:run?addBookmark:undefined,onRenameBookmark:renameBookmark,onDeleteBookmark:deleteBookmark};const timeline=clockData?<Timeline {...timelineProps}/>:null;
 const signalLabels=Object.fromEntries((run?.signals||[]).map((s:Dict)=>[s.name,s.display_name||s.name]));
 const contributions=Object.entries(snapshot.data?.reward_terms||{}).sort((a:any,b:any)=>Math.abs(b[1]??0)-Math.abs(a[1]??0));
 const visibleContributions=contributions.filter(([name,value])=>(showZero||value!==0)&&`${signalLabels[name]||''} ${name}`.toLowerCase().includes(rewardSearch.toLowerCase()));
 const visibleSpecs=(policy.reward_specs||[]).filter((s:Dict)=>(showZero||s.weight!==0)&&`${s.display_name||''} ${s.category||''} ${s.name}`.toLowerCase().includes(rewardSearch.toLowerCase())).sort((a:Dict,b:Dict)=>(a.category||'').localeCompare(b.category||''));
 const rewardSum=contributions.length&&contributions.every(([,v])=>typeof v==='number')?contributions.reduce((sum,[,v]:any)=>sum+v,0):null;const rewardFields=run?.reward_fields||[];
 const exportHref=(fields=analysisFields)=>(format:string)=>`/api/runs/${run?.id}/export?${context}&${qs({fields:fields.join(','),format,...(mode!=='all'?rangeQuery(viewRange,analysisAxis):{})})}`;
 const analysisPortal=view==='signals'&&run?createPortal(<RunAnalysis restore={restored?.key===contextKey?restored:undefined} key={contextKey} run={run} env={selection.env} episode={selection.episode} step={step} playing={playing} jointName={current.joint} onJoint={setJoint} onStep={changeStep} axis={analysisAxis} range={viewRange} rangeMode={mode} onRange={onRange} onAll={onAll} onFocus={onFocus} clip={clip} onClip={()=>clip&&setRangeState({key:contextKey,mode:'clip',range:clip})} referenceStep={referenceStep} onReference={value=>setReference({key:contextKey,step:value})} onContext={value=>setAnalysisInfo({key:contextKey,...value})}/>,analysisMount):null;
 if(view==='sensors')return <Sensors policy={policy} selection={selection} onSelection={onSelection} connect={connect} onShowScene={()=>{setReplayOpen(true);showSignals?.();}}/>;
 return <div className="view-stack records-workspace"><div className="execution-context">{projectSelectors||<><Select label={policy.kind==='comparison'?'정책 버전':'자료 묶음'} value={selection.runId} onChange={e=>changeRun(e.target.value)}><option value="">자료 선택</option>{runs.map(r=><option value={r.id} key={r.id}>{r.name}</option>)}</Select>{run?.episodes?.length>0&&<Select label="조건·장면" value={`${selection.env}|${selection.episode}`} onChange={e=>{const [env,episode]=e.target.value.split('|');onSelection({...selection,env,episode,step:0});}}>{run?.episodes.map((entry:Dict)=><option key={`${entry.env}/${entry.episode}`} value={`${entry.env}|${entry.episode}`}>{sceneLabel(run,entry.env,entry.episode)}</option>)}</Select>}</>}<Button kind="quiet" onClick={connect}>기록 추가</Button><div className="execution-state"><span className="recording-badge">{follow?'새 기록 조회 중':run?.analysis_context?.source==='simulation'?'시뮬 기록':run?.analysis_context?.source==='real_recording'?'실물 기록':'기록 재생'}</span><span>{fmt(episodeCount??run?.rows)}개 표본</span></div>{run?.kind==='recording'&&<label className="check-control"><input type="checkbox" checked={follow} onChange={e=>setFollow(e.target.checked)}/>새 기록 따라가기 · 1.5초</label>}</div>
 <ErrorMessage error={runInfo.error||data.error||snapshot.error} retry={()=>{runInfo.reload();data.reload();snapshot.reload();}}/>
 {view==='signals'&&(run?<>{run.metadata?.display_note&&<p className="notice">{run.metadata.display_note}</p>}{clockData?.timing_note&&<p className="notice">{clockData.timing_note}{canPlay?' 제어 주기에 따라 step을 재생합니다.':' 속도 기준이 없어 자동 재생은 제공하지 않습니다.'}</p>}{run.metadata?.outcome_label&&<details className={`run-outcome ${run.metadata.outcome?.first_tread_success?'success':'failure'}`}><summary><strong>{run.metadata.outcome_label}</strong><span>{run.metadata?.paired_playback?`${fmt(run.metadata.paired_playback.start_time_s,2)}–${fmt(run.metadata.paired_playback.end_time_s,2)}초 · 영상·신호·센서 동일 구간`:'첫 단 판정 · 선택 사례'}</span></summary><p>{run.metadata.outcome_scope}</p><p>관절 목표·토크는 직전 제어 구간, 입력·정책 출력은 다음 제어 구간의 기록입니다. 같은 시각에도 적용 순서를 구분해 해석하세요.</p><div className="outcome-events">{(marks.data||[]).filter(m=>['strict_recorded_evaluation','verified_single_drop_events'].includes(m.origin)).map(m=><Button key={m.step} onClick={()=>changeStep(m.step)}>{m.label} ↗</Button>)}</div></details>}<div className="analysis-modebar"><div className="segmented" role="group" aria-label="실행 표시 방식"><button aria-pressed={!replayOpen} onClick={()=>setReplayOpen(false)}>신호 중심</button><button aria-pressed={replayOpen} onClick={()=>setReplayOpen(true)}>3D · 영상</button></div>{!replayOpen&&timeline}<Button kind="quiet" onClick={()=>setCompareOpen(true)}>영상·신호 비교</Button></div>
 {run.metadata?.sensor_world_overlay?.surface_matches_physics===false&&<Notice>높이 입력은 원래 배포 설정의 두 단을 가정합니다. 실제 물리 맵은 한 단 뒤 평지이며, 센서 탭에 원본 입력을 그대로 표시합니다.</Notice>}
 {replayOpen?<Replay expanded={expanded} onExpanded={onExpanded} navigation={presentationNavigation} key={run.id+'|'+selection.env+'|'+selection.episode} run={run} env={selection.env} episode={selection.episode} step={step} time={time} seekRevision={seekRevision} onVideoStep={videoStep} onStep={changeStep} jointName={current.joint} onJoint={setJoint} timeline={timelineProps} points={clockPoints} plotView={plotView} onClipRange={onClipChanged} analysisMount={analysisMount} analysisHome={analysisHome}/>:null}
 <div className="signal-workbench">
 <div ref={analysisHome} className="analysis-inline-host"/>
 <details className="readable-detail execution-tools"><summary>구간 저장 · 내보내기</summary><div className="analysis-toolbar"><Button onClick={()=>setMarkOpen(true)}>관심 시점·구간 저장</Button>{analysisFields.length>0&&<Downloads href={exportHref()} formats={['csv','json','svg','pdf']} label={mode==='all'?'선택 신호 내보내기':'공통 구간 내보내기'}/>}<span className="muted">현재 분석 신호 · {mode==='all'?'전체 실행':'선택한 공통 구간'}의 원본 값</span></div></details></div>
 <details className="readable-detail"><summary>실행 조건과 수집 범위</summary><p>{run.metadata?.context}</p><Facts value={run.metadata?.conditions||{}}/>{run.metadata?.missing?.length>0&&<p>미수집: {run.metadata.missing.join(' · ')}</p>}{run.metadata?.artifacts?.map((a:Dict)=><a className="btn secondary" key={a.file_id} href={`/api/files/${a.file_id}`} download>{a.label} 저장</a>)}</details></>:<Empty title="실행 기록이 없습니다" action={<Button onClick={connect}><Plus size={15}/>기록 연결</Button>}>CSV 또는 수집한 실행 기록을 연결하세요.</Empty>)}
    {view==='rewards'&&<><div className="reward-toolbar"><label className="search-box"><input aria-label="보상 검색" placeholder="보상 이름·분류 검색" value={rewardSearch} onChange={e=>setRewardSearch(e.target.value)}/></label><label className="check-control"><input type="checkbox" checked={showZero} onChange={e=>setShowZero(e.target.checked)}/>0인 항목도 보기</label></div><div className="local-view-controls"><div className="segmented" role="group" aria-label="보상 표시 방식"><button aria-pressed={rewardMode==='values'} onClick={()=>setRewardMode('values')}>실행 값</button><button aria-pressed={rewardMode==='definitions'} onClick={()=>setRewardMode('definitions')}>보상 정의</button></div><span className="muted">실행 기록과 원본 학습 설정을 구분합니다.</span></div>
      {rewardMode==='values'?(contributions.length?<Section title="항목별 보상" meta="선택한 transition의 최종 기여도" action={<Downloads href={exportHref(rewardFields)}/>}><div className="reward-facts"><div><span>전체 보상</span><strong>{fmt(snapshot.data?.signals?.reward_total)}</strong></div><div><span>항목 합계</span><strong>{fmt(rewardSum)}</strong></div><div><span>기록 최대 잔차</span><strong>{fmt(run?.reward_residual_max)}</strong></div></div><div className="table-scroll"><table><thead><tr><th scope="col">보상 항목</th><th scope="col">기여도</th><th scope="col" className="numeric">값</th></tr></thead><tbody>{visibleContributions.map(([name,value]:any)=><tr key={name}><td className="signal-name"><span>{signalLabels[name]||name}</span><small className="cell-detail">{run?.signals.find((s:Dict)=>s.name===name)?.category}</small></td><td><div className="contribution-track"><span className={value<0?'negative-fill':'positive-fill'} style={{width:`${Math.max(1,Math.abs(value??0)/Math.max(...contributions.map(([,v]:any)=>Math.abs(v??0)),.0001)*100)}%`}}/></div></td><td className="numeric">{fmt(value)}</td></tr>)}</tbody></table></div>{timeline}<div className="section-foot"><span>{contributions.length}개 보상 항목</span><span>{run?.reward_semantics==='recorded_contribution'?'weight·dt 적용 후 기록된 값':'항목의 적용 기준 미확정'}</span></div></Section>:<Empty title="항목별 실행 보상이 없습니다" action={<Button onClick={()=>setRewardMode('definitions')}>저장된 보상 정의 보기</Button>}>보상 설정만으로 실행 값을 추정하지 않습니다.</Empty>):<Section title="보상 정의" meta="원본 학습 환경의 함수 · 계수 · 파라미터">{policy.reward_specs?.length?<div className="table-scroll"><table><thead><tr><th scope="col">항목</th><th scope="col">의미</th><th scope="col" className="numeric">계수</th></tr></thead><tbody>{visibleSpecs.map((spec:Dict)=><tr key={spec.name}><td><button className="table-link" onClick={()=>setRewardDetail(spec)}>{spec.display_name||spec.name}</button><small className="cell-detail">{spec.category}</small></td><td className="muted signal-name">{spec.description}</td><td className="numeric">{fmt(spec.weight)}</td></tr>)}</tbody></table></div>:<Empty title="보상 정의가 저장되지 않았습니다"/>}</Section>}
      <details className="disclosure"><summary>보상 집계 기준</summary><div className="formula" dangerouslySetInnerHTML={{__html:katex.renderToString('r_t = \\sum_i c_{i,t}',{displayMode:true,throwOnError:false,trust:false})}}/><p>cᵢ,ₜ는 기록된 최종 transition 기여도입니다. 보존된 항목이 모두 있을 때 합계를 확인합니다.</p></details>
    </>}
 {analysisPortal}
 {markOpen&&run&&<MarkDialog run={run} env={selection.env} episode={selection.episode} step={step} initialStart={mode==='all'?undefined:activeAnalysis?.inspection?.window_start?.step} initialEnd={mode==='all'?undefined:activeAnalysis?.inspection?.window_end?.step} onClose={()=>setMarkOpen(false)} onDone={marks.reload}/>}
 {compareOpen&&run&&<RunComparison run={run} runs={runs} fields={analysisFields} env={selection.env} episode={selection.episode} onClose={()=>setCompareOpen(false)}/>}

 {rewardDetail&&<Dialog title="보상 항목 설명" drawer onClose={()=>setRewardDetail(null)}><h3>{rewardDetail.display_name||rewardDetail.name}</h3><p>{rewardDetail.description}</p><Facts value={{weight:rewardDetail.weight}}/><h4>계산에 사용하는 기준</h4><Facts value={rewardDetail.params?.original_params||rewardDetail.params}/><p className="muted">여기에는 저장된 보상 정의를 표시합니다. 실행에서 실제 받은 보상은 ‘실행 값’에서 확인하세요.</p></Dialog>}
 </div>;
}
