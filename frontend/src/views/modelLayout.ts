/** ONNX nodes arrive in topological order. Group only single-use activations. */
export type Op = {id:string,name:string,op:string,shape?:unknown[],output_shapes?:(unknown[]|null)[],
  inputs?:string[],outputs?:string[],parameters?:number,weight_shapes?:number[][],attributes?:Record<string,unknown>}
type Edge={source:string,target:string}
type Block={id:string,rank:number,ops:Op[],x:number,y:number}
export const boxWidth=146,boxHeight=94
export function layout(nodes:Op[],edges:Edge[]){
  if(!nodes.length||nodes.length>150||edges.length>320)return null
  const parents=new Map<string,Set<string>>(),uses=new Map<string,Set<string>>()
  for(const {source,target} of edges){
    if(!parents.has(target))parents.set(target,new Set())
    if(!uses.has(source))uses.set(source,new Set())
    parents.get(target)!.add(source);uses.get(source)!.add(target)
  }
  const owners=new Map<string,Block>(),levels:Block[][]=[],blocks:Block[]=[]
  for(const node of nodes){
    const prev=[...parents.get(node.id)||[]]
    if(prev.some(p=>!owners.has(p))||owners.has(node.id))return null
    const sources=prev.map(p=>owners.get(p)!)
    if(sources.length===1&&uses.get(prev[0])?.size===1&&node.inputs?.length===1&&
        ['Gemm','MatMul','Conv'].includes(sources[0].ops[0].op)&&sources[0].ops.length===1&&
        ['Relu','Elu','Sigmoid','Tanh','LeakyRelu','Gelu','Selu'].includes(node.op)){
      sources[0].ops.push(node);owners.set(node.id,sources[0]);continue
    }
    const rank=Math.max(0,...sources.map(p=>p.rank+1))
    const b={id:node.id,rank,ops:[node],x:20+rank*(boxWidth+54),y:0}
    ;(levels[rank]??=[]).push(b);blocks.push(b);owners.set(node.id,b)
  }
  const paths:{a:Block,b:Block,lane:number}[]=[]
  const seen=new Set<string>()
  let lanes=0
  for(const edge of edges){
    const a=owners.get(edge.source),b=owners.get(edge.target)
    if(!a||!b)return null
    if(a===b||seen.has(a.id+'>'+b.id))continue
    seen.add(a.id+'>'+b.id)
    paths.push({a,b,lane:b.rank>a.rank+1?++lanes:0})
  }
  const tallest=Math.max(...levels.map(l=>l.length))
  const pad=32+lanes*14,dy=boxHeight+32
  for(const level of levels)level.forEach((b,i)=>b.y=pad+dy*(i+(tallest-level.length)/2))
  return {blocks,width:levels.length*(boxWidth+54)-14,height:pad+dy*tallest,
    paths:paths.map(({a,b,lane})=>{
      const x=a.x+boxWidth,y=a.y+boxHeight/2,end=b.x-5,to=b.y+boxHeight/2
      const d=lane?'M '+x+' '+y+' h 14 V '+(pad-lane*14-5)+' H '+(end-14)+' V '+to+' H '+end:
        'M '+x+' '+y+' C '+(x+28)+' '+y+' '+(end-28)+' '+to+' '+end+' '+to
      return {source:a.id,target:b.id,d}
    })}
}
