import {useEffect,useMemo,useRef,useState} from 'react';
import {WebViewer,LogChannel} from '@rerun-io/web-viewer';
import {Dict} from './api';
import SceneViewControls from './components/SceneViewControls';

type Props={run:Dict,env:string,episode:string,step:number,onStep:(v:number)=>void,robot?:boolean,onJoint?:(name:string)=>void,selectedJoint?:string,sensorKind?:string,sensorId?:string,sensorView?:'scene'|'points',scene?:Dict,mode?:string,onMode?:(mode:string)=>void,follow?:boolean,onFollow?:()=>void};
export default function SensorViewer({run,env,episode,step,onStep,robot=false,onJoint,selectedJoint='',sensorKind,sensorId,sensorView='scene',scene,mode='robot',onMode,follow=true,onFollow}:Props){
 const element=useRef<HTMLDivElement>(null),viewer=useRef<WebViewer|null>(null),channel=useRef<LogChannel|null>(null);
 const callbacks=useRef({onJoint,onStep,parts:run.robot?.parts||run.robot?.joints||[]});callbacks.current={onJoint,onStep,parts:run.robot?.parts||run.robot?.joints||[]};
 const currentStep=useRef(step);currentStep.current=step;
 const [error,setError]=useState(''),[loading,setLoading]=useState(true),[opened,setOpened]=useState(0),[highlightState,setHighlightState]=useState('');
 const [generation,setGeneration]=useState(0),[retryBusy,setRetryBusy]=useState(false);
 const [resetView,setResetView]=useState(0),[sensorKey,setSensorKey]=useState(''),[appliedView,setAppliedView]=useState('');
 const [sceneStatus,setSceneStatus]=useState<Dict|null>(null),[selectionError,setSelectionError]=useState(''),[viewError,setViewError]=useState('');
 const sensors:Dict[]=scene?.sensors||[],sensor=sensors.find(s=>s.key===sensorKey)||sensors[0];
 const sensorFailed=!!sensor&&sceneStatus?.sensor_loaded?.[sensor.key]===0;
 const actualMode=mode==='points'&&(!sensor||sensorFailed)||mode==='combined'&&(!sensor?.combined||sensorFailed)?'robot':mode;
 const ready=useRef(false),synchronizedAt=useRef(0),openedId=useRef(''),appliedJoint=useRef('');
 useEffect(()=>{
  if(!element.current)return;let disposed=false;const controller=new AbortController();const v=new WebViewer();viewer.current=v;ready.current=false;openedId.current='';appliedJoint.current='';setError('');setSelectionError('');setViewError('');setSceneStatus(null);setLoading(true);setHighlightState('');setAppliedView('');
  const fail=(message:string)=>{if(disposed)return;setError(message);setLoading(false);};
  const deadline=window.setTimeout(()=>{controller.abort();fail('3D 자료를 불러오는 시간이 초과됐습니다. 다시 불러오기를 눌러주세요.');},45000);
  v.on('recording_open',event=>{
   if(disposed||openedId.current===event.recording_id)return;
   openedId.current=event.recording_id;synchronizedAt.current=performance.now();ready.current=true;
   v.set_active_recording_id(event.recording_id);v.set_playing(event.recording_id,false);v.set_active_timeline(event.recording_id,'step');v.set_current_time(event.recording_id,'step',currentStep.current);setOpened(n=>n+1);
  });
  v.on('play',event=>{if(robot&&!disposed)v.set_playing(event.recording_id,false);});
  v.on('time_update',event=>{
   if(!disposed&&openedId.current===event.recording_id&&v.get_active_timeline(event.recording_id)==='step')element.current?.parentElement?.setAttribute('data-viewer-step',String(event.time));
   if(disposed||!ready.current||robot||v.get_active_timeline(event.recording_id)!=='step'||!v.get_playing(event.recording_id)||performance.now()-synchronizedAt.current<100)return;
   if(Math.round(event.time)!==currentStep.current)callbacks.current.onStep(Math.round(event.time));
  });
  v.on('selection_change',event=>{
   if(!robot||disposed)return;
   for(const item of event.items){
    if(item.type!=='entity')continue;const path=item.entity_path.replace(/^\//,'');
    const part=callbacks.current.parts.find((p:Dict)=>p.entity_paths?.some((p:string)=>path===p.replace(/^\//,'')||path.startsWith(p.replace(/^\//,'')+'/')));
    if(part){callbacks.current.onJoint?.(part.name);return;}
   }
  });
  const params=new URLSearchParams({env,episode});if(sensorKind)params.set('kind',sensorKind);if(sensorId)params.set('sensor_id',sensorId);if(!robot)params.set('view',sensorView);
  const url=new URL(`/api/runs/${run.id}/${robot?'robot/':''}recording.rrd?${params}`,location.origin).href;
  v.start(null,element.current,{hide_welcome_screen:true,theme:'light',width:'100%',height:'100%',render_backend:'webgl',check_for_updates_on_startup:false,memory_limit:'512MB'}).then(async()=>{
   if(disposed){v.stop();return;}
   for(const panel of ['top','time','blueprint','selection'] as const)v.override_panel_state(panel,'hidden');
   // Fetch a complete, finalized file explicitly. HTTP/decoder failures must
   // reach our error UI, and an old scene's download must stop on navigation.
   const response=await fetch(url,{signal:controller.signal,cache:'no-store'});
   if(!response.ok)throw new Error(`3D 자료를 불러오지 못했습니다 (${response.status}).`);
   const bytes=new Uint8Array(await response.arrayBuffer());if(disposed||controller.signal.aborted)return;
   const c=v.open_channel('scene-controls');channel.current=c;
   for(let i=0;!disposed&&!controller.signal.aborted&&!c.ready&&i<200;i++)await new Promise(resolve=>setTimeout(resolve,25));
   if(disposed||controller.signal.aborted)return;
   if(!c.ready)throw new Error('3D 뷰어 연결을 준비하지 못했습니다.');
   c.send_rrd(bytes);
   for(let i=0;!disposed&&!controller.signal.aborted&&i<400;i++){
    const id=openedId.current,range=id?v.get_time_range(id,'step'):null;
    if(range){
     v.set_current_time(id,'step',currentStep.current);
     element.current?.parentElement?.setAttribute('data-time-min',String(range.min));
     element.current?.parentElement?.setAttribute('data-time-max',String(range.max));
     window.clearTimeout(deadline);setLoading(false);setOpened(n=>n+1);return;
    }
    await new Promise(resolve=>setTimeout(resolve,25));
   }
   if(!disposed&&!controller.signal.aborted)throw new Error('3D 기록의 시간축을 읽지 못했습니다.');
  }).catch(e=>{window.clearTimeout(deadline);if(!disposed&&e.name!=='AbortError')fail(String(e));});
  return ()=>{disposed=true;controller.abort();window.clearTimeout(deadline);ready.current=false;channel.current?.close();channel.current=null;v.stop();viewer.current=null;};
 },[run.id,env,episode,run.sensor_frames?.length,robot,sensorKind,sensorId,sensorView,generation]);
 useEffect(()=>{
  const v=viewer.current;if(!ready.current||!v)return;const id=v.get_active_recording_id();
  if(id){synchronizedAt.current=performance.now();if(v.get_active_timeline(id)!=='step')v.set_active_timeline(id,'step');v.set_current_time(id,'step',step);}
 },[step,opened]);
 useEffect(()=>{
  if(!robot||!ready.current||!channel.current)return;
  if(appliedJoint.current===selectedJoint){setHighlightState(selectedJoint?'selected':'original');return;}
  const controller=new AbortController(),v=viewer.current,c=channel.current,id=openedId.current;let active=true;setHighlightState('loading');
  fetch(`/api/runs/${run.id}/robot/selection`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({env,episode,joint:selectedJoint||null,previous_joint:appliedJoint.current||null,incremental:true}),signal:controller.signal}).then(async response=>{
   if(!response.ok)throw new Error('선택 부위의 색상을 표시하지 못했습니다.');const bytes=new Uint8Array(await response.arrayBuffer());
   for(let retry=0;active&&!c.ready&&retry<100;retry++)await new Promise(resolve=>setTimeout(resolve,30));
   if(active&&!c.ready)throw new Error('3D 선택 표시 연결을 준비하지 못했습니다.');
   if(active&&c.ready&&v?.get_active_recording_id()===id){c.send_rrd(bytes);appliedJoint.current=selectedJoint;setHighlightState(selectedJoint?'selected':'original');setSelectionError('');}
  }).catch(e=>{if(e.name!=='AbortError'&&active)setSelectionError(e.message);});
  return ()=>{active=false;controller.abort();};
 },[run.id,env,episode,selectedJoint,opened,robot]);
 useEffect(()=>{
  const v=viewer.current,c=channel.current,id=openedId.current;if(!robot||!ready.current||!c||!id||!scene)return;
  const controller=new AbortController();let active=true;
  const params=new URLSearchParams({env,episode,mode:actualMode,follow:String(follow),step:String(currentStep.current)});if(sensor)params.set('sensor',sensor.key);
  fetch(`/api/runs/${run.id}/robot/view?${params}`,{method:'POST',signal:controller.signal}).then(async r=>{
   if(!r.ok){const data=await r.json();throw new Error(data.detail||'3D 보기를 바꾸지 못했습니다.');}const bytes=new Uint8Array(await r.arrayBuffer());
   for(let retry=0;active&&!c.ready&&retry<100;retry++)await new Promise(resolve=>setTimeout(resolve,30));
   if(active&&!c.ready)throw new Error('3D 보기 연결을 준비하지 못했습니다.');
   if(active&&c.ready&&openedId.current===id){c.send_rrd(bytes);v?.set_current_time(id,'step',currentStep.current);setAppliedView(actualMode);setViewError('');}
  }).catch(e=>{if(e.name!=='AbortError'&&active)setViewError(e.message);});
  return ()=>{active=false;controller.abort();};
 // Step is intentionally read through a ref: scrubbing must not reset the camera.
 },[run.id,env,episode,robot,actualMode,follow,sensor?.key,resetView,opened,!!scene]);
 useEffect(()=>{
  if(!robot||!ready.current)return;const controller=new AbortController();
  fetch(`/api/runs/${run.id}/robot/scene-status?${new URLSearchParams({env,episode})}`,{signal:controller.signal}).then(async r=>{if(!r.ok)throw new Error('3D 자료의 수집 상태를 확인하지 못했습니다.');return r.json();}).then(value=>{if(!controller.signal.aborted)setSceneStatus(value);}).catch(e=>{if(e.name!=='AbortError')setError(e.message);});
  return ()=>controller.abort();
 },[run.id,env,episode,robot,opened]);
 const sample=useMemo(()=>{
  const samples:Dict[]=sensor?.samples||[];let lo=0,hi=samples.length;
  while(lo<hi){const mid=(lo+hi)>>>1;if(samples[mid].step<=step)lo=mid+1;else hi=mid;}
  return samples[lo-1];
 },[sensor,step]);
 const spatial=actualMode==='points'||actualMode==='combined';
 const failedFrame=sceneStatus?.sensor_errors?.some((e:Dict)=>e.sensor===sensor?.key&&e.step===sample?.step);
 const frameNote=spatial?(failedFrame?'이 시점의 센서 원본을 읽지 못해 표시하지 않습니다.':sample?`${sensor?.label} · 수집 step ${sample.step}${sample.step!==step?` · ${step-sample.step} step 전 프레임`:''}${sensor?.reference?' · 시간 미정합 참고 자료':''}`:'이 시점 이전에 수집된 센서 프레임이 없습니다.'):
  actualMode==='coordinates'?scene?.coordinates_note:scene?.world_pose===false?'관절 기록 재생 · 몸통의 세계 위치·자세 미수집':'기록된 자세 · 관절 선택으로 신호 확인';
 return <div className={`rerun-host ${robot?'robot-viewer recorded-scene-viewer':''}`} data-step={step} data-load-state={error?'error':loading?'loading':'ready'} data-recording-id={openedId.current} data-view-mode={robot?appliedView:undefined} data-sensor-view={robot?undefined:sensorView} data-highlight-joint={highlightState==='selected'?selectedJoint:''}>
  {robot&&scene&&<SceneViewControls mode={actualMode} onMode={onMode||(()=>{})} follow={follow} onFollow={onFollow||(()=>{})} onReset={()=>setResetView(n=>n+1)} reasons={{points:sensorFailed?'센서 원본을 읽지 못했습니다.':sensor?'':scene.points_reason,combined:sensorFailed?'센서 원본을 읽지 못했습니다.':sensor?.combined?'':sensor?.combined_reason||scene.points_reason}}/>}
  {robot&&sensors.length>1&&<label className="scene-sensor-picker">센서<select aria-label="3D 공간 센서" value={sensor?.key||''} onChange={e=>setSensorKey(e.target.value)}>{sensors.map(s=><option key={s.key} value={s.key}>{s.label} · {s.id}</option>)}</select></label>}
  {!robot&&<div className="viewer-caption"><span>Rerun · {sensorView==='points'?'센서 원본':run.metadata?.sensor_world_overlay?.verified&&['pointcloud','elevation'].includes(sensorKind||'')?'같은 맵 · 로봇 · 센서 기록':'센서 원본'}</span><span>{run.metadata?.time_alignment==='not_aligned'?'별도 참고 자료':'기록된 step'}</span></div>}
  {loading&&<div className="viewer-loading" role="status">자료를 불러오는 중…</div>}
  {(error||selectionError||viewError)&&<div className="viewer-error" role="alert">{error||selectionError||viewError} <button onClick={()=>setGeneration(n=>n+1)}>다시 불러오기</button></div>}
  <div ref={element} className="sensor-viewport"/>
  {robot&&<div className="recorded-scene-note"><span>{frameNote}</span>{!sensor&&<span>점군·높이 격자 미수집</span>}{!!sceneStatus?.sensor_errors?.length&&<span className="scene-warning">센서 {sceneStatus.sensor_errors.length}개 프레임 읽기 실패 <button disabled={retryBusy} onClick={async()=>{setRetryBusy(true);try{const r=await fetch(`/api/runs/${run.id}/robot/retry?${new URLSearchParams({env,episode})}`,{method:'POST'});const data=await r.json();if(!r.ok)throw new Error(data.detail);setGeneration(n=>n+1);}catch(e:any){setError(e.message);}finally{setRetryBusy(false);}}}>자료 다시 불러오기</button></span>}{spatial&&<span>{actualMode==='points'?sensor?.native_label:'같은 실행의 세계 좌표에 정합'}</span>}{selectedJoint&&<span className="scene-selected-part"><i/>{callbacks.current.parts.find((j:Dict)=>j.name===selectedJoint)?.label||selectedJoint}</span>}</div>}
 </div>;
}
