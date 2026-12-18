import {useEffect,useState} from 'react';
import {api,Dict} from './api';

/** A replaceable API boundary; views never interpret source files or run a policy. */
export function useApi<T=Dict>(path:string|null,{retainKey}:{retainKey?:string}={}){
  const [revision,setRevision]=useState(0);
  const [state,setState]=useState<{path:string|null,retainKey?:string,data:T|null,error:string,loading:boolean}>({path:null,data:null,error:'',loading:false});
  useEffect(()=>{
    if(!path){setState({path:null,data:null,error:'',loading:false});return;}
    const controller=new AbortController();
    setState(previous=>({path,retainKey,data:previous.path===path||retainKey!==undefined&&previous.retainKey===retainKey?previous.data:null,error:'',loading:true}));
    api<T>(path,{signal:controller.signal}).then(data=>setState({path,retainKey,data,error:'',loading:false})).catch(error=>{
      if(error.name!=='AbortError')setState(previous=>({path,retainKey,data:retainKey!==undefined&&previous.retainKey===retainKey?previous.data:null,error:error.message,loading:false}));
    });
    return ()=>controller.abort();
  },[path,revision,retainKey]);
  return {...(state.path===path?state:{data:path&&retainKey!==undefined&&state.retainKey===retainKey?state.data:null,error:'',loading:!!path}),reload:()=>setRevision(v=>v+1)};
}

export type View='model'|'io'|'signals'|'rewards'|'sensors'|'training'|'evaluation'|'figures'|'live';
export const AREAS=[
  {id:'structure',label:'정책 구조',views:[{id:'model',label:'모델'},{id:'io',label:'입출력'}]},
  {id:'records',label:'동작 분석',views:[{id:'signals',label:'신호'},{id:'rewards',label:'보상'},{id:'sensors',label:'센서'},{id:'live',label:'실시간'}]},
  {id:'results',label:'학습·평가',views:[{id:'figures',label:'정리 그래프'},{id:'training',label:'학습'},{id:'evaluation',label:'평가'}]},
] as const;
export type Area=typeof AREAS[number]['id'];
export type RecordSelection={runId:string,env:string,episode:string,step:number,sensorId:string};
export function initialRecordSelection(policy:Dict):RecordSelection{
  const runs=policy.runs||[];
  const run=runs.find((r:Dict)=>r.id===policy.preferred_run_id)||runs.find((r:Dict)=>r.robot&&r.media?.length)||runs.find((r:Dict)=>r.robot)||runs.find((r:Dict)=>r.kind!=='training'&&r.reward_fields?.length)||runs.find((r:Dict)=>r.kind==='telemetry'||r.kind==='recording');
  return {runId:run?.id||'',env:String(run?.episodes?.[0]?.env||'0'),episode:String(run?.episodes?.[0]?.episode||'0'),step:Number(run?.metadata?.default_step||0),sensorId:run?.sensor_frames?.length?run.id:runs.find((r:Dict)=>r.sensor_frames?.length)?.id||''};
}
export function defaultMetrics(run:Dict|null):string[]{
  const names:string[]=run?.signals?.map((s:Dict)=>s.name)||[];
  const preferred=['Train/mean_reward','Loss/value_function','reward_mean','rollout_successes','actor_gradient','reward_total','joint/FL_thigh_joint/position','joint/FL_thigh_joint/target','vx_body','raw_action_policy_0','target_art_0'];
  const found=preferred.filter(name=>names.includes(name));
  return (found.length?found:names.filter(name=>!['terminated','truncated','time_s','episode_step'].includes(name))).slice(0,2);
}
export function tensorShape(values:Dict[]|undefined){return values?.map(value=>value.shape?.join(' × ')).join(', ')||'미수집';}
export function qs(values:Record<string,string|number|undefined>){
  return new URLSearchParams(Object.fromEntries(Object.entries(values).filter(([,v])=>v!==undefined).map(([k,v])=>[k,String(v)]))).toString();
}
