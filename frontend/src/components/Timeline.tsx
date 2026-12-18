import {useEffect,useRef,useState} from 'react';
import {ArrowLeft,ArrowRight,Bookmark,BookmarkPlus,ChevronLeft,ChevronRight,Magnet,Pause,Pencil,Play,Trash2,X} from 'lucide-react';
import {Dict} from '../api';
import {Button,ErrorMessage,IconButton} from './ui';
export type TimelineProps={step:number,min:number,max:number,time:number|null,playing:boolean,previousStep?:number,nextStep?:number,playable?:boolean,onToggle:()=>void,onStep:(value:number)=>void,onTime?:(value:number)=>void,events?:Dict[],bookmarks?:Dict[],onBookmark?:(mark:Dict)=>void,onAddBookmark?:(name:string,step:number)=>Promise<void>,onRenameBookmark?:(id:string,name:string)=>Promise<void>,onDeleteBookmark?:(id:string)=>Promise<void>};
export default function Timeline({step,min,max,time,playing,previousStep,nextStep,playable=true,onToggle,onStep,onTime,events=[],bookmarks=[],onBookmark,onAddBookmark,onRenameBookmark,onDeleteBookmark}:TimelineProps){
 const rail=useRef<HTMLInputElement>(null),dragging=useRef(false),sticky=useRef<number|null>(null),altKey=useRef(false);
 const [railWidth,setRailWidth]=useState(300),[listIds,setListIds]=useState<string[]|null>(null);
 const [snap,setSnap]=useState(true),[snapped,setSnapped]=useState<number|null>(null),[list,setList]=useState(false),[editor,setEditor]=useState<{id?:string,name:string,step:number}|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const jump=(mark:Dict)=>{onBookmark?onBookmark(mark):onStep(mark.step);setList(false);setEditor(null);};
 useEffect(()=>{const element=rail.current;if(!element)return;const observer=new ResizeObserver(()=>{if(element.clientWidth)setRailWidth(element.clientWidth);});observer.observe(element);return ()=>observer.disconnect();},[]);
 const groups:{at:number,marks:Dict[]}[]=[];
 for(const mark of [...bookmarks].filter(m=>m.step>=min&&m.step<=max).sort((a,b)=>a.step-b.step)){
  const last=groups.at(-1),previous=last?.marks.at(-1);
  if(last&&previous&&Math.abs(mark.step-previous.step)/Math.max(1,max-min)*Math.max(1,railWidth-18)<22)last.marks.push(mark);else groups.push({at:mark.step,marks:[mark]});
 }
 const scrub=(value:number,alt=false)=>{
  let at=value;const width=Math.max(1,(rail.current?.clientWidth||300)-18),pixels=(a:number,b:number)=>Math.abs(a-b)/Math.max(1,max-min)*width;
  if(dragging.current&&snap&&!alt&&bookmarks.length){
   const near=bookmarks.reduce((a,b)=>pixels(value,a.step)<pixels(value,b.step)?a:b);
   if(sticky.current!=null&&pixels(value,sticky.current)<=14){
    // Close markers must remain reachable without first leaving the entire
    // sticky zone. Prefer the next one once it is unambiguously closer.
    if(near.step!==sticky.current&&pixels(value,near.step)<=8&&pixels(value,near.step)+Math.min(4,pixels(near.step,sticky.current)/4)<pixels(value,sticky.current))sticky.current=near.step;
    at=sticky.current??value;
   }else{sticky.current=null;if(pixels(value,near.step)<=8){at=near.step;sticky.current=at;}}
  }else sticky.current=null;
  setSnapped(sticky.current);onStep(at);
 };
 const edit=(mark?:Dict)=>{if(playing)onStep(step);setList(false);setError('');setEditor(mark?{id:mark.id,name:mark.label,step:mark.step}:{name:'',step});};
 const save=async()=>{if(!editor?.name.trim()||busy)return;setBusy(true);setError('');try{if(editor.id)await onRenameBookmark?.(editor.id,editor.name.trim());else await onAddBookmark?.(editor.name.trim(),editor.step);setEditor(null);}catch(e:any){setError(e.message);}finally{setBusy(false);}};
 const ordered=[...bookmarks].sort((a,b)=>a.step-b.step);const prev=ordered.filter(m=>m.step<step).at(-1),next=ordered.find(m=>m.step>step);
 return <div className={`timeline-bar ${onAddBookmark?'has-bookmarks':''}`}>
  <div className="playback-actions"><IconButton label={playing?'재생 정지':'기록 재생'} title={playable?'선택한 분석 구간에서 재생합니다.':'선택 구간에 재생할 표본이 없습니다.'} disabled={!playable} onClick={onToggle}>{playing?<Pause size={17}/>:<Play size={17}/>}</IconButton><IconButton label="이전 step" disabled={step<=min} onClick={()=>onStep(previousStep??step-1)}><ArrowLeft size={15}/></IconButton><IconButton label="다음 step" disabled={step>=max} onClick={()=>onStep(nextStep??step+1)}><ArrowRight size={15}/></IconButton></div>
  <TimeInput time={time} step={step} onTime={onTime}/>
  <div className="bookmark-track"><div className="bookmark-ruler" aria-label="저장한 북마크 위치">{bookmarks.filter(m=>m.step>=min&&m.step<=max).map(m=>{const f=(m.step-min)/Math.max(1,max-min);return <span key={'tick-'+m.id} className="bookmark-tick" style={{left:`calc(${f*100}% + ${9-18*f}px)`}}/>;})}{groups.map(({at,marks})=>{const fraction=(at-min)/Math.max(1,max-min);return <button type="button" key={at} className={`bookmark-pin ${marks.some(m=>m.step===step)?'active':''} ${marks.some(m=>m.step===snapped)?'snapped':''}`} style={{left:`calc(${fraction*100}% + ${9-18*fraction}px)`}} aria-label={marks.length===1?`북마크 ${marks[0].label}`:`북마크 ${marks.length}개 · 이름으로 선택`} title={marks.map(m=>m.label+' · step '+m.step).join(' / ')} onClick={()=>{if(marks.length===1)jump(marks[0]);else{setListIds(marks.map(m=>m.id));setList(true);setEditor(null);}}}><Bookmark size={14} fill="currentColor"/>{marks.length>1&&<b className="bookmark-cluster-count">{marks.length}</b>}{snapped===at&&<span>{marks[0].label}</span>}</button>;})}</div>
   <input ref={rail} type="range" aria-label="장면 시간축" min={min} max={max||1} value={step} onPointerDown={e=>{altKey.current=e.altKey;dragging.current=true;sticky.current=null;onStep(step);}} onPointerMove={e=>{altKey.current=e.altKey;}} onPointerUp={()=>{dragging.current=false;sticky.current=null;setSnapped(null);}} onPointerCancel={()=>{dragging.current=false;sticky.current=null;setSnapped(null);}} onKeyDown={()=>{dragging.current=false;sticky.current=null;setSnapped(null);}} onChange={e=>scrub(Number(e.target.value),altKey.current)}/>
  </div>
  <label className="step-field">Step<input aria-label="step 직접 입력" type="number" min={min} max={max} value={step} onChange={e=>onStep(Number(e.target.value))}/></label>
  {events.length>0&&<select aria-label="이벤트로 이동" className="event-select" value="" onChange={e=>onStep(Number(e.target.value))}><option value="">관심 시점 이동</option>{events.map((event,i)=><option key={event.id||i} value={event.step}>{event.step} · {event.label||event.name}</option>)}</select>}
  {onAddBookmark&&<div className="bookmark-tools"><Button onClick={()=>edit()}><BookmarkPlus size={14}/>북마크 추가</Button><Button aria-expanded={list} onClick={()=>{setList(v=>!v);setListIds(null);setEditor(null);setError('');}}><Bookmark size={13}/>북마크 {bookmarks.length}</Button><IconButton label="이전 북마크" disabled={!prev} onClick={()=>prev&&jump(prev)}><ChevronLeft size={15}/></IconButton><IconButton label="다음 북마크" disabled={!next} onClick={()=>next&&jump(next)}><ChevronRight size={15}/></IconButton><Button className="snap-toggle" aria-pressed={snap} title="마우스로 시간축을 옮길 때만 북마크에 붙습니다. Alt를 누르면 잠시 해제합니다." onClick={()=>{setSnap(v=>!v);sticky.current=null;setSnapped(null);}}><Magnet size={14}/>스냅 {snap?'켬':'끔'}</Button></div>}
  {editor&&<form className="bookmark-editor" onSubmit={e=>{e.preventDefault();void save();}}><label>{editor.id?'북마크 이름 변경':`step ${editor.step}에 북마크`}<input aria-label="북마크 이름" autoFocus maxLength={100} placeholder="예: 오른발 착지" value={editor.name} onChange={e=>setEditor({...editor,name:e.target.value})} onKeyDown={e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();setEditor(null);}}}/></label><Button type="submit" kind="primary" disabled={busy||!editor.name.trim()}>저장</Button><IconButton label="북마크 편집 닫기" onClick={()=>setEditor(null)}><X size={14}/></IconButton><small>현재 관절·신호·분석 구간도 함께 저장합니다.</small></form>}
  {list&&<div className="bookmark-list" aria-label="저장한 북마크">{listIds&&<button className="bookmark-show-all" onClick={()=>setListIds(null)}>모든 북마크 보기</button>}{bookmarks.length?bookmarks.filter(m=>!listIds||listIds.includes(m.id)).map(mark=><div key={mark.id} className={mark.step===step?'current':''}><button className="bookmark-jump" onClick={()=>jump(mark)}><Bookmark size={13}/><strong>{mark.label}</strong><small>step {mark.step}{mark.focus?.joint?' · 관절 포함':''}</small></button><IconButton label={`${mark.label} 이름 변경`} onClick={()=>edit(mark)}><Pencil size={13}/></IconButton><IconButton label={`${mark.label} 북마크 삭제`} disabled={busy} onClick={async()=>{setBusy(true);setError('');try{await onDeleteBookmark?.(mark.id);}catch(e:any){setError(e.message);}finally{setBusy(false);}}}><Trash2 size={13}/></IconButton></div>):<p>관심 시점에서 ‘북마크 추가’를 누르세요.</p>}</div>}
  <ErrorMessage error={error}/>
 </div>;
}
function TimeInput({time,step,onTime}:{time:number|null,step:number,onTime?:((n:number)=>void)}){
 const [draft,setDraft]=useState(String(time??'')),[editing,setEditing]=useState(false);
 useEffect(()=>{if(!editing)setDraft(time==null?'':String(Number(time.toFixed(3))));},[time,editing]);
 if(!onTime)return <span className="timeline-time">{time!=null?`${Number(time.toFixed(2))} s`:`step ${step}`}</span>;
 const apply=()=>{if(draft.trim()&&Number.isFinite(Number(draft)))onTime(Number(draft));setEditing(false);};
 return <label className="time-input"><input aria-label="기록 시각 직접 입력" type="number" step="any" value={draft} onFocus={()=>setEditing(true)} onChange={e=>setDraft(e.target.value)} onBlur={apply} onKeyDown={e=>{if(e.key==='Enter'){apply();e.currentTarget.blur();}}}/>s</label>;
}
