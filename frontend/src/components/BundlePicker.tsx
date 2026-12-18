import {useEffect,useState} from 'react'
import FolderChooser from './FolderChooser'
import {RefreshCw} from 'lucide-react'
import {api,Dict} from '../api'
import {Button,ErrorMessage,Select} from './ui'

export type Choice={model?:string,revision:string,selection?:string}
const groups=[
  ['models','ONNX 모델'],['checkpoints','체크포인트 후보'],['settings','설정'],
  ['logs','TensorBoard 로그'],['other_logs','CSV · JSONL 로그'],['evaluations','평가 파일 후보'],
]
function size(n:number){
  return n<1024?n+' B':n<1048576?(n/1024).toFixed(1)+' KiB':(n/1048576).toFixed(1)+' MiB'
}
function Files({group,items,title}:{group:string,items:Dict[],title:string}){
  const [all,setAll]=useState(false)
  if(!items.length)return null
  return <details className="mi-files" open={['models','settings','logs','other_logs','checkpoints'].includes(group)}>
    <summary>{title} <b>{items.length}</b></summary>
    {(all?items:items.slice(0,4)).map(f=><div key={f.name}><span>{f.name}{f.role==='config'&&' · 목록만'}</span><small>{size(f.size)}</small></div>)}
    {!all&&items.length>4&&<Button kind="quiet" onClick={()=>setAll(true)}>나머지 {items.length-4}개 보기</Button>}
  </details>
}

type Props={hint:(text:string)=>void,path:string,change:(s:string)=>void,choose:(s:Choice|null)=>void,disabled:boolean,picking:boolean,setPicking:(value:boolean)=>void}
export default function BundlePicker({hint,path,change,choose,disabled,picking,setPicking}:Props){
  const [info,show]=useState<Dict>(),[selected,select]=useState(''),[tick,refresh]=useState(0)
  const [error,fail]=useState(''),[progress,loading]=useState(false)
  const [selection,setSelection]=useState<string>()
  const params=new URLSearchParams(location.search)
  const fromProject=!!(params.has('connect')&&params.get('project')&&params.get('source')&&params.get('version'))
  function usePath(next:string,key?:string){
    choose(null);select('');show(undefined);fail('');setSelection(key);change(next);refresh(t=>t+1)
  }
  useEffect(()=>{
    const pid=params.get('project'),key=params.get('source'),version=params.get('version')
    if(!pid||!key||!version||!params.has('connect'))return
    const request=new AbortController()
    setPicking(true)
    api('/research-folders/'+encodeURIComponent(pid)+'/open',{method:'POST',headers:{'Content-Type':'application/json'},
      signal:request.signal,body:JSON.stringify({key,version})})
      .then(result=>{if(!request.signal.aborted)usePath(result.path,result.selection)})
      .catch(e=>{if(!request.signal.aborted)fail(e.message)})
      .finally(()=>{if(!request.signal.aborted)setPicking(false)})
    return ()=>request.abort()
  },[])
  useEffect(()=>{
    if(!path){loading(false);return}
    const controller=new AbortController()
    loading(true)
    const id=setTimeout(async()=>{
      try{
        const result=await api('/import/preview',{method:'POST',signal:controller.signal,
          headers:{'Content-Type':'application/json'},body:JSON.stringify({path,selection})})
        if(controller.signal.aborted)return
        show(result)
        if(result.models.length===1){const model=result.models[0].name;select(model);choose({model,revision:result.revision,selection})}
        else if(!result.models.length&&['settings','checkpoints','logs','evaluations','other_logs'].some(k=>result[k].length))choose({revision:result.revision,selection})
      }catch(e:any){if(!controller.signal.aborted)fail(e.message)}
      finally{if(!controller.signal.aborted)loading(false)}
    },0)
    return ()=>{clearTimeout(id);controller.abort()}
  },[path,tick,choose,selection])
  useEffect(()=>{
    hint(picking?'폴더를 선택하거나 취소하세요':error?'폴더를 다시 확인하세요':!path?'먼저 폴더를 선택하세요':
      progress||!info?'파일 확인 중…':info.models.length>1&&!selected?'분석할 ONNX 모델을 선택하세요':'연결할 파일이 없습니다')
  },[picking,error,path,progress,info,selected,hint])
  return <fieldset className="mi-picker" disabled={disabled}>
    <FolderChooser purpose="bundle" startOpen={!fromProject} path={path} busy={picking} setBusy={setPicking} onError={fail}
      onChoose={entry=>usePath(entry.path,entry.selection)}/>
    {path&&!picking&&<div className="mi-path">
      <label className="input-field"><span>선택한 모델 폴더</span><input readOnly value={path} title={path}/></label>
      <Button aria-label="파일 다시 확인" onClick={()=>usePath(path,selection)}><RefreshCw size={15}/></Button>
    </div>}
    {progress&&<span role="status">파일 확인 중…</span>}
    <ErrorMessage error={error}/>
    {info&&!picking&&<div className="mi-preview">
      <strong>연결할 파일 미리보기</strong>
      {info.models.length>1&&<Select label="분석할 ONNX 모델" value={selected} onChange={e=>{
        const model=e.target.value;select(model);choose(model?{model,revision:info.revision,selection}:null)
      }}><option value="">파일을 선택하세요</option>{info.models.map((m:Dict)=><option key={m.name}>{m.name}</option>)}</Select>}
      {groups.map(([group,title])=><Files key={group} group={group} items={info[group]} title={title}/>)}
      {!info.models.length&&<p className="muted">{['settings','checkpoints','logs','evaluations','other_logs'].some(k=>info[k].length)?
        'ONNX가 없어 신경망 구조는 표시할 수 없습니다.':'연결할 모델, 설정 또는 학습 기록이 없습니다.'}</p>}
      {!!(info.checkpoints.length+info.other_logs.length)&&<p className="muted">CSV · JSONL은 학습 과정에서 열 수 있습니다. 체크포인트는 실행하지 않습니다.</p>}
      {info.models.length>1&&!!(info.logs.length+info.evaluations.length)&&<p className="muted">모델이 여러 개라 학습 로그와 평가 결과는 자동 연결하지 않습니다.</p>}
      {info.models.length<=1&&info.logs.length>info.log_limit&&<p>TensorBoard 로그는 앞 {info.log_limit}개만 읽습니다.</p>}
    </div>}
  </fieldset>
}
