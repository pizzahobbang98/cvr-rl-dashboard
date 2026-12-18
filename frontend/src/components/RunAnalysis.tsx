import {useEffect,useMemo,useRef,useState} from 'react';
import {Maximize2,Plus,SlidersHorizontal} from 'lucide-react';
import {Dict,fmt} from '../api';
import {PlotView,questionCatalog,questions,rangeQuery,ViewRange} from '../analysis';
import {useViewState} from '../viewState';
import {qs,useApi} from '../workspace';
import SignalBoard from './SignalBoard';
import SignalLibrary from './SignalLibrary';
import {Button,Dialog,ErrorMessage,Select,SignalPicker} from './ui';
import {jointOptions,nearestPoint} from '../signals';

type Props={run:Dict,env:string,episode:string,step:number,playing:boolean,jointName:string,onStep:(n:number)=>void,
 axis:'time'|'step',range:ViewRange,rangeMode:string,onRange:(r:ViewRange)=>void,onAll:()=>void,onFocus:()=>void,
 clip?:ViewRange,onClip:()=>void,referenceStep?:number,onReference:(n:number|undefined)=>void,
 restore?:{id:number,focus:Dict},onContext:(value:{fields:string[],inspection:Dict|null,display:Dict})=>void,onJoint?:(name:string)=>void};
export default function RunAnalysis({run,env,episode,step,playing,jointName,onStep,axis,range,rangeMode,onRange,onAll,onFocus,clip,onClip,referenceStep,onReference,onContext,onJoint,restore}:Props){
 const availability=useApi(`/runs/${run.id}/availability?${qs({env,episode,revision:run.revision||0})}`);
 const analysisRun=useMemo(()=>{if(!availability.data)return run;const valid=new Set(availability.data.channels.filter((s:Dict)=>s.valid_count>0).map((s:Dict)=>s.name));return {...run,signals:run.signals.filter((s:Dict)=>valid.has(s.name))};},[run,availability.data]);
 const available=useMemo(()=>questions(analysisRun,jointName),[analysisRun,jointName]);
 const [preferences,setPreferences]=useViewState<Dict>(run.policy_id,'analysis',{questionId:'',custom:null,smoothing:0,columns:'2'});
 const questionId=preferences.questionId,custom=preferences.custom as string[]|null;
 const setQuestionId=(v:string|((old:string)=>string))=>setPreferences(old=>({...old,questionId:typeof v==='function'?v(old.questionId):v}));
 const setCustom=(custom:string[]|null)=>setPreferences(old=>({...old,custom}));
 const smoothing=preferences.smoothing??0,columns=preferences.columns||'2';
 const setSmoothing=(smoothing:number)=>setPreferences(old=>({...old,smoothing})),setColumns=(columns:string)=>setPreferences(old=>({...old,columns}));
 const [picker,setPicker]=useState(false);
 const [readout,setReadout]=useState(false),[help,setHelp]=useState(false),[catalog,setCatalog]=useState(false);
 const [topics,setTopics]=useState(false),[expandRequest,setExpandRequest]=useState(0);
 const [inspectStep,setInspectStep]=useState(step);
 const callbacks=useRef(onContext);callbacks.current=onContext;
 const previousJoint=useRef(jointName);
 useEffect(()=>{if(previousJoint.current===jointName)return;previousJoint.current=jointName;if(!jointName)return;setQuestionId(current=>jointName==='__body__'?'motion':current==='actuation'?'actuation':'tracking');setCustom(null);},[jointName]);
 useEffect(()=>{if(!restore)return;setCustom(restore.focus.fields||[]);setSmoothing(restore.focus.smoothing??0);setColumns(restore.focus.columns||'2');},[restore?.id]);
 useEffect(()=>{const timer=setTimeout(()=>setInspectStep(step),120);return ()=>clearTimeout(timer);},[step]);
 const question=available.find(q=>q.id===questionId)||available[0];
 const quick=available.filter((q,i)=>i<3||q.id===question?.id),allTopics=questionCatalog(analysisRun,jointName),joints=jointOptions(analysisRun);
 const missingJoint=!custom&&['tracking','actuation'].includes(question?.id||'')&&!!jointName&&jointName!=='__body__'&&!joints.some((j:Dict)=>j.name===jointName);
 const missingFields=(custom||[]).filter(n=>!analysisRun.signals.some((s:Dict)=>s.name===n));
 const fields=(missingJoint?[]:custom||question?.fields||[]).filter(n=>analysisRun.signals.some((s:Dict)=>s.name===n)).slice(0,16),fieldsKey=fields.join(',');
 const data=useApi(fields.length?`/runs/${run.id}/signals?${qs({env,episode,fields:fieldsKey,limit:10000,revision:run.revision||0})}`:null);
 const inspection=useApi(fields.length&&!playing?`/runs/${run.id}/inspect?${qs({env,episode,fields:fieldsKey,step:inspectStep,revision:run.revision||0,reference_step:referenceStep,...rangeQuery(range,axis)})}`:null);
 useEffect(()=>callbacks.current({fields,inspection:inspection.data,display:{smoothing,columns}}),[fieldsKey,inspection.data,smoothing,columns]);
 const view:PlotView={range,onRange,onReset:onAll,referenceStep,height:columns==='1'?360:columns==='3'?250:280,readout:inspection.data||undefined};
 const cursorValue=axis==='time'?nearestPoint(data.data?.points||[],step)?.[1]:step;
 const outside=cursorValue!=null&&(cursorValue<range[0]-1e-8||cursorValue>range[1]+1e-8);
 const choose=(id:string)=>{setQuestionId(id);setCustom(null);};
 return <section className={`run-analysis columns-${columns}`} aria-label="상황과 신호 분석">
  <div className="question-bar"><div className="question-tabs" role="group" aria-label="확인할 질문">{quick.map(q=><button key={q.id} aria-pressed={!custom&&q.id===question?.id} onClick={()=>choose(q.id)}>{q.label}</button>)}<Select label="분석 주제" value={custom?'custom':question?.id||''} onChange={e=>choose(e.target.value)}>{custom&&<option value="custom">직접 선택 · {fields.length}개</option>}{available.map(q=><option key={q.id} value={q.id}>{q.label} · {q.fields.length}개 신호</option>)}</Select></div><div className="question-actions"><Select label="그래프 배치" value={columns} onChange={e=>setColumns(e.target.value)}><option value="1">1열 크게</option><option value="2">2열</option><option value="3">3열</option></Select><Button onClick={()=>setExpandRequest(v=>v+1)} disabled={!fields.length}><Maximize2 size={14}/>그래프 크게</Button><Button onClick={()=>setPicker(true)}><Plus size={14}/>신호 선택</Button></div></div>
  {missingFields.length>0&&<p className="notice">이 실행에 없는 선택 신호 {missingFields.length}개는 표시하지 않습니다. 신호 선택에서 바꿀 수 있습니다.</p>}
  {missingJoint&&<p className="notice">이 실행에는 선택한 관절({jointName})이 없습니다. 확인할 부위에서 다시 선택하세요.</p>}
  <div className="question-help"><p>{custom?'직접 선택한 신호를 같은 시각·구간으로 확인합니다.':question?.help}</p><div><button aria-expanded={help} onClick={()=>setHelp(v=>!v)}>읽는 방법</button><button onClick={()=>setTopics(true)}>준비된 분석 항목 {allTopics.length}종</button></div></div>
  {availability.data&&<details className="record-availability"><summary><span className="availability-dot"/>이 실행의 데이터 <strong>기록 {availability.data.recorded}개 · 계산 {availability.data.derived}개</strong>{availability.data.empty>0&&<span>값 없는 열 {availability.data.empty}개</span>}</summary><div><p>그래프는 실제 값이 있는 채널만 표시합니다. ‘시점 결측’은 현재 표본에만 값이 없는 경우입니다. 계산값은 기록된 원본으로 계산하며 신호 설명에서 근거를 확인합니다.</p><p>수치 비교의 ‘—’는 기준점 미지정 또는 비교할 값이 없다는 뜻입니다. 추가 수집은 새 실행부터 적용되며 과거의 없는 값을 채우지 않습니다.</p>{run.metadata?.missing?.length>0&&<p><strong>이 실행에서 따로 기록하지 않은 자료:</strong> {run.metadata.missing.join(' · ')}</p>}{availability.data.empty>0&&<p>값 없는 열은 기본 주제에서 제외했습니다. {availability.data.channels.filter((s:Dict)=>s.status==='empty').map((s:Dict)=>run.signals.find((r:Dict)=>r.name===s.name)?.display_name||s.name).join(' · ')}</p>}</div></details>}
  {!custom&&['tracking','actuation'].includes(question?.id||'')&&joints.length>0&&onJoint&&<div className="analysis-joint-choice"><Select label="분석 관절" value={jointName&&jointName!=='__body__'?jointName:joints[0].name} onChange={e=>onJoint(e.target.value)}>{joints.map(j=><option key={j.name} value={j.name}>{j.label}</option>)}</Select><span>같은 관절의 기록과 적용 목표를 확인합니다.</span></div>}
  {help&&<div className="reading-guide"><p><strong>{question?.help}</strong></p><p>{question?.caution}</p><ol><li>영상·이벤트·그래프에서 관심 시점을 고릅니다.</li><li>전후 구간을 확대한 뒤 함께 변하는 신호를 확인합니다.</li><li>기준점을 정하고 원본 값·차이·극값 시각을 비교합니다. 급변 자체가 실패 원인은 아닙니다.</li></ol><p>주황 세로선은 현재 시각, 회색 점선은 기준점입니다. Alt+휠 확대는 열린 그래프에 함께 적용됩니다. 세로축도 표시 구간의 값에 맞춥니다.</p></div>}
  <div className="shared-range-bar" aria-label="공통 분석 구간"><span className="control-label">구간</span><div className="range-presets"><button aria-pressed={rangeMode==='all'} onClick={onAll}>전체</button><button disabled={!clip||axis!=='time'} aria-pressed={rangeMode==='clip'} onClick={onClip}>영상</button><button aria-pressed={rangeMode==='focus'} onClick={onFocus}>{axis==='time'?'현재 ±1초':'현재 ±50 step'}</button></div><RangeInputs range={range} onChange={onRange} unit={axis==='time'?'초':'step'}/><Button kind="quiet" aria-pressed={readout} onClick={()=>setReadout(v=>!v)}><SlidersHorizontal size={14}/>수치 비교</Button><Button kind="quiet" onClick={()=>{onReference(step);setReadout(true);}}>현재를 기준점으로</Button></div>
  <div className="analysis-plot-options"><span>표시·재생 구간 · {fmt(range[0],3)}–{fmt(range[1],3)} {axis==='time'?'s':'step'}</span><div>{outside&&<button className="current-outside" onClick={onFocus}>현재 시점은 구간 밖 · 주변 보기</button>}{referenceStep!=null&&<button className="reference-chip" onClick={()=>onReference(undefined)}>기준 step {referenceStep} 해제 ×</button>}<label className="smoothing-control">평활 {smoothing.toFixed(2)}<input aria-label="분석 그래프 평활 계수" type="range" min="0" max="0.95" step="0.05" value={smoothing} onChange={e=>setSmoothing(Number(e.target.value))}/></label></div></div>
  {readout&&<ExactReadout run={run} fields={fields} data={inspection.data} loading={inspection.loading||inspectStep!==step} playing={playing} onStep={onStep}/>}
  <ErrorMessage error={data.error||inspection.error||availability.error}/>
  <SignalBoard run={run} points={data.data?.points||[]} fields={fields} step={step} onStep={onStep} loading={data.loading} controls={{axis,smoothing}} heading={false} plotView={view} expandRequest={expandRequest}/>
  <details className="analysis-catalog" onToggle={e=>setCatalog(e.currentTarget.open)}><summary>전체 신호에서 찾기 <span>{analysisRun.signals?.length||0}개 · 분류·검색</span></summary>{catalog&&<SignalLibrary run={analysisRun} env={env} episode={episode} step={step} onStep={onStep} sharedControls={{axis,smoothing}} plotView={view}/>}</details>
  {picker&&<SignalPicker max={16} signals={analysisRun.signals||[]} selected={fields} missing={run.metadata?.missing||[]} onChange={names=>setCustom(names)} onClose={()=>setPicker(false)}/>}
  {topics&&<Dialog title="분석 주제와 필요한 신호" onClose={()=>setTopics(false)} className="topics-dialog"><p>범용 주제를 준비하고, 이 기록에 실제 있는 신호만 연결합니다. 미수집 항목은 해당 실행에서 추가 기록해야 합니다.</p><div className="topic-catalog">{allTopics.map(q=><article key={q.id} className={q.fields.length?'available-topic':'missing-topic'}><header><h3>{q.label}</h3><span>{q.fields.length?`${q.fields.length}개 연결 가능`:'추가 기록 필요'}</span></header><p>{q.help}</p><small>필요한 자료: {q.needs}</small>{q.fields.length>0&&<Button onClick={()=>{if(q.id==='general')setPicker(true);else choose(q.id);setTopics(false);}}>이 주제로 보기</Button>}</article>)}</div><p className="topic-training-note">학습 보상·손실·KL·entropy·학습률·gradient 등의 진단은 학습·평가 탭에서 실제 수집된 지표로 봅니다.</p></Dialog>}
 </section>;
}

function RangeInputs({range,onChange,unit}:{range:ViewRange,onChange:(r:ViewRange)=>void,unit:string}){
 const [draft,setDraft]=useState(range.map(v=>String(Number(v.toFixed(4))))),[error,setError]=useState('');
 useEffect(()=>{setDraft(range.map(v=>String(Number(v.toFixed(4)))));setError('');},[range[0],range[1]]);
 const apply=()=>{const a=Number(draft[0]),b=Number(draft[1]);if(draft.some(v=>!v.trim())||!Number.isFinite(a)||!Number.isFinite(b)||b<=a){setError('시작보다 큰 종료값을 입력하세요.');return;}setError('');onChange([a,b]);};
 return <div className="range-inputs"><input aria-label="공통 구간 시작" type="number" step="any" value={draft[0]} onChange={e=>setDraft([e.target.value,draft[1]])} onKeyDown={e=>{if(e.key==='Enter')apply();}}/><span>–</span><input aria-label="공통 구간 종료" type="number" step="any" value={draft[1]} onChange={e=>setDraft([draft[0],e.target.value])} onKeyDown={e=>{if(e.key==='Enter')apply();}}/><span>{unit}</span><Button onClick={apply}>적용</Button>{error&&<span role="alert" className="range-error">{error}</span>}</div>;
}
function ExactReadout({run,fields,data,loading,playing,onStep}:{run:Dict,fields:string[],data:Dict|null,loading:boolean,playing:boolean,onStep:(n:number)=>void}){
 const stamp=(s:Dict|undefined)=>s?`${s.time!=null?fmt(s.time,3)+' s · ':''}step ${s.step}`:'지정 안 됨';
 return <section className="exact-readout" aria-label="원본 수치 비교"><header><strong>원본 수치</strong><span>{playing?'재생을 멈추면 정확한 수치를 조회합니다.':loading?'선택 시점을 조회하는 중…':`현재 ${stamp(data?.current)} · ${data?.reference?'기준 '+stamp(data.reference):'기준점 미지정'}`}</span></header>
  {data&&!playing&&<>{data.reference&&<div className="measured-changes" aria-label="확인한 수치 변화">{fields.slice(0,3).map(name=>{const s=run.signals.find((s:Dict)=>s.name===name)||{display_name:name};const a=data.reference.values[name],b=data.current?.values[name];return <p key={name}><span>{s.display_name}</span><strong>{fmt(a)} → {fmt(b)} <small>{s.unit||'원본 단위'}</small></strong></p>;})}</div>}<div className="table-scroll"><table><thead><tr><th>신호 · 단위</th><th>현재</th><th>기준</th><th>현재 − 기준</th><th>구간 최솟값</th><th>구간 최댓값</th></tr></thead><tbody>{fields.map(name=>{
   const s=run.signals.find((s:Dict)=>s.name===name)||{display_name:name};const st=data.statistics.find((v:Dict)=>v.name===name);
   const extreme=(v:Dict|undefined)=>v?<button className="extreme-jump" onClick={()=>onStep(v.step)} aria-label={`${s.display_name} ${st?.min===v?'최솟값':'최댓값'} 시점으로 이동`}><b>{fmt(v.value)}</b><small>{v.time!=null?fmt(v.time,3)+' s':'step '+v.step} ↗</small></button>:'—';
   return <tr key={name}><th scope="row">{s.display_name}<small>{s.unit||'단위 미명시'}{st?.missing_count>0?` · 유효 ${st.count} · 결측 ${st.missing_count}`:''}</small></th><td>{data.current?.values[name]==null?'시점 결측':fmt(data.current.values[name])}</td><td title={!data.reference?'기준점을 지정하면 표시합니다.':undefined}>{data.reference?(data.reference.values[name]==null?'시점 결측':fmt(data.reference.values[name])):'—'}</td><td>{fmt(st?.delta)}</td><td>{extreme(st?.min)}</td><td>{extreme(st?.max)}</td></tr>;
  })}</tbody></table></div><p>{data.window_count}개 원본 표본의 구간 통계 · 평활/표시 축소 전 값 · 극값을 누르면 해당 시점으로 이동합니다.{!data.reference&&' 전후 차이는 ‘현재를 기준점으로’를 누른 뒤 다른 시각으로 이동하면 표시됩니다.'}</p></>}
 </section>;
}
