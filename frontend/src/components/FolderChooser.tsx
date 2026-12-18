import {useEffect,useRef,useState} from 'react'
import {Folder,FolderOpen,FolderUp} from 'lucide-react'
import {api} from '../api'
import './folder-chooser.css'

export type LocationChoice={path:string,selection?:string}
type Purpose='project'|'bundle'
type Props={
 purpose:Purpose
 startOpen?:boolean
 path?:string
 busy:boolean
 setBusy:(value:boolean)=>void
 onChoose:(folder:LocationChoice,signal:AbortSignal)=>void|Promise<void>
 onError:(message:string)=>void
}
type Listing={path:string,parent:string|null,folders:string[]}

// Server allowlists apply only to this explicitly opened remote-access section.
function RemoteFolders({choose,button}:{choose:(path:string)=>void,button:string}){
 const [path,edit]=useState(''),[current,visit]=useState('')
 const [listing,show]=useState<Listing>(),[error,warn]=useState('')
 useEffect(()=>{
  const request=new AbortController()
  const signal=request.signal
  show(undefined);warn('')
  async function load(){
   const result=current?await api<Listing>('/import/folders',{method:'POST',signal,
    headers:{'Content-Type':'application/json'},body:JSON.stringify({path:current})}):
    {path:'',parent:null,folders:(await api<{paths:string[]}>('/allowed-roots',{signal})).paths}
   if(!signal.aborted)show(result)
  }
  load().catch(e=>{if(!signal.aborted)warn(e.message)})
  return ()=>request.abort()
 },[current])
 function go(next:string){visit(next);edit(next)}
 return <div className="fc-remote">
  <span>원격 접속 중입니다. 서버가 허용한 폴더만 표시합니다.</span>
  <div className="fc-address">
   {!!current&&<button type="button" className={button} aria-label="상위 폴더" onClick={()=>go(listing?.parent||'')}><FolderUp size={16}/></button>}
   <input aria-label="서버 폴더 경로" placeholder="서버 경로 입력" value={path} onChange={e=>edit(e.target.value)}
    onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();if(path.trim())choose(path)}}}/>
   <button className={button} type="button" disabled={!path.trim()} onClick={()=>choose(path)}>이 폴더 선택</button>
  </div>
  {error?<span role="alert">{error}</span>:!listing?<span role="status">목록 확인 중…</span>:
   <div className="fc-folders">{listing.folders.map(name=>
    <button type="button" key={name} onClick={()=>go(current?listing.path.replace(/\/$/,'')+'/'+name:name)}><Folder size={15}/>{name}</button>)}
    {!listing.folders.length&&<span>하위 폴더 없음</span>}
   </div>}
 </div>
}

type LocalListing=Listing & {places:Record<string,string>,stamp:string|null,partial:boolean}

function localRequest<T>(purpose:Purpose,path:string,hidden:boolean,signal:AbortSignal,confirm?:string){
 return api<T>('/local-folders',{method:'POST',signal,
  headers:{'Content-Type':'application/json','X-Model-Picker':'1'},
  body:JSON.stringify({purpose,path,hidden,confirm})})
}

function LocalFolders({purpose,button,cancel,choose,start}:{
 start:string
 purpose:Purpose,button:string,cancel:()=>void,choose:(folder:LocationChoice)=>void
}){
 const [listing,show]=useState<LocalListing>(),[address,edit]=useState(start)
 const [hidden,reveal]=useState(false),[filter,search]=useState('')
 const [error,warn]=useState(''),[loading,load]=useState(true)
 const [nativeStatus,note]=useState('')
 const native=useRef<AbortController|null>(null)
 const pending=useRef<AbortController|null>(null)
 const list=useRef<HTMLDivElement>(null)
 // The desktop dialog is optional. The in-page list remains usable even if GTK fails.
 async function desktop(){
  if(native.current)return
  const request=new AbortController()
  native.current=request
  note('Ubuntu 창을 기다리는 중입니다. 아래 목록에서도 선택할 수 있습니다.')
  try{
   const endpoint=purpose==='bundle'?'/import/pick-folder':'/research-folders/pick'
   const result=await api<LocationChoice>(endpoint,{
    method:'POST',headers:{'X-Model-Picker':'1'},signal:request.signal,
   })
   if(request.signal.aborted)return
   note('')
   if(result.path&&result.selection)choose(result)
  }catch{
   if(!request.signal.aborted)note('Ubuntu 창을 열지 못했습니다. 아래에서 폴더를 선택하세요.')
  }finally{
   if(native.current===request)native.current=null
  }
 }
 async function go(path:string,includeHidden=hidden,stamp?:string){
  native.current?.abort()
  native.current=null
  note('')
  pending.current?.abort()
  const request=new AbortController()
  pending.current=request
  const signal=request.signal
  load(true);warn('');edit(path)
  try{
   if(stamp){
    const choice=await localRequest<LocationChoice>(purpose,path,includeHidden,signal,stamp)
    if(signal.aborted)return
    if(!choice.selection||choice.path!==path)throw Error('폴더를 다시 열어 주세요.')
    choose(choice)
   }else{
    const result=await localRequest<LocalListing>(purpose,path,includeHidden,signal)
    if(signal.aborted)return
    show(result);edit(result.path);reveal(includeHidden);search('')
    if(list.current)list.current.scrollTop=0
   }
  }catch(e:any){if(!signal.aborted)warn(e.message)}
  finally{if(!signal.aborted)load(false)}
 }
 useEffect(()=>{void go(start);return ()=>{pending.current?.abort();native.current?.abort()}},[])
 const changed=address!==listing?.path
 const folders=listing?.folders.filter(n=>n.toLowerCase().includes(filter.toLowerCase()))
 return <section aria-label="로컬 폴더 선택" className="fc-local"
  onKeyDown={e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();cancel()}}}>
  <div className="fc-location">
   <strong><FolderOpen size={17}/>내 컴퓨터</strong>
   <button className={button} type="button" disabled={loading||!!native.current} onClick={desktop}>Ubuntu 창으로 선택</button>
  </div>
  {nativeStatus&&<span role="status">{nativeStatus}</span>}
  <div className="fc-places">{Object.entries(listing?.places||{'홈':'~'}).map(([name,path])=>
   <button type="button" key={name} className={button} onClick={()=>go(path)} aria-pressed={listing?.path===path}>{name}</button>)}</div>
  <div className="fc-address">
   <button type="button" className={button} title="상위 폴더" aria-label="상위 폴더" disabled={!listing?.parent}
    onClick={()=>go(listing!.parent!)}><FolderUp size={16}/></button>
   <input aria-label="로컬 폴더 경로" value={address} onChange={e=>edit(e.target.value)} disabled={loading}
    onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();if(address&&!e.nativeEvent.isComposing)void go(address)}}}/>
   <button className={button} type="button" disabled={!address||loading} onClick={()=>go(address)}>이동</button>
  </div>
  {listing&&<div className="fc-address">
   <input type="search" aria-label="폴더 이름 검색" placeholder="현재 위치에서 폴더 검색" value={filter}
    onChange={e=>search(e.target.value)} onKeyDown={e=>{if(e.key==='Enter')e.preventDefault()}}/>
   <label><input type="checkbox" checked={hidden} disabled={loading} onChange={e=>go(listing.path,e.target.checked)}/>숨김 폴더</label>
  </div>}
  {error&&<span role="alert">{error}</span>}
  <div className="fc-folders" ref={list}>
   {loading?<span role="status">폴더 확인 중…</span>:listing&&<>
    {folders!.map(name=><button key={name} type="button" onClick={()=>go(listing.path.replace(/\/$/,'')+'/'+name)}>
     <Folder size={16}/>{name}</button>)}
    {!folders!.length&&<span>{filter?'검색 결과 없음':'하위 폴더가 없습니다. 파일은 이 폴더를 선택한 뒤 확인할 수 있습니다.'}</span>}
    {listing.partial&&<span>일부만 표시됩니다. 경로를 입력해 바로 이동할 수 있습니다.</span>}
   </>}
  </div>
  <div className="fc-actions">
   <span>{loading?'':!listing?'':changed?'경로 입력 후 이동을 누르세요':!listing.stamp?'하위 폴더를 열어 주세요':listing.path.split('/').pop()}</span>
   <button type="button" className={button} onClick={cancel}>취소</button>
   <button type="button" className={button+' primary'} disabled={loading||!!error||changed||!listing?.stamp}
    onClick={()=>{if(listing?.stamp)void go(listing.path,hidden,listing.stamp)}}>이 폴더 선택</button>
  </div>
 </section>
}

export default function FolderChooser({purpose,busy,setBusy,onChoose,onError,startOpen=false,path}:Props){
 const onPC=['localhost','127.0.0.1','[::1]'].includes(location.hostname)
 const [local,browse]=useState(startOpen&&onPC)
 const current=useRef<AbortController|null>(null)
 const button=purpose==='bundle'?'btn':'rx-btn'
 useEffect(()=>{if(local)setBusy(true)},[local,setBusy])
 useEffect(()=>()=>current.current?.abort(),[])
 async function choose(folder:LocationChoice){
  if(current.current)return
  const request=new AbortController()
  current.current=request
  const signal=request.signal
  browse(false);setBusy(true);onError('')
  try{
   await onChoose(folder,signal)
  }catch(e:any){if(!signal.aborted)onError(e.message)}
  finally{
   current.current=null
   if(!signal.aborted)setBusy(false)
  }
 }
 return <div className="fc-picker">
  {local?<LocalFolders start={path||'~'} purpose={purpose} button={button} choose={choose} cancel={()=>{browse(false);setBusy(false)}}/>:
   busy?<span role="status">선택한 폴더 확인 중…</span>:
   !onPC?<RemoteFolders button={button} choose={path=>choose({path})}/>:
   <button type="button" data-autofocus className={button+' primary fc-main'} onClick={()=>{onError('');setBusy(true);browse(true)}}>
    <FolderOpen size={19}/>{path?'폴더 변경':'내 컴퓨터에서 폴더 선택'}
   </button>}
 </div>
}
