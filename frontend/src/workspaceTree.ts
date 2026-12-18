import {useState} from 'react';
import {api,Dict} from './api';
import {useApi} from './workspace';
export type PageTarget={policy_id:string,view:string,run_id?:string,env?:string,episode?:string,step?:number,sensor_id?:string,state?:Dict};
export type TreeNode={id:string,kind:'folder'|'page',name:string,parent_id:string|null,target?:PageTarget};
export type TreeState={nodes:TreeNode[],revision:number,last_created_id?:string};
export function useWorkspaceTree(){
 const query=useApi<TreeState>('/workspace'),[local,setLocal]=useState<TreeState|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const state=local&&local.revision>=(query.data?.revision??-1)?local:query.data;
 const action=async(body:Dict)=>{setBusy(true);setError('');try{const next=await api('/workspace/actions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}) as TreeState;setLocal(current=>!current||next.revision>=current.revision?next:current);return next;}catch(e:any){setError(e.message);throw e;}finally{setBusy(false);}};
 return {nodes:state?.nodes||[],state,busy,error:error||query.error,action,reload:query.reload};
}
export function treeContains(nodes:TreeNode[],parent:string,id:string):boolean{
 let current=nodes.find(n=>n.id===id);const seen=new Set<string>();
 while(current?.parent_id&&!seen.has(current.id)){if(current.parent_id===parent)return true;seen.add(current.id);current=nodes.find(n=>n.id===current!.parent_id);}return false;
}
export function scopePages(nodes:TreeNode[],pageId:string){
 const current=nodes.find(n=>n.id===pageId),parent=current?.parent_id;
 return nodes.filter(n=>n.kind==='page'&&(!parent||n.parent_id===parent||treeContains(nodes,parent,n.id)));
}
export function treePath(nodes:TreeNode[],id:string){
 const result:string[]=[];let current=nodes.find(n=>n.id===id);const seen=new Set<string>();
 while(current&&!seen.has(current.id)){seen.add(current.id);result.unshift(current.name);current=nodes.find(n=>n.id===current!.parent_id);}return result.join(' / ');
}
