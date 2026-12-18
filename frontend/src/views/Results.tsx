import {useEffect,useState} from 'react';
import {ArrowUpRight,Search,SlidersHorizontal} from 'lucide-react';
import {Dict,fmt} from '../api';
import TrainingLogs from './TrainingLogs';
import Figures from './Figures';
import Chart from '../Chart';
import SignalBoard from '../components/SignalBoard';
import SignalLibrary from '../components/SignalLibrary';
import {Facts,Settings} from '../components/Readable';
import {human,readable} from '../present';
import {useViewState} from '../viewState';
import {defaultMetrics,qs,useApi} from '../workspace';
import {Button,Dialog,Downloads,Empty,ErrorMessage,JsonBlock,Loading,Notice,Section,Select,SignalPicker} from '../components/ui';

export default function Results({policy,policies,view,connect}:{policy:Dict,policies:Dict[],view:'training'|'evaluation'|'figures',connect:()=>void}){
  const training:Dict[]=policy.runs?.filter((run:Dict)=>run.kind==='training')||[];
  const defaultRun=training.find(run=>run.axis==='update')||training[0];
  const [runId,setRunId]=useViewState<string>(policy.id,'trainingRun','');const run=training.find(run=>run.id===runId)||defaultRun||null;
  const [metrics,setMetrics]=useViewState<{run:string,names:string[]}>(policy.id,'trainingMetrics',{run:'',names:[]});const selected=metrics.run===run?.id?metrics.names:defaultMetrics(run);
  const [picker,setPicker]=useState(false);const [settings,setSettings]=useState(false);const [comparison,setComparison]=useState(false);
  const [libraryOpen,setLibraryOpen]=useState(false);
  const labels=Object.fromEntries((run?.signals||[]).map((s:Dict)=>[s.name,s.display_name||s.name]));
  const data=useApi(view==='training'&&run&&selected.length?`/runs/${run.id}/signals?fields=${encodeURIComponent(selected.join(','))}`:null);
  const records:Dict[]=policy.evaluations||[];
  const groups=[...new Set<string>(records.map(record=>record.protocol.condition_id))];
  const preferred=records.find(record=>record.protocol.checkpoint_matches_selected&&record.protocol.physics_probe?.static_friction===1)||records.find(record=>record.protocol.checkpoint_matches_selected)||records[0];
  const [conditionId,setConditionId]=useViewState<string>(policy.id,'evalCondition','');const condition=groups.includes(conditionId)?conditionId:preferred?.protocol.condition_id||'';
  const group=records.filter(record=>record.protocol.condition_id===condition);
  const names=[...new Set<string>(group.flatMap(record=>Object.keys(record.metrics)))];
  const [metricId,setMetricId]=useViewState<string>(policy.id,'evalMetric','');const metric=names.includes(metricId)?metricId:names.find(name=>/settled|relaunch|reward/.test(name))||names[0]||'';
  const metricLabels=Object.fromEntries(Object.entries(policy.evaluation_labels||{}).map(([key,value]:any)=>[key,value.display_name]));const metricLabel=metricLabels[metric]||metric;
  const evaluation=group.filter(record=>typeof record.metrics[metric]==='number');
  useEffect(()=>{if(run&&runId!==run.id)setRunId(run.id);if(run&&metrics.run!==run.id)setMetrics({run:run.id,names:selected});},[run?.id]);
  useEffect(()=>{if(condition&&conditionId!==condition)setConditionId(condition);if(metric&&metricId!==metric)setMetricId(metric);},[condition,metric]);
  const [detail,setDetail]=useState<Dict|null>(null);
  const groupLabel=(id:string)=>records.find(record=>record.protocol.condition_id===id)?.protocol.condition_label||id;
  const exportHref=(format:string)=>`/api/runs/${run?.id}/export?${qs({env:'learner',episode:'0',fields:selected.join(','),format})}`;
  const logView=view==='training'&&policy.bundle?.other_logs?.length?<TrainingLogs key={policy.id} policy={policy} policies={policies}/>:null;
  if(logView&&!training.length)return <div className="view-stack">{logView}</div>;
  if(view==='figures')return <Figures policy={policy}/>;
  return <div className="view-stack">
    {view==='training'?<>{logView}<div className="context-row"><Select label="학습 기록" value={run?.id||''} onChange={event=>setRunId(event.target.value)}><option value="">기록 선택</option>{training.map(run=><option key={run.id} value={run.id}>{run.name}</option>)}</Select><span className="context-summary">{run?.axis==='elapsed_seconds'?'경과 시간':'Learner update'}{run&&` · ${fmt(run.rows)}개 시점`}</span><Button kind="quiet" onClick={()=>setSettings(true)}>학습 설정<ArrowUpRight size={14}/></Button></div><ErrorMessage error={data.error} retry={data.reload}/>
      {run?<Section title="학습 지표" meta={run.axis==='elapsed_seconds'?'경과 초 기준 · 기록된 원본 집계':'업데이트 기준 · 기록된 원본 집계'} action={<><Button onClick={()=>setPicker(true)}><SlidersHorizontal size={15}/>지표 선택<span className="button-count">{selected.length}</span></Button><Downloads href={exportHref}/></>}>

        {data.loading&&!data.data?<Loading/>:data.data?.points?.length?<><SignalBoard key={run.id} run={run} points={data.data.points} fields={selected} allowTimeAxis={false}/><details className="analysis-catalog" onToggle={e=>setLibraryOpen(e.currentTarget.open)}><summary>전체 학습 지표에서 찾기 <span>{run.signals?.length||0}개 · 분류·검색</span></summary>{libraryOpen&&<SignalLibrary key={run.id} run={run} training/>}</details></>:<Empty title="학습 지표를 선택하세요" action={<Button onClick={()=>setPicker(true)}>지표 선택</Button>}/>}
        {policy.training_note&&<Notice>{policy.training_note}</Notice>}<div className="section-foot"><span>{fmt(data.data?.source_count)}개 원본 시점</span><span>{run.axis==='elapsed_seconds'?'Elapsed seconds':'Learner update'} · 내보내기는 원본 값</span></div>
        {data.data?.points?.length>0&&<details className="disclosure"><summary>최근 기록의 원본 값</summary><div className="table-scroll"><table><thead><tr><th scope="col">{run.axis==='elapsed_seconds'?'경과 초':'Update'}</th>{selected.map(name=><th scope="col" key={name}>{labels[name]||name}</th>)}</tr></thead><tbody>{data.data?.points.slice(-10).map((point:any[],i:number)=><tr key={i}><td>{fmt(point[0])}</td>{selected.map((name,index)=><td key={name} className="numeric">{fmt(point[index+2])}</td>)}</tr>)}</tbody></table></div></details>}
      </Section>:<Empty title="연결된 학습 로그가 없습니다" action={<Button onClick={connect}>학습 기록 연결</Button>}>TensorBoard 로그가 포함된 정책 폴더를 연결하세요.</Empty>}
    </>:<><div className="context-row"><Select label="평가 조건" value={condition} onChange={event=>setConditionId(event.target.value)}>{groups.length?groups.map(id=><option key={id} value={id}>{groupLabel(id)}</option>):<option value="">평가 기록 없음</option>}</Select>{names.length>0&&<Select label="평가 지표" value={metric} onChange={event=>setMetricId(event.target.value)}>{names.map(name=><option key={name} value={name}>{metricLabels[name]||name}</option>)}</Select>}<Button kind="quiet" onClick={()=>setComparison(true)}>설정 비교<ArrowUpRight size={14}/></Button></div>
      {evaluation.length?<><Section title="조건별 평가" meta={policy.kind==='comparison'?'같은 지형·시작 난수·성공 기준 · 전체 실행 구성 차이 포함':'동일한 체크포인트·task·물리 조건의 평가 seed'} action={<Downloads href={format=>`/api/policies/${policy.id}/evaluation-plot?${qs({condition,metric,format})}`} formats={['svg','pdf']}/>}>
        <div className="evaluation-summary"><div><span>{policy.kind==='comparison'?'조건별 평가 횟수':'평균'}</span><strong>{policy.kind==='comparison'?`${group[0]?.trials||'—'}회 / 버전`:fmt(evaluation.reduce((sum,record)=>sum+record.metrics[metric],0)/evaluation.length)}</strong></div><p><strong>{evaluation.length}개</strong> {policy.kind==='comparison'?'정책 버전':'평가 seed'} · {metricLabel}</p></div>
        {!group[0]?.protocol.checkpoint_matches_selected&&<Notice>선택한 정책과 다른 체크포인트의 참고 평가입니다.</Notice>}
        <Chart points={evaluation.map(record=>[String(policy.kind==='comparison'?record.name:record.seed),0,record.metrics[metric]])} names={[metric]} labels={metricLabels} height={300} bar/>
        <details className="disclosure"><summary>평가 집계 기준</summary><p>독립 학습 seed 수가 확인되지 않아 학습 반복에 대한 신뢰구간을 표시하지 않습니다. 평가 조건의 전체 원본은 아래 기록을 선택해 확인하세요.</p></details>
      </Section><Section title="평가 기록" meta={`${evaluation.length}개 결과`} action={<a className="btn secondary" href={`/api/policies/${policy.id}/export`} download>결과 묶음</a>}><div className="table-scroll"><table><thead><tr><th scope="col">기록</th><th scope="col">{policy.kind==='comparison'?'시작 난수군':'Seed'}</th><th scope="col">환경 수</th><th scope="col" className="numeric">{metricLabel}</th></tr></thead><tbody>{group.map(record=><tr key={record.id}><td><button className="table-link" onClick={()=>setDetail(record)}>{record.name}</button></td><td>{record.seed}</td><td>{fmt(record.protocol.envs)}</td><td className="numeric">{fmt(record.metrics[metric])}</td></tr>)}</tbody></table></div></Section></>:<Empty title="별도 평가 결과가 없습니다">실행 기록만으로 성공률이나 평가 결과를 만들지 않습니다.</Empty>}
    </>}
    {picker&&run&&<SignalPicker signals={run.signals} selected={selected} onChange={names=>setMetrics({run:run.id,names})} onClose={()=>setPicker(false)}/>}
    {settings&&<Dialog title="학습 설정" drawer onClose={()=>setSettings(false)}><h3>학습 알고리즘</h3><Facts value={policy.config.agent?.algorithm}/><h3>신경망</h3><Facts value={policy.config.agent?.policy}/><h3>학습 진행</h3><Facts value={policy.config.agent} keys={['num_steps_per_env','max_iterations','seed','empirical_normalization']}/><h3>학습 환경의 변화</h3><Settings value={policy.config.environment?.curriculum}/><Settings value={policy.config.environment?.terminations}/></Dialog>}
    {detail&&<Dialog title="평가 기록 상세" drawer onClose={()=>setDetail(null)}><h3 className="detail-title">{detail.name}</h3><dl className="property-list"><div><dt>Seed</dt><dd>{detail.seed}</dd></div><div><dt>Checkpoint</dt><dd>{detail.protocol.checkpoint?.split('/').pop()||'미명시'}</dd></div></dl><h4>평가 조건</h4><Facts value={detail.protocol} keys={["task","envs","checkpoint_matches_selected","condition_label"]}/><h4>측정 결과</h4><Facts value={detail.metrics}/></Dialog>}
    {comparison&&<Comparison policy={policy} policies={policies} onClose={()=>setComparison(false)}/>}
  </div>;
}

function Comparison({policy,policies,onClose}:{policy:Dict,policies:Dict[],onClose:()=>void}){
 const [other,setOther]=useState(''),[search,setSearch]=useState('');const result=useApi(other?`/policies/${other}`:null);const b=result.data;
 const basic=(p:Dict)=>[{key:'알고리즘',value:p.algorithm},{key:'입력 크기',value:p.inputs?.map((v:Dict)=>v.shape?.join(' × ')).join(' / ')},{key:'출력 크기',value:p.outputs?.map((v:Dict)=>v.shape?.join(' × ')).join(' / ')},{key:'제어 간격 (초)',value:p.control_dt},...['learning_rate','gamma','lam','clip_param','entropy_coef','num_learning_epochs','num_mini_batches'].map(k=>({key:human(k),value:p.config?.agent?.algorithm?.[k]})),...['actor_hidden_dims','critic_hidden_dims','activation'].map(k=>({key:human(k),value:p.config?.agent?.policy?.[k]}))];
 const aRows=basic(policy),bRows=b?basic(b):[];const rows=aRows.map((r,i)=>({key:r.key,a:readable(r.value),b:readable(bRows[i]?.value)})).filter(r=>r.a!==r.b&&r.key.includes(search));
 return <Dialog title="정책 설정 비교" onClose={onClose} className="wide-dialog"><Select label="비교할 정책" value={other} onChange={e=>setOther(e.target.value)}><option value="">정책 선택</option>{policies.filter(p=>p.id!==policy.id).map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</Select><p>입력·출력·제어 주기와 핵심 학습 설정의 차이를 비교합니다. 성능 비교는 같은 평가 조건의 결과로 확인하세요.</p><ErrorMessage error={result.error}/>{b&&<><label className="search-box"><Search size={15}/><input aria-label="설정 차이 검색" placeholder="학습률, 입력 크기…" value={search} onChange={e=>setSearch(e.target.value)}/></label>{rows.length?<div className="table-scroll"><table><thead><tr><th>설정</th><th>{policy.name}</th><th>{b.name}</th></tr></thead><tbody>{rows.map(r=><tr key={r.key}><td>{r.key}</td><td>{r.a}</td><td>{r.b}</td></tr>)}</tbody></table></div>:<p className="muted">확인한 핵심 설정에서 차이가 없습니다. 전체 환경 설정이 같다는 뜻은 아닙니다.</p>}</>}</Dialog>;
}
