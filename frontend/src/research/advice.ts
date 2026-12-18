import {markdown,md,mixed,fmt,deltaUnit,type Report} from './report.ts'

type D=Record<string,any>
export type Idea={title:string,why:string,action?:'evaluate'|'train',seeds?:number[],tests?:number[]}
export const statuses:Record<string,string>={explore:'탐색 비교',hold:'판정 보류',met:'목표 달성',miss:'목표 미달'}

export function recommendations(d:D,a:D,b:D,report:Report,protocol:string):Idea[]{
 const proposals:Idea[]=[]
 const absent=(d.absent||[]).some(Boolean)
 const pending=[a,b].some(e=>e.jobs.some((j:D)=>['training','evaluating','queued'].includes(j.state)))
 const failed=[a,b].flatMap(e=>e.jobs).filter(j=>j.state==='failed')
 if(pending)proposals.push({title:'진행 중인 작업의 결과 확인',why:'아직 끝나지 않은 작업이 있어요. 현재 결과는 중간 집계입니다.'})
 if(failed.length)proposals.push({title:'오류로 끝난 작업 확인',why:'실험 기록에서 오류 원인을 먼저 확인하세요. 해당 학습 시드 · '+failed.map(j=>j.seed??'미기록').join(', ')})
 const unverified=d.mismatches||d.verified<d.n
 const unmatched=d.excluded.some(Boolean)||d.diff.eval_seeds||absent||d.coverage.some((x:D)=>x.missing>0)
 const canEvaluate=b.protocol===protocol&&b.jobs.some((j:D)=>j.checkpoint&&j.state==='done'&&j.seed!=null)
 if(unverified||unmatched){
   const tests=a.eval_seeds||[]
   const seeds=b.jobs.filter((j:D)=>j.checkpoint&&j.state==='done'&&j.seed!=null&&a.jobs.some((x:D)=>x.state==='done'&&(x.seed===j.seed||x.seed==null))).map((j:D)=>j.seed)
   const ready=!pending&&canEvaluate&&seeds.length&&tests.length&&tests.length<=1000
   proposals.push({title:'시작 조건을 맞춰 재평가',why:unverified?'초기 상태를 확인하지 못한 쌍이 있습니다. 두 실행 모두 같은 초기 상태를 사용하고 해시를 기록하세요.':'비교에 빠진 시행이 있습니다. 두 모델에 같은 평가 번호를 적용하세요.',
     ...(ready?{action:'evaluate' as const,seeds,tests}:{})})
 }
 if(d.early)proposals.push({title:'조기 종료 전후 비교',why:d.early+'쌍에서 조기 종료가 있었어요. 두 모델이 함께 움직인 구간의 오차와 전체 완주율을 나눠 확인하세요.'})
 const n=report.metrics[0]?.by_seed.filter(x=>x.seed!=null).length||0
 if(!pending&&!failed.length&&!d.shared.some(Boolean)&&(n<2||report.metrics.some(mixed))){
   const used=new Set([...a.jobs,...b.jobs].map(j=>j.seed))
   let next=0
   while(used.has(next))next++
   const canTrain=b.mode==='train'&&b.protocol===protocol&&b.steps>0&&Object.keys(b.changes||{}).length<=1
   proposals.push({title:'같은 학습 시드로 두 설정 반복',why:(n<2?'비교한 학습 시드가 부족합니다.':'시드에 따라 변화 방향이 다릅니다.')+' 두 설정에 새 시드 '+next+'번을 함께 추가하는 방법이 있습니다.',
      ...(canTrain?{action:'train' as const,seeds:[next],tests:b.eval_seeds}:{})})
 }
 if(report.changes.length>1)proposals.push({title:'한 가지 설정만 바꾼 대조 실험',why:'여러 설정이 동시에 달라졌습니다. 나머지를 고정해 개별 효과를 확인하세요.'})
 if(!proposals.length)proposals.push({title:'다른 평가 조건에서 재확인',why:'같은 변화가 처음 보는 조건에서도 유지되는지 확인할 수 있어요. 현재 결과만으로 일반화 여부를 알 수 없습니다.'})
 return proposals
}

export function researchNote(report:Report,question:string,decision:string,details:string[],ideas:Idea[],stamp:string){
 return ['# 연구 노트',stamp,'','## 연구 질문',md(question),'','## 사전 기준과 결과',md(decision),
   ...details.map(v=>'- '+md(v)),'',markdown(report).replace(/^# 실험 비교/,'## 비교한 실험'),
   '## 해석과 결정','- 관찰한 변화와 원인 가설을 구분해 적어 주세요.','- 결정과 근거를 적어 주세요.','',
   '## 다음 실험 후보 (선택)',...ideas.map(t=>'- '+md(t.title)+' · '+md(t.why)),''].join('\n')
}

export function assessment(d:D,report:Report){
 const status=d.decision?.status||'explore'
 const details=[...(d.decision?.reasons||[])]
 if(status!=='explore')for(const check of d.decision.checks){
   const m=report.metrics.find(m=>m.key===check.key)
   if(m)details.push(m.name+(check===d.decision.checks[0]?' 평균 변화 ':' 가장 불리한 시드의 변화 ')+fmt(check.delta)+' '+deltaUnit(m))
 }
 return {title:statuses[status],details,status}
}
