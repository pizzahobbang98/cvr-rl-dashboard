import {Dict} from './api';

export function sceneLabel(run:Dict|undefined,env:string|number,episode:string|number){
 return run?.metadata?.episode_labels?.[`${env}|${episode}`]||`환경 ${env} · 장면 ${episode}`;
}

// A version may contain scenes with different terrain, duration and input notes.
export function sceneRun(run:Dict|undefined|null,env:string|number,episode:string|number){
 const context=run?.metadata?.scene_contexts?.[`${env}|${episode}`];
 return context?{...run,metadata:{...run!.metadata,...context}}:run;
}
