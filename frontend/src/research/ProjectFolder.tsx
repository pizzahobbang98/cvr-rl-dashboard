import {useEffect,useRef,useState} from 'react'
import FolderChooser,{type LocationChoice} from '../components/FolderChooser'
import {Folder,RefreshCw} from 'lucide-react'
import {api} from '../api'
import {D,Popup,Note,post} from './ui'

type FolderChoice={path:string,selection?:string,signature:string,auto:boolean}
export type Picked={folder:FolderChoice,info:D}
type SourceProps={value:Picked|null,change:(v:Picked|null)=>void,waiting:boolean,setWaiting:(v:boolean)=>void,disabled:boolean}

function Counts({info}:{info:D}){
 const c=info.counts
 const labels=[['code','Python'],['configs','설정'],['models','ONNX'],['weights','체크포인트 후보'],['logs','로그 후보']]
 const counts=labels.filter(([k])=>c[k]).map(([k,label])=>label+' '+c[k]+'개')
 if(info.results.length)counts.push('평가 JSON 후보 '+info.results.length+'개')
 return <div className="rx-small">{counts.join(' · ')||'인식한 파일 없음'}{info.partial&&' · 일부 폴더만 확인'}</div>
}

export function ProjectSource({value,change,waiting,setWaiting,disabled}:SourceProps){
 const [error,warn]=useState('')
 async function preview(selected:LocationChoice,signal:AbortSignal){
  const info=await api('/research-folders/preview',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(selected),signal})
  if(!signal.aborted)change({folder:{...selected,signature:info.signature,auto:true},info})
 }
 return <fieldset className="rx-folder" disabled={disabled}>
  <strong>{value?value.info.name:'기존 프로젝트 폴더'}</strong>
  <FolderChooser purpose="project" path={value?.folder.path} busy={waiting} setBusy={setWaiting} onChoose={preview} onError={warn}/>
  {value&&!waiting&&<><div className="rx-folder-path">{value.info.path}</div><Counts info={value.info}/>
   <div className="rx-between">
    {value.info.existing?<a className="rx-btn primary" href={'?project='+encodeURIComponent(value.info.existing.id)}>{value.info.existing.name} 열기</a>:
    <label className="rx-wait"><input type="checkbox" checked={value.folder.auto} onChange={e=>change({...value,folder:{...value.folder,auto:e.target.checked}})}/>이 프로젝트를 볼 때 평가 결과 자동 수집</label>}
    <button className="rx-link" type="button" onClick={()=>{change(null);warn('')}}>선택 취소</button>
   </div></>}
  <Note bad>{error}</Note>
 </fieldset>
}

function Attach({p,close,refresh}:{p:D,close:()=>void,refresh:()=>void}){
 const [picked,pick]=useState<Picked|null>(null),[waiting,wait]=useState(false),[busy,save]=useState(false),[error,warn]=useState('')
 async function attach(){
  if(!picked||busy||waiting)return
  save(true)
  try{await post('/research-folders/'+p.id+'/attach',{folder:picked.folder,revision:p.revision});refresh();close()}
  catch(e:any){warn(e.message);save(false)}
 }
 return <Popup title={p.name+' · 폴더 연결'} close={()=>{if(!busy)close()}}>
   <ProjectSource value={picked} change={pick} waiting={waiting} setWaiting={wait} disabled={busy}/>
   <p>이 프로젝트의 자료만 선택하세요. 기존 실험 기록과 실행 환경 설정은 유지됩니다.</p>
   <Note bad>{error}</Note>
   <div className="rx-actions"><button type="button" className="rx-btn primary" onClick={attach} disabled={busy||waiting||!picked||!!picked.info.existing}>이 프로젝트에 연결</button></div>
 </Popup>
}

export function ProjectFolder({p,refresh}:{p:D,refresh:()=>void}){
 const [dialog,open]=useState(false),[info,show]=useState<D>(),[choice,choose]=useState('')
 const [error,warn]=useState(''),[busy,wait]=useState(false),[tick,run]=useState(0)
 const [notice,notify]=useState('')
 const last=useRef(refresh)
 last.current=refresh
 const url='/research-folders/'+encodeURIComponent(p.id)
 useEffect(()=>{
  if(!p.has_folder)return
  let current=true,pending=false,retry:number|undefined
  const controller=new AbortController()
  async function scan(mode:string){
   if(pending)return
   pending=true;wait(true)
   try{
    const data=await api(url+'/scan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({version:p.folder_version,mode}),signal:controller.signal})
    if(!current)return
    if(data.scanning){retry=window.setTimeout(()=>scan(mode),700);return}
    show(data);warn('')
    if(data.added){notify('평가 '+data.added+'회 등록');last.current()}
    else if(mode==='manual')notify('새로 등록한 평가 없음')
   }catch(e:any){if(current){show(undefined);warn(e.message)}}
   finally{pending=false;if(current)wait(false)}
  }
  const auto=()=>{if(!document.hidden)scan('auto')}
  if(tick)scan('manual')
  else if(p.auto_collect)auto()
  else scan('list')
  const timer=p.auto_collect?setInterval(auto,10000):undefined
  return ()=>{current=false;controller.abort();clearInterval(timer);clearTimeout(retry)}
 },[url,p.folder_version,tick])
 async function toggle(){
  try{await post(url+'/auto',{version:p.folder_version,auto:!p.auto_collect});refresh()}
  catch(e:any){warn(e.message)}
 }
 const selected=info?.folders.find((item:D)=>item.key===choice)||info?.folders[0]
 return <>
  {!p.has_folder?<button className="rx-btn" onClick={()=>open(true)}><Folder size={16}/>프로젝트 폴더 연결</button>:
   <div className="rx-folder rx-linked">
    <div className="rx-between"><strong><Folder size={16}/>{info?.name||'프로젝트 폴더'}</strong>
     <div className="rx-row"><label className="rx-wait"><input type="checkbox" checked={p.auto_collect} onChange={toggle}/>자동 수집 · 10초</label>
      <button className="rx-btn" disabled={busy} onClick={()=>run(t=>t+1)}><RefreshCw size={15}/>지금 수집</button>
      <button className="rx-link" onClick={()=>open(true)}>연결 변경</button></div></div>
    <Note bad>{error}</Note>
    {info&&<>
     <div className="rx-folder-path">{info.path}</div><Counts info={info}/>
     {selected&&<div className="rx-row"><select value={selected.key} aria-label="모델 또는 로그 폴더" onChange={e=>choose(e.target.value)}>
      {info.folders.map((f:D)=><option value={f.key} key={f.key}>{f.relative==='.'?info.name:f.relative} · {f.count}개</option>)}</select>
      <a className="rx-btn" href={'?'+new URLSearchParams({view:'model',connect:'1',project:p.id,source:selected.key,version:p.folder_version})}>모델·로그 확인</a></div>}
     <div className="rx-small" role="status">{[notice,info.ignored>0&&'평가 형식 미확인 '+info.ignored+'개',info.pending&&'일부만 확인했습니다. 다음 수집 때 이어서 읽습니다.'].filter(Boolean).join(' · ')}</div>
     <details><summary>평가 결과를 가져오는 위치</summary>
      <p>이 폴더와 results, eval, evaluation 하위 폴더에서 평가 JSON을 확인합니다. 시드와 평가 기준이 맞는 결과만 등록합니다.</p>
      {info.results.slice(0,12).map((name:string)=><div key={name} className="rx-folder-path">{name}</div>)}
      {info.results.length>12&&<span>외 {info.results.length-12}개</span>}
     </details>
     {!!info.errors?.length&&<details><summary>등록하지 못한 결과 {info.errors.length}개</summary>{info.errors.map((v:string)=><div key={v}>{v}</div>)}</details>}
    </>}
   </div>}
  {dialog&&<Attach p={p} close={()=>open(false)} refresh={refresh}/>}
 </>
}
