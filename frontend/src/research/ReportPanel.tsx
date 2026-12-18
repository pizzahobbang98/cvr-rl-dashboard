import {useState} from 'react'
import {Download, ChevronDown} from 'lucide-react'
import {chart, csv, markdown, change, caution, scopeName, summary, mixed, fmt, deltaUnit, type Report, type Measure} from './report'
import {D,display,label,modes,names,niceMetric,Note} from './ui'
import './reports.css'

export function download(data:Blob, file:string){
  const link=document.createElement('a')
  link.href=URL.createObjectURL(data)
  link.download=file
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(()=>URL.revokeObjectURL(link.href),30000)
}

async function raster(svg:string){
  // Image decoders can drop Korean glyphs from standalone SVGs. Draw the
  // labels at export resolution with the same fonts as the document.
  const doc=new DOMParser().parseFromString(svg,'image/svg+xml')
  const labels=Array.from(doc.querySelectorAll('text'))
  labels.forEach(t=>t.remove())
  const image=new Image()
  const vectors=new XMLSerializer().serializeToString(doc.documentElement)
  image.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(vectors)
  await image.decode()
  const canvas=document.createElement('canvas')
  canvas.width=image.naturalWidth*2.5
  canvas.height=Math.round(image.naturalHeight*2.5)
  const ctx=canvas.getContext('2d')
  if(!ctx)throw Error('canvas')
  ctx.drawImage(image,0,0,canvas.width,canvas.height)
  const font=doc.querySelector('g')?.getAttribute('font-family')||'sans-serif'
  try{await document.fonts?.load('18px Pretendard','시드')}catch{ /* use system fonts */ }
  ctx.setTransform(2.5,0,0,2.5,0,0)
  ctx.fillStyle=doc.querySelector('g')?.getAttribute('fill')||'#193342'
  for(const text of labels){
    ctx.font=text.getAttribute('font-size')+'px '+font
    ctx.textAlign=text.getAttribute('text-anchor')==='middle'?'center':'left'
    ctx.fillText(text.textContent||'',Number(text.getAttribute('x')),Number(text.getAttribute('y')))
  }
  return new Promise<Blob>((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error('png')),'image/png'))
}

const fields:D={mode:'실행 방식',arm:'정책',parent:'시작 모델',eval_seeds:'평가 초기조건',steps:'학습 스텝',
  runner_revision:'실행 환경 버전',profile:'실행기 버전',base_config:'기본 설정 버전',code:'코드 버전'}
function changes(diff:D){
  const result:string[]=[]
  for(const [k,[x,y]] of Object.entries(diff) as [string,any[]][]){
    if(k==='changes'){
      for(const key of new Set([...Object.keys(x||{}),...Object.keys(y||{})])){
        const a=x?.[key],b=y?.[key]
        if(a===b)continue
        const show=(v:any)=>v==null?'미기록':typeof v==='boolean'?(v?'사용':'해제'):String(v)
        const safe=!/key|token|password|secret/i.test(key)&&[a,b].every(v=>v==null||['number','boolean'].includes(typeof v))
        result.push((names[key]||key)+(safe?' '+show(a)+' → '+show(b):' 변경'))
      }
    }else if(k==='mode'||k==='steps'){
      const show=(v:any)=>v==null?'미기록':k==='mode'?modes[v]:fmt(v)
      result.push(fields[k]+' '+show(x)+' → '+show(y))
    }else if(k==='eval_seeds')result.push('평가 초기조건 변경 ('+(x?.length??0)+'개 → '+(y?.length??0)+'개)')
    else result.push((fields[k]||k)+(x==null||y==null?' 한쪽 미기록':' 변경'))
  }
  return result
}

export function experimentReport(d:D,a:D,b:D,c:string):Report {
  const limits:string[]=[],alerts:string[]=[]
  const states=(d.trial_states||[]) as D[]
  states.forEach((s,i)=>{
    const waiting=(s.queued||0)+(s.training||0)+(s.evaluating||0)
    const missing=d.absent?.[i]||0
    const skipped=[['대기·실행 중',waiting],['오류',s.failed],['취소',s.cancelled],['해당 조건 없음',missing]]
      .filter(([,n])=>n).map(([name,n])=>name+' '+n+'건')
    if(skipped.length)alerts.push((i?'비교':'기준')+' 실험의 작업 '+Object.values(s).reduce<number>((a,v)=>a+v,0)+'건 중 '+skipped.join(', ')+' 제외')
  })
  if(d.early)limits.push('조기 종료 '+d.early+'/'+d.n+'쌍. 완주한 짝의 오차는 끝까지 수행한 경우에만 해당합니다.')
  if(d.excluded.some(Boolean))alerts.push('짝이 없는 기록은 기준 '+d.excluded[0]+'회, 비교 '+d.excluded[1]+'회입니다.')
  if(d.mismatches)alerts.push('초기 상태 해시가 다르거나 한쪽에만 있어 '+d.mismatches+'쌍을 제외했습니다.')
  if(d.shared?.some(Boolean))alerts.push('학습 시드 미기록. 공통 기록을 여러 시드와 짝지어도 별도 학습 횟수로 세지 않습니다.')
  if(!d.has_completion)alerts.push('완주 여부가 없어 조기 종료의 영향을 구분할 수 없습니다.')
  if(d.verified<d.n)alerts.push('초기 상태 미확인 '+(d.n-d.verified)+'쌍은 초기조건 번호로만 맞췄습니다.')
  limits.push('초기 상태 해시 일치 '+d.verified+'/'+d.n+'쌍. 코드 비교 범위는 기록된 파일과 버전입니다.')
  if(a.retry_of||b.retry_of)alerts.push('재시도는 원래 실패 기록과 분리된 한 시드의 결과입니다.')
  const counts=(d.coverage||[]).map((t:D,i:number)=>(i?'비교':'기준')+' '+t.recorded+
    (t.planned==null?'회 수집 · 계획 수 미확인':'/'+t.planned+'회 수집'+(t.missing?' (미수집 '+t.missing+'회)':'')))
  const settings=changes(d.diff)
  if(settings.length>1)alerts.push('여러 설정이 다르므로 하나의 변경으로 결과를 설명할 수 없습니다.')
  return {left:display(a),right:display(b),total:d.n,context:a.protocol+' · '+label(c),changes:settings,alerts,limits,coverage:counts.join(' · '),
    method:'시드별 평균에 같은 가중치를 줬습니다. 중복을 뺀 평가 횟수는 기준 '+d.unique[0]+'회, 비교 '+d.unique[1]+'회입니다.',
    metrics:d.rows.map((m:D)=>({...m,name:niceMetric(m)}))}
}

export function ReportPanel({report:r,metric}:{report:Report,metric:string}){
  const [error,warn]=useState(false),[busy,set]=useState(false)
  const m=r.metrics.find(t=>t.key===metric)||r.metrics[0]
  const improved=r.metrics.filter(v=>change(v)==='개선'), worse=r.metrics.filter(v=>change(v)==='악화')
  const chartData=chart(r,m)
  const formats=['Markdown','CSV','SVG','PNG']
  const seedCount=m.by_seed.filter(t=>t.seed!=null).length
  async function save(format:string){
    set(true);warn(false)
    try{
      if(format==='Markdown')download(new Blob([markdown(r)],{type:'text/markdown;charset=utf-8'}),'comparison.md')
      if(format==='CSV')download(new Blob([csv(r)],{type:'text/csv;charset=utf-8'}),'comparison.csv')
      if(format==='SVG')download(new Blob([chartData],{type:'image/svg+xml;charset=utf-8'}),'metric.svg')
      if(format==='PNG')download(await raster(chartData),'metric.png')
    }catch{warn(true)}finally{set(false)}
  }
  const list=(items:Measure[])=>items.map(x=>x.name).join(', ')
  return <section className="rx-panel rx-report">
    <div className="rx-between"><h2>결과 요약</h2>
      <div className="rx-export" role="group" aria-label="비교 결과 내보내기">
       {formats.map(f=><button className="rx-btn" key={f} onClick={()=>save(f)}
        disabled={busy||(!chartData&&['SVG','PNG'].includes(f))} title={['SVG','PNG'].includes(f)?m.name+' 그래프 저장':'모든 지표 저장'}>
        <Download size={14}/>{f}</button>)}
      </div>
    </div>
    {error&&<Note bad>파일을 저장할 수 없습니다. 그래프는 SVG 형식으로도 저장할 수 있습니다.</Note>}
    <div className="rx-report-context">{r.changes.length?r.changes.slice(0,3).join(' · '):'기록에서 확인한 설정 차이 없음'}
      {r.changes.length>3&&' 외 '+(r.changes.length-3)+'개'}</div>
    <div className="rx-report-focal">
      <div><b>{m.name}</b> <span className="rx-small">{scopeName[m.scope]} {m.n}/{r.total}쌍</span></div>
      <strong>{summary(m)}</strong>
    </div>
    {!!r.alerts?.length&&<Note bad>{r.alerts.join(' · ')}</Note>}
    {r.coverage&&<p className="rx-small">{r.coverage}</p>}
    {mixed(m)&&<Note bad>시드에 따라 변화 방향이 다릅니다. 평균과 시드별 차이를 함께 확인하세요.</Note>}
    <div className="rx-report-list">
      <div><b className="positive">개선 {improved.length}개</b><span>{list(improved)}</span></div>
      <div><b className="negative">악화 {worse.length}개</b><span>{list(worse)}</span></div>
    </div>
    {r.metrics.some(v=>!v.n)&&<Note bad>비교할 짝이 없는 지표는 개선·악화에서 제외했습니다.</Note>}
    <div className="rx-small rx-report-meta">{!m.n?'유효한 짝 없음':seedCount?'학습 시드 '+seedCount+'개':'학습 시드 미기록'} · {m.sd==null?'시드 간 변동성 계산 불가':'변화량의 표본 표준편차 '+fmt(m.sd)+' '+deltaUnit(m)}{m.sd!=null&&caution(m)?' (참고용) · '+caution(m):''}</div>
    <details><summary><ChevronDown size={15}/>시드별 그래프와 집계 기준</summary>
      {chartData&&<div className="rx-report-plot"><picture>
        <source media="(max-width:660px)" srcSet={'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(chart(r,m,true))}/>
        <img src={'data:image/svg+xml;charset=utf-8,'+encodeURIComponent(chartData)} alt={m.name+'의 전체 및 학습 시드별 기준과 비교 값'}/></picture></div>}
      <p>{r.method}</p>{r.limits.map((s,i)=><p key={i} className="rx-small">{s}</p>)}
      <p className="rx-small">Markdown과 CSV에는 모든 지표, SVG와 PNG에는 선택한 지표의 그래프를 담습니다. 파일을 공유하기 전에 실험명과 설정을 확인하세요.</p>
    </details>
  </section>
}
