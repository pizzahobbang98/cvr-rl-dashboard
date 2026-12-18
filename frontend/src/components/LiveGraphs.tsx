import {memo,useMemo,useState} from 'react';
import {Dict,fmt} from '../api';
import {seriesPresentation} from '../signals';
import Chart from '../Chart';
import {Empty,Select} from './ui';

type Props={frames:Dict[],specs:Dict[],joint:string,step:number,positionLabel?:string,torqueLabel?:string,displayTime?:number};
function lastAt(rows:Dict[],step:number){for(let i=rows.length-1;i>=0;i--)if(rows[i].step<=step)return rows[i];}
// Index each batch once. Selection/status renders reuse the graph data.
export default memo(function LiveGraphs({frames,specs,joint,step,positionLabel='몸통 위치 · Point-LIO',torqueLabel='추정 토크',displayTime}:Props){
 const [extra,setExtra]=useState('');
 const index=useMemo(()=>{
  const out=new Map<string,Dict[]>();
  for(const f of frames)for(const [name,value] of Object.entries(f.signals)){

   let rows=out.get(name);if(!rows){rows=[];out.set(name,rows);}rows.push(f);
  }
  return out;
 },[frames]);
 const available=useMemo(()=>specs.filter(s=>index.get(s.name)?.some(f=>f.signals[s.name]!=null)),[index,specs]);
 const selected=useMemo(()=>joint&&joint!=='__body__'?available.filter(s=>s.joint===joint):available.filter(s=>!s.joint),[available,joint]);
 const groups=useMemo(()=>{
  const pick=(title:string,test:(s:Dict)=>boolean)=>({title,signals:selected.filter(test)});
  const result=joint&&joint!=='__body__'?[
   pick(selected.some(s=>s.quantity==='target')?'관절 각도 · 목표와 실측':'관절 각도 · 실측',s=>['position','target'].includes(s.quantity)),
   pick('관절 속도',s=>s.quantity==='velocity'),pick(torqueLabel,s=>s.quantity==='torque'),pick('목표 − 실측 오차',s=>s.quantity==='error'),
  ]:[
   pick('몸통 기울기 · 중력 방향',s=>s.name.startsWith('imu/gravity_')),
   pick(positionLabel,s=>/^base\/[xyz]$/.test(s.name)),
   pick('몸통 각속도 · IMU',s=>/^base\/w[xyz]$/.test(s.name)),
   pick('몸통 가속도 · IMU',s=>s.name.startsWith('imu/acc/')),
   pick('발 힘 · 원본 채널',s=>s.name.startsWith('foot_force_raw/')),
  ];
  const extraSpec=available.find(s=>s.name===extra);
  if(extraSpec&&!result.some(g=>g.signals.some(s=>s.name===extra)))result.unshift({title:extraSpec.display_name,signals:[extraSpec]});
  return result.filter(g=>g.signals.length);
 },[joint,selected,available,extra,positionLabel,torqueLabel]);
 const current=useMemo(()=>lastAt(frames,step),[frames,step]);
 const categories=useMemo(()=>[...new Set(available.map(s=>s.category||'추가 수신'))],[available]);
 if(!frames.length)return <Empty title="수신된 신호가 없습니다">수신이 시작되면 선택한 몸통·관절의 실제 채널이 표시됩니다.</Empty>;
 return <div className="live-graphs" data-step={step}>
  <div className="live-add-signal"><Select label="다른 수신 신호 추가" value={available.some(s=>s.name===extra)?extra:''} onChange={e=>setExtra(e.target.value)}>
   <option value="">기본 신호 · 다른 신호 추가</option>{categories.map(category=><optgroup key={category} label={category}>{available.filter(s=>(s.category||'추가 수신')===category).map(s=><option key={s.name} value={s.name}>{s.display_name}{s.unit?` (${s.unit})`:''}</option>)}</optgroup>)}
  </Select><p>몸통 또는 관절을 선택하세요. 수신하지 않은 목표·오차는 표시하지 않습니다.</p></div>
  {groups.map(g=><SignalCard key={g.title} group={g} index={index} step={step} displayTime={displayTime}/>)}
  {!groups.length&&<Empty title="이 부위의 신호가 아직 없습니다">다른 부위나 수신 채널을 선택하세요.</Empty>}
  <p className="live-clock-note">선택 시각: 수신 후 {fmt(current?.time,2)}초 · {current?.clock_id||'원본 clock 미명시'} · 발 힘 원본은 보정된 N 값이 아닙니다.</p>
 </div>;
});

const SignalCard=memo(function SignalCard({group,index,step,displayTime}:{displayTime?:number,group:{title:string,signals:Dict[]},index:Map<string,Dict[]>,step:number}){
 const data=useMemo(()=>{
  const specs=group.signals,fields=specs.map(s=>s.name),presentation=seriesPresentation(specs);
  const shortLabels:Record<string,string>={position:'실측',target:'목표',velocity:'속도',torque:'토크',error:'오차'};
  presentation.labels=Object.fromEntries(specs.map(s=>[s.name,s.joint&&shortLabels[s.quantity]?shortLabels[s.quantity]:specs.length>1&&/ [XYZ]$/.test(s.display_name)?s.display_name.slice(-1):presentation.labels[s.name]]));
  const selected=new Map<number,Dict>();
  const independent=Object.fromEntries(fields.map((name,i)=>{const rows:any[][]=[];let prior:number|undefined;
   for(const f of (index.get(name)||[]).filter(f=>f.step<=step)){if(prior!=null&&f.time-prior>1)rows.push([f.step,prior+.001,...fields.map(()=>null)]);selected.set(f.step,f);rows.push([f.step,f.time,...fields.map((_,j)=>j===i?f.signals[name]:null)]);prior=f.time;}
   return [name,rows];}));
  const points=[...selected.values()].sort((a,b)=>a.step-b.step).map(f=>[f.step,f.time,...fields.map(n=>f.signals[n]??null)]);
  const latest=Object.fromEntries(fields.map(name=>[name,lastAt(index.get(name)||[],step)?.signals[name]]));
  return {fields,presentation,independent,points,latest};
 },[group,index,step]);
 const {fields,presentation,independent,points,latest}=data;
 return <article className="scalar-card"><header><h3>{group.title}</h3><span>{group.signals[0].unit}</span></header>
  <div className="live-signal-legend">{group.signals.map(s=><span key={s.name} style={{color:presentation.colors[s.name]}}>{presentation.labels[s.name]} <b>{displayTime!=null&&displayTime-(lastAt(index.get(s.name)||[],step)?.time??0)>1?'—':fmt(latest[s.name],3)}</b>{displayTime!=null&&displayTime-(lastAt(index.get(s.name)||[],step)?.time??0)>1&&<small> · 갱신 지연</small>}</span>)}</div>
  <Chart points={points} names={fields} seriesPoints={independent} labels={presentation.labels} colors={presentation.colors} dashedNames={presentation.dashed} unit={group.signals[0].unit} overlay axis="time" legend={false} streaming height={220}/>
 </article>;
});
