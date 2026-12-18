import {Dict} from './api';
export function signalCompatibility(a:Dict,b:Dict,runA:Dict,runB:Dict){
 const conflicts:string[]=[],unknown:string[]=[];
 for(const [key,label] of [['unit','단위'],['quantity','물리량'],['joint','관절'],['frame_id','좌표계']]){
  const av=a[key],bv=b[key];
  if(av!=null&&bv!=null&&av!==bv)conflicts.push(label+' 다름');
  else if((key==='frame_id'&&!a.joint||key==='unit'||key==='quantity')&&(!av||!bv))unknown.push(label+' 미명시');
 }
 const ta=a.state_timing||runA.metadata?.state_timing,tb=b.state_timing||runB.metadata?.state_timing;
 if(ta&&tb&&ta!==tb)conflicts.push('기록 시점 기준 다름');else if(!ta||!tb)unknown.push('기록 시점 기준 미명시');
 return {conflicts,unknown};
}
export function conditionDifferences(a:Dict,b:Dict){
 const ac=a.metadata?.conditions||{},bc=b.metadata?.conditions||{};
 const differences=Object.keys({...ac,...bc}).filter(k=>JSON.stringify(ac[k])!==JSON.stringify(bc[k]));
 const af=a.execution_identity?.fingerprint||a.identity_validation?.fingerprint,bf=b.execution_identity?.fingerprint||b.identity_validation?.fingerprint;
 return {differences,stack:af&&bf?(af===bf?'구성 식별자 같음':'구성 식별자 다름'):'구성 식별자 미등록',timing:a.metadata?.state_timing&&b.metadata?.state_timing?(a.metadata.state_timing===b.metadata.state_timing?'기록 시점 기준 같음':'기록 시점 기준 다름'):'기록 시점 기준 미명시'};
}
