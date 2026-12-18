import {useLayoutEffect,useRef} from 'react';
export const SCENE_VIEWS=[['robot','로봇 자세'],['points','점군'],['coordinates','센서 좌표'],['combined','로봇 + 센서']] as const;
type Props={mode:string,onMode:(mode:string)=>void,follow:boolean,onFollow:()=>void,reasons?:Record<string,string>,camera?:boolean,onReset:()=>void};
/** Shared controls; mode changes never own a viewer or change its clock. */
export default function SceneViewControls({mode,onMode,follow,onFollow,reasons={},camera=false,onReset}:Props){
 const toolbar=useRef<HTMLDivElement>(null);
 useLayoutEffect(()=>{const node=toolbar.current,parent=node?.parentElement;if(!node||!parent)return;const resize=()=>{parent.style.setProperty('--scene-toolbar-height',Math.ceil(node.getBoundingClientRect().height)+'px');};const observer=new ResizeObserver(resize);observer.observe(node);resize();return ()=>observer.disconnect();},[]);
 const views:ReadonlyArray<readonly [string,string]>=camera?[...SCENE_VIEWS,['camera','카메라']]:SCENE_VIEWS;
 return <div ref={toolbar} className="live-scene-toolbar scene-view-toolbar" role="group" aria-label="3D 화면 보기">{views.map(([id,label])=><button key={id} type="button" aria-pressed={mode===id} disabled={!!reasons[id]} title={reasons[id]||label} onClick={()=>onMode(id)}>{label}</button>)}<button type="button" aria-pressed={follow} disabled={mode==='points'||mode==='camera'} title="로봇이 이동해도 화면 중앙에서 보기 · 자세는 그대로 표시" onClick={onFollow}>따라가기</button><button type="button" title="현재 시점에서 카메라 다시 맞추기" onClick={onReset}>화면 맞춤</button></div>;
}
