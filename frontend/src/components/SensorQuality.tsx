import {useEffect,useRef,useState} from 'react';
import {Dict,fmt} from '../api';
import {qs,useApi} from '../workspace';
import Chart from '../Chart';
import {ErrorMessage} from './ui';

export default function SensorQuality({run,kind,sensorId,env,episode,step,onStep,playing=false}:{run:Dict,kind:string,sensorId:string,env:string,episode:string,step:number,onStep:(n:number)=>void,playing?:boolean}){
 const identity=`${run.id}|${kind}|${sensorId}|${env}|${episode}`,latest=useRef(step),busy=useRef(false);latest.current=step;
 const [sample,setSample]=useState({identity,step}),[intervalOpen,setIntervalOpen]=useState(false);
 useEffect(()=>{setSample({identity,step:latest.current});if(!playing)return;const timer=setInterval(()=>{if(!busy.current)setSample({identity,step:latest.current});},200);return ()=>clearInterval(timer);},[identity,playing]);
 const queryStep=playing&&sample.identity===identity?sample.step:step;
 const query=useApi(`/runs/${run.id}/sensor-quality?${qs({kind,sensor_id:sensorId,env,episode,step:queryStep})}`,{retainKey:identity}),data=query.data;
 busy.current=query.loading;
 if(data?.available===false)return <section className="sensor-quality"><header><h2>센서 품질</h2></header><p className="notice">{data.notice} · 분석 step {step}</p></section>;
 const temporal=data?.temporal,ratio=data?.metrics.find((m:Dict)=>m.key==='valid_ratio');
 const primary=data?.metrics.filter((m:Dict)=>['valid_ratio','valid_count','missing_count','median_hits','decoded','width','height','channels'].includes(m.key));
 return <section className="sensor-quality" aria-label="센서 품질 분석" aria-busy={query.loading} data-frame-step={data?.frame_step} data-run-id={run.id}><header><div><span className="eyebrow">원본에서 확인</span><h2>센서 품질</h2></div><span>{data?(data.alignment==='not_aligned'?`참고 캡처 ${data.frames}개 · 시뮬 시각과 미정합`:`${data.frames}프레임 · 표시 step ${data.frame_step}`):'분석 중…'}<small className={`quality-refresh ${data&&query.loading?'is-updating':''}`} aria-hidden={!query.loading}>갱신 중</small></span></header><ErrorMessage error={query.error}/>
  {data&&<><p className="validity-rule">유효 기준: {data.validity_rule}</p><div className="quality-metrics">{primary.map((m:Dict)=><div key={m.key}><span>{m.label}</span><strong>{typeof m.value==='number'?fmt(m.value,2):String(m.value)}<small>{m.unit}</small></strong></div>)}</div>
  {ratio&&<div className="validity-meter" role="meter" aria-label="유효값 비율" aria-valuemin={0} aria-valuemax={100} aria-valuenow={ratio.value}><span style={{width:`${ratio.value||0}%`}}/></div>}
  {data.coverage&&<><div className="sensor-grid-footprint"><strong>격자 범위 {fmt(Math.max(...data.coverage.x)-Math.min(...data.coverage.x),2)} × {fmt(Math.max(...data.coverage.y)-Math.min(...data.coverage.y),2)} m</strong><span>{data.coverage.x.length} × {data.coverage.y.length}칸{data.metrics.find((m:Dict)=>m.key==='x_pitch')&&` · ${fmt(data.metrics.find((m:Dict)=>m.key==='x_pitch').value*100,2)} cm 간격`}</span><small>원본 좌표 기준입니다. 확대해도 실제 크기와 정책 입력은 바뀌지 않습니다.</small></div><Coverage coverage={data.coverage}/></>}
  <div className="temporal-quality"><div><span>프레임 기록 간격 · 중앙값</span><strong>{temporal.interval?`${fmt(temporal.interval.median_ms,2)} ms`:'미기록'}</strong><small>{temporal.interval?`P95 ${fmt(temporal.interval.p95_ms,2)} ms · 최대 ${fmt(temporal.interval.max_ms,2)} ms`:'두 개 이상 기록 시각 필요'}</small></div><div><span>sequence 기준 누락</span><strong>{temporal.missing_frames==null?'미기록':`${fmt(temporal.missing_frames)}프레임`}</strong><small>번호 중복·역행은 별도 확인</small></div><div><span>수집 → 수신 지연 · 중앙값</span><strong>{temporal.latency?`${fmt(temporal.latency.median_ms,2)} ms`:'미기록'}</strong><small>같은 clock의 수집·수신 시각 필요</small></div></div>
  {temporal.nonincreasing_timestamps>0&&<p className="quality-note">시각 중복·역행 {temporal.nonincreasing_timestamps}건이 있어 해당 간격은 그래프에서 비웠습니다.</p>}
  {temporal.points.length>1&&<details className="sensor-interval-chart quality-details" onToggle={e=>setIntervalOpen(e.currentTarget.open)}><summary>기록 간격 그래프</summary>{intervalOpen&&<Chart points={temporal.points} names={['interval']} labels={{interval:'기록 간격'}} axis="time" unit="ms" height={230} cursor={data.frame_step} onSelect={onStep}/>}</details>}
  <details className="quality-details"><summary>관측 범위 · 해석 기준</summary><dl className="readable-facts">{data.metrics.filter((m:Dict)=>!primary.includes(m)).map((m:Dict)=><div key={m.key}><dt>{m.label}</dt><dd>{typeof m.value==='boolean'?(m.value?'일치':'불일치'):fmt(m.value,3)} {m.unit}{m.detail&&<small>{m.detail}</small>}</dd></div>)}</dl>{[...data.notes,...temporal.notes,data.notice].map((n:string,i:number)=><p key={i}>{n}</p>)}</details>
  </>}
 </section>;
}

function Coverage({coverage}:{coverage:Dict}){
 const [mode,setMode]=useState('valid');
 const {x,y,valid}=coverage;const width=420,height=280,cell=Math.min((width-60)/x.length,(height-42)/y.length),gw=cell*x.length,gh=cell*y.length;
 const values:number[]=coverage.height.flatMap((row:any[])=>row.filter(v=>v!=null&&Number.isFinite(v))),lo=Math.min(...values),hi=Math.max(...values);
 const color=(value:number)=>{const t=Math.max(0,Math.min(1,(value-lo)/(hi-lo||1))),a=t<.5?[47,112,153]:[236,242,239],b=t<.5?[236,242,239]:[218,142,54],u=t<.5?t*2:(t-.5)*2;return `rgb(${a.map((v,i)=>Math.round(v+(b[i]-v)*u)).join(',')})`;};
 return <div className="coverage-view"><div><h3>{mode==='valid'?'관측된 셀과 빈 셀':'셀별 높이 값'}</h3><div className="coverage-mode-switch"><button aria-pressed={mode==='valid'} onClick={()=>setMode('valid')}>관측 여부</button><button disabled={!values.length} aria-pressed={mode==='height'} onClick={()=>setMode('height')}>높이 값</button></div>{mode==='valid'?<><p><i className="coverage-valid"/>유효 높이 <i className="coverage-missing"/>결측</p><small>음수·0 높이도 유효한 값입니다.</small></>:<><p className="height-color-scale"/><small>낮음 {fmt(lo,4)} → 높음 {fmt(hi,4)} m</small><small>색은 높이이며 정상/실패 판정이 아닙니다.</small></>}</div><svg role="img" aria-label={mode==='valid'?'고도 맵의 유효 셀과 결측 셀 분포':'고도 맵의 실제 높이 값 분포'} viewBox={`0 0 ${width} ${height}`}><g transform={`translate(${(width-gw)/2},8)`}>{x.flatMap((xv:number,i:number)=>y.map((yv:number,j:number)=><rect key={`${i},${j}`} x={i*cell} y={(y.length-1-j)*cell} width={cell-.7} height={cell-.7} fill={valid[i][j]?(mode==='valid'?'#438e88':color(coverage.height[i][j])):'#d1d9e1'}><title>{`x ${fmt(xv,3)}m · y ${fmt(yv,3)}m · ${valid[i][j]?fmt(coverage.height[i][j],4)+'m':'결측'}`}</title></rect>))}<text x={gw/2} y={gh+17} textAnchor="middle">X {fmt(Math.min(...x),2)}–{fmt(Math.max(...x),2)} m</text><text x={gw/2} y={gh+32} textAnchor="middle">Y {fmt(Math.min(...y),2)}–{fmt(Math.max(...y),2)} m</text></g></svg></div>;
}
