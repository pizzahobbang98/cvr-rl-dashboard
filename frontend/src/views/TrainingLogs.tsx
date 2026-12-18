import {useEffect,useState} from 'react'
import {RefreshCw} from 'lucide-react'
import {api,Dict as D,fmt} from '../api'
import {Button,ErrorMessage,Loading,Section,Select} from '../components/ui'
import {useApi} from '../workspace'

const colors=['#225eb1','#c45a17','#0c816a','#7451b2','#98406a','#487892','#596128','#603728']
const titles:Record<string,string>={
  steps:'학습 스텝',step:'스텝',global_step:'전체 스텝',total_steps:'누적 스텝',iteration:'반복 횟수',update:'업데이트 횟수',
  reward:'보상',mean_reward:'평균 보상',reward_mean:'평균 보상',return:'누적 보상',loss:'손실',
  actor_loss:'정책 손실',policy_loss:'정책 손실',critic_loss:'가치 손실',value_loss:'가치 손실',
  success_rate:'성공률',entropy:'엔트로피',learning_rate:'학습률',path_cm:'골반 경로 오차 (cm)',joint_deg:'관절 각도 오차 (°)',
}
const title=(key:string)=>titles[key.toLowerCase()]||key
const name=(key:string)=>title(key)===key?key:title(key)+' · '+key
type Source={id:string,file:string,label:string}
const short=(n:number)=>Math.abs(n)>=1e5||Math.abs(n)<.001&&n!==0?n.toExponential(2):fmt(n,4)
function Curves({data,x,y}:{data:D[],x:string,y:string}){
  const series=data.flatMap(log=>log.series.map((s:D)=>({...s,label:[
    log.label,s.seed!=null?(log.seed_key==='seed'?'시드 ':'학습 시드 ')+s.seed:'',s.group,
    s.segment>1?'구간 '+s.segment:''].filter(Boolean).join(' · ')})))
  const points:number[][]=series.flatMap(s=>s.points)
  if(!points.length)return <p>선택한 두 열에 함께 기록된 숫자가 없습니다.</p>
  const bounds=(i:number)=>points.reduce(([lo,hi],p)=>[Math.min(lo,p[i]),Math.max(hi,p[i])],[Infinity,-Infinity])
  const [left,right]=bounds(0),[min,max]=bounds(1)
  const pad=max===min?Math.abs(min)*.05||1:(max-min)*.06
  const lo=min-pad,hi=max+pad
  const X=(v:number)=>left===right?476:96+(v-left)/(right-left)*760
  const Y=(v:number)=>265-(v-lo)/(hi-lo)*226
  const ticks=[0,.25,.5,.75,1]
  return <>
    <div className="mi-chart">
      <svg viewBox="0 0 920 330" role="img" aria-label={title(x)+'에 따른 '+title(y)} fill="#344862" fontSize="13">
        <text x="96" y="20" fontWeight="600">{title(y)}</text>
        {ticks.map(k=>{
          const v=lo+k*(hi-lo),u=left+k*(right-left)
          return <g key={k}>
            <line x1="96" x2="856" y1={Y(v)} y2={Y(v)} stroke="#dce5ef"/>
            <text x="85" y={Y(v)+4} textAnchor="end">{short(v)}</text>
            {(left!==right||!k)&&<text x={X(u)} y="289" textAnchor="middle">{short(u)}</text>}
          </g>
        })}
        <text x="476" y="319" textAnchor="middle" fontWeight="600">{title(x)}</text>
        {series.map((s,i)=><g key={i} stroke={colors[i%colors.length]} fill="none">
          <title>{s.label}</title>
          <polyline points={s.points.map(([a,b]:number[])=>X(a)+','+Y(b)).join(' ')}
            strokeDasharray={i%2?'7 3':undefined} strokeWidth={2.3} strokeLinejoin="round"/>
          {(s.points.length<=40?s.points:s.points.slice(-1)).map(([a,b]:number[],j:number)=>
            <circle key={j} cx={X(a)} cy={Y(b)} r="3.5" fill={colors[i%colors.length]}>
              <title>{s.label} · {fmt(a)} → {fmt(b,7)}</title>
            </circle>)}
        </g>)}
      </svg>
    </div>
    <div className="mi-legends">{series.map((s,i)=><span key={i}>
      <i style={{borderTop:'3px '+(i%2?'dashed':'solid')+' '+colors[i%colors.length]}}/>{s.label} · 마지막 값 <b>{fmt(s.points.at(-1)[1],6)}</b>
    </span>)}</div>
    {data.map((log,i)=><p className="muted" key={i}>{log.label} · {fmt(log.rows)}행 중 사용 {fmt(log.rows-log.invalid)}행
      {!!log.invalid&&' · 값 없음·형식 오류 '+fmt(log.invalid)+'행 제외'}
      {!!log.omitted&&' · 구간별 최솟값·최댓값 표시, '+fmt(log.omitted)+'점 생략'}</p>)}
    {series.some(s=>s.segment>1)&&<p className="muted">스텝이 감소하거나 중복된 곳, 값이 빠진 곳은 선을 끊었습니다.</p>}
    <details className="mi-fold"><summary>마지막 기록 확인</summary>
      <div className="table-scroll"><table><thead><tr><th>로그</th><th>{title(x)}</th><th>{title(y)}</th></tr></thead>
        <tbody>{series.map((s,i)=>s.points.slice(-5).map(([a,b]:number[],j:number)=>
          <tr key={i+'-'+j}><td>{s.label}</td><td>{fmt(a)}</td><td>{fmt(b,8)}</td></tr>))}</tbody>
      </table></div>
    </details>
  </>
}

function useCurve(source:Source|undefined,x:string,y:string,tick:number){
  const [result,set]=useState<{key:string,data?:D,error?:string}>()
  const key=source?JSON.stringify([source.id,source.file,x,y,tick]):''
  useEffect(()=>{
    if(!source)return
    const c=new AbortController()
    api('/policies/'+encodeURIComponent(source.id)+'/training-log',{method:'POST',signal:c.signal,
      headers:{'Content-Type':'application/json'},body:JSON.stringify({file:source.file,x:x||null,y:y||null})})
      .then(data=>{if(!c.signal.aborted)set({key,data})})
      .catch(e=>{if(!c.signal.aborted)set({key,error:e.message})})
    return ()=>c.abort()
  },[key])
  return result?.key===key?result:{loading:!!key,error:'',data:undefined}
}

export default function TrainingLogs({policy,policies}:{policy:D,policies:D[]}){
  const pid=new URLSearchParams(location.search).get('project')
  const ctx=useApi(pid?'/research/'+encodeURIComponent(pid):null)
  const own:Source[]=(policy.bundle?.other_logs||[]).map((f:D)=>({id:policy.id,file:f.name,label:f.name+' · '+policy.name}))
  const linked:D[]=ctx.data?.model_links||[]
  const others:Source[]=linked.some(l=>l.policy_id===policy.id)?linked.filter(l=>l.policy_id!==policy.id).flatMap(l=>
    (policies.find(p=>p.id===l.policy_id)?.training_files||[]).map((file:string)=>({id:l.policy_id,file,label:file+' · '+l.name}))):[]
  const [file,choose]=useState(own.find(s=>/(^|\/)(train|log|progress)\./i.test(s.file))?.file||own[0]?.file)
  const [compare,select]=useState(''),[tick,reload]=useState(0),[x,setX]=useState(''),[y,setY]=useState('')
  const options=[...own.filter(v=>v.file!==file),...others]
  const first=own.find(s=>s.file===file)||own[0],second=options.find(o=>o.id+'/'+o.file===compare)
  const a=useCurve(first,x,y,tick),d=a.data
  const b=useCurve(d?.x&&d?.y?second:undefined,d?.x,d?.y,tick)
  if(!first)return null
  return <Section title="학습 로그" action={<Button onClick={()=>reload(tick+1)}><RefreshCw size={14}/>다시 읽기</Button>}>
    <div className="mi-log-fields">
      <Select label="로그 파일" value={first.file} onChange={e=>{choose(e.target.value);setX('');setY('');select('')}}>
        {own.map(f=><option key={f.file}>{f.file}</option>)}
      </Select>
      {d&&<>
        <Select label="가로축" value={d.x||''} onChange={e=>{setX(e.target.value);setY('')}}>
          <option value="">스텝 열 선택</option>{d.columns.map((k:string)=><option key={k} value={k}>{name(k)}</option>)}
        </Select>
        <Select label="지표" value={d.y||''} onChange={e=>setY(e.target.value)}>
          {d.metrics.map((k:string)=><option key={k} value={k}>{name(k)}</option>)}
        </Select>
        {!!options.length&&<Select label="함께 볼 로그" value={second?compare:''} onChange={e=>select(e.target.value)}>
          <option value="">선택 안 함</option>{options.map(o=><option key={o.id+'/'+o.file} value={o.id+'/'+o.file}>{o.label}</option>)}
        </Select>}
      </>}
    </div>
    <ErrorMessage error={a.error||b.error||''}/>
    {(!d&&!a.error||second&&d?.x&&d.y&&!b.data&&!b.error)&&<Loading/>}
    {d&&(!d.x||!d.y?<p>가로축과 지표에 사용할 숫자 열이 필요합니다. 행 번호는 스텝으로 간주하지 않습니다.</p>:
      <Curves x={d.x} y={d.y} data={[{...d,label:first.label},...(second&&b.data?[{...b.data,label:second.label}]:[])]}/>)}
    <p className="muted">파일에 기록된 값입니다. 폴더만으로 모델과 로그의 관계를 확인할 수 없습니다. 비교할 때 단위와 집계 방식을 확인하세요.</p>
  </Section>
}
