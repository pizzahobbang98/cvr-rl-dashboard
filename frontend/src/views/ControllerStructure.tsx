import {ArrowRight} from 'lucide-react';
import {Dict} from '../api';
import {Notice,Section} from '../components/ui';

export default function ControllerStructure({policy,view}:{policy:Dict,view:'model'|'io'}){
 const overview=policy.system_overview;
 return <div className="view-stack simple-policy">
  <Notice>{policy.description}</Notice>
  {view==='model'?<Section title="비행 제어 흐름" meta="이번 실행에 사용한 제어기와 상태 추정의 역할입니다.">
   <div className="overview-flow">{(policy.controller_flow||[]).map((item:Dict,i:number,items:Dict[])=><div className="overview-flow-item" key={item.title}><div><span className="flow-index">0{i+1}</span><h3>{item.title}</h3><strong>{item.value}</strong><p>{item.description}</p></div>{i<items.length-1&&<ArrowRight size={21}/>}</div>)}</div>
  </Section>:<Section title="기록된 입력과 명령" meta="좌표계와 출처를 구분해서 신호를 해석합니다."><div className="explain-grid">{(policy.controller_io||[]).map((item:Dict)=><div key={item.title}><h3>{item.title}</h3><p>{item.description}</p></div>)}</div></Section>}
  {overview&&<Section title={overview.title} meta={overview.note}><div className="explain-grid">{overview.items.map((item:Dict)=><div key={item.title}><h3>{item.title}</h3><p>{item.description}</p></div>)}</div></Section>}
 </div>;
}
