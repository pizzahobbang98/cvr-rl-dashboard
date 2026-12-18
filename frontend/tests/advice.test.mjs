import {test} from 'node:test'
import assert from 'node:assert/strict'
import {researchNote,recommendations,assessment} from '../src/research/advice.ts'

const a={jobs:[{state:'done',seed:3}],protocol:'v1',eval_seeds:[0,1]}
const b={...a,mode:'train',steps:100,changes:{rate:1},jobs:[{state:'done',seed:3,checkpoint:'ok'}]}
const report={left:'기준',right:'후보',changes:['설정 변경'],limits:[],context:'기본',total:2,method:'시드별 평균',
 metrics:[{key:'error',name:'오차',unit:'cm',scope:'all',goal:'min',n:2,delta:-1,sd:null,left:3,right:2,
 by_seed:[{seed:3,n:2,left:3,right:2,delta:-1}]}]}
const data={n:2,verified:2,shared:[false,false],excluded:[0,0],diff:{},coverage:[{missing:0},{missing:0}]}

test('ideas are pure data, no re-evaluation without matching model and protocol',()=>{
 const source=structuredClone([a,b,report,data])
 const pending={...b,jobs:[...b.jobs,{state:'training',seed:5}]}
 assert(recommendations({...data,verified:0},a,pending,report,'v1').every(x=>!x.action))
 const different=recommendations({...data,verified:0},a,b,report,'v2')
 assert(!different.some(x=>x.action))
 const ideas=recommendations({...data,verified:0},a,b,report,'v1')
 assert.deepEqual(ideas.find(x=>x.action==='evaluate').seeds,[3])
 assert.deepEqual(ideas.find(x=>x.action==='train').seeds,[0])
 assert.deepEqual([a,b,report,data],source)
})
test('explicit note includes interpretation limits, proposed actions and masked free text',()=>{
 const notices=assessment({...data,decision:{status:'hold',reasons:['시드 부족'],checks:[]}},report)
 const note=researchNote(report,'secret=synthetic',notices.title,notices.details,
   recommendations(data,a,b,report,'v1'),'today')
 for(const text of ['연구 노트','판정 보류','시드 부족','다음 실험 후보 (선택)','시드 3','비공개'])assert(note.includes(text))
 assert(!note.includes('synthetic'))
})
