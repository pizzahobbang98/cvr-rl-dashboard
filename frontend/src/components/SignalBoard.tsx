import {useEffect,useMemo,useState} from 'react';
import {Maximize2,Pin,RotateCcw} from 'lucide-react';
import {Dict,fmt} from '../api';
import Chart from '../Chart';
import {nearestPoint,PlotGroup,plotGroups,plotReading,seriesPresentation} from '../signals';
import {Dialog,Empty,IconButton,Select} from './ui';
import {PlotView} from '../analysis';

type Props={run:Dict,points:any[][],fields:string[],step?:number,onStep?:(step:number)=>void,compact?:boolean,loading?:boolean,allowTimeAxis?:boolean,heading?:boolean,controls?:{axis:'step'|'time',smoothing:number},plotView?:PlotView,expandRequest?:number};
export default function SignalBoard({run,points,fields,step,onStep,compact=false,loading=false,allowTimeAxis=true,heading=true,controls,plotView,expandRequest=0}:Props){
 const [axis,setAxis]=useState<'step'|'time'>(allowTimeAxis?'time':'step'),[smoothing,setSmoothing]=useState(0),[pins,setPins]=useState<string[]>([]),[search,setSearch]=useState('');
 const [expanded,setExpanded]=useState<string|null>(null),[single,setSingle]=useState(false),[columns,setColumns]=useState('2');
 const [hidden,setHidden]=useState<Record<string,string[]>>({});
 const groups=useMemo(()=>plotGroups(run.signals||[],fields),[run.signals,fields.join('|')]);
 const hasTime=points.some(p=>p[1]!=null),effectiveAxis=(controls?.axis||axis)==='time'&&hasTime&&allowTimeAxis?'time':'step';
 const shown=groups.filter(g=>`${g.title} ${g.names.join(' ')}`.toLowerCase().includes(search.toLowerCase())).sort((a,b)=>Number(pins.includes(b.id))-Number(pins.includes(a.id)));
 const focused=shown.find(g=>g.id===expanded)||shown[0];
 const open=(id:string)=>{setExpanded(id);setSingle(shown.length<2);setColumns(shown.length===3||shown.length>=5?'3':'2');};
 useEffect(()=>{if(expandRequest&&shown.length)open(shown[0].id);},[expandRequest]);
 const xLabel=run.axis==='elapsed_seconds'?'경과 시간 (s)':run.axis==='update'?'Learner update':undefined;
 const content=(group:PlotGroup,workspace=false)=><SignalCard group={group} run={run} points={points} fields={fields} step={step} onStep={onStep} axis={effectiveAxis} smoothing={controls?.smoothing??smoothing} compact={compact&&!workspace} big={workspace&&single} workspace={workspace} readSpace={workspace&&shown.some(g=>!!plotReading(g))} xLabel={xLabel} plotView={workspace?{...plotView,height:260}:plotView} hidden={hidden[group.id]||[]} onHidden={names=>setHidden(v=>({...v,[group.id]:names}))} pinned={pins.includes(group.id)} onPin={()=>setPins(p=>p.includes(group.id)?p.filter(id=>id!==group.id):[...p,group.id])} onExpand={()=>open(group.id)}/>;
 return <div className={`signal-board ${compact?'compact':''}`}>
  {heading&&<div className="board-toolbar"><div className="board-heading"><h2>{compact?'선택 부위 신호':'그래프'}</h2><span>{groups.length}개 카드 · {(controls?.smoothing??smoothing)>0?'원본 + 평활':'원본 값'}</span></div><div className="board-options">{!compact&&<input className="board-search" aria-label="그래프 카드 검색" placeholder="카드 검색" value={search} onChange={e=>setSearch(e.target.value)}/>}<Select label="가로축" value={effectiveAxis} onChange={e=>setAxis(e.target.value as 'step'|'time')}><option value="step">{run.axis==='update'?'Update':run.axis==='elapsed_seconds'?'경과 시간':'Step'}</option>{allowTimeAxis&&<option value="time" disabled={!hasTime}>시간 (s)</option>}</Select><label className="smoothing-control"><span>평활 <b>{smoothing.toFixed(2)}</b></span><input type="range" aria-label="그래프 평활 계수" min="0" max="0.95" step="0.05" value={smoothing} onChange={e=>setSmoothing(Number(e.target.value))}/></label></div></div>}
  {loading&&!points.length?<div className="plot-skeleton" role="status">신호를 불러오는 중…</div>:shown.length?<div className="scalar-grid">{shown.map(g=><div key={g.id}>{content(g)}</div>)}</div>:<Empty title="표시할 신호가 없습니다">주제를 고르거나 신호를 추가하세요.</Empty>}
  {!controls&&smoothing>0&&<p className="board-note">흐린 선은 원본, 진한 선은 표시용 평활입니다. 수치와 내보내기는 원본입니다.</p>}
  {expanded&&focused&&<Dialog title="그래프 확대 분석" onClose={()=>setExpanded(null)} className={`graph-workspace ${single?'is-single':''}`}><div className="graph-workspace-toolbar"><div><strong>{single?focused.title:`현재 보드의 그래프 ${shown.length}개`}</strong><span>같은 신호 · 같은 구간 · 같은 시각 · {(controls?.smoothing??smoothing)>0?`옅은 선은 원본 · 진한 선은 평활 ${(controls?.smoothing??smoothing).toFixed(2)} · 숫자는 원본`:'원본 값'}</span></div><div className="segmented"><button aria-pressed={!single} disabled={shown.length<2} onClick={()=>setSingle(false)}>함께 보기</button><button aria-pressed={single} onClick={()=>setSingle(true)}>선택 그래프만</button></div>{!single&&<Select label="확대 그래프 배치" value={columns} onChange={e=>setColumns(e.target.value)}><option value="1">1열</option><option value="2">2열</option><option value="3">3열</option></Select>}</div><div className="scalar-grid expanded-graphs" style={{gridTemplateColumns:`repeat(${single?1:columns},minmax(0,1fr))`}}>{(single?[focused]:[focused,...shown.filter(g=>g.id!==focused.id)]).map(g=><div key={g.id} className={g.id===focused.id?'focused-graph':''}>{content(g,true)}</div>)}</div></Dialog>}
 </div>;
}

type CardProps={group:PlotGroup,run:Dict,points:any[][],fields:string[],step?:number,onStep?:(step:number)=>void,axis:'step'|'time',smoothing:number,compact:boolean,big:boolean,workspace:boolean,readSpace:boolean,xLabel?:string,pinned:boolean,onPin:()=>void,onExpand:()=>void,plotView?:PlotView,hidden:string[],onHidden:(names:string[])=>void};
function SignalCard({group,run,points,fields,step,onStep,axis,smoothing,compact,big,workspace,readSpace,xLabel,pinned,onPin,onExpand,plotView,hidden,onHidden}:CardProps){
 const [reset,setReset]=useState(0),exact=plotView?.readout?.current;
 const rawRow=exact&&exact.step===step?[exact.step,exact.time,...fields.map(n=>exact.values[n])]:step!=null?nearestPoint(points,step):points.at(-1);
 const selected=group.names.map(n=>(run.signals||[]).find((s:Dict)=>s.name===n)||{name:n,display_name:n});
 const extracted=useMemo(()=>points.map(p=>[p[0],p[1],...group.names.map(n=>p[fields.indexOf(n)+2])]),[points,fields.join('|'),group.names.join('|')]);
 const {labels,colors,dashed}=seriesPresentation(selected),reading=plotReading(group);
 return <article className={`scalar-card ${pinned?'pinned':''}`} data-card={group.id}><header><div className="scalar-title"><span className="tag-path">{selected[0].joint_label||selected[0].category||'지표'}</span><h3>{group.title}</h3></div><div className="scalar-actions"><IconButton label={`${group.title} 축 초기화`} onClick={()=>plotView?.onReset?plotView.onReset():setReset(v=>v+1)}><RotateCcw size={14}/></IconButton>{!workspace&&<><IconButton label={`${group.title} 고정`} aria-pressed={pinned} onClick={onPin}><Pin size={14}/></IconButton><IconButton label={`${group.title} 그래프 확대`} onClick={onExpand}><Maximize2 size={14}/></IconButton></>}</div></header>
  <div className="scalar-legend">{selected.map(s=>{const value=rawRow?.[fields.indexOf(s.name)+2];return <button key={s.name} aria-pressed={!hidden.includes(s.name)} onClick={()=>onHidden(hidden.includes(s.name)?hidden.filter(n=>n!==s.name):[...hidden,s.name])}><span style={{background:colors[s.name],color:colors[s.name]}} className={dashed.includes(s.name)?'dashed-dot':''}/><span>{labels[s.name]}</span><b title={value==null?(rawRow?'이 시점에는 값이 없습니다. 다른 시점의 기록은 그래프로 표시합니다.':'표본을 불러오는 중입니다.'):undefined}>{value==null?(rawRow?'시점 결측':'조회 중'):fmt(value)}</b><small>{s.unit||'단위 미명시'}</small></button>;})}</div>
  {(reading||readSpace)&&<p className={`graph-reading ${!reading?'is-empty':''}`} aria-hidden={!reading||undefined}>{reading||' '}</p>}
  <Chart points={extracted} names={group.names} labels={labels} colors={colors} dashedNames={dashed} hidden={hidden} cursor={step} onSelect={onStep} height={big?520:compact?180:plotView?.height||280} overlay smoothing={smoothing} axis={axis} unit={group.unit} legend={false} resetKey={reset} xLabel={xLabel} viewRange={plotView?.range} onViewRange={plotView?.onRange} onResetView={plotView?.onReset} referenceStep={plotView?.referenceStep}/>
  <footer><span>{selected.map(s=>s.source_label||'기록값').filter((v,i,a)=>a.indexOf(v)===i).join(' · ')}</span><span>{rawRow?`${step!=null&&rawRow[0]!==step?'가까운 표본 · ':''}${run.axis==='elapsed_seconds'?`경과 ${fmt(rawRow[0],2)} s`:run.axis==='update'?`update ${rawRow[0]}`:`현재 ${rawRow[1]!=null?fmt(rawRow[1],3)+' s · ':''}step ${rawRow[0]}`}`:'자료 없음'}</span></footer>
  <details className="signal-explanation"><summary>신호 설명 · 출처</summary>{selected.map(s=><div key={s.name}><strong>{labels[s.name]} · {s.provenance==='derived'?'계산값':'기록값'}</strong><p>{s.description||'의미 설명이 등록되지 않았습니다.'}</p>{s.dependencies?.length>0&&<small>계산에 사용한 원본: {s.dependencies.join(' · ')}</small>}</div>)}</details>
 </article>;
}
