import {useEffect,useMemo,useRef} from 'react';
import * as echarts from 'echarts';
import {fmt} from './api';
import {smoothValues} from './signals';
import {ViewRange,visibleExtent} from './analysis';

const EMPTY_LABELS:Record<string,string>={};
const PALETTE=['#f28e2b','#4e79a7','#e15759','#59a14f','#b07aa1','#76b7b2'];
const html=(s:any)=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]!));
type Props={points:any[][],names:string[],cursor?:number,onSelect?:(step:number)=>void,height?:number,bar?:boolean,labels?:Record<string,string>,overlay?:boolean,smoothing?:number,axis?:'step'|'time',unit?:string,colors?:Record<string,string>,legend?:boolean,hidden?:string[],resetKey?:number,xLabel?:string,seriesPoints?:Record<string,any[][]>,viewRange?:ViewRange,onViewRange?:(range:ViewRange)=>void,onResetView?:()=>void,referenceStep?:number,dashedNames?:string[],streaming?:boolean};
export default function Chart({points,names,cursor,onSelect,height=260,bar=false,labels=EMPTY_LABELS,overlay=false,smoothing=0,axis='step',unit='',colors=EMPTY_LABELS,legend=true,hidden=[],resetKey=0,xLabel,seriesPoints,viewRange,onViewRange,onResetView,referenceStep,dashedNames,streaming=false}:Props){
 const container=useRef<HTMLDivElement>(null);const instance=useRef<echarts.ECharts|null>(null);const callback=useRef(onSelect);callback.current=onSelect;
 const refs=useRef({points,names,axis,onViewRange,onResetView,viewRange});refs.current={points,names,axis,onViewRange,onResetView,viewRange};const applying=useRef(false);
 const plotted=useRef<{grid:number,data:any[][]}[]>([]),streamStyle=useRef('');
 const namesKey=names.join('\0'),labelsKey=names.map(n=>labels[n]||n).join('\0'),colorsKey=names.map(n=>colors[n]||'').join('|'),hiddenKey=hidden.join('\0'),dashedKey=dashedNames?.join('|');
 const multi=!bar&&!overlay&&names.length>1;const gridsCount=multi?names.length:1;const plotHeight=multi?Math.max(height,names.length*125+76):height;
 const cursorX=useMemo(()=>{if(cursor==null)return null;if(axis==='step')return cursor;const row=points.find(p=>p[0]===cursor);return row?.[1]??null;},[cursor,points,axis]);
 useEffect(()=>{
  if(!container.current)return;const chart=echarts.init(container.current,undefined,{renderer:'canvas'});instance.current=chart;streamStyle.current='';
  const observer=new ResizeObserver(()=>chart.resize());observer.observe(container.current);let disposed=false;
  document.fonts.ready.then(()=>{if(!disposed)chart.resize();});
  chart.getZr().on('dblclick',()=>{if(refs.current.onResetView)refs.current.onResetView();else chart.dispatchAction({type:'dataZoom',start:0,end:100});});
  chart.on('datazoom',(event:any)=>{
   if(applying.current||!refs.current.onViewRange)return;const e=event.batch?.[0]||event;const {points,axis}=refs.current;const column=axis==='time'?1:0;
   let lo=Infinity,hi=-Infinity;for(const p of points)if(p[column]!=null&&Number.isFinite(p[column])){lo=Math.min(lo,p[column]);hi=Math.max(hi,p[column]);}
   if(!Number.isFinite(lo)||hi<=lo)return;
   const start=e.startValue??lo+(hi-lo)*(e.start??0)/100,end=e.endValue??lo+(hi-lo)*(e.end??100)/100;
   if(end>start)refs.current.onViewRange?.([start,end]);
  });
  chart.getZr().on('click',(event:any)=>{
   for(let index=0;index<gridsCount;index++){if(!chart.containPixel({gridIndex:index},[event.offsetX,event.offsetY]))continue;const xy=chart.convertFromPixel({gridIndex:index},[event.offsetX,event.offsetY]);if(!Array.isArray(xy))break;
    const {points,axis}=refs.current;if(!points.length)break;const column=axis==='time'?1:0;const nearest=points.filter(p=>p[column]!=null).reduce((best,p)=>!best||Math.abs(p[column]-xy[0])<Math.abs(best[column]-xy[0])?p:best,undefined as any[]|undefined);if(nearest)callback.current?.(nearest[0]);break;
   }
  });
  return ()=>{disposed=true;observer.disconnect();chart.dispose();instance.current=null;};
 },[gridsCount]);
 useEffect(()=>{
  const chart=instance.current;if(!chart)return;
  const grids=multi?names.map((_,i)=>({top:legend?40+i*(plotHeight-92)/names.length:18+i*(plotHeight-70)/names.length,left:62,right:25,height:(plotHeight-92)/names.length-22})): [{top:legend?38:20,left:62,right:18,bottom:38}];
  const series:any[]=[];plotted.current=[];
  names.forEach((name,index)=>{
   const color=colors[name]||PALETTE[index%PALETTE.length];const source=seriesPoints?.[name]||points;const raw=source.map(p=>p[index+2]==null?null:Number(p[index+2]));const smoothed=smoothValues(raw,smoothing);
   const datum=(values:(number|null)[])=>source.flatMap((p,i)=>axis==='time'&&p[1]==null?[]:[[axis==='time'?p[1]:p[0],values[i],p[0],raw[i],p[1]]]);
   const common={name,xAxisIndex:multi?index:0,yAxisIndex:multi?index:0,type:bar?'bar':'line',barMaxWidth:72,showSymbol:false,connectNulls:false,silent:hidden.includes(name),itemStyle:{color,opacity:hidden.includes(name)?0:1}};
   if(!hidden.includes(name)){plotted.current.push({grid:multi?index:0,data:datum(raw)});if(smoothing>0)plotted.current.push({grid:multi?index:0,data:datum(smoothed)});}
   if(smoothing>0&&!bar)series.push({...common,id:'raw:'+name,name:name+' · 원본',lineStyle:{color,width:1,opacity:hidden.includes(name)?0:.2},data:datum(raw),tooltip:{show:false},silent:true});
   series.push({...common,id:'main:'+name,lineStyle:{color,width:1.8,opacity:hidden.includes(name)?0:1,type:(dashedNames?dashedNames.includes(name):/target/.test(name))?'dashed':'solid'},data:datum(smoothed)});
  });
  const activeRange=refs.current.viewRange;
  const yFormat=(grid:number)=>{let lo=Infinity,hi=-Infinity;for(const group of plotted.current)if(group.grid===grid)for(const row of group.data)if(row[1]!=null&&Number.isFinite(row[1])){lo=Math.min(lo,row[1]);hi=Math.max(hi,row[1]);}const span=hi-lo,precision=span>0&&Number.isFinite(span)?Math.max(3,Math.min(8,Math.ceil(-Math.log10(span/4))+1)):3;return (v:number)=>v!==0&&Math.abs(v)<.001?v.toExponential(2):fmt(v,precision);};
  const styleKey=JSON.stringify([namesKey,labelsKey,colorsKey,hiddenKey,dashedKey,bar,overlay,smoothing,axis,unit,legend,plotHeight,xLabel,resetKey]);
  if(streaming&&streamStyle.current===styleKey){chart.setOption({series,yAxis:grids.map((_,i)=>({axisLabel:{formatter:yFormat(i)}}))},{lazyUpdate:true});return;}
  streamStyle.current=styleKey;
  chart.setOption({animation:false,backgroundColor:'transparent',color:PALETTE,textStyle:{fontFamily:'Pretendard, sans-serif',fontSize:13},aria:{enabled:true},
   tooltip:{trigger:'axis',confine:true,backgroundColor:'#fff',borderColor:'#c9d3df',textStyle:{color:'#27364b',fontSize:13},formatter:(params:any)=>{const items=(Array.isArray(params)?params:[params]).filter((p:any)=>!String(p.seriesId).startsWith('raw:')&&!hidden.includes(p.seriesName));if(!items.length)return '';return `<b>${axis==='time'?'시각 ':''}${html(fmt(items[0].value[0],3))}${axis==='time'?' s':''}</b><br/>`+items.map((p:any)=>`${p.marker}${html(labels[p.seriesName]||p.seriesName)}<br/>원본 <b>${html(fmt(p.value[3]))}</b> ${html(unit)}${smoothing>0?` · 평활 <b>${html(fmt(p.value[1]))}</b>`:''} · step ${html(p.value[2])}`).join('<br/>');}},
   legend:legend?{top:0,type:'scroll',textStyle:{fontSize:12,color:'#596b80'},formatter:(n:string)=>(labels[n]||n).slice(0,45),data:names,selected:Object.fromEntries(names.map(n=>[n,!hidden.includes(n)]))}:{show:false},
   grid:grids,axisPointer:{link:[{xAxisIndex:'all'}]},
   xAxis:grids.map((_,i)=>({gridIndex:i,type:bar?'category':'value',boundaryGap:bar,min:bar?undefined:'dataMin',max:bar?undefined:'dataMax',name:!multi||i===names.length-1?(xLabel||(axis==='time'?'시간 (s)':'Step')):'',nameLocation:'middle',nameGap:28,nameTextStyle:{color:'#718197',fontSize:11},axisLabel:{show:!multi||i===names.length-1,color:'#5e728b',fontSize:13,hideOverlap:true,formatter:(value:any)=>bar?String(value):Math.abs(Number(value))<1e-9?'0':fmt(value,2)},axisLine:{lineStyle:{color:'#ced9e5'}},axisTick:{show:false},splitLine:{show:!bar,lineStyle:{color:'#ededed'}}})),
   yAxis:grids.map((_,i)=>({gridIndex:i,type:'value',scale:!bar,name:unit,nameGap:6,nameTextStyle:{color:'#718197'},axisLabel:{color:'#5e728b',fontSize:13,formatter:yFormat(i)},splitNumber:4,axisLine:{show:false},axisTick:{show:false},splitLine:{lineStyle:{color:'#dedede'}}})),
   dataZoom:bar?[]:[{type:'inside',xAxisIndex:grids.map((_,i)=>i),filterMode:'none',zoomOnMouseWheel:'alt',moveOnMouseWheel:false,...(activeRange?{startValue:activeRange[0],endValue:activeRange[1]}:{})}],series
  },{notMerge:true});
 },[points,namesKey,labelsKey,colorsKey,hiddenKey,dashedKey,bar,overlay,smoothing,axis,unit,legend,plotHeight,xLabel,resetKey,gridsCount,seriesPoints,streaming]);
 useEffect(()=>{const chart=instance.current;if(!chart||bar||streaming)return;applying.current=true;const yAxis=Array.from({length:gridsCount},(_,i)=>{const extent=viewRange?visibleExtent(plotted.current.filter(p=>p.grid===i).map(p=>p.data),viewRange):null;return {min:extent?.[0]??null,max:extent?.[1]??null};});chart.setOption({dataZoom:[viewRange?{startValue:viewRange[0],endValue:viewRange[1]}:{start:0,end:100}],yAxis});if(container.current){container.current.dataset.yMin=String(yAxis[0]?.min??'');container.current.dataset.yMax=String(yAxis[0]?.max??'');}applying.current=false;},[viewRange?.[0],viewRange?.[1],points,namesKey,smoothing,axis,hiddenKey,dashedKey,resetKey,gridsCount,plotHeight,seriesPoints]);
 useEffect(()=>{const chart=instance.current;if(!chart||bar||streaming)return;const reference=referenceStep==null?null:axis==='time'?points.find(p=>p[0]===referenceStep)?.[1]:referenceStep;const marks=[...(cursorX!=null?[{xAxis:cursorX,lineStyle:{color:'#b66b22',width:1.3,type:'solid'}}]:[]),...(reference!=null?[{xAxis:reference,lineStyle:{color:'#718096',width:1.3,type:'dashed'}}]:[])];chart.setOption({series:names.map(name=>({id:'main:'+name,markLine:{silent:true,symbol:'none',label:{show:false},data:marks}}))},{lazyUpdate:true});},[cursorX,referenceStep,namesKey,points,smoothing,axis,resetKey,gridsCount,hiddenKey,dashedKey,labelsKey,colorsKey,unit,legend,overlay,xLabel,plotHeight,seriesPoints,viewRange?.[0],viewRange?.[1]]);
 return <div className="chart-canvas" ref={container} data-range-start={viewRange?.[0]} data-range-end={viewRange?.[1]} role="img" aria-label={`${names.map(n=>labels[n]||n).join(', ')} 그래프${overlay?' · 같은 단위 비교':' · 신호별 독립 축'}. Alt와 휠로 확대, 클릭으로 시점 선택.`} style={{height:plotHeight,width:'100%'}}/>;
}
