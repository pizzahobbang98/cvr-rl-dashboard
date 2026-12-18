import LinkedRun from './LinkedRun'
import {useState} from 'react'
import {Link2} from 'lucide-react'
import {api,Dict} from '../api'
import {useApi} from '../workspace'
import {Button,Dialog,ErrorMessage,Select} from '../components/ui'

function LinkEditor({projects,policy,close,refresh}:{projects:Dict[],policy:Dict,close:()=>void,refresh:()=>void}){
  const home=new URLSearchParams(location.search).get('project')
  const find=(pid:string)=>projects.find(p=>p.id===pid)?.model_links?.find((l:Dict)=>l.policy_id===policy.id)
  const [pid,choose]=useState(projects.find(p=>p.id===home)?.id||'')
  const initial=find(pid)
  const [exp,experiment]=useState(initial?.experiment||''),[tid,trial]=useState(initial?.trial||''),[file,checkpoint]=useState(initial?.checkpoint||'')
  const [busy,working]=useState(false),[error,fail]=useState('')
  const query=useApi(pid?'/research/'+encodeURIComponent(pid):null)
  const project=query.data
  const current=project?.model_links?.find((l:Dict)=>l.policy_id===policy.id)
  const options:Dict[]=project?.experiments||[]
  const jobs:Dict[]=options.find(e=>e.id===exp)?.jobs.filter((j:Dict)=>j.state==='done')||[]
  const run=jobs.find(j=>j.id===tid)
  const sha=run?.checkpoint||run?.reported_checkpoint
  const files:Dict[]=policy.bundle?.checkpoints||[]
  async function submit(unlink=false){
    if(!project||project.id!==pid||busy)return
    working(true);fail('')
    try{
      await api('/research/'+encodeURIComponent(pid)+'/models',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({revision:project.revision,policy_id:policy.id,model_sha256:policy.model_source?.sha256,
          experiment:exp||null,trial:tid||null,checkpoint:file||null,unlink})})
      refresh();close()
    }catch(e:any){fail(e.message)}finally{working(false)}
  }
  return <Dialog title="프로젝트 연결" onClose={()=>{if(!busy)close()}} footer={<>
    {current&&<Button disabled={busy} onClick={()=>submit(true)}>연결 해제</Button>}
    <Button kind="primary" disabled={busy||!project||query.loading||!!(exp&&!options.some(e=>e.id===exp)||tid&&!run||file&&!files.some(f=>f.name===file))} onClick={()=>submit()}>
      {busy?'확인 중…':current?'연결 변경':'연결 저장'}</Button></>}>
    <fieldset disabled={busy} className="mi-picker">
      <strong>{policy.name}</strong>
      <Select label="프로젝트" value={pid} onChange={e=>{const old=find(e.target.value)
        choose(e.target.value);experiment(old?.experiment||'');trial(old?.trial||'');checkpoint(old?.checkpoint||'');fail('')}}>
        <option value="">프로젝트 선택</option>{projects.map(p=><option key={p.id} value={p.id}>{p.name} · {p.id.slice(0,8)}</option>)}
      </Select>
      {current&&<p className="muted">현재 연결　{current.experiment_name||'프로젝트만'} {current.seed!=null&&'· 시드 '+current.seed} {current.checkpoint}</p>}
      {project&&<Select label="실험" value={exp} onChange={e=>{experiment(e.target.value);trial('');checkpoint('');fail('')}}>
        <option value="">프로젝트만 연결</option>{options.map(o=><option key={o.id} value={o.id}>{o.name} · {o.id.slice(0,8)}</option>)}
      </Select>}
      {exp&&<Select label="완료한 실행" value={tid} onChange={e=>{trial(e.target.value);checkpoint('');fail('')}}>
        <option value="">{jobs.length?'실험만 연결':'완료한 실행 없음'}</option>
        {jobs.map(j=><option key={j.id} value={j.id}>학습 시드 {j.seed} · {j.id.slice(0,8)}</option>)}
      </Select>}
      {tid&&sha&&files.length>0&&<Select label="기록과 비교할 체크포인트" value={file} onChange={e=>{checkpoint(e.target.value);fail('')}}>
        <option value="">파일 비교 없이 연결</option>{files.map(f=><option key={f.name}>{f.name}</option>)}
      </Select>}
      {tid&&<p className="muted">{!sha?'실행 기록에 체크포인트 해시가 없습니다.':!files.length?'폴더에서 체크포인트를 찾지 못했습니다.':
        '기록된 SHA-256　'+sha.slice(0,12)+'…'}</p>}
      {file?<p>선택한 파일과 실행 기록의 해시를 대조합니다. ONNX를 이 파일에서 내보냈는지는 확인할 수 없습니다.</p>:
        <p className="muted">직접 지정한 연결로 저장합니다. 학습이나 평가는 실행되지 않습니다.</p>}
      <ErrorMessage error={error||query.error}/>
    </fieldset>
  </Dialog>
}

export default function ModelLinks({policy,onLinksChanged}:{policy:Dict,onLinksChanged:()=>void}){
  const [editing,edit]=useState(false)
  const query=useApi<Dict[]>('/research'),projects=query.data||[]
  const from=new URLSearchParams(location.search).get('project')
  const links=projects.filter(p=>!from||from===p.id).flatMap(p=>(p.model_links||[]).filter((l:Dict)=>l.policy_id===policy.id).map((l:Dict)=>({p,l})))
  return <div className="mi-links">
    <div className="mi-line">
      <Button onClick={()=>edit(true)} disabled={!projects.length}><Link2 size={15}/>{links.length?'연결 관리':'프로젝트 연결'}</Button>
      {!query.loading&&!projects.length&&!query.error&&<a href="?">프로젝트 만들기</a>}
      {links.map(({p,l})=><a href={'?project='+encodeURIComponent(p.id)+'&tab=runs'+(l.experiment?'&experiment='+encodeURIComponent(l.experiment):'')} key={p.id}>
        {p.name}{l.experiment_name&&' / '+l.experiment_name}{l.seed!=null&&' / 시드 '+l.seed}
        <span>{l.matched_to?(l.matched_to==='reported'?'제출된 해시 일치':'체크포인트 해시 일치')+' · '+l.checkpoint:'직접 지정'}</span>
      </a>)}
    </div>
    {links.some(({l})=>l.matched_to)&&<p className="muted">체크포인트 파일과 실행 기록의 해시가 같습니다. ONNX 변환 출처는 미확인입니다.</p>}
    {links.filter(({l})=>l.trial).map(({p,l})=><LinkedRun key={p.id+l.trial+p.revision} project={p.id} trial={l.trial} policy={policy.id}/>)}
    <ErrorMessage error={query.error} retry={query.reload}/>
    {editing&&<LinkEditor projects={projects} policy={policy} refresh={()=>{query.reload();onLinksChanged()}} close={()=>edit(false)}/>}
  </div>
}
