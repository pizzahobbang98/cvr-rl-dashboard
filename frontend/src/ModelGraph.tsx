import {useMemo,useState} from 'react';
import {ReactFlow,Background,Controls,MiniMap,MarkerType} from '@xyflow/react';
import {Dict,fmt} from './api';

export default function ModelGraph({model,onSelect}:{model:Dict,onSelect:(node:Dict)=>void}){
 const [expanded,setExpanded]=useState(false);
 const graph=useMemo(()=>{
  const primary=new Set(['Input','Output','Gemm','MatMul','Conv','LSTM','GRU','Attention']);
  const visible=model.nodes.filter((n:Dict)=>expanded||primary.has(n.op));const ids=new Set(visible.map((n:Dict)=>n.id));
  const incoming:Record<string,string[]>={};for(const e of model.edges)(incoming[e.target]??=[]).push(e.source);
  const nearest=(id:string,visited=new Set<string>()):string[]=>{if(visited.has(id))return [];visited.add(id);if(ids.has(id))return [id];return (incoming[id]||[]).flatMap(parent=>nearest(parent,visited));};
  const edges:Dict[]=[];const keys=new Set<string>();
  for(const n of visible)for(const parent of incoming[n.id]||[])for(const source of nearest(parent)){const key=`${source}|${n.id}`;if(source===n.id||keys.has(key))continue;keys.add(key);edges.push({id:key,source,target:n.id,type:'smoothstep',markerEnd:{type:MarkerType.ArrowClosed,width:14,height:14},style:{stroke:'#aaa8bc',strokeWidth:1.3}});}
  // Stable topological ranks from actual edges; no layout based on node-name guesses.
  const depth:Record<string,number>={};for(const n of visible)depth[n.id]=0;
  for(let pass=0;pass<visible.length;pass++){let changed=false;for(const e of edges){const next=Math.min(visible.length,depth[e.source]+1);if(depth[e.target]<next){depth[e.target]=next;changed=true;}}if(!changed)break;}
  const levels:Record<number,number>={};
  return {edges,nodes:visible.map((n:Dict)=>{const x=depth[n.id],y=levels[x]||0;levels[x]=y+1;return {id:n.id,position:{x:x*240,y:y*138},ariaLabel:`${n.name}, ${n.op}`,data:{source:n,label:<div className="graph-node"><span>{n.op==='Input'?'입력':n.op==='Output'?'출력':n.op}</span><strong title={n.name}>{n.name.replace(/^\//,'')}</strong><small>{n.shape?n.shape.join(' × '):`${fmt(n.parameters)} 가중치 값`}</small></div>},sourcePosition:'right' as any,targetPosition:'left' as any,className:['Input','Output'].includes(n.op)?'io-node':'module-node',style:{width:200}};})};
 },[model,expanded]);
 return <><div className="graph-toolbar"><div className="inline-facts"><span><strong>{model.nodes.length}</strong> 전체 연산</span><span><strong>{fmt(model.total_parameters)}</strong> 초기화 값</span></div><div className="segmented" role="group" aria-label="모델 표시 방식"><button aria-pressed={!expanded} onClick={()=>setExpanded(false)}>핵심 연산</button><button aria-pressed={expanded} onClick={()=>setExpanded(true)}>전체 연산</button></div></div><div className="model-canvas"><ReactFlow key={String(expanded)} nodes={graph.nodes} edges={graph.edges as any} fitView fitViewOptions={{padding:.18,maxZoom:1}} minZoom={.015} maxZoom={2} nodesDraggable nodesConnectable={false} onNodeClick={(_,node)=>onSelect(node.data.source as Dict)} proOptions={{hideAttribution:true}}><Background gap={22} color="#e6e7ee"/><Controls showInteractive={false}/>{expanded&&<MiniMap pannable zoomable/>}</ReactFlow></div></>;
}
