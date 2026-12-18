import {chooseModel} from './modelSelection';
import BundlePicker,{type Choice} from './components/BundlePicker';
import {lazy,Suspense,useEffect,useRef,useState} from 'react';
import {Activity,ArrowDownToLine,ChevronRight,Database,FileText,GitBranch,Menu,Network,PanelLeftClose,PanelLeftOpen,Plus,Search} from 'lucide-react';
import {api,Dict,fmt} from './api';
import {AREAS,Area,initialRecordSelection,RecordSelection,tensorShape,useApi,View} from './workspace';
import {Button,Dialog,Empty,ErrorMessage,IconButton,JsonBlock,Loading,Select} from './components/ui';
import Structure from './views/Structure';
import SidebarTree from './components/SidebarTree';
const ShareDialog=lazy(()=>import('./components/ShareDialog'));
import {readViewState,writeViewState} from './viewState';
import {treePath,PageTarget,TreeNode,scopePages,useWorkspaceTree} from './workspaceTree';
const Recordings=lazy(()=>import('./views/Recordings'));
const Live=lazy(()=>import('./views/Live'));
const Results=lazy(()=>import('./views/Results'));
const CourseScene=lazy(()=>import('./views/CourseScene'));

const ICONS={structure:GitBranch,records:Activity,results:Database};
function pageUrl(policy:string,view:View,page?:string){const params=new URLSearchParams(location.search);params.set('policy',policy);params.set('view',view);if(page)params.set('page',page);else params.delete('page');history.replaceState(null,'',location.pathname+'?'+params.toString());}
export default function App(){
  const projectId=new URLSearchParams(location.search).get('project')
  const project=useApi(projectId?'/research/'+encodeURIComponent(projectId):null)
  const catalog=useApi<(Dict & {id:string})[]>('/policies'+(projectId?'?project_id='+encodeURIComponent(projectId):''))
  const policies=catalog.data||[]
  const selectedKey='policy-inspector:selected'+(projectId?':'+projectId:'')
  const [collapsed,setCollapsed]=useState(()=>localStorage.getItem('cvr:sidebar-collapsed')==='true');
  useEffect(()=>localStorage.setItem('cvr:sidebar-collapsed',String(collapsed)),[collapsed]);
  const [policyId,setPolicyId]=useState(()=>projectId?'':new URLSearchParams(location.search).get('policy')||localStorage.getItem(selectedKey)||'');
  const [opened,setOpened]=useState('')
  const policyQuery=useApi(policyId?`/policies/${policyId}`:null)
  const policy=policyQuery.data
  const temporary=!!(projectId&&policyId&&policyId===opened&&!policies.some(item=>item.id===policyId))
  const requested=new URLSearchParams(location.search).get('policy')
  const unavailable=!!(projectId&&requested&&!policyId&&catalog.data&&!catalog.data.some(item=>item.id===requested))
  const [view,setView]=useState<View>(()=>{const v=new URLSearchParams(location.search).get('view');return AREAS.some(a=>a.views.some(t=>t.id===v))?v as View:'model';});const [lastViews,setLastViews]=useState<Record<Area,View>>({structure:'model',records:'signals',results:'figures'});
  const areas=policy?.kind==='environment'?[{id:'structure' as const,label:'코스',views:[{id:'model' as const,label:'3D 맵'}]}]:AREAS;
  const area=areas.find(area=>area.views.some(tab=>tab.id===view))||areas[0];
  const [recordSelections,setRecordSelections]=useState<Record<string,RecordSelection>>({});
  const workspace=useWorkspaceTree()
  const scoped=projectId&&(!project.data||project.data.has_folder)
  const tree=scoped?{...workspace,nodes:workspace.nodes.filter(n=>n.kind==='page'&&policies.some(p=>p.id===n.target?.policy_id))}:workspace
  const initialPage=useRef({id:new URLSearchParams(location.search).get('page'),view:new URLSearchParams(location.search).get('view')});
  const [pageId,setPageId]=useState(()=>new URLSearchParams(location.search).get('page')||localStorage.getItem('cvr:active-page')||''),[presentationOpen,setPresentationOpen]=useState(false),[presentationJoint,setPresentationJoint]=useState('');
  const [connectKind,setConnectKind]=useState('bundle');
  const [shareOpen,setShareOpen]=useState(false);
  const [search,setSearch]=useState('');const [connect,setConnect]=useState(()=>new URLSearchParams(location.search).has('connect'));const [mobile,setMobile]=useState(false);
  useEffect(()=>{
    if(!catalog.data)return
    const preferred=localStorage.getItem('policy-inspector:ui-version')==='3'?localStorage.getItem(selectedKey):null
    setPolicyId(chooseModel(catalog.data,requested,opened,policyId,preferred,!!projectId))
    localStorage.setItem('policy-inspector:ui-version','3')
  },[catalog.data])
  useEffect(()=>{
    if(policyId&&!temporary)localStorage.setItem(selectedKey,policyId)
  },[policyId,temporary,selectedKey])
  const selectView=(next:View)=>{pageUrl(policyId,next,pageId);if(next!=='signals')setPresentationOpen(false);setView(next);const owner=AREAS.find(area=>area.views.some(tab=>tab.id===next));if(owner)setLastViews(current=>({...current,[owner.id]:next}));};
  useEffect(()=>{if(policy?.id===policyId&&policy.kind==='environment'&&view!=='model')selectView('model');},[policy?.id,policy?.kind,policyId,view]);
  const resolvedPageId=tree.nodes.some(n=>n.id===pageId&&n.target?.policy_id===policyId)?pageId:tree.nodes.find(n=>n.kind==='page'&&n.target?.policy_id===policyId)?.id||'';
  const currentSelection=policy?(recordSelections[policy.id]||initialRecordSelection(policy)):null;
  const pageTarget:(()=>PageTarget)|undefined=policy&&policy.id===policyId?()=>({policy_id:policy.id,view,state:readViewState(policy.id),...(currentSelection&&['signals','rewards','sensors'].includes(view)?{run_id:currentSelection.runId,env:currentSelection.env,episode:currentSelection.episode,step:currentSelection.step,sensor_id:currentSelection.sensorId}:{})}):undefined;
  const openPage=(node:TreeNode)=>{if(!node.target)return;const target=node.target;if(target.state)writeViewState(target.policy_id,{...readViewState(target.policy_id),...target.state});setPageId(node.id);localStorage.setItem('cvr:active-page',node.id);setPolicyId(target.policy_id);selectView(presentationOpen?'signals':target.view as View);if(target.run_id)setRecordSelections(current=>({...current,[target.policy_id]:{runId:target.run_id!,sensorId:target.sensor_id||target.run_id!,env:String(target.env||'0'),episode:String(target.episode||'0'),step:Number(target.step||0)}}));pageUrl(target.policy_id,presentationOpen?'signals':target.view as View,node.id);setMobile(false);};
  useEffect(()=>{if(!tree.state||!initialPage.current.id)return;const wanted=initialPage.current;initialPage.current={id:null,view:null};const node=tree.nodes.find(n=>n.id===wanted.id);if(node?.target)openPage({...node,target:{...node.target,view:AREAS.some(a=>a.views.some(v=>v.id===wanted.view))?wanted.view!:node.target.view}});},[tree.state]);
  const openModels=()=>{
    setMobile(false)
    setConnectKind('bundle')
    setConnect(true)
  }
  const closeConnect=()=>{
    const url=new URL(location.href);url.searchParams.delete('connect');url.searchParams.delete('source');url.searchParams.delete('version');history.replaceState(null,'',url);setConnect(false)
  };
  const selectPolicy=(id:string)=>{setPolicyId(id);const page=tree.nodes.find(n=>n.kind==='page'&&n.target?.policy_id===id);setPageId(page?.id||'');pageUrl(id,view);};
  const pages=scopePages(tree.nodes,resolvedPageId).filter(n=>policies.some(p=>p.id===n.target?.policy_id));
  const setRecordSelection=(selection:RecordSelection)=>{if(!policy)return;setRecordSelections(current=>({...current,[policy.id]:selection}));if(selection.runId!==currentSelection?.runId){const linked=pages.find(n=>n.target?.policy_id===policy.id&&n.target?.run_id===selection.runId);if(linked){setPageId(linked.id);localStorage.setItem('cvr:active-page',linked.id);pageUrl(policy.id,view,linked.id);}}};
  const presentationPages=<div className="presentation-page-picker"><Select label="페이지 선택" value={pages.some(n=>n.id===resolvedPageId)?resolvedPageId:pages.find(n=>n.target?.policy_id===policyId)?.id||''} disabled={policyQuery.loading} onChange={e=>{const node=tree.nodes.find(n=>n.id===e.target.value);if(node)openPage(node);}}>{pages.map(n=><option key={n.id} value={n.id}>{n.name}</option>)}</Select>{policyQuery.loading&&<span role="status">정책 불러오는 중…</span>}{policyQuery.error&&<span role="alert">{policyQuery.error}</span>}</div>;
  const navigation=<><div className="brand"><span className="brand-mark"><Network size={18}/></span><strong>CVR Lab-RL<br/>DashBoard</strong></div><a href={new URLSearchParams(location.search).has('project')?'?project='+encodeURIComponent(new URLSearchParams(location.search).get('project')!):'?'} style={{padding:'12px 20px',display:'block',color:'inherit',fontWeight:650}}>← 프로젝트로 돌아가기</a><div className="sidebar-section-label">분석</div><nav className="area-nav" aria-label="분석 영역">{areas.map(entry=>{const Icon=ICONS[entry.id];return <button key={entry.id} className={area.id===entry.id?'active':''} aria-label={entry.label} title={entry.label} aria-current={area.id===entry.id?'page':undefined} onClick={()=>{selectView(lastViews[entry.id]);setMobile(false);}}><Icon size={17}/><span>{entry.label}</span></button>;})}</nav>
    <div className="sidebar-divider"/>{scoped?<div className="mi-project-nav"><strong>{project.data?.name}</strong>
      {policies.map(item=><button type="button" key={item.id} aria-pressed={item.id===policyId} onClick={()=>selectPolicy(item.id)}>{item.name}</button>)}
      <Button onClick={openModels}>모델 폴더 연결</Button></div>:<SidebarTree nodes={tree.nodes} activeId={resolvedPageId} policyId={policyId} busy={tree.busy} error={tree.error} target={pageTarget} onOpen={openPage} onAction={tree.action}/>}<div className="sidebar-bottom"><span className="local-dot"/>로컬 워크스페이스<span className="version">08</span></div></>;
  const tabs=<div className="view-tabs" role="tablist" aria-label={`${area.label} 보기`}>{area.views.map((entry,index)=><button key={entry.id} id={`tab-${entry.id}`} type="button" role="tab" aria-selected={view===entry.id} aria-controls="workspace-panel" tabIndex={view===entry.id?0:-1} onClick={()=>selectView(entry.id)} onKeyDown={event=>{let next=index;if(event.key==='ArrowRight')next=(index+1)%area.views.length;else if(event.key==='ArrowLeft')next=(index+area.views.length-1)%area.views.length;else if(event.key==='Home')next=0;else if(event.key==='End')next=area.views.length-1;else return;event.preventDefault();const id=area.views[next].id;selectView(id);document.getElementById(`tab-${id}`)?.focus();}}>{entry.label}</button>)}</div>;
  return <div className={`app-shell ${collapsed?'sidebar-collapsed':''}`}><a className="skip-link" href="#main-content">분석 내용으로 이동</a><aside className="sidebar">{navigation}<button className="sidebar-toggle" aria-label={collapsed?'탐색 펼치기':'탐색 접기'} aria-expanded={!collapsed} onClick={()=>setCollapsed(v=>!v)}>{collapsed?<PanelLeftOpen size={18}/>:<PanelLeftClose size={18}/>}<span>{collapsed?'탐색 펼치기':'탐색 접기'}</span></button></aside><div className="workspace"><header className="topbar"><div className="topbar-location"><span className="mobile-menu"><IconButton label="탐색 메뉴 열기" onClick={()=>setMobile(true)}><Menu size={19}/></IconButton></span><Select label={policy?.kind==='environment'?'현재 페이지':'현재 정책'} value={policyId} onChange={e=>selectPolicy(e.target.value)}>
      {unavailable&&<option value="">모델 선택</option>}
      {temporary&&<option value={policyId}>{policy?.name||'불러오는 중…'} · 개별 분석</option>}
      {policies.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</Select><ChevronRight size={14}/><strong title={treePath(tree.nodes,resolvedPageId)}>{area.label}</strong></div>{area.id!=='structure'&&tabs}<div className="topbar-share"><Button disabled={!policy||policy.id!==policyId||policyQuery.loading} onClick={()=>setShareOpen(true)}>공유</Button></div></header>
    <main id="main-content" className={`area-${area.id}`} tabIndex={-1}><ErrorMessage error={catalog.error||policyQuery.error} retry={()=>{catalog.reload();policyQuery.reload();}}/>
      {policyQuery.loading&&!policy?<Loading/>:policy?<><div className="policy-heading"><div><h1>{policy.name}</h1><p><span>{policy.algorithm}</span><span className="metadata-separator">·</span>{policy.kind==='environment'?<span>정적 목표 환경 · 자유 탐색</span>:policy.kind==='comparison'?<span>{policy.policy_versions?.length||0}개 정책 버전 · 실행 조건 비교</span>:policy.kind==='controller'?<span>기존 제어기 · RL 학습 없음</span>:<><span>입력 {tensorShape(policy.inputs)}</span><span className="metadata-separator">→</span><span>출력 {tensorShape(policy.outputs)}</span></>}{policy.control_dt>0&&<><span className="metadata-separator">·</span><span>{fmt(1/policy.control_dt,1)} Hz</span></>}</p></div><span className="tag" title={treePath(tree.nodes,resolvedPageId)}>{tree.nodes.find(n=>n.id===resolvedPageId)?.name||'저장된 데이터'}</span></div>
      {temporary&&!catalog.loading&&<p role="status" className="mi-detached">프로젝트 폴더 밖의 모델을 열었습니다. 이 프로젝트에 저장하려면 ‘프로젝트 연결’을 선택하세요.</p>}
      {area.id==='structure'&&tabs}
      <div id="workspace-panel" role="tabpanel" aria-labelledby={`tab-${view}`} tabIndex={0} className="workspace-panel">
        <Suspense fallback={<Loading/>}>{(view==='model'||view==='io')&&(policy.kind==='environment'?<CourseScene key={policy.id} policy={policy}/>:<Structure key={policy.id} policy={policy} view={view} onLinksChanged={catalog.reload}/>)}
        {(view==='signals'||view==='rewards'||view==='sensors')&&<Recordings key={policy.id} expanded={presentationOpen} onExpanded={setPresentationOpen} presentationJoint={presentationJoint} onPresentationJoint={setPresentationJoint} presentationPages={presentationPages} showSignals={()=>selectView('signals')} policy={policy} view={view} selection={recordSelections[policy.id]||initialRecordSelection(policy)} onSelection={setRecordSelection} connect={()=>{setConnectKind(view==='sensors'?'sensor':'session');setConnect(true);}}/>}
        {view==='live'&&<Live key={policy.id} policy={policy}/>}
        {(view==='training'||view==='evaluation'||view==='figures')&&<Results key={policy.id} policy={policy} policies={policies} view={view} connect={openModels}/>}</Suspense>
      </div></>:unavailable?<Empty title="이 프로젝트에 연결되지 않은 모델입니다" action={<Button kind="primary" onClick={openModels}>모델 폴더 연결</Button>}>
        프로젝트 목록에서 모델을 선택하거나 폴더를 다시 열어 주세요.
      </Empty>:!catalog.loading?<Empty title="모델 파일을 연결하면 구조를 볼 수 있어요" action={<Button kind="primary" onClick={openModels}>모델 폴더 연결</Button>}>기존 실험 결과는 전체 프로젝트에서 바로 볼 수 있어요. 모델 구조를 보려면 ONNX 파일이 있는 폴더를 선택하세요.</Empty>:<Loading/>}
    </main></div>
    {shareOpen&&policy&&policy.id===policyId&&<Suspense fallback={<Loading/>}><ShareDialog key={policy.id} policy={policy} selection={currentSelection} onClose={()=>setShareOpen(false)}/></Suspense>}
    {mobile&&<Dialog title="탐색" onClose={()=>setMobile(false)} drawer className="mobile-navigation">{navigation}</Dialog>}
    {connect&&<Connect initialKind={connectKind} policyId={policyId} onClose={closeConnect} onDone={(id,bundle)=>{
      closeConnect();selectPolicy(id)
      if(bundle){setOpened(id);pageUrl(id,'model');setView('model');setPresentationOpen(false)}
      catalog.reload();tree.reload();policyQuery.reload()
    }}/>}
  </div>;
}

function Connect({policyId,onClose,onDone,initialKind='bundle'}:{initialKind?:string,policyId:string,onClose:()=>void,onDone:(id:string,bundle:boolean)=>void}){
  const [backupBusy,setBackupBusy]=useState(false),[backupNote,setBackupNote]=useState('');
  const [choice,choose]=useState<Choice|null>(null);
  const [hint,setHint]=useState('먼저 폴더를 선택하세요');
  const [picking,setPicking]=useState(false);
  const [kind,setKind]=useState(initialKind);const [path,setPath]=useState('');const [name,setName]=useState('');const [busy,setBusy]=useState(false);const [error,setError]=useState('');const roots=useApi<{paths:string[]}>(kind==='bundle'?null:'/allowed-roots');const inbox=useApi('/inbox');
  const submit=async(event:React.FormEvent)=>{
    event.preventDefault();if(busy||picking||(kind==='bundle'&&!choice))return;setBusy(true);setError('');
    try{const result=await api('/import',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind,path,...(kind==='bundle'?choice:{}),name:name||undefined,policy_id:kind==='bundle'?undefined:policyId||undefined,metadata:name?{name}:{}})});onDone(result.policy_id||result.id,kind==='bundle');}catch(error:any){setError(error.message);}finally{setBusy(false);}
  };
  const browsing=kind==='bundle'&&picking
  return <Dialog title={kind==='bundle'?'모델 폴더 연결':'데이터 연결'} className="mi-connect" onClose={()=>{if(!busy)onClose();}} footer={!(kind==='bundle'&&(!path||browsing))&&<><span className="muted" role="status">{kind==='bundle'?(picking||!choice?hint:'선택한 폴더를 연결합니다'):!path.trim()?'경로를 입력하세요':''}</span><Button kind="primary" type="submit" form="connect-form" disabled={busy||picking||!path.trim()||(kind==='bundle'&&!choice)}>{busy?'연결하는 중…':'연결하기'}</Button></>}>
    <form id="connect-form" className="form-stack" onSubmit={submit}>
    <Select label="자료 종류" value={kind} disabled={busy} onChange={event=>{setPicking(false);choose(null);setPath('');setError('');setKind(event.target.value)}}>
    <option value="bundle">정책 폴더 · 모델 / 설정 / 학습 로그</option>
    <option value="controller">기존 제어기 폴더 · 코드 / 실행 구성</option>
    <option value="csv" disabled={!policyId}>현재 정책에 실행 CSV 연결</option>
    <option value="session">통합 실행 폴더 · 자세 / 신호 / 영상</option>
    <option value="recording">Recorder 실행 기록</option>
    <option value="sensor" disabled={!policyId}>라이다 고도 맵 · NPZ 참고 자료</option>
    </Select>
    {kind==='bundle'?<BundlePicker hint={setHint} disabled={busy} picking={picking} setPicking={setPicking} path={path} change={v=>{setPath(v);setError('')}} choose={choose}/>:
    <label className="input-field"><span>파일 또는 폴더 경로</span><input data-autofocus autoFocus required value={path} onChange={event=>setPath(event.target.value)} placeholder="경로 입력"/></label>}
    {!browsing&&<>
    <label className="input-field"><span>표시 이름 <small>선택</small></span><input value={name} onChange={event=>setName(event.target.value)} placeholder="기록을 구분할 이름"/></label>
    {kind!=='bundle'&&<details className="disclosure"><summary>연결할 수 있는 폴더</summary><ul className="path-list">{roots.data?.paths.map(root=><li key={root}>{root}</li>)}</ul></details>}
    <details className="disclosure"><summary>새 실행 자동 연결</summary><label className="check-control"><input type="checkbox" checked={inbox.data?.enabled||false} onChange={async e=>{try{await api('/inbox',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({enabled:e.target.checked})});inbox.reload();}catch(error:any){setError(error.message);}}}/>지정 폴더의 새 기록을 자동 연결</label><p className="source-path">{inbox.data?.path}</p><p>정책 ID·모델 SHA256을 확인하고 복합 정책은 전체 구성 식별자까지 검증합니다.</p>{inbox.data?.last_error&&<p className="error">{inbox.data.last_error}</p>}</details>
    <details className="disclosure"><summary>자료 백업 · 표시 캐시 관리</summary><p>백업은 정책·원본·실행 기록·북마크·폴더를 포함합니다. 수신과 기록을 종료한 뒤 사용하세요. 복원은 새 자료 폴더에서 진행합니다.</p><div className="backup-controls"><Button disabled={backupBusy} onClick={async()=>{setBackupBusy(true);setBackupNote('백업 파일 준비 중…');try{const r=await fetch('/api/workspace/backup',{method:'POST'});if(!r.ok){const e=await r.json();throw new Error(e.detail);}const blob=await r.blob(),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=r.headers.get('content-disposition')?.match(/filename="?([^";]+)/)?.[1]||'workspace.cvr.zip';a.click();setTimeout(()=>URL.revokeObjectURL(url),60000);setBackupNote('백업 저장 완료');}catch(e:any){setBackupNote(e.message);}finally{setBackupBusy(false);}}}>전체 자료 백업</Button><Button disabled={backupBusy} onClick={async()=>{try{const r=await api('/workspace/cache/prune',{method:'POST'});setBackupNote(`오래된 표시 캐시 ${r.removed}개 정리 · 원본 유지`);}catch(e:any){setBackupNote(e.message);}}}>오래된 표시 캐시 정리</Button></div><p role="status">{backupNote}</p></details>
    <ErrorMessage error={error}/>
    </>}
    </form>
    </Dialog>;
}
