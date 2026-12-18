import {useEffect} from 'react'
import {Activity as Pulse, ChevronDown} from 'lucide-react'
import {useApi} from '../workspace'
import {D,CopyLine,dated,jobs,number,offline} from './ui'

const phase:D={saved:'모델 저장됨',waiting:'이번 목표 기록 없음',stale:'최근 기록 없음',saving:'모델 저장 확인 중',recent:'진행 기록 확인'}
function Progress({step,total,unit}:{step:number,total:number,unit:string}){
 return <div className="rx-progress">
  <progress max={total} value={Math.min(total,step)} aria-label={unit+' 진행률'}/>
  <b>{number(step)} / {number(total)} {unit}</b>
 </div>
}
function speed(j:D,live:boolean){
 if(!live||j.stale)return null
 return <>{j.speed!=null&&<span>{number(j.speed)} 전이/초</span>}{j.minutes!=null&&<span>이 작업 {j.minutes<.1?'1분 미만':'약 '+number(j.minutes,1)+'분'} 남음</span>}</>
}
export function Activity(){
 const q=useApi<D>('/research-activity')
 useEffect(()=>{
  if(offline)return
  const timer=setInterval(()=>{if(!document.hidden)q.reload()},15000)
  return ()=>clearInterval(timer)
 },[])
 const data=q.data
 if(!data?.at)return q.error?<p className="rx-small" role="status">진행 상태를 불러오지 못했어요. 실험 기록은 계속 볼 수 있습니다.</p>:null
 const live=!offline&&!data.snapshot
 const ext=data.external, external:D[]=ext?.jobs||[], active=external.find(j=>j.state==='recent'||j.state==='saving')
 const saved=external.filter(j=>j.state==='saved').length
 const waiting=data.jobs.filter((j:D)=>j.state==='queued').length
 const running=data.jobs.length-waiting
 const state=active?active.group+' · 시드 '+active.seed+(live?'':' 기록'):saved===external.length?'학습 모델 저장 완료':'최근 진행 기록 없음'
 return <section className="rx-activity rx-panel" aria-label="학습과 평가 현황">
  <div className="rx-between">
   <div className="rx-row"><Pulse size={19}/><h2>학습과 평가</h2>
   {running>0&&<span className="rx-tag">실행 등록 {running}건</span>}{waiting>0&&<span className="rx-tag">대기 {waiting}건</span>}</div>
   <div className="rx-row rx-small">
    {data.devices.length?data.devices.map((g:D)=><span key={g.index}>GPU {g.index} 사용률 <b>{g.load}%</b> · 메모리 {number(g.used/1024,1)} / {number(g.total/1024,1)} GiB</span>):<span>GPU 사용률 확인 불가</span>}
    <span>{live?'15초마다 확인':'저장본'} · {dated(data.at)}</span>
   </div>
  </div>
  {ext&&<>
   <div className="rx-activity-row">
    <div><strong>R1 보상 비교</strong>　{state}<div className="rx-small">목표 {number(ext.target)}회 · 모델 {saved}/{external.length}개 저장</div></div>
    <div>{active?<Progress step={active.step} total={ext.target} unit="회"/>:<Progress step={saved} total={external.length} unit="개"/>}
     {active&&<div className="rx-row rx-small">{speed(active,live)}</div>}</div>
   </div>
   {ext.evaluations.map((s:D)=><div className="rx-activity-row" key={s.suite+s.starts}>
    <b>{s.suite==='dev'?'개발곡':'추가 두 곡'} · 시작 자세 {s.starts}개 · {s.summary?'집계표 저장됨':'평가 파일 수'}</b>
    <Progress step={s.count} total={s.total} unit="개"/>
   </div>)}
  </>}
  {!ext&&!data.jobs.length&&<p className="rx-small">등록된 학습이나 평가 대기가 없어요.</p>}
  {data.jobs.filter((j:D)=>j.state!=='queued').map((j:D,i:number)=><div key={i} className="rx-activity-row">
    <a href={'?project='+encodeURIComponent(j.project)+'&tab=runs'}><b>{j.projectName}</b> · {j.name} · 시드 {j.seed}</a>
    <div>{j.target>0&&<Progress step={j.step} total={j.target} unit="스텝"/>}
    <div className="rx-row rx-small">{jobs[j.state]}{j.invalid?<b className="negative">계산값 이상 · 최근 로그 확인</b>:j.stale?' · 최근 기록 없음':''}{speed(j,live)}</div></div>
  </div>)}
  {(ext||waiting>0)&&<details><summary>조건별 진행 상황{waiting>0?'과 대기 목록':''} <ChevronDown size={15}/></summary>
   {ext&&<><p className="rx-small">R1 보상 비교는 따로 실행한 실험입니다. 마지막으로 기록된 반복 수를 표시합니다. 3분간 기록이 없으면 남은 시간을 숨깁니다. 모델 저장과 평가 통과는 별개입니다.</p>
    <div className="rx-activity-grid">{external.map(j=><div key={j.group+j.seed}>
     <strong>{j.group} · 시드 {j.seed}</strong><span>{phase[j.state]} {j.step>0&&' · '+number(j.step)+'회'}</span>
    </div>)}</div></>}
   {data.jobs.filter((j:D)=>j.state==='queued').map((j:D,i:number)=><p key={i}><a href={'?project='+encodeURIComponent(j.project)+'&tab=runs'}>{j.projectName} · {j.name} · 시드 {j.seed} · 실행 대기</a></p>)}
  </details>}
  {!offline&&!live&&<details><summary>저장된 시점의 기록입니다. 실시간으로 보려면</summary>
    <p>기존 서버에는 진행 상황 조회 기능이 없습니다. 저장소에서 아래 명령을 실행한 뒤 <a className="rx-link" href="http://127.0.0.1:18767/">실시간 화면 열기</a>를 누르세요. 기존 학습은 그대로 진행됩니다.</p>
    <CopyLine text=".venv/bin/python -m backend.cli serve --port 18767"/></details>}
 </section>
}
