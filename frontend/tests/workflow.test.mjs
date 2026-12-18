import {test} from 'node:test'
import assert from 'node:assert/strict'
import {parseTarget,ranges,latest,linkedForm} from '../src/research/workflow.ts'

const a={name:'a',id:'exp',added:2,protocol:'flat',jobs:[7,8].map(seed=>({id:'trial'+seed,state:'done',seed,checkpoint:'test',summary:{hill:{n:4}}}))}
const project={id:'p',experiments:[a],model_links:[{policy_id:'model',trial:'trial7',seed:7,experiment:'exp'}]}
test('linked plan starts with one seed, reported hash or stale scope never unlocks a draft',()=>{
 const q=new URLSearchParams('project=p&generation=&plan=evaluate&fromModel=model&trial=trial7')
 assert.deepEqual(linkedForm(project,q).draft.seeds,[7])
 assert.equal(linkedForm({...project,generation:'restored'},q),null)
 assert.equal(linkedForm({...project,id:'other'},q),null)
 assert.equal(linkedForm({...project,experiments:[{...a,jobs:[{...a.jobs[0],checkpoint:null,reported_checkpoint:'test'}]}]},q),null)
})
test('newest eligible result skips partial, incompatible, unrelated seeds and other conditions',()=>{
 const good={...a,id:'candidate',added:6}
 const jobs=a.jobs.map(j=>({...j,state:'queued'}))
 const bad={...a,id:'newer',added:8}
 const items=[a,{...good,id:'old',added:3},good,{...bad,jobs},{...bad,protocol:'ice'},
  {...bad,jobs:[{...a.jobs[0],seed:15}]},{...bad,jobs:[{...a.jobs[0],summary:{other:{n:3}}}]}]
 assert.equal(latest({experiments:items},a),good)
})
test('case ranges use inclusive bounds and never silently remove duplicates',()=>{
 assert.deepEqual(parseTarget('4, 0-2, 6'),[0,1,2,4,6])
 assert.equal(ranges([0,1,2,3,6,7]),'0-3, 6-7')
 for(const t of ['','1,1','4-2','0-1000','1-2,2','-2','4,,7'])assert.equal(parseTarget(t),null)
})
