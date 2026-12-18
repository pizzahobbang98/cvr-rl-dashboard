import {useEffect,useRef,useState} from 'react';
import {WebViewer,LogChannel} from '@rerun-io/web-viewer';
import {Expand,RotateCcw} from 'lucide-react';
import {Dict} from '../api';
import {Button,ErrorMessage,Loading} from '../components/ui';
import './CourseScene.css';

/** A static environment asset: no telemetry, robot replay or training result. */
export default function CourseScene({policy}:{policy:Dict}){
 const scene=policy.course_scene||{},file=scene.recording;
 const host=useRef<HTMLDivElement>(null),card=useRef<HTMLDivElement>(null);
 const [generation,setGeneration]=useState(0),[loading,setLoading]=useState(true);
 const [error,setError]=useState(''),[recordingId,setRecordingId]=useState('');
 useEffect(()=>{
  if(!host.current||!file?.id)return;
  let disposed=false;let channel:LogChannel|null=null;
  const controller=new AbortController(),viewer=new WebViewer();setLoading(true);setError('');setRecordingId('');
  viewer.on('recording_open',event=>{
   if(disposed)return;
   viewer.set_active_recording_id(event.recording_id);
   viewer.set_playing(event.recording_id,false);
   setRecordingId(event.recording_id);setLoading(false);
  });
  viewer.start(null,host.current,{
   hide_welcome_screen:true,theme:'light',width:'100%',height:'100%',
   render_backend:'webgl',check_for_updates_on_startup:false,memory_limit:'1GB',
  }).then(async()=>{
   if(disposed){viewer.stop();return;}
   for(const panel of ['top','time','blueprint','selection'] as const)viewer.override_panel_state(panel,'hidden');
   // The registered-file API URL has no .rrd suffix. Explicit binary loading
   // avoids Rerun treating that URL as a remote data-catalog endpoint.
   const response=await fetch(`/api/files/${file.id}`,{signal:controller.signal});
   if(!response.ok)throw new Error('코스의 3D 자료를 불러오지 못했습니다.');
   const bytes=new Uint8Array(await response.arrayBuffer());if(disposed)return;
   channel=viewer.open_channel('goal-course');
   for(let i=0;!disposed&&!channel.ready&&i<200;i++)await new Promise(resolve=>setTimeout(resolve,25));
   if(disposed)return;
   if(!channel.ready)throw new Error('3D 뷰어 연결을 준비하지 못했습니다.');
   channel.send_rrd(bytes);
  }).catch(e=>{if(!disposed&&e.name!=='AbortError'){setError(String(e));setLoading(false);}});
  return ()=>{disposed=true;controller.abort();channel?.close();viewer.stop();};
 },[file?.id,generation]);
 const fullscreen=async()=>{
  try{
   if(document.fullscreenElement===card.current)await document.exitFullscreen();
   else await card.current?.requestFullscreen();
  }catch(e){setError(String(e));}
 };
 return <section className="course-scene" aria-label="최종 목표 코스 3D">
  <div className="course-summary">{(scene.dimensions||[]).map((item:Dict)=><div key={item.label}><span>{item.label}</span><strong>{item.value}</strong></div>)}</div>
  <div ref={card} className="course-scene-card">
   <header><div><strong>코스 자유 탐색 <span>Rerun</span></strong><p>마우스로 회전·이동하고 휠로 확대·축소하세요.</p></div>
    <div className="course-actions">
     {scene.stage?.id && <a className="btn secondary" href={`/api/files/${scene.stage.id}`} download>맵 USD</a>}
     {scene.download?.id && <a className="btn secondary" href={`/api/files/${scene.download.id}`} download>텍스처 포함 ZIP</a>}<Button onClick={()=>setGeneration(v=>v+1)}><RotateCcw size={15}/>시점 초기화</Button><Button onClick={fullscreen}><Expand size={15}/>전체화면</Button></div>
   </header>
   <div className="course-viewport" data-ready={!!recordingId} data-recording-id={recordingId}>
    <div ref={host} className="course-rerun-host"/>
    {loading&&<div className="course-loading"><Loading/></div>}
   </div>
  </div>
  <ErrorMessage error={error} retry={()=>setGeneration(v=>v+1)}/>
  <p className="course-status">{scene.note||'설계한 목표 환경입니다. 로봇의 전체 코스 주행은 아직 검증 전입니다.'}</p>
  {scene.plan?.id&&<details className="course-plan"><summary>배치도와 진행 순서</summary><img src={`/api/files/${scene.plan.id}`} alt="준비 구역에서 네 L코너, 좁아지는 측면 통로, 두 단 하강, 종치기를 거쳐 도착하는 배치도" loading="lazy"/></details>}
 </section>;
}
