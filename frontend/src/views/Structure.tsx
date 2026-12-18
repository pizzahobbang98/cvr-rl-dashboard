import ModelFigure from './ModelFigure'
import ModelChannels from './ModelChannels'
import ModelLinks from './ModelLinks'
import {useState} from 'react';
import {Search} from 'lucide-react';
import {Dict,fmt} from '../api';
import {human,readable} from '../present';
import {Empty,Notice,Section,Select} from '../components/ui';
import ControllerStructure from './ControllerStructure';

export default function Structure({policy,view,onLinksChanged}:{policy:Dict,view:'model'|'io',onLinksChanged:()=>void}){
 const [search,setSearch]=useState(''),[role,setRole]=useState('policy');
 const observations:Dict[]=policy.observation_specs||[],groups=[...new Set<string>(observations.map(s=>s.group))];const group=groups.includes(role)?role:groups[0];
 const labels:Record<string,string>={policy:'정책이 보는 정보',actor:'정책이 보는 정보',critic:'학습할 때만 쓰는 정보',terrain:'주변 지형',terrain_critic:'학습용 지형',catch:'보조 정책 입력',handoff:'전환 정책 입력'};
 const env=policy.config?.environment||{},deploy=policy.config?.deployment||{};
 const [actionSource,setActionSource]=useState(Object.keys(deploy.actions||{}).length?'deployment':'environment'),[actionName,setActionName]=useState('');
 const actions:Dict=actionSource==='deployment'?deploy.actions||{}:env.actions||{},names=Object.keys(actions),action=actions[actionName]||actions[names[0]];
 const at=(value:any,index:number)=>Array.isArray(value)?value[index]:value;
 const scaleLabel=(value:any)=>value==null?'변경 없음':Array.isArray(value)?value.every(v=>v===value[0])?`${fmt(value[0])} · ${value.length}개 값 공통`:`값마다 다름 · ${value.length}개`:fmt(value);
 const jointLabel=(n:string)=>n.replace('_joint','').replace('FR_','오른쪽 앞다리 ').replace('FL_','왼쪽 앞다리 ').replace('RR_','오른쪽 뒷다리 ').replace('RL_','왼쪽 뒷다리 ').replace('thigh','위쪽 관절').replace('calf','무릎').replace('hip','벌림 관절');
 const agent=policy.config?.agent?.policy||{}
 if(policy.kind==='comparison')return <div className="view-stack"><Section title="비교하는 정책 버전" meta={policy.description}><div className="explain-grid">{policy.policy_versions.map((v:Dict)=><article key={v.id}><h3>{v.name}</h3><p>{v.description}</p><strong>{v.input_summary}</strong><p>{v.runtime_summary}</p></article>)}</div></Section><Section title="비교 범위"><p>{policy.comparison_scope}</p><p>‘동작 분석’에서 정책 버전과 조건·장면을 고르면 같은 실행의 영상·3D 자세·신호·실행 조건을 함께 확인합니다. ‘학습·평가’의 성공률은 선택 영상이 아닌 새 평가 전체를 기준으로 합니다.</p></Section></div>;
 if(policy.kind==='controller')return <ControllerStructure policy={policy} view={view}/>;
 return <div className="view-stack simple-policy"><ModelLinks policy={policy} onLinksChanged={onLinksChanged}/>
 {view==='model'?<>
 {!!policy.bundle?.other_logs?.length&&<div className="mi-line">
   <a className="btn secondary" href={'?'+new URLSearchParams({policy:policy.id,view:'training',...(new URLSearchParams(location.search).get('project')?{project:new URLSearchParams(location.search).get('project')!}:{})})}>학습 로그 보기 · {policy.bundle.other_logs.length}개 파일</a>
 </div>}
 {(policy.model||!policy.bundle?.other_logs?.length)&&<ModelFigure policy={policy}/>}
 {policy.warnings?.map((w:string,i:number)=><Notice key={i}>{w}</Notice>)}
 {policy.system_overview&&<Section title={policy.system_overview.title} meta={policy.system_overview.note}><div className="explain-grid">{policy.system_overview.items.map((item:Dict)=><div key={item.title}><h3>{item.title}</h3><p>{item.description}</p></div>)}</div></Section>} {policy.execution_stack?.length>0&&<Section title="이 정책의 실제 실행 구성" meta="저장된 전체 구성입니다. 포함된 보정망도 실행 조건에 따라 비활성일 수 있습니다. 구조 그림은 기본 모델입니다."><div className="module-grid">{policy.execution_stack.map((m:Dict)=><article className="module-summary" key={m.name}><h3>{m.name}</h3><p>{m.label}</p><strong>{m.input_dim?`${m.input_dim} → `:''}{m.output_dim}개 출력</strong></article>)}</div></Section>}
 {(agent.actor_hidden_dims||agent.critic_hidden_dims)&&<details className="mi-fold"><summary>학습 설정의 네트워크</summary>
   <div className="human-facts">{['actor_hidden_dims','critic_hidden_dims','activation'].filter(k=>agent[k]!=null).map(k=><div key={k}><span>{human(k)}</span><strong>{readable(agent[k])}</strong></div>)}</div>
 </details>}
 {policy.bundle&&<details className="mi-fold"><summary>연결한 파일</summary>
   {policy.model_source?.sha256&&<p>모델 SHA-256　<code>{policy.model_source.sha256}</code></p>}
   {[policy.bundle.model,...['settings','logs','other_logs','checkpoints'].flatMap(k=>(policy.bundle[k]||[]).map((m:Dict)=>m.name))].filter(Boolean).map(n=><div key={n}>{n}</div>)}
 </details>}
 </>:<>
 <ModelChannels policy={policy}/>
 <details className="mi-fold"><summary>관측 설정과 이력</summary><Section title="정책이 받는 정보" meta="입력의 의미와 처리 방식입니다. 실제 입력 값은 기록된 실행에서 확인합니다.">{groups.length?<><div className="observation-controls"><Select label="입력 용도" value={group} onChange={e=>setRole(e.target.value)}>{groups.map(g=><option key={g} value={g}>{labels[g]||g}</option>)}</Select><label className="search-box"><Search size={16}/><input aria-label="관측 검색" placeholder="자세, 관절, 지형…" value={search} onChange={e=>setSearch(e.target.value)}/></label></div><div className="easy-observations">{observations.filter(s=>s.group===group&&`${s.display_name} ${s.description}`.includes(search)).map(s=><article key={s.name}><h3>{s.display_name}</h3><p>{s.description}</p><div><span className="observation-role">{s.role}</span><span>배율 <b>{scaleLabel(s.scale)}</b></span><span>사용 이력 <b>{s.effective_history>0?`${s.effective_history}개 시점`:'현재 시점'}</b></span>{s.clip&&<span>입력 제한 <b>{readable(s.clip)}</b></span>}</div></article>)}</div></>:<Empty title="저장된 관측 명세가 없습니다">입력 크기만으로 각 값의 의미를 추정하지 않습니다.</Empty>}</Section>
 </details><details className="mi-fold"><summary>행동 배율과 제한</summary><Section title="행동 변환 설정"><div className="observation-controls"><Select label="행동 설정 출처" value={actionSource} onChange={e=>{setActionSource(e.target.value);setActionName('');}}><option value="deployment">배포·실행 설정{!Object.keys(deploy.actions||{}).length?' · 없음':''}</option><option value="environment">학습 환경 설정{!Object.keys(env.actions||{}).length?' · 없음':''}</option></Select>{names.length>1&&<Select label="행동 변환" value={actionName||names[0]} onChange={e=>setActionName(e.target.value)}>{names.map(n=><option key={n}>{n}</option>)}</Select>}</div><div className="human-facts">{[{label:'제어 주기',value:policy.control_dt?`${fmt(policy.control_dt,3)}초 · ${fmt(1/policy.control_dt,1)} Hz`:'기록 없음'},...['use_default_offset','speed_limit','max_joint_delta'].filter(k=>action?.[k]!=null).map(k=>({label:human(k),value:readable(action![k])}))].map(r=><div key={r.label}><span>{r.label}</span><strong>{r.value}</strong></div>)}</div>{Array.isArray(action?.joint_names)?<details className="readable-detail" open><summary>명령이 전달되는 관절 순서</summary><div className="table-scroll"><table><thead><tr><th>순서 · 관절</th><th>출력 배율</th><th>기본 자세 / offset</th><th>원본 출력 제한</th></tr></thead><tbody>{action.joint_names.map((n:string,i:number)=><tr key={n}><th>{i+1} · {jointLabel(n)}</th><td>{readable(at(action.scale,i))}</td><td>{readable(at(action.offset,i)??(action.use_default_offset?deploy.default_joint_pos?.[i]:undefined))}</td><td>{readable(Array.isArray(action.clip?.[0])?action.clip[i]:action.clip)}</td></tr>)}</tbody></table></div></details>:action&&<div className="human-facts">{['scale','clip','offset'].filter(k=>action[k]!=null).map(k=><div key={k}><span>{human(k)}</span><strong>{readable(action[k])}</strong></div>)}</div>}{action&&<p className="muted">출처: {actionSource==='deployment'?'배포·실행':'학습 환경'} 설정 · {actionName||names[0]}{actionSource==='deployment'?' · 실제 동작은 해당 실행에 적용된 설정을 기준으로 확인하세요.':''}</p>}{!action&&<p className="muted">행동 변환 설정이 연결되지 않았습니다.</p>}</Section><Notice>설정과 실행 값은 구분합니다. 관측·행동의 실제 변화는 해당 실행에 수집된 신호로 확인하세요.</Notice></details></>}
 </div>;
}
