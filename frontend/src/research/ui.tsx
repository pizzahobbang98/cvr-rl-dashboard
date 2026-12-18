import {useEffect,useRef,ReactNode} from 'react'
import {ArrowRight, X, Check, Copy, Info} from 'lucide-react'
import {useState} from 'react'
import {finished,latest} from './workflow'
import {api,Dict} from '../api'
import {useApi} from '../workspace'

export type D=Dict
export const offline=Boolean((window as any).__RESEARCH_PREVIEW__)
export const media=(file:string)=>(offline?'../frontend/public/':'./')+'research-local/'+file
export const post=(path:string,body:D={})=>api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})
export const jobs:D={queued:'실행 대기',training:'학습 중',evaluating:'평가 중',done:'실행 완료',failed:'실행 오류',cancelled:'취소됨'}
export const modes:D={archive:'불러온 기록',train:'새 학습',finetune:'추가 학습',evaluate:'재평가'}
export const label=(s:string)=>({anti:'ANTIFRAGILE',bad:'BAD',super:'손오공','super-shy':'Super Shy',whiplash:'Whiplash'} as D)[s]||s
export const number=(n:number,d=2)=>n==null?'—':n.toLocaleString('ko-KR',{maximumFractionDigits:d})
export const sign=(n:number,d=2)=>(n>0?'+':'')+number(n,d)
export const dated=(v:number)=>new Date(v*1000).toLocaleString('ko-KR',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'})
export const scale=(s:string)=>s==='%'?'%p':s
export const conditions=(e?:D)=>[...new Set<string>((e?.jobs||[]).flatMap((j:D)=>Object.keys(j.summary)))]
export const isNew=(e:D)=>e.protocol.startsWith('새 안무')
export const title=(e:D)=>e.arm&&e.mode==='archive'?
 (({A:'A · SONIC 단독',B:'B · 골반 오차 입력 없음',C:'C · 골반 오차 입력 사용'} as D)[e.arm]||e.name):e.name
export const names:D={'reward_weights.pose':'관절 자세 보상','reward_weights.path':'골반 위치 보상','reward_weights.velocity':'골반 속도 보상',learning_rate:'학습률',gamma:'할인율',gae:'GAE 계수',clip:'PPO 클리핑 범위',correction:'진입 보정'}
export const display=(e:D)=>title(e).replace(/(?:reward_weights\.\w+|learning_rate|gamma|gae|clip)=/g,(k:string)=>(names[k.slice(0,-1)]||k.slice(0,-1))+' ')
export const qualified=(e:D)=>display(e)+(e.mode==='archive'&&e.arm?'  ·  '+(isNew(e)?'새 안무':'개발곡'):'')
export function options(p:D){
 const all:D[]=p.experiments||[]
 const done=all.filter(e=>conditions(e).length)
 const pinned=done.find(e=>e.id===p.pinned_baseline&&finished(e))
 if(pinned)return {done,a:pinned,b:latest(p,pinned) as D|undefined}
 const compatible=(x:D)=>done.filter(e=>e.id!==x.id&&x.protocol===e.protocol&&conditions(x).some(c=>conditions(e).includes(c)))
 const a=done.find(e=>e.mode==='archive'&&e.arm==='B'&&!isNew(e)&&compatible(e).length)||[...done].reverse().find(x=>compatible(x).length)||done[0]
 const candidates=a?compatible(a):[]
 const b=candidates.find(e=>e.arm==='C')||candidates[0]
 return {done,a,b}
}
export function useComparison(project_id:string,a?:D,b?:D,condition?:string){
 const query=useApi(a&&b&&condition?'/research-compare?'+new URLSearchParams({left:a.id,right:b.id,condition,project_id}):null)
 const revision=[a?.replay_version,b?.replay_version].join(':')+[a,b].flatMap(e=>e?.jobs||[]).map(j=>j.id+'-'+j.updated).join(',')
 const last=useRef(revision)
 useEffect(()=>{
  if(last.current!==revision&&query.data)query.reload()
  last.current=revision
 },[revision])
 const d=query.data
 if(!d)return query
 if(!d.rows?.every((m:D)=>m.selected))return {...query,data:null,error:'비교 기능을 업데이트하려면 서버를 다시 시작하거나 저장본을 다시 만드세요.'}
 return {...query,data:{...d,rows:d.rows.map((m:D)=>({...m,...m.selected}))}}
}
export const direction=(m:D)=>m.goal==='min'?'작을수록 좋음':'클수록 좋음'
export const niceMetric=(m:D)=>m.key==='seconds'&&m.name==='실행 시간'?'동작 유지 시간':m.name
export const outcomes=(d:D,k:string)=>d.cases.reduce((r:number[],v:D)=>{
 const i=(v.left[k]===100?2:0)+(v.right[k]===100?1:0)
 r[i]++;return r
},[0,0,0,0])
export function LinkTo({text,go}:{text:string,go:()=>void}){
 return <button className="rx-link" onClick={go}>{text}<ArrowRight size={15}/></button>
}
export function Note({children,bad=false}:{children:ReactNode,bad?:boolean}){
 return children?<div className={'rx-note'+(bad?' warn':'')} role={bad?'alert':'note'}><Info size={17}/><div>{children}</div></div>:null
}
export function Popup({title,children,close}:{title:string,children:ReactNode,close:()=>void}){
 const ref=useRef<HTMLDialogElement>(null)
 useEffect(()=>{
  const node=ref.current!,before=document.activeElement as HTMLElement,old=document.body.style.overflow
  document.body.style.overflow='hidden'
  if(node.showModal)node.showModal();else node.open=true
  return ()=>{node.close?.(); document.body.style.overflow=old;before?.focus()}
 },[])
 return <dialog ref={ref} className="rx-modal" aria-label={title} onCancel={e=>{e.preventDefault();close()}}
   onClick={e=>{if(e.target===e.currentTarget)close()}}>
   <div><div className="rx-between"><h2>{title}</h2><button className="rx-icon" aria-label="닫기" onClick={close}><X size={19}/></button></div>{children}</div>
 </dialog>
}
export function CopyLine({text}:{text:string}){
 const [s,msg]=useState('')
 return <div className="rx-copy"><code>{text}</code><button type="button" aria-label="명령 복사" onClick={async()=>{
 try{await navigator.clipboard.writeText(text);msg('복사됨')}catch{msg('직접 선택해 주세요')}
 }}>{s==='복사됨'?<Check size={15}/>:<Copy size={15}/>}{s||'복사'}</button></div>
}
export function Terms({close}:{close:()=>void}){
 const terms=[
 ['프로젝트와 실험','같은 과업을 다루는 연구를 프로젝트에 모읍니다. 하나의 설정으로 여러 시드를 돌려도 실험은 하나입니다.'],
 ['학습 시드','모델을 학습할 때 쓰는 난수의 시작값입니다. 42와 43은 따로 학습한 두 정책을 뜻합니다.'],
 ['평가 시드와 레인','MAPush에서 평가 시드는 환경을 정하는 번호이고 레인은 한 번에 비교한 통로 번호입니다. 같은 시드와 같은 레인의 결과를 맞춰 봅니다.'],
 ['평가 초기조건','같은 모델을 여러 시작 자세나 환경에서 시험합니다. R1의 0번은 원래 자세, 1~16번은 관절을 조금씩 바꾼 자세입니다.'],
 ['평가 한 쌍','같은 시작 조건에서 두 방법을 한 번씩 실행해 비교합니다. 두 시드에 각각 17번이면 34쌍입니다.'],
 ['골반 경로 오차','매 순간 목표와 실제 골반 사이의 수평 거리를 제곱해 평균한 뒤 제곱근을 구합니다. 단위는 cm이고 작을수록 좋습니다.'],
 ['완주와 전체 통과','끝까지 서 있으면 완주입니다. R1은 완주하면서 골반 오차 15 cm, 관절 오차 10°, 손발 오차 10 cm 기준을 모두 만족해야 전체 통과입니다.'],
 ['개발곡과 새 안무','개발곡은 학습 중 점검에 쓴 두 곡입니다. 새 안무 세 곡은 별도 평가에 쓴 기록입니다.'],
 ['체크포인트','특정 시점에 저장한 모델입니다. 같은 모델을 다시 평가하거나 추가 학습의 출발점으로 쓸 수 있어요.'],
 ['추가 학습','저장한 모델 가중치에서 출발합니다. R1은 최적화 상태를 새로 만들고 결과를 별도 폴더에 저장합니다.'],
 ['학습률','한 번에 모델 가중치를 얼마나 바꿀지 조절하는 값입니다.'],
 ['%p','두 비율의 차이입니다. 성공률이 80%에서 90%가 되면 10%p 올랐습니다.']]
 return <Popup title="사용법과 준비할 파일" close={close}>
  <p>서버에서 접근할 수 있는 로컬 폴더를 선택하세요. 외부로 파일을 올릴 필요가 없습니다.</p>
  <details open><summary>모델과 학습 로그 보기</summary>
   <p>모델 폴더 연결 → 모델이 있는 폴더 열기 → 이 폴더 선택 → 파일 확인 → 연결하기</p>
   <p>홈에서 폴더 이름을 눌러 이동하거나 경로를 입력하고 이동을 누르세요. ONNX가 여러 개면 분석할 모델을 고르세요. 원격 접속에서는 서버가 허용한 폴더가 표시됩니다.</p>
   <p>구조 그림은 ONNX, 차원별 단위는 model_io.json을 사용합니다. CSV나 JSONL만 있어도 학습 로그를 볼 수 있습니다. 스텝과 보상·손실을 각각 숫자 열로 기록하세요.</p>
   <p>같은 프로젝트에서 여러 모델을 비교하려면 각 모델의 프로젝트 연결에서 실험과 완료한 실행을 선택하세요.</p>
  </details>
  <details><summary>평가 결과 가져오기</summary>
   <p>프로젝트 추가 → 내 컴퓨터에서 폴더 선택에서 연구 폴더를 고르세요. 이미 만든 프로젝트에서는 프로젝트 폴더 연결을 누르세요.</p>
   <p>프로젝트의 results 또는 eval 폴더에 있는 평가 JSON을 읽습니다. 자동 수집을 켜면 현재 보고 있는 프로젝트만 10초마다 확인합니다. 다른 프로젝트로 바꾸면 수집할 폴더도 바뀝니다.</p>
   <p>파일 예시는 docs/RESEARCH.md의 ‘기존 학습 프로그램에서 결과만 보내기’에 있습니다. 학습 로그만으로 실험의 평가 결과를 만들 수 없습니다.</p>
  </details>
  <details><summary>기준 고정과 빠진 평가 확인</summary>
   <p>개요에서 기준 모델을 고정하면 같은 평가 기준과 공통 조건이 있는 최신 완료 실험을 찾습니다. 수동 비교 후에는 ‘최신 실험과 비교’를 누르세요.</p>
   <p>실험 기록 → 빠진 평가 조건 확인에서 목표 번호를 입력합니다. 0-16은 0과 16을 포함한 17개입니다. 추가 평가는 새 실험으로 등록합니다.</p>
  </details>
  <details><summary>추가 학습과 재평가</summary>
   <p>연결한 실행에 실제 체크포인트가 있어야 합니다. ONNX나 파일 이름만으로 학습할 수 없습니다. 계획을 확인하고 대기열에 등록한 후 안내된 터미널 명령을 별도로 실행합니다.</p>
  </details>
  <details><summary>언제 업데이트되나요?</summary>
   <p>프로젝트 목록과 실험 기록은 화면이 보일 때 15초마다 갱신됩니다. 열린 로그는 ‘다시 읽기’를 누르세요. Git 커밋은 결과 수집이나 화면 빌드를 실행하지 않습니다.</p>
  </details>
  <details><summary>용어 안내</summary><dl className="rx-terms">{terms.map(([a,b])=><div key={a}><dt>{a}</dt><dd>{b}</dd></div>)}</dl></details></Popup>
}
