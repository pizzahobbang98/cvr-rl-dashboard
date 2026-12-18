import {useEffect,useState} from 'react';
import {ExternalLink} from 'lucide-react';
import {api,Dict} from '../api';
type Props={sourceId?:string,active:boolean};
const ENGINES=[['mujoco','MuJoCo'],['isaac','Isaac Sim']];
const STATES:Record<string,string>={starting:'여는 중',running:'시작 중',waiting:'자료 대기',receiving:'연결됨',stale:'수신 지연',stopping:'닫는 중',closed:'닫힘',failed:'실행 실패'};
export default function NativeViewerButtons({sourceId,active}:Props){
 const [entries,setEntries]=useState<Dict[]>([]),[busy,setBusy]=useState(''),[error,setError]=useState('');
 useEffect(()=>{
  setEntries([]);setError('');if(!sourceId)return;
  let disposed=false;
  const reload=()=>api<Dict[]>(`/live-sources/${sourceId}/native-viewers`).then(data=>{if(!disposed)setEntries(data);}).catch(e=>{if(!disposed)setError(e.message);});
  void reload();const timer=setInterval(reload,2000);return ()=>{disposed=true;clearInterval(timer);};
 },[sourceId]);
 const toggle=async(engine:string,running:boolean)=>{
  if(!sourceId||busy)return;setBusy(engine);setError('');
  try{setEntries(await api(`/live-sources/${sourceId}/native-viewers/${engine}/${running?'stop':'start'}`,{method:'POST'}));}
  catch(e:any){setError(e.message);}finally{setBusy('');}
 };
 const errors=entries.filter(e=>e.state==='failed').map(e=>`${e.label}: ${e.error||'실행 실패'}`);
 return <div className="native-viewer-controls" role="group" aria-label="외부 실시간 뷰어">
  <span className="native-window-label" title="각 앱은 별도 창에서 최신 수신을 따라갑니다. 대시보드의 화면 정지와는 독립적입니다."><ExternalLink size={13}/>별도 창 · 최신 수신</span>
  {ENGINES.map(([id,label])=>{
   const entry=entries.find(e=>e.engine===id),running=!!entry?.running;
   const reason=!sourceId?'수신 설정을 먼저 선택하세요.':!entry?'설치 상태 확인 중':!entry.available?entry.reason:!active?'수신 준비 또는 저장 자료 미리보기를 시작하세요.':'';
   return <button type="button" className="btn secondary" key={id} aria-pressed={running} aria-label={running?`${label} 창 닫기`:`${label} 창 열기`} disabled={!!busy||!!reason&&!running} title={running?`${label} 창 닫기 · ${STATES[entry.state]||entry.state}`:reason||`${label} 앱에서 현재 로봇 자세 보기`} onClick={()=>toggle(id,running)}>{label}{running&&<span className={`native-dot ${entry.state==='stale'?'stale':''}`}/>}</button>;
  })}
  {(error||errors.length>0)&&<span className="native-viewer-error" role="alert">{error||errors.join(' · ')}</span>}
  {entries.some(e=>e.running)&&<span className="native-viewer-state" role="status">{entries.filter(e=>e.running).map(e=>`${e.label} ${STATES[e.state]||e.state}`).join(' · ')}</span>}
 </div>;
}
