import {test} from 'node:test'
import assert from 'node:assert/strict'
import {layout,boxWidth,boxHeight} from '../src/views/modelLayout.ts'

const node=(id,op)=>({id,op,name:id,inputs:['v']})
const edge=([source,target])=>({source,target})
const graph=[node('a','Input'),node('b','Gemm'),node('c','Relu'),node('d','Add'),node('e','Output')]

test('a single-use activation groups with its layer, skip path stays above boxes',()=>{
  const result=layout(graph,['ab','bc','cd','ad','de'].map(edge))
  assert.equal(result.blocks.length,4)
  assert.deepEqual(result.blocks[1].ops.map(n=>n.op),['Gemm','Relu'])
  assert.match(result.paths.find(p=>p.source==='a'&&p.target==='d').d,/ V /)
  assert.deepEqual(result,layout(graph,['ab','bc','cd','ad','de'].map(edge)))
})

test('fork keeps pre-activation edge, shared input and both branches visible',()=>{
  const result=layout(graph,['ab','bc','cd','bd','de'].map(edge))
  assert.equal(result.blocks.length,5)
  assert.equal(result.paths.length,5)
  const fork=layout(graph,['ab','ac','bd','cd','de'].map(edge))
  for(const a of fork.blocks){
    assert.ok(a.x+boxWidth<fork.width&&a.y+boxHeight<fork.height)
    for(const b of fork.blocks)if(b!==a)
      assert.ok(Math.abs(b.x-a.x)>boxWidth||Math.abs(b.y-a.y)>boxHeight)
  }
})
test('unsupported graphs never turn into a fictitious chain',()=>{
  assert.equal(layout(graph,['za'].map(edge)),null)
  assert.equal(layout(graph,['ab','ba'].map(edge)),null)
  assert.equal(layout([],[]),null)
  assert.equal(layout(Array(151).fill(graph[0]),[]),null)
})

import {annotate,expandNotes} from '../src/views/tensorRanges.ts'
test('manual annotations keep physical and model units separate, including missing ranges',()=>{
  const n={start:1,end:3,quantity:'몸통 각속도',components:['x','y','z'],unit:'rad/s',transform:'표준화',tensor_unit:''}
  const values=annotate([],n,4)
  const rows=expandNotes(4,values)
  assert.deepEqual(rows[0],{index:0})
  assert.equal(rows[3].component,'z')
  assert.equal(rows[1].tensor_unit,'무차원')
  assert.equal(expandNotes(4,[{...n,transform:'미확인'}])[1].tensor_unit,'')
  assert.throws(()=>annotate(values,n,4))
  assert.throws(()=>annotate([],{...n,components:['x']},4))
  assert.throws(()=>annotate([],n,3))
})
