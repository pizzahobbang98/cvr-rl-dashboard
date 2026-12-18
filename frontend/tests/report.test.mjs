import {test} from 'node:test'
import assert from 'node:assert/strict'
import {alignedMeasure,chart,csv,markdown,change,mixed,safeLabel} from '../src/research/report.ts'

function pair(seed,n,x,y){
 return {seed,n,results:{a:{error:x,complete:100},b:{error:y,complete:n?100:0}}}
}
const rows=[pair(0,2,10,14),pair(1,2,10,8),pair(1,2,10,8),pair(1,2,10,8),pair(1,0,0,0)]
const error=(data)=>alignedMeasure(data,'a','b',['error','거리','cm'],false)
const rate=alignedMeasure(rows,'a','b',['complete','완주율','%'],true)
const report={left:'기준 설정',right:'비교 설정',total:5,context:'합성 조건',method:'시행별 평균',
 changes:['학습률 0.01 → 0.02'],alerts:['오류 1건 제외'],limits:['검증용'],metrics:[error(rows),rate]}

test('aligned runs weight attempts equally, keep failed rollouts in completion, SD uses seed deltas',()=>{
 const m=error(rows)
 assert.equal(m.n,4)
 assert.equal(m.delta,-.5)
 assert.deepEqual(m.by_seed.map(s=>s.n),[1,3])
 assert.ok(Math.abs(m.sd-Math.sqrt(18))<1e-12)
 assert.equal(change(m),'개선')
 assert.ok(mixed(m))
 assert.equal(rate.n,5)
 assert.equal(rate.delta,-20)
 const md=markdown(report)
 for(const s of ['검증용','공통 구간','시드별 방향 다름','학습률','오류 1건 제외','-20 %p'])assert.ok(md.includes(s))
 const data=csv(report)
 assert.equal(data.trimEnd().split('\r\n').length,7)
 assert.match(data,/"전체",,5,5,100,80,-20,"%p"/)
 assert.match(data,/"시드별",0,1,5,10,14,4/)
})
test('empty cohort never looks like zero, one seed has no dispersion',()=>{
 const m=error(rows.slice(-1))
 assert.equal(change(m),'비교 불가')
 assert.equal(chart(report,m),'')
 assert.equal(error(rows.slice(0,1)).sd,null)
 assert.match(markdown({...report,metrics:[m]}),/—\|—\|—\|비교 불가/)
})
test('exports escape markup, neutralize formulas, omit paths and keep units',()=>{
 const r={...report,left:' =3+4',right:'<script> | ](x)',context:'/local/test'}
 assert.ok(csv(r).includes("'=3+4"))
 assert.equal(safeLabel('rad/s'),'rad/s')
 assert.doesNotMatch(markdown(r),/<script>|\/local\//)
 for(const compact of [true,false]){
   const svg=chart(r,error(rows),compact)
   assert.doesNotMatch(svg,/<script>|NaN|Infinity|\/local\//)
   assert.ok(svg.includes('공통 구간 4/5쌍'))
   assert.ok(svg.includes('오류 1건 제외'))
   assert.ok(svg.includes('거리 (cm)'))
 }
})

test('conditional seed estimates, missing records and status warnings agree in both documents',()=>{
 const m={...error(rows),scope:'completed',left:10,right:11,delta:1}
 const r={...report,total:6,coverage:'비교 6/9회 수집 (미수집 3회)',alerts:['초기 상태 미확인 6쌍'],metrics:[m]}
 const md=markdown(r), data=csv(r)
 for(const file of [md,data]){
   for(const text of [r.coverage,...r.alerts,'둘 다 완주','시드별 표본 수가 다릅니다','시드가 2개뿐입니다'])assert.ok(file.includes(text))
 }
 assert.match(md,/\|10\|11\|\+1 cm\|.*\|4\|4.243 cm/)
 assert.ok(data.includes(',4,6,10,11,1,"cm",'+Math.sqrt(18)))
})
