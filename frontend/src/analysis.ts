import {Dict} from './api';
import {jointOptions,signalFamily} from './signals';

export type ViewRange=[number,number];
export type PlotView={range?:ViewRange,onRange?:(range:ViewRange)=>void,onReset?:()=>void,referenceStep?:number,height?:number,readout?:Dict};
export type AnalysisQuestion={id:string,label:string,help:string,caution:string,needs:string,fields:string[]};
export function questionCatalog(run:Dict,jointName=''):AnalysisQuestion[]{
 const signals:Dict[]=run.signals||[],names=signals.map(s=>s.name),has=(n:string)=>names.includes(n);
 const family=(id:string)=>signals.filter(s=>signalFamily(s)===id).map(s=>s.name);
 const match=(pattern:RegExp)=>signals.filter(s=>pattern.test(s.name.toLowerCase())).map(s=>s.name);
 const preferred=(priorities:string[],fallback:string[],limit=5)=>[...new Set([...priorities.filter(has),...fallback])].slice(0,limit);
 const joints=jointOptions(run),joint=joints.find(j=>j.name===jointName)||joints[0];
 const tracking=joint?['position','target','error','velocity','torque'].map(q=>joint.fields[q]).filter(n=>n&&has(n)):names.filter(n=>/^(q_art_|target_art_|dq_art_|tau_est_art_)0$/.test(n));
 const goals=match(/(?:^|[/_])(goal|anchor|waypoint|path_error|position_error|heading_error|command)(?:$|[/_])/);
 const actuation=signals.filter(s=>['torque','current'].includes(s.quantity)||['A','N·m','Nm'].includes(s.unit)||/torque|tau_est|motor_current|joint_current|saturat|clipp|joint_limit|actuator_limit|temperature|voltage/.test(s.name.toLowerCase())).map(s=>s.name);
 const energy=signals.filter(s=>['W','J','Wh','kWh'].includes(s.unit)||/(?:^|[/_])(power|energy|work|cost_of_transport)(?:$|[/_])/.test(s.name.toLowerCase())).map(s=>s.name);
 return [
  ...(has('position_hold/forward_error_m')?[{id:'position_hold',label:'위치 유지',help:'전후 위치 오차와 적용 보정 속도를 먼저 보고, 위치 출처의 유효성과 기준점 설정을 같은 구간에서 확인합니다.',caution:'보정 속도는 실측 몸체 속도가 아닙니다. 원래 Point-LIO 추정인지 시뮬 정답 위치인지 실행 안내를 확인하세요.',needs:'위치 오차·적용 보정·출처 유효성·기준점 상태',fields:preferred(['position_hold/forward_error_m','position_hold/applied_command_x','position_hold/source_valid','position_hold/anchor_ready'],[],4)}]:[]),
  {id:'motion',label:'몸의 움직임',help:'기록된 속도·회전·자세가 같은 구간에서 어떻게 변했는지 봅니다.',caution:'계단의 높이 감소나 물구나무의 큰 기울기는 정상일 수 있습니다. 목표 자세 오차와 구분하세요.',needs:'몸체 위치·속도·자세·각속도와 좌표계',fields:preferred(['base/vz','analysis/angular_speed','analysis/body_speed','analysis/body_tilt'],family('body'),4)},
  {id:'tracking',label:'명령 추종',help:'같은 관절의 적용 목표와 기록 각도, 차이·속도·토크를 함께 봅니다.',caution:'목표의 변경 시각과 기록 기준을 확인하세요. 관절 추종 오차는 상태 추정 오차와 다릅니다.',needs:'같은 관절의 목표·위치·속도·토크, 적용 명령 시각',fields:tracking},
  {id:'estimation',label:'추정·오차',help:'추정값·보정값·오차가 관심 구간에서 어떻게 바뀌는지 봅니다.',caution:'추정값만으로 정확도를 평가할 수는 없습니다. 같은 좌표계·시각의 기준값과 오차 정의를 확인하세요.',needs:'추정 상태·기준 상태·오차·공분산 또는 보정값',fields:signals.filter(s=>!s.joint&&signalFamily(s)==='errors').map(s=>s.name).slice(0,4)},
  {id:'support',label:'접촉·지지',help:'접촉 관련 기록과 몸의 움직임을 같은 구간에서 확인합니다.',caution:'한쪽 지지와 접촉력 급변은 단계에 따라 정상일 수 있습니다. 미끄럼은 접촉 중 발 속도도 필요합니다.',needs:'접촉력·접촉 상태·발 속도·지면 여유와 시각',fields:preferred(['contact/FR','contact/FL','analysis/front_load',...(family('contact').length?['base/vz']:[])],family('contact'),4)},
  {id:'goals',label:'목표·경로',help:'이동 목표·기준 위치·경로 오차와 현재 위치의 관계를 봅니다.',caution:'목표와 상태의 좌표계·원점·시각이 같은지 먼저 확인하세요. 서로 다른 좌표를 자동으로 빼지 않습니다.',needs:'목표/기준 위치·자세·속도, 실제 상태와 좌표 변환',fields:goals.length?preferred(goals,[...goals,...['base/x','base/y'].filter(has)],5):[]},
  {id:'perception',label:'센서·지각',help:'기록된 높이·거리·지각 상태 채널을 봅니다. 전체 원본은 센서 탭에서 확인합니다.',caution:'몇 개 스칼라와 전체 이미지/격자는 다릅니다. 원본·정책 전처리 입력·참고 자료를 구분하세요.',needs:'height scan·거리/지각 요약·유효성·센서 원본과 시각',fields:match(/height_scan|height_grid|lidar|depth|point_count|scan_valid|perception|(?:^|[/_])(scan|camera)(?:$|[/_])/).slice(0,4)},
  {id:'actuation',label:'구동·한계',help:'토크·전류·포화·관절 한계 등 구동 상태를 확인합니다.',caution:'추정 토크와 실측 힘은 다릅니다. 제한값·제어기 상태 없이 힘 부족이나 포화를 단정하지 않습니다.',needs:'토크/전류·적용 명령·한계값·포화 플래그·온도',fields:actuation.length?preferred([joint?.fields.torque].filter(Boolean),actuation,5):[]},
  {id:'energy',label:'에너지·효율',help:'실제로 기록된 전력·에너지·효율 지표를 확인합니다.',caution:'토크만으로 소비 에너지를 만들지 않습니다. 일·전기 에너지·누적 기준을 구분하세요.',needs:'전력·에너지 또는 토크/속도·전압/전류와 적분 기준',fields:energy.slice(0,4)},
  {id:'policy',label:'정책 반응',help:'기록된 입력과 원본/적용 출력을 같은 상황에서 확인합니다.',caution:'원본 action과 스케일·클리핑 후 명령을 구분하세요. 영상만으로 미수집 입력을 복원하지 않습니다.',needs:'원본/정규화 관측·원본 action·적용 action·이력',fields:preferred([],[...family('input').slice(0,2),...family('action').slice(0,3)],5)},
  {id:'rewards',label:'보상·성과',help:'전체 보상·항목별 기여·기록된 성과 지표를 확인합니다.',caution:'학습 집계 보상과 실행 한 step의 보상은 다릅니다. 성공 기준과 종료 조건도 함께 확인하세요.',needs:'전체/항목별 보상·작업 오차·성공 플래그·평가 조건',fields:preferred(['reward_total'],[...family('reward'),...match(/success|completion|task_error|distance_to_goal/)],5)},
  {id:'events',label:'단계·종료',help:'동작 단계·접촉 전환·종료 이유가 바뀌는 순간을 확인합니다.',caution:'종료·시간 제한·실패는 같은 의미가 아닙니다. 플래그가0이라는 사실만으로 성공률을 만들지 않습니다.',needs:'동작 단계·전환/종료/실패 원인·시간 제한 플래그',fields:family('events').slice(0,4)},
  {id:'quality',label:'수집 상태',help:'유효성·지연·누락 등 실제 기록 상태 채널을 봅니다.',caution:'센서 원본에서 계산한 품질은 센서 탭에서 확인합니다. 미기록은0이 아닙니다.',needs:'원본/수신 시각·clock·sequence·유효성·지연/누락',fields:family('quality').slice(0,5)},
  {id:'general',label:'기록 살펴보기',help:'수집된 채널을 직접 골라 같은 구간의 변화와 수치를 봅니다.',caution:'단위·좌표계·기록 기준을 확인한 뒤 해석하세요.',needs:'수치 채널과 의미·단위·시각 명세',fields:names.filter(n=>!['time_s','episode_step'].includes(n)).slice(0,4)}
 ];
}
export function questions(run:Dict,jointName=''):AnalysisQuestion[]{
 const catalog=questionCatalog(run,jointName),specific=catalog.filter(q=>q.id!=='general'&&q.fields.length);
 return specific.length?specific:catalog.filter(q=>q.id==='general'&&q.fields.length);
}
export function nearestAxis(points:any[][],value:number,axis:'time'|'step'):any[]|undefined{
 const col=axis==='time'?1:0;return points.filter(p=>p[col]!=null&&Number.isFinite(p[col])).reduce((best,p)=>!best||Math.abs(p[col]-value)<Math.abs(best[col]-value)?p:best,undefined as any[]|undefined);
}
export function axisBounds(points:any[][],axis:'time'|'step'):ViewRange{
 const col=axis==='time'?1:0,values=points.filter(p=>p[col]!=null&&Number.isFinite(p[col])).map(p=>p[col]);
 if(!values.length)return [0,1];let lo=Infinity,hi=-Infinity;for(const v of values){lo=Math.min(lo,v);hi=Math.max(hi,v);}return [lo,hi===lo?lo+1:hi];
}
export function boundedRange(range:ViewRange,bounds:ViewRange):ViewRange{
 let start=Math.max(bounds[0],Math.min(range[0],bounds[1])),end=Math.max(bounds[0],Math.min(range[1],bounds[1]));
 if(!Number.isFinite(start)||!Number.isFinite(end)||end<=start)return bounds;return [start,end];
}
export function clipRange(clip:Dict|undefined):ViewRange|undefined{
 if(!clip)return;const start=clip.start_time,end=clip.frame_times?.at(-1)??start+Math.max(0,clip.duration-1/clip.fps)*(clip.playback_rate||1);
 return Number.isFinite(start)&&Number.isFinite(end)&&end>start?[start,end]:undefined;
}
export function rangeQuery(range:ViewRange|undefined,axis:'step'|'time'){
 return range?axis==='time'?{start_time:range[0],end_time:range[1]}:{start_step:range[0],end_step:range[1]}:{};
}
/** Scale to visible original/EMA values without discarding data before smoothing. */
export function visibleExtent(series:any[][][],range:ViewRange):ViewRange|null{
 let lo=Infinity,hi=-Infinity;
 for(const data of series)for(const point of data){const [x,y]=point;if(x>=range[0]-1e-9&&x<=range[1]+1e-9&&y!=null&&Number.isFinite(y)){lo=Math.min(lo,y);hi=Math.max(hi,y);}}
 if(!Number.isFinite(lo))return null;const span=hi-lo,pad=span>0?span*.07:Math.max(Math.abs(lo)*.05,1e-6);
 return [lo-pad,hi+pad];
}
