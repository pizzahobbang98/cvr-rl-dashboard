import {useState} from 'react'
import {RotateCcw,Trash2} from 'lucide-react'
import {api} from '../api'
import {useApi} from '../workspace'
import {D,dated,Note,offline,Popup,post} from './ui'

const projectPath=(p:D)=>'/research/'+encodeURIComponent(p.id)
const confirmation=(p:D)=>({name:p.name,revision:p.revision})

export function DeleteButton({p,open}:{p:D,open:(p:D)=>void}){
 if(offline||!p.revision)return null
 return <button className="rx-icon rx-remove" title="프로젝트 삭제" aria-label={p.name+' 프로젝트 삭제'}
   onClick={()=>open(p)}><Trash2 size={17}/></button>
}

function Identity({p}:{p:D}){
 return <div className="rx-trash-info"><strong>{p.name}</strong>
   <div className="rx-small">{p.task} · 실험 {p.count}개</div>
   <div className="rx-small">프로젝트 ID <code>{p.id}</code></div>
 </div>
}

// Keep the exact selection the user saw, even when catalogue polling updates the card.
export function ConfirmDelete({p,close,removed}:{p:D,close:()=>void,removed:()=>void}){
 const [busy,setBusy]=useState(false),[error,warn]=useState('')
 const running=(p.states.training||0)+(p.states.evaluating||0),waiting=p.states.queued||0
 const blocked=running+waiting>0
 async function remove(){
   if(busy||blocked)return
   setBusy(true)
   try{
     const result=await api(projectPath(p),{method:'DELETE',headers:{'Content-Type':'application/json'},
       body:JSON.stringify(confirmation(p))})
     if(result.id!==p.id||!result.trashed)throw Error('삭제 결과를 확인할 수 없습니다. 목록을 새로고침하세요.')
     removed()
   }catch(e:any){warn(e.message);setBusy(false)}
 }
 return <Popup title={blocked?'작업이 남아 있어요':'프로젝트를 삭제할까요?'} close={()=>{if(!busy)close()}}>
   <div className="rx-trash-item"><Identity p={p}/></div>
   {blocked?<Note>실행 중 {running}건 · 대기 {waiting}건<br/>{running>0&&'실행 중인 작업이 끝나야 삭제할 수 있어요. '}{waiting>0&&'대기 작업은 실험 기록에서 취소할 수 있어요.'}</Note>:
    <p>이 프로젝트와 실험 기록을 휴지통으로 옮깁니다. 원본 파일과 체크포인트는 그대로 남고, 언제든 복원할 수 있어요.</p>}
   <Note bad>{error}</Note>
   <div className="rx-actions">
    <button className="rx-btn" disabled={busy} onClick={close}>{blocked||error?'닫기':'취소'}</button>
    {blocked?<a className="rx-btn primary" href={'?project='+encodeURIComponent(p.id)+'&tab=runs'}>실험 기록 보기</a>:
     !error&&<button className="rx-btn rx-danger" disabled={busy} onClick={remove}><Trash2 size={16}/>{busy?'이동 중…':'휴지통으로 이동'}</button>}
   </div>
 </Popup>
}

export function Trash({close,restored}:{close:()=>void,restored:()=>void}){
 const q=useApi<D[]>('/research-trash')
 const [busy,setBusy]=useState(''),[error,warn]=useState('')
 async function restore(p:D){
   if(busy)return
   setBusy(p.id);warn('')
   try{
     const result=await post(projectPath(p)+'/restore',confirmation(p))
     if(result.id!==p.id||result.trashed!==false)throw Error('복원 결과를 확인할 수 없습니다. 목록을 새로고침하세요.')
     restored()
   }catch(e:any){warn(e.message);q.reload();setBusy('')}
 }
 return <Popup title="휴지통" close={()=>{if(!busy)close()}}>
   <Note bad>{q.error||error}</Note>
   {q.loading&&!q.data&&<p role="status">불러오는 중…</p>}
   {q.data?.length===0&&<p>휴지통이 비어 있어요.</p>}
   {q.data?.map(p=><div className="rx-trash-item" key={p.id}>
     <div><Identity p={p}/><span className="rx-small">{dated(p.removed)} 삭제</span></div>
     <button className="rx-btn" aria-label={p.name+' 복원'} disabled={!!busy} onClick={()=>restore(p)}>
       <RotateCcw size={16}/>{busy===p.id?'복원 중…':'복원'}</button>
   </div>)}
 </Popup>
}
