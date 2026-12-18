import {Dict as D,fmt} from '../api'
import {useApi} from '../workspace'
import {compatible,latest,resolveLink} from '../research/workflow'

export default function LinkedRun({project,policy,trial}:{project:string,policy:string,trial:string}){
  const {data:p,error}=useApi('/research/'+encodeURIComponent(project))
  if(!p)return error?<p role="alert">{error}</p>:null
  const found=resolveLink(p,policy,trial)
  if(!found)return <p>연결된 실행 기록을 다시 확인하세요.</p>
  const {source,run,eligible}=found
  const pinned=p.experiments.find((e:D)=>e.id===p.pinned_baseline&&compatible(source,e))
  const other=pinned||latest(p,source)
  const plan=(mode:string)=>'?'+new URLSearchParams({project,tab:'runs',fromModel:policy,experiment:source.id,
    generation:p.generation||'',trial,plan:mode})
  return <div className="mi-run">
    <div className="mi-line"><strong>{source.name} · {run.seed==null?'시드 미기록':'학습 시드 '+run.seed}</strong>
      {run.steps!=null&&<span>{fmt(run.steps)} 스텝</span>}
      {run.checkpoint&&<code>실행 체크포인트 {run.checkpoint.slice(0,12)}</code>}
    </div>
    <div className="mi-line">
      {eligible&&<><a href={plan('finetune')}>추가 학습 계획</a><a href={plan('evaluate')}>재평가 계획</a></>}
      {other&&<a href={'?'+new URLSearchParams({project,tab:'compare',a:other.id,b:source.id})}>실험 비교 · 전체 시드</a>}
    </div>
    {!eligible&&<p className="muted">실행에 저장된 체크포인트와 학습 시드가 있어야 계획을 열 수 있습니다.</p>}
    <details><summary>연결한 실행의 평가 결과 · 전체 시행 평균</summary>
      <div className="table-scroll"><table><thead><tr><th>조건</th><th>시행</th>
        {p.metrics.map((m:D)=><th key={m.key}>{m.name} {m.unit}</th>)}</tr></thead>
        <tbody>{Object.entries(run.summary).map(([condition,s]:[string,any])=>
          <tr key={condition}><th>{condition}</th><td>{s.n}</td>
            {p.metrics.map((m:D)=><td key={m.key}>{fmt(s.metrics[m.key])}</td>)}</tr>)}</tbody>
      </table></div>
      <p className="muted">조기 종료한 시행도 포함합니다. 모델 간 차이는 실험 비교에서 같은 조건끼리 확인하세요.</p>
    </details>
  </div>
}
