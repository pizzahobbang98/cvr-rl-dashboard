import {useMemo,useState} from 'react';
import {X} from 'lucide-react';
import {Dict,fmt} from '../api';
import {nearestPoint,QUANTITY_LABELS} from '../signals';
import {qs,useApi} from '../workspace';
import SignalBoard from '../components/SignalBoard';
import {IconButton} from '../components/ui';
import {PlotView} from '../analysis';
export default function JointInspector({run,joint,env,episode,step,onStep,onClose,plotView}:{run:Dict,joint:Dict,env:string,episode:string,step:number,onStep:(value:number)=>void,onClose:()=>void,plotView?:PlotView}){
 const [mode,setMode]=useState('tracking');const body=joint.kind==='body';
 const fields:string[]=body?joint.signal_names:['position','target','error','velocity','torque'].map(q=>joint.fields[q]).filter(Boolean);
 const data=useApi(fields.length?`/runs/${run.id}/signals?${qs({env,episode,fields:fields.join(','),limit:10000})}`:null);const points:any[][]=data.data?.points||[];const row=nearestPoint(points,step);
 const selected:string[]=body?fields.filter(n=>mode==='tracking'?['base/z','analysis/body_speed','analysis/body_tilt'].includes(n):['base/vx','base/vy','base/vz','analysis/vertical_acceleration'].includes(n)):mode==='tracking'?['position','target','error'].map(q=>joint.fields[q]).filter(Boolean):['velocity','torque'].map(q=>joint.fields[q]).filter(Boolean);
 const shown=body&&!selected.length?fields.slice(mode==='tracking'?0:3,mode==='tracking'?3:6):selected;
 const plotPoints=useMemo(()=>points.map(p=>[p[0],p[1],...shown.map(n=>p[fields.indexOf(n)+2])]),[data.data,shown.join('|'),fields.join('|')]);
 const metrics=body?fields.slice(0,4).map(name=>({name,label:run.signals.find((s:Dict)=>s.name===name)?.display_name||name})):['position','target','error','velocity','torque'].map(q=>({name:joint.fields[q],label:QUANTITY_LABELS[q]}));
 return <aside className="joint-inspector" aria-label="선택 부위 분석"><header className="inspector-heading"><div><span className="eyebrow"><i/>선택한 부위</span><h3>{joint.label}</h3><p>step {step} {row?.[1]!=null?`· ${fmt(row[1],2)}초`:''}</p></div><IconButton label="부위 선택 해제" onClick={onClose}><X size={17}/></IconButton></header><div className="joint-values">{metrics.map(({name,label})=><div key={label}><span>{label}</span><strong>{name?(row?fmt(row[fields.indexOf(name)+2]):'조회 중'):'미수집'}<small>{run.signals.find((s:Dict)=>s.name===name)?.unit||''}</small></strong></div>)}</div><div className="inspector-plots"><div className="segmented"><button aria-pressed={mode==='tracking'} onClick={()=>setMode('tracking')}>{body?'몸체·자세':'위치·추종 오차'}</button><button aria-pressed={mode==='drive'} onClick={()=>setMode('drive')}>{body?'속도·가속도':'속도·토크'}</button></div>{data.error?<p role="alert">{data.error}</p>:shown.length?<SignalBoard run={run} points={plotPoints} fields={shown} step={step} onStep={onStep} compact loading={data.loading} plotView={plotView}/>:<p>이 항목은 수집되지 않았습니다.</p>}</div><p className="inspector-footnote">주황색은 선택한 부위입니다. 계산값은 기록된 상태로부터 계산한 신호입니다.</p></aside>;
}
