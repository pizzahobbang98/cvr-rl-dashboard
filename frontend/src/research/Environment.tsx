import {useState} from 'react'
import {Settings2} from 'lucide-react'
import {useApi} from '../workspace'
import {D,Popup,CopyLine,Note} from './ui'
import {download} from './ReportPanel'

export function Environment({p}:{p:D}){
 const [open,show]=useState(false)
 const q=useApi<D>(open?'/research/'+encodeURIComponent(p.id)+'/environment':null)
 const d=q.data
 function template(){
  const config={project:p.id,protocol:p.protocol,python:'local-inputs/train-env/bin/python',
    eval_python:'local-inputs/eval-env/bin/python',script:'local-inputs/adapter.py',parameters:[],defaults:{},sources:[],gpu:false,eval_gpu:false}
  download(new Blob([JSON.stringify(config,null,2)],{type:'application/json'}),'runner.'+p.id+'.json')
 }
 return <><button className="rx-btn" onClick={()=>show(true)}><Settings2 size={16}/>실행 환경</button>
  {open&&<Popup title={p.name+' · 실행 환경'} close={()=>show(false)}>
    <Note bad>{q.error}</Note>
    {q.loading&&<p>설정을 확인하는 중…</p>}
    {d&&<>
      <h3>{d.state==='ready'?'실행 파일 확인됨':d.state==='invalid'?'설정을 확인하세요':'연결된 실행 환경 없음'}</h3>
      {d.state==='ready'&&<><dl className="rx-terms">
       <div><dt>학습</dt><dd>{d.train_gpu?'GPU 사용':'CPU'}</dd></div>
       <div><dt>평가</dt><dd>{d.eval_gpu?'GPU 사용':'CPU'}</dd></div>
       <div><dt>Python</dt><dd>{d.separate?'학습과 평가에 각각 지정':'같은 경로 사용'}</dd></div>
       <div><dt>설정 버전</dt><dd><code>{d.revision.slice(0,12)}</code></dd></div>
      </dl><p className="rx-small">파일과 실행 권한을 확인했습니다. 패키지 호환성과 실행 결과는 별도 확인이 필요합니다.</p></>}
      {d.builtin?<p>내장 실행기를 사용합니다. 학습은 로컬 설정의 train_python, 평가는 프로젝트 설정의 native_python을 사용합니다.</p>:
       <details open={d.state!=='ready'}><summary>프로젝트 전용 설정 연결</summary>
        <p>설정 예시를 저장소 루트에 두고 Python 경로, 실행 스크립트와 GPU 설정을 확인한 뒤 터미널에서 연결하세요.</p>
        <button className="rx-btn" onClick={template}>설정 예시 받기</button>
        <CopyLine text={'./research.sh environment '+p.id+' --profile runner.'+p.id+'.json'+(d.state!=='unset'?' --replace':'')}/>
        <p className="rx-small">연결만 진행합니다. 기존 설정을 교체할 때는 대기·실행 중인 작업이 없어야 합니다.</p>
       </details>}
    </>}
    <div className="rx-actions"><button className="rx-btn" disabled={q.loading} onClick={q.reload}>다시 확인</button></div>
  </Popup>}
 </>
}
