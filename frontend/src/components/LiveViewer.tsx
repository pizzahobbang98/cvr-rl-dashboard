import {useEffect,useRef,useState} from 'react';
import {WebViewer,LogChannel} from '@rerun-io/web-viewer';
import {Dict} from '../api';
import {ErrorMessage} from './ui';
type Props={sourceId:string,enabled:boolean,parts:Dict[],joint:string,onJoint:(name:string)=>void,cursor:number,paused:boolean,resetView:number,mode:string,follow:boolean,onDisplayCursor:(step:number)=>void,onTelemetry:(data:Dict)=>void,onConnection:(state:string)=>void};
export default function LiveViewer({sourceId,enabled,parts,joint,onJoint,cursor,paused,resetView,mode,follow,onDisplayCursor,onTelemetry,onConnection}:Props){
 const host=useRef<HTMLDivElement>(null),wrapper=useRef<HTMLDivElement>(null),viewer=useRef<WebViewer|null>(null),channel=useRef<LogChannel|null>(null),recording=useRef(''),applied=useRef('');
 const callbacks=useRef({onTelemetry,onConnection,onJoint,onDisplayCursor,parts,cursor,paused,mode});callbacks.current={onTelemetry,onConnection,onJoint,onDisplayCursor,parts,cursor,paused,mode};
 const pinned=useRef<Uint8Array[]>([]),restoreFailed=useRef(false);
 const latestCursor=useRef(0),displayed=useRef(-1),frameRequest=useRef(0),reconnectAttempts=useRef(0);
 useEffect(()=>{reconnectAttempts.current=0;},[sourceId]);
 const scheduleCursor=()=>{if(frameRequest.current)return;frameRequest.current=requestAnimationFrame(()=>{frameRequest.current=0;const v=viewer.current,id=recording.current;if(!v||!id)return;const step=callbacks.current.paused?callbacks.current.cursor:latestCursor.current;if(displayed.current===step)return;v.set_current_time(id,'step',step);displayed.current=step;if(wrapper.current)wrapper.current.dataset.step=String(step);callbacks.current.onDisplayCursor(step);});};
 const [opened,setOpened]=useState(0),[error,setError]=useState(''),[highlight,setHighlight]=useState(''),[selectionError,setSelectionError]=useState(''),[viewError,setViewError]=useState('');
 useEffect(()=>{
  if(!enabled||!host.current)return;let disposed=false,socket:WebSocket|null=null,retry:number|undefined;const v=new WebViewer();viewer.current=v;recording.current='';applied.current='';latestCursor.current=0;displayed.current=-1;setError('');setSelectionError('');setViewError('');setHighlight('');callbacks.current.onConnection('connecting');
  v.on('recording_open',event=>{if(disposed||recording.current===event.recording_id)return;recording.current=event.recording_id;v.set_active_recording_id(event.recording_id);v.set_active_timeline(event.recording_id,'step');v.set_playing(event.recording_id,false);setOpened(n=>n+1);scheduleCursor();});
  v.on('selection_change',event=>{for(const item of event.items){if(item.type!=='entity')continue;const path=item.entity_path.replace(/^\//,'');const part=callbacks.current.parts.find(p=>p.entity_paths?.some((name:string)=>path===name.replace(/^\//,'')||path.startsWith(name.replace(/^\//,'')+'/')));if(part){callbacks.current.onJoint(part.name);return;}}});
  v.on('play',event=>v.set_playing(event.recording_id,false));
  v.start(null,host.current,{hide_welcome_screen:true,theme:'light',width:'100%',height:'100%',render_backend:'webgl',memory_limit:'384MB',check_for_updates_on_startup:false}).then(async()=>{
   if(disposed){v.stop();return;}const c=v.open_channel('live-telemetry');channel.current=c;for(const panel of ['top','time','blueprint','selection'] as const)v.override_panel_state(panel,'hidden');
   for(let i=0;!disposed&&!c.ready&&i<150;i++)await new Promise(resolve=>setTimeout(resolve,20));if(disposed)return;if(!c.ready)throw new Error('실시간 3D 채널을 준비하지 못했습니다.');
   const url=new URL(`/api/live-sources/${sourceId}/stream`,location.origin);url.protocol=location.protocol==='https:'?'wss:':'ws:';const connect=()=>{if(disposed)return;let bootstrapping=true;socket=new WebSocket(url);socket.binaryType='arraybuffer';socket.onopen=()=>{callbacks.current.onConnection('connected');setError('');for(const blob of pinned.current)if(c.ready)c.send_rrd(blob);};
   socket.onmessage=event=>{if(disposed)return;if(typeof event.data==='string'){const data=JSON.parse(event.data);if(data.type==='telemetry'){if(bootstrapping){bootstrapping=false;applied.current='';for(const blob of pinned.current)if(c.ready)c.send_rrd(blob);setOpened(n=>n+1);}reconnectAttempts.current=0;latestCursor.current=data.status.display_tick??data.status.tick;scheduleCursor();callbacks.current.onTelemetry(data);}else if(data.type==='cursor'&&(!recording.current||data.recording_id===recording.current)){latestCursor.current=data.step;scheduleCursor();}else if(data.type==='resync_required')socket?.close();else if(data.type==='stopped')callbacks.current.onConnection('stopped');}else if(c.ready)c.send_rrd(new Uint8Array(event.data));};
   socket.onerror=()=>{if(!disposed)setError('화면 스트림 연결을 확인하세요. 수신기와 로봇 제어는 별도입니다.');};socket.onclose=()=>{if(!disposed){callbacks.current.onConnection('disconnected');const delay=Math.min(8000,1500*2**Math.min(reconnectAttempts.current++,3));retry=window.setTimeout(connect,delay);}};};connect();
  }).catch(e=>{if(!disposed){setError(String(e));callbacks.current.onConnection('disconnected');}});
  return ()=>{disposed=true;if(retry)clearTimeout(retry);if(frameRequest.current)cancelAnimationFrame(frameRequest.current);frameRequest.current=0;socket?.close();channel.current?.close();channel.current=null;v.stop();viewer.current=null;};
 },[sourceId,enabled]);
 useEffect(()=>{
  if(!enabled||!paused){pinned.current=[];restoreFailed.current=false;return;}
  const c=channel.current,id=recording.current;if(!c?.ready||!id)return;const controller=new AbortController();
  fetch(`/api/live-sources/${sourceId}/frozen?step=${cursor}`,{signal:controller.signal}).then(async r=>{
   if(!r.ok){const data=await r.json();throw new Error(data.detail||'정지 시점의 자세를 복원하지 못했습니다.');}
   const data=new Uint8Array(await r.arrayBuffer()),blobs:Uint8Array[]=[];let at=0;
   while(at+4<=data.length){const n=new DataView(data.buffer,data.byteOffset+at,4).getUint32(0,true);at+=4;if(at+n>data.length)throw new Error('정지 자료가 완전하지 않습니다.');blobs.push(data.slice(at,at+n));at+=n;}
   if(!controller.signal.aborted&&recording.current===id){pinned.current=blobs;for(const blob of blobs)c.send_rrd(blob);restoreFailed.current=false;setViewError('');}
  }).catch(e=>{if(e.name!=='AbortError'){restoreFailed.current=true;setViewError(e.message);}});
  return ()=>controller.abort();
 },[sourceId,enabled,paused,paused?cursor:0,opened]);
 // Graph updates never throttle the live 3D cursor. Pause/resume uses one shared step.
 useEffect(()=>{scheduleCursor();},[paused,paused?cursor:0,opened]);
 useEffect(()=>{
  const c=channel.current,id=recording.current;if(!enabled||!c?.ready||!id||applied.current===joint)return;const controller=new AbortController();let active=true;
  fetch(`/api/live-sources/${sourceId}/selection`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({joint:joint||null,previous_joint:applied.current||null}),signal:controller.signal}).then(async response=>{if(!response.ok)throw new Error('부위 강조를 적용하지 못했습니다.');const blob=new Uint8Array(await response.arrayBuffer());if(active&&c.ready&&recording.current===id){c.send_rrd(blob);applied.current=joint;setHighlight(joint);setSelectionError('');}}).catch(e=>{if(e.name!=='AbortError'&&active)setSelectionError(e.message);});return ()=>{active=false;controller.abort();};
 },[sourceId,enabled,joint,opened]);
 useEffect(()=>{const c=channel.current,id=recording.current;if(!enabled||!c?.ready||!id)return;const controller=new AbortController();fetch(`/api/live-sources/${sourceId}/view?step=${displayed.current<0?callbacks.current.cursor:displayed.current}&mode=${mode}&follow=${follow}`,{method:'POST',signal:controller.signal}).then(async r=>{if(!r.ok){const data=await r.json();throw new Error(data.detail||'3D 보기를 바꾸지 못했습니다.');}const bytes=new Uint8Array(await r.arrayBuffer());if(!controller.signal.aborted&&c.ready&&recording.current===id){c.send_rrd(bytes);scheduleCursor();setViewError('');}}).catch(e=>{if(e.name!=='AbortError')setViewError(e.message);});return ()=>controller.abort();},[resetView,mode,follow,opened,sourceId,enabled]);
 return <div ref={wrapper} className="live-viewer" data-highlight-joint={highlight} data-paused={paused} data-view-mode={mode}><div ref={host} className="live-rerun-host"/><ErrorMessage error={error||selectionError||viewError}/>{paused&&restoreFailed.current&&<div className="live-awaiting"><strong>정지 시점의 자세를 복원할 수 없습니다.</strong><span>최신 따라가기로 복귀하세요.</span></div>}</div>;
}
