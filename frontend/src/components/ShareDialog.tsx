import {useEffect,useState} from 'react';
import {Copy,ExternalLink,Share2,Trash2} from 'lucide-react';
import {api,Dict} from '../api';
import {Button,Dialog,ErrorMessage} from './ui';
import './ShareDialog.css';

const statusLabel:Record<string,string>={preparing:'자료 준비 중',ready:'로컬 공유본 준비됨',uploading:'업로드 중',published:'공유 중',failed:'준비 실패'};
const size=(n:number)=>n?`${(n/1024/1024).toFixed(1)} MB`:'';
export default function ShareDialog({policy,selection:incomingSelection,onClose}:{policy:Dict,selection:Dict|null,onClose:()=>void}){
 const [selection]=useState<Dict|null>(()=>incomingSelection?{...incomingSelection}:null);
 const scenes=(policy.runs||[]).flatMap((r:Dict)=>(r.episodes||[]).map((e:Dict)=>({run_id:r.id,env:String(e.env),episode:String(e.episode),label:e.label||`장면 ${e.episode}`,version:r.name,key:`${r.id}:${e.env}:${e.episode}`})));
 const [title,setTitle]=useState(policy.name),[selected,setSelected]=useState<string[]>(()=>{const current=scenes.find((s:Dict)=>s.run_id===selection?.runId&&s.env===String(selection?.env)&&s.episode===String(selection?.episode));return current?[current.key]:scenes.length?[scenes[0].key]:[];});
 const [include3d,set3d]=useState(true),[video,setVideo]=useState(true),[signals,setSignals]=useState(true);
 const [items,setItems]=useState<Dict[]>([]),[settings,setSettings]=useState<Dict>({}),[error,setError]=useState(''),[note,setNote]=useState(''),[busy,setBusy]=useState(false),[deleting,setDeleting]=useState('');
 const [viewerUrl,setViewerUrl]=useState(''),[dataUrl,setDataUrl]=useState('');
 const reload=async()=>{const r=await api('/shares');setItems(r.items);setSettings(r.settings);return r;};
 useEffect(()=>{let live=true;api('/shares').then(r=>{if(live){setItems(r.items);setSettings(r.settings);setViewerUrl(r.settings.viewer_url);setDataUrl(r.settings.data_url);}}).catch(e=>{if(live)setError(e.message);});return ()=>{live=false;};},[]);
 const visibleItems=items.filter(s=>s.policy_id===policy.id);
 const pending=visibleItems.some(s=>['preparing','uploading'].includes(s.status));
 useEffect(()=>{if(!pending)return;let live=true;const id=window.setInterval(()=>api('/shares').then(r=>{if(live){setItems(r.items);setSettings(r.settings);}}).catch(e=>{if(live)setError(e.message);}),1500);return ()=>{live=false;clearInterval(id);};},[pending]);
 const create=async()=>{
  setBusy(true);setError('');setNote('');
  try{
   await api('/shares',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({policy_id:policy.id,title,scenes:scenes.filter((s:Dict)=>selected.includes(s.key)).map((s:Dict)=>({run_id:s.run_id,env:s.env,episode:s.episode,...(s.run_id===selection?.runId&&s.env===String(selection?.env)&&s.episode===String(selection?.episode)?{step:selection?.step}:{})})),include_3d:include3d,include_video:video,include_signals:signals})});
   await reload();setNote('창을 닫아도 공유본 준비는 계속됩니다. 완료 후 미리보기에서 확인하세요.');
  }catch(e:any){setError(e.message);}finally{setBusy(false);}
 };
 const publish=async(id:string)=>{setError('');try{await api(`/shares/${id}/publish`,{method:'POST'});await reload();}catch(e:any){setError(e.message);}};
 const remove=async(id:string)=>{setError('');try{await api(`/shares/${id}`,{method:'DELETE'});setDeleting('');await reload();}catch(e:any){setError(e.message);}};
 return <Dialog className="share-dialog" title="장면 공유" onClose={onClose}>
  <p className="share-intro">선택한 장면을 읽기 전용으로 복사합니다. 업로드가 완료되면 로컬 대시보드를 꺼도 볼 수 있어요. 링크를 아는 누구나 열람할 수 있습니다.</p>
  <div className="share-scope"><span>대상 프로젝트</span><strong>{policy.name}</strong><p>{policy.kind==='environment'?'현재 3D 코스를 공유합니다.':'아래에서 체크한 장면만 포함됩니다. 원하는 장면을 추가로 선택하세요.'}</p></div>
  <label className="input-field"><span>공유본 이름</span><input value={title} maxLength={120} onChange={e=>setTitle(e.target.value)} placeholder="공유할 장면 이름"/></label>
  {policy.kind==='environment'?<p className="share-course-note">현재 3D 코스와 안내를 공유합니다. 주행 기록이 없는 정적 맵으로 표시돼요.</p>:<fieldset className="share-scene-list"><legend>포함할 장면 · {selected.length} / 24</legend>{scenes.map((s:Dict)=><label key={s.key}><input type="checkbox" checked={selected.includes(s.key)} disabled={!selected.includes(s.key)&&selected.length>=24} onChange={()=>setSelected(v=>v.includes(s.key)?v.filter(k=>k!==s.key):[...v,s.key])}/><span><small>{s.version}</small><strong>{s.label}</strong></span></label>)}</fieldset>}
  <div className="share-includes" role="group" aria-label="공유 자료 선택"><label><input type="checkbox" checked={include3d} disabled={policy.kind==='environment'} onChange={e=>set3d(e.target.checked)}/>3D·맵</label>{policy.kind!=='environment'&&<><label><input type="checkbox" checked={video} onChange={e=>setVideo(e.target.checked)}/>영상</label><label><input type="checkbox" checked={signals} onChange={e=>setSignals(e.target.checked)}/>수집된 신호</label></>}</div>
  <p className="share-scope-note">시간축·북마크는 선택한 장면에 함께 저장됩니다. 정책 구조·학습 평가 화면은 이 공유본에 포함되지 않습니다.</p>
  <div className="share-create"><Button kind="primary" disabled={busy||!title.trim()||(policy.kind!=='environment'&&!selected.length)||(!include3d&&!video&&!signals)} onClick={create}><Share2 size={15}/>{busy?'요청 중…':'공유본 만들기'}</Button><span>원본 정책·모델 가중치는 포함되지 않습니다.</span></div>
  {note&&<p className="share-note" role="status">{note}</p>}
  <ErrorMessage error={error}/>
  <div className="share-library"><h3>이 프로젝트의 공유본</h3>{!visibleItems.length&&<p className="muted">아직 만든 공유본이 없습니다.</p>}{visibleItems.map(s=><article className="share-item" key={s.id}><div className="share-item-heading"><strong>{s.title}</strong><span className={`share-status ${s.status}`}>{statusLabel[s.status]}</span></div><p>{s.scene_count?`${s.scene_count}개 장면 · `:''}{size(s.size)}{s.size?' · ':''}{new Date(s.created_at*1000).toLocaleDateString('ko-KR')}</p>{s.error&&<p className="share-item-error" role="alert">{s.error}</p>}
   <div className="share-item-actions">{s.size&&<a className="btn secondary" href={s.preview_url} target="_blank" rel="noreferrer"><ExternalLink size={14}/>미리보기</a>}
    {s.status==='ready'&&<Button disabled={!settings.publish_ready} title={!settings.publish_ready?'Vercel·저장소 연결 후 사용할 수 있습니다.':undefined} onClick={()=>publish(s.id)}>공유 링크 만들기</Button>}
    {s.published&&<><Button onClick={async()=>{try{await navigator.clipboard.writeText(s.url);setNote('링크를 복사했어요. 노션에 붙여 열 수 있습니다. 임베드가 지원되지 않으면 새 탭으로 열립니다.');}catch{setNote(`공유 링크: ${s.url}`);}}}><Copy size={14}/>링크 복사</Button><a href={s.url} className="btn secondary" target="_blank" rel="noreferrer">공유본 열기</a></>}
    {!['preparing','uploading'].includes(s.status)&&<Button kind="quiet" aria-label={`${s.title} 공유본 삭제`} onClick={()=>setDeleting(s.id)}><Trash2 size={14}/>삭제</Button>}
   </div>{deleting===s.id&&<div className="share-delete-confirm"><span>{s.published?'공유 링크를 삭제할까요?':'공유용 복사본을 삭제할까요?'} 로컬 원본은 유지됩니다.</span><Button onClick={()=>setDeleting('')}>취소</Button><Button onClick={()=>remove(s.id)}>공유본 삭제</Button></div>}
  </article>)}</div>
  {!settings.publish_ready&&<p className="share-connection-note">현재는 로컬 공유본·미리보기를 사용할 수 있어요. 노션용 링크는 Vercel과 파일 저장소 연결을 마친 뒤 생성할 수 있습니다.</p>}
  <details className="share-settings"><summary>배포 연결</summary><p>Vercel은 뷰어 코드만, R2는 선택한 영상·3D·신호만 저장합니다.</p><label className="input-field"><span>Vercel 뷰어 주소</span><input type="url" value={viewerUrl} onChange={e=>setViewerUrl(e.target.value)} placeholder="https://cvr-rl-share.vercel.app"/></label><label className="input-field"><span>R2 공개 파일 주소</span><input type="url" value={dataUrl} onChange={e=>setDataUrl(e.target.value)} placeholder="https://media.example.com"/></label><Button onClick={async()=>{try{const r=await api('/shares/settings',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({viewer_url:viewerUrl,data_url:dataUrl})});setSettings(r);setNote('공개 주소를 저장했습니다. 뷰어의 config.json에도 같은 파일 주소를 설정하세요.');}catch(e:any){setError(e.message);}}}>주소 저장</Button><p>{settings.storage_ready?'저장소 인증 설정 있음':'저장소 인증 연결 필요 · 자격 정보는 뷰어·공유본에 넣지 않습니다.'}</p></details>
 </Dialog>;
}
