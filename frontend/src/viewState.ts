import {useCallback,useSyncExternalStore} from 'react';
import {Dict} from './api';

// Small, versioned view preferences only. Telemetry and assets never go here.
const prefix='cvr:view:v15:';
const cache=new Map<string,{raw:string|null,value:Dict}>();
function read(id:string):Dict{
 let raw:string|null=null;try{raw=localStorage.getItem(prefix+id);}catch{}
 const prior=cache.get(id);if(prior?.raw===raw)return prior.value;
 let value:Dict={};try{const parsed=JSON.parse(raw||'{}');if(parsed&&typeof parsed==='object'&&!Array.isArray(parsed))value=parsed;}catch{}
 cache.set(id,{raw,value});return value;
}
export function readViewState(id:string){return read(id);}
export function writeViewState(id:string,value:Dict){
 try{localStorage.setItem(prefix+id,JSON.stringify(value));cache.delete(id);window.dispatchEvent(new Event('cvr:view-state'));}catch{}
}
function subscribe(callback:()=>void){window.addEventListener('cvr:view-state',callback);window.addEventListener('storage',callback);return ()=>{window.removeEventListener('cvr:view-state',callback);window.removeEventListener('storage',callback);};}
export function useViewState<T>(id:string,section:string,initial:T):[T,(value:T|((old:T)=>T))=>void]{
 const state=useSyncExternalStore(subscribe,useCallback(()=>read(id),[id]));
 const value=(state[section]??initial) as T;
 const set=useCallback((next:T|((old:T)=>T))=>{const current=read(id),old=(current[section]??initial) as T;const updated=typeof next==='function'?(next as (old:T)=>T)(old):next;writeViewState(id,{...current,[section]:updated});},[id,section]);
 return [value,set];
}
