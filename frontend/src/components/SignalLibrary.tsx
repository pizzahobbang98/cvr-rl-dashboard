import {useEffect,useState} from 'react';
import {Search} from 'lucide-react';
import {Dict} from '../api';
import {qs,useApi} from '../workspace';
import {signalFamilies,initialFamilies} from '../signals';
import {PlotView,ViewRange} from '../analysis';
import SignalBoard from './SignalBoard';
import {Button,ErrorMessage,Select,Empty} from './ui';

type Props={run:Dict,env?:string,episode?:string,step?:number,onStep?:(n:number)=>void,training?:boolean,plotView?:PlotView,sharedControls?:{axis:'step'|'time',smoothing:number}};
export default function SignalLibrary({run,env,episode,step,onStep,training=false,plotView,sharedControls}:Props){
 const [search,setSearch]=useState(''),[timeAvailable,setTimeAvailable]=useState(false),[showMissing,setShowMissing]=useState(false);
 const [axis,setAxis]=useState<'step'|'time'>(training?'step':'time'),[smoothing,setSmoothing]=useState(0),[range,setRange]=useState<ViewRange>();
 const [open,setOpen]=useState<string[]>(()=>initialFamilies(run,training));
 const effectiveAxis=sharedControls?.axis||(axis==='time'&&timeAvailable&&!training?'time':'step');
 const groups=signalFamilies(run),controls=sharedControls||{axis:effectiveAxis,smoothing};
 const view=plotView||{range,onRange:setRange,onReset:()=>setRange(undefined),height:280};
 const matches=(name:string)=>{const s=run.signals.find((s:Dict)=>s.name===name);return `${s.display_name} ${s.description} ${name} ${(s.aliases||[]).join(' ')}`.toLowerCase().includes(search.toLowerCase());};
 return <div className="signal-library">
  <div className="library-heading"><div><h2>{training?'학습 지표':'전체 신호'}</h2>{!sharedControls&&<p>분류를 펼쳐 신호를 찾으세요. Alt+휠 확대는 열린 그래프에 함께 적용됩니다.</p>}</div><label className="search-box"><Search size={16}/><input aria-label="전체 신호 검색" placeholder="속도, 하중, 오차…" value={search} onChange={e=>setSearch(e.target.value)}/></label></div>
  <div className="library-controls">
   {!sharedControls&&<><Select label="신호 가로축" value={effectiveAxis} onChange={e=>{setAxis(e.target.value as any);setRange(undefined);}}><option value="step">{training?(run.axis==='elapsed_seconds'?'경과 시간':'학습 업데이트'):'Step'}</option>{!training&&<option value="time" disabled={!timeAvailable}>시간 (초)</option>}</Select><label className="smoothing-control">평활 {smoothing.toFixed(2)}<input aria-label="전체 그래프 평활 계수" type="range" min="0" max="0.95" step="0.05" value={smoothing} onChange={e=>setSmoothing(Number(e.target.value))}/></label>{range&&<Button onClick={()=>setRange(undefined)}>전체 구간</Button>}</>}
   <label className="check-control"><input type="checkbox" checked={showMissing} onChange={e=>setShowMissing(e.target.checked)}/>미수집 분류도 보기</label>
   <span>{sharedControls?'위에서 선택한 공통 구간 적용':smoothing>0?'흐린 선은 원본 · 진한 선은 평활':'원본 값 · Alt+휠 확대 · 더블클릭 복귀'}</span>
  </div>
  {search&&groups.every(g=>!g.names.some(matches))&&<Empty title="이 기록에서 찾을 수 없는 신호입니다">{run.metadata?.missing?.some((n:string)=>n.includes(search))?`이 실행에서 ${search} 항목은 미수집입니다.`:'다른 검색어로 찾거나 해당 신호를 수집한 실행을 선택하세요.'}</Empty>}
  {groups.filter(g=>(showMissing||g.names.length>0)&&(!search||g.names.some(matches))).map(g=>{
   const names=g.names.filter(matches),expanded=!!search||open.includes(g.id);
   return <section className={`signal-family ${expanded?'is-open':''}`} key={g.id} data-family={g.id}>
    <button className="family-toggle" aria-expanded={expanded} onClick={()=>setOpen(v=>v.includes(g.id)?v.filter(id=>id!==g.id):[...v,g.id])}><span className="family-chevron">{expanded?'▾':'▸'}</span><strong>{g.title}</strong><span>{g.names.length?`${g.names.length}개 신호`:'미수집'}</span><small>{g.description}</small></button>
    {expanded&&(names.length?<FamilyPlots key={run.id+'|'+g.id+'|'+search} run={run} names={names} env={env} episode={episode} step={step} onStep={onStep} training={training} controls={controls} plotView={view} onTimeAvailable={setTimeAvailable}/>:<p className="uncollected-note">이 기록에는 {g.title} 신호가 없습니다. 해당 실행에서 수집한 자료를 연결하면 표시됩니다.</p>)}
   </section>;
  })}
 </div>;
}
function FamilyPlots({run,names,env,episode,step,onStep,training,controls,onTimeAvailable,plotView}:any){
 const [page,setPage]=useState(0);
 const priority=['analysis/body_speed','analysis/body_tilt','base/z','analysis/angular_speed','analysis/front_load','analysis/front_balance','analysis/rear_load','analysis/total_load','reward_total'];
 const sorted=[...names].sort((a,b)=>{const ai=priority.indexOf(a),bi=priority.indexOf(b);return (ai<0?100:ai)-(bi<0?100:bi);});
 const fields=sorted.slice(page*3,page*3+3),data=useApi(`/runs/${run.id}/signals?${qs({env,episode,fields:fields.join(','),limit:10000})}`);
 useEffect(()=>{if(data.data)onTimeAvailable(data.data.points.some((p:any[])=>p[1]!=null));},[data.data,onTimeAvailable]);
 return <div className="family-content"><ErrorMessage error={data.error}/><SignalBoard run={run} points={data.data?.points||[]} fields={fields} step={step} onStep={onStep} loading={data.loading} allowTimeAxis={!training} controls={controls} plotView={plotView} heading={false}/>{names.length>3&&<div className="family-pagination"><Button disabled={!page} onClick={()=>setPage(page-1)}>이전 신호</Button><span>{page*3+1}–{Math.min(names.length,page*3+3)} / {names.length}</span><Button disabled={(page+1)*3>=names.length} onClick={()=>setPage(page+1)}>다음 신호</Button></div>}</div>;
}
