import {Dict} from './api';

export type PlotGroup={id:string,title:string,names:string[],unit:string,description?:string};
export const QUANTITY_LABELS:Record<string,string>={position:'관절 위치',target:'적용 목표',velocity:'관절 속도',error:'추종 오차',torque:'토크'};
export function seriesPresentation(signals:Dict[]){
 const labels:Record<string,string>={},colors:Record<string,string>={},dashed:string[]=[];
 for(const [i,s] of signals.entries()){
  labels[s.name]=({'contact/FR':'오른쪽 앞발','contact/FL':'왼쪽 앞발','analysis/front_load':'앞발 합계'} as Record<string,string>)[s.name]||(signals.length>1?({position:'기록된 관절 각도',target:'적용한 목표 각도'} as Record<string,string>)[s.quantity]||QUANTITY_LABELS[s.quantity]||s.short_name||s.display_name:s.short_name||s.display_name)||s.name;
  colors[s.name]=({'contact/FR':'#2f6fbc','contact/FL':'#ed8c23','analysis/front_load':'#526775'} as Record<string,string>)[s.name]||({position:'#2f6fbc',target:'#e58a32',error:'#8970c8',velocity:'#15978d',torque:'#b46e37'} as Record<string,string>)[s.quantity]||['#377fbc','#e58a32','#8970c8'][i%3];
  if(s.quantity==='target')dashed.push(s.name);
 }
 return {labels,colors,dashed};
}
export function plotReading(group:PlotGroup):string{
 if(group.id.startsWith('tracking:'))return '파랑: 기록된 관절 각도 · 주황 점선: 적용한 목표 각도. 두 선의 간격을 함께 봅니다.';
 if(group.id==='front-contact')return '파랑: 오른쪽 앞발 · 주황: 왼쪽 앞발 · 회색: 두 발 합계. 같은 시각의 지지 변화를 봅니다.';
 return '';
}
export function jointOptions(run:Dict):Dict[]{
 const mapped:Dict[]=run.robot?.joints||[];
 if(mapped.length){const names=new Set((run.signals||[]).map((s:Dict)=>s.name));return mapped.map(j=>{const inferred=Object.fromEntries((run.signals||[]).filter((s:Dict)=>s.joint===j.name&&s.quantity).map((s:Dict)=>[s.quantity,s.name]));return {...j,fields:{...inferred,...Object.fromEntries(Object.entries(j.fields||{}).filter(([,n])=>names.has(n)))}};});}
 const joints=new Map<string,Dict>();for(const s of run.signals||[]){if(!s.joint)continue;const joint=joints.get(s.joint)||{name:s.joint,label:s.joint_label||s.joint,fields:{}};joint.fields[s.quantity]=s.name;joints.set(s.joint,joint);}return [...joints.values()];
}
export function presets(run:Dict):Dict[]{
 const signals:Dict[]=run.signals||[];
 const definitions=[
 {id:'tracking',label:'구동 추종',description:'관절의 적용 목표와 기록된 위치·오차를 비교합니다.',match:(s:Dict)=>!!s.joint},
 {id:'body',label:'몸체 움직임',description:'몸체의 위치·자세·이동 및 회전 속도를 확인합니다.',match:(s:Dict)=>s.name.startsWith('base/')||['몸 상태','자세·균형'].includes(s.category)},
 {id:'contact',label:'접촉',description:'기록된 접촉력과 지지 상태를 확인합니다.',match:(s:Dict)=>s.name.startsWith('contact/')||s.category==='접촉'},
 {id:'policy',label:'정책 반응',description:'실행에서 수집한 입력·출력·보상만 확인합니다.',match:(s:Dict)=>/^(observations|policy_input|action|applied_action|reward_|raw_action_policy)/.test(s.name)||s.category==='정책 출력'},
 ];
 return [...definitions.map(d=>({...d,names:signals.filter(d.match).map(s=>s.name)})).filter(d=>d.names.length),{id:'custom',label:'직접 선택',description:'수집된 전체 채널에서 확인할 신호를 고릅니다.',names:signals.map(s=>s.name)}];
}
export function choosePreset(run:Dict,id:string,jointName=''):string[]{
 if(id==='tracking'){
  const options=jointOptions(run);const joint=options.find(j=>j.name===jointName)||options[0];
  return ['position','target','error','torque'].map(q=>joint?.fields[q]).filter(Boolean).slice(0,6);
 }
 const found=presets(run).find(p=>p.id===id);const names:string[]=found?.names||[];
 if(id==='body'){const priority=['analysis/body_speed','analysis/body_tilt','base/z','analysis/angular_speed','base/vx','base/wz','gz','vx_body'];const preferred=priority.filter(n=>names.includes(n));return (preferred.length?preferred:names).slice(0,3);}
 return names.slice(0,id==='contact'?2:3);
}
export function plotGroups(signals:Dict[],selected:string[]):PlotGroup[]{
 const byName=new Map(signals.map(s=>[s.name,s]));const used=new Set<string>();const groups:PlotGroup[]=[];
 for(const name of selected){if(used.has(name))continue;const s=byName.get(name)||{name,display_name:name};
  if(['contact/FR','contact/FL','analysis/front_load'].includes(name)&&s.unit==='N'){
   const feet=selected.filter(n=>['contact/FR','contact/FL','analysis/front_load'].includes(n)&&byName.get(n)?.unit==='N');
   if(feet.length>1){feet.forEach(n=>used.add(n));groups.push({id:'front-contact',title:'앞발 접촉력',names:feet,unit:'N',description:'오른쪽·왼쪽 앞발과 합계를 같은 단위로 비교'});continue;}
  }
  if(s.joint&&['position','target'].includes(s.quantity)&&s.unit){const pair=selected.filter(other=>{const value=byName.get(other);return value&&value.joint===s.joint&&value.unit===s.unit&&['position','target'].includes(value.quantity);});if(pair.length>1){pair.forEach(n=>used.add(n));groups.push({id:`tracking:${s.joint}`,title:'목표와 관절 위치',names:pair,unit:s.unit,description:'같은 관절·같은 단위 · 적용 목표와 기록된 위치'});continue;}}
  used.add(name);groups.push({id:name,title:s.short_name||s.display_name||name,names:[name],unit:s.unit||'',description:s.description});
 }
 return groups;
}
export function nearestPoint(points:any[][],step:number):any[]|undefined{
 if(!points.length)return;let low=0,high=points.length-1;while(low<high){const middle=(low+high)>>1;if(points[middle][0]<step)low=middle+1;else high=middle;}if(low>0&&Math.abs(points[low-1][0]-step)<Math.abs(points[low][0]-step))return points[low-1];return points[low];
}
/** TensorBoard-style debiased EMA; gaps reset history and weight=0 is raw. */
export function smoothValues(values:(number|null)[],weight:number):(number|null)[]{
 if(weight<=0)return values.slice();let accumulated=0,count=0;const w=Math.max(0,Math.min(.99,weight));
 return values.map(value=>{if(value==null||!Number.isFinite(value)){accumulated=0;count=0;return null;}accumulated=w*accumulated+(1-w)*value;count++;return accumulated/(1-Math.pow(w,count));});
}

export function defaultPreset(run:Dict):string{const items=presets(run);return ['body','tracking','policy','custom'].find(id=>items.some(p=>p.id===id))||'custom';}

export function signalFamily(s:Dict):string{
 const n=s.name;
 if(/valid|dropped|latency|lost|temperature|voltage|tick|frequency|(?:^|[_/])age(?:$|[_/])/.test(n))return 'quality';
 if(/reward|Episode_Reward/.test(n)||s.category==='보상')return 'reward';
 if(/terminated|truncated|transition_done|fallen|collision|phase|stage|hold_latched|success|failure/.test(n))return 'events';
 if(s.quantity==='error'||/error|correction|estimate/.test(n)&&!n.startsWith('tau_'))return 'errors';
 if(s.joint)return 'joints';
 if(['force','contact_force','slip_velocity'].includes(s.quantity)||s.unit==='N'||/contact|foot_|load|balance|slip|clearance/.test(n)||s.category==='접촉')return 'contact';
 if(/observations|policy_input/.test(n))return 'input';
 if(/action|command|target/.test(n)||s.category==='정책 출력')return 'action';
 if(n.startsWith('base/')||n.startsWith('analysis/')||['gx','gy','gz','wx','wy','wz','ax','ay','az','x','y','z','vx_body','vy_body','yaw_rad','vx_world','vy_world'].includes(n)||['몸 상태','자세·균형'].includes(s.category))return 'body';
 if(s.category==='학습'||/Loss\/|Train\/|Policy\//.test(n))return 'learning';
 return 'other';
}
export const FAMILIES=[
 ['body','몸체·자세','몸체의 이동·회전·기울기'],['errors','추정·오차','목표와 상태의 차이, 추정·보정 값'],['joints','관절·구동','위치·적용 목표·속도·토크'],['contact','접촉·하중','발 접촉력·좌우 하중·착지·미끄럼'],['input','관측 입력','기록된 원본 관측과 정책 입력'],['action','정책 출력·명령','정책 출력과 실제 적용 명령'],['reward','보상','전체 보상과 항목별 기여도'],['events','사건·동작 단계','종료·접촉 전환·동작 상태'],['quality','센서·수집 상태','유효성·지연·온도·누락'],['learning','학습 지표','보상·손실·탐색·학습률'],['other','기타 기록','아직 분류되지 않은 실제 수집 채널']
];
export function signalFamilies(run:Dict){return FAMILIES.map(([id,title,description])=>({id,title,description,names:(run.signals||[]).filter((s:Dict)=>signalFamily(s)===id).map((s:Dict)=>s.name)}));}
export function initialFamilies(run:Dict,training=false):string[]{
 const available=new Set(signalFamilies(run).filter(g=>g.names.length).map(g=>g.id));
 return (training?['learning','reward','other','quality']:['body','contact','input','action','reward','errors','joints','events','quality','other']).filter(id=>available.has(id)).slice(0,2);
}
