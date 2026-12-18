// Presentation-neutral result for both the experiment ledger and aligned rollouts.
export type Estimate = {seed:number|null, n:number, left:number, right:number, delta:number}
export type Measure = {
  key:string, name:string, unit:string, goal:'min'|'max', scope:'all'|'completed'|'common',
  n:number, left:number|null, right:number|null, delta:number|null,
  sd:number|null, by_seed:Estimate[]
}
export type Report = {
  left:string, right:string, context:string, total:number,
  coverage?:string, changes:string[], alerts?:string[], limits:string[], method:string, metrics:Measure[]
}
export const scopeName = {all:'수집한 짝', completed:'둘 다 완주', common:'공통 구간'}
export const deltaUnit = (m:Measure)=>m.unit==='%'?'%p':m.unit
export const fmt = (v:number|null)=>{
  if(v==null || !Number.isFinite(v))return '—'
  return v!==0 && Math.abs(v)<.001 ? v.toExponential(2) : v.toLocaleString('ko-KR',{maximumFractionDigits:3})
}
export function change(m:Measure){
  if(!m.n || m.delta==null)return '비교 불가'
  if(m.delta===0)return '동일'
  return (m.delta>0)===(m.goal==='max')?'개선':'악화'
}
export const mixed = (m:Measure)=>m.by_seed.some(x=>x.delta<0)&&m.by_seed.some(x=>x.delta>0)
export const signed = (v:number|null)=>(v!=null&&v>0?'+':'')+fmt(v)
export function caution(m:Measure){
  const counts=m.by_seed.filter(s=>s.seed!=null).map(s=>s.n)
  if(!counts.length)return ''
  if(counts.length===1)return '단일 시드'
  return [counts.length<3?'시드가 2개뿐입니다':'',new Set(counts).size>1?'시드별 표본 수가 다릅니다':'']
    .filter(Boolean).join(' · ')
}
export function summary(m:Measure){
  if(m.delta==null || m.n===0)return m.name+' 비교에 사용할 짝이 없습니다.'
  const value=(n:number|null)=>[fmt(n),m.unit].filter(Boolean).join(' ')
  return value(m.left)+' → '+value(m.right)+'  ('+signed(m.delta)+' '+deltaUnit(m)+')'
}

export function alignedMeasure(rows:any[],a:string,b:string,metric:string[],outcome:boolean):Measure {
  const [key,name,unit]=metric
  const valid=rows.filter(t=>outcome||t.n>0)
  const mean=(items:any[],arm:string)=>items.reduce((s,t)=>s+t.results[arm][key],0)/items.length
  const by_seed=[...new Set<number>(valid.map(t=>t.seed))].sort((x,y)=>x-y).map(seed=>{
    const subset=valid.filter(t=>t.seed===seed)
    const left=mean(subset,a),right=mean(subset,b)
    return {seed,n:subset.length,left,right,delta:right-left}
  })
  const n=by_seed.length
  const avg=by_seed.reduce((s,r)=>s+r.delta,0)/n
  const sd=n>1?Math.sqrt(by_seed.reduce((s,r)=>s+(r.delta-avg)**2,0)/(n-1)):null
  const left=valid.length?mean(valid,a):null,right=valid.length?mean(valid,b):null
  return {key,name,unit,scope:outcome?'all':'common',goal:outcome?'max':'min',
    n:valid.length,left,right,delta:left==null||right==null?null:right-left,sd,by_seed}
}

// Export display labels and aggregate quantities only, never the raw trial payload.
export function safeLabel(text:string){
  const clean=String(text).replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g,' ').trim()
  if(/(?:^|[\s=:])(?:[a-z]:[\\/]|[~.]?\/)|\\|:\/\/|\S+@\S+|(?:secret|token|password|authorization|api[_-]?key)|[0-9a-f]{32,}/i.test(clean))return '비공개'
  return clean
}
export const md=(s:string)=>safeLabel(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
  .replace(/([|*_\x60[\]#!])/g,'\\$1')
const seedName=(s:Estimate)=>s.seed==null?'학습 시드 미기록':'시드 '+s.seed
const direction=(m:Measure)=>m.goal==='min'?'작을수록 좋음':'클수록 좋음'
export function markdown(r:Report){
  const lines=['# 실험 비교','',md(r.left)+' → '+md(r.right),'',md(r.context)+' · '+r.total+'쌍','',
    '## 달라진 설정','',...(r.changes.length?r.changes:['기록에서 확인한 설정 차이 없음']).map(t=>'- '+md(t)),
    '','## 지표별 결과','','|지표|기준|비교|변화|방향|대상|쌍|시드별 변화의 표준편차|해석 주의|',
    '|---|---:|---:|---:|---|---|---:|---:|---|']
  for(const m of r.metrics){
    const delta=md(deltaUnit(m))
    lines.push('|'+[md(m.name)+' '+md(m.unit),fmt(m.left),fmt(m.right),
      m.delta==null?'—':signed(m.delta)+' '+delta,change(m)+(mixed(m)?' · 시드별 방향 다름':''),
      scopeName[m.scope],m.n,m.sd==null?'—':fmt(m.sd)+' '+delta,caution(m)].join('|')+'|')
  }
  lines.push('','## 학습 시드별 결과','','|지표|시드|기준|비교|변화|쌍|','|---|---|---:|---:|---:|---:|')
  for(const m of r.metrics)for(const s of m.by_seed){
    lines.push('|'+[md(m.name)+' '+md(m.unit),seedName(s),fmt(s.left),fmt(s.right),signed(s.delta)+' '+md(deltaUnit(m)),s.n].join('|')+'|')
  }
  lines.push('','## 비교 범위','',...[r.coverage||'',r.method,...r.alerts??[],...r.limits].filter(Boolean).map(t=>'- '+md(t)))
  return lines.join('\n')+'\n'
}
function cell(v:string|number|null){
  if(v==null)return ''
  if(typeof v==='number')return String(v)
  let s=safeLabel(v)
  if(/^[\s\uFEFF]*[=+@\-＝＋－＠]/.test(s))s="'"+s
  return '"'+s.replace(/"/g,'""')+'"'
}
export function csv(r:Report){
  const data:(string|number|null)[][]=[['평가 조건','기준 실험','비교 실험','지표','단위','개선 방향','대상','구분','학습 시드','사용한 쌍','전체 짝',
    '기준 평균','비교 평균','변화량','변화 단위','시드별 변화의 표본 표준편차','설정 차이','집계 기준','주의 사항']]
  for(const m of r.metrics){
    for(const s of [null,...m.by_seed]){
      const v=s??m
      data.push([r.context,r.left,r.right,m.name,m.unit,direction(m),scopeName[m.scope],s?'시드별':'전체',
        s?.seed??null,v.n,r.total,v.left,v.right,v.delta,deltaUnit(m),s?null:m.sd,r.changes.join(' · '),[r.coverage,r.method].filter(Boolean).join(' · '),[caution(m),...r.alerts??[],...r.limits].filter(Boolean).join(' · ')])
    }
  }
  return '\uFEFF'+data.map(row=>row.map(cell).join(',')).join('\r\n')+'\r\n'
}

const xml=(s:string)=>safeLabel(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;')
function wrap(text:string,width:number) {
  const lines:string[]=[]
  let line='',n=0
  for(const ch of safeLabel(text)){
    const size=ch.charCodeAt(0)>255?2:1.25
    if(n+size>width){lines.push(line);line='';n=0}
    line+=ch;n+=size
  }
  return [...lines,line]
}
export function chart(r:Report,m:Measure,compact=false){
  if(m.left==null||m.right==null||!m.n)return ''
  const width=compact?480:960,start=compact?155:185,span=compact?265:674
  const labels=[wrap('기준 · '+r.left,40),wrap('비교 · '+r.right,40)]
  const axis=wrap(m.name+(m.unit?' ('+m.unit+')':''),compact?38:71)
  const y0=56+(compact?labels.flat().length:Math.max(...labels.map(v=>v.length)))*24
  const lines=[{name:'평균',n:m.n,left:m.left,right:m.right},
    ...m.by_seed.filter(v=>v.seed!=null).map(v=>({...v,name:seedName(v)}))]
  const vals=lines.flatMap(v=>[v.left,v.right])
  const min=Math.min(...vals),max=Math.max(...vals)
  const pad=(max-min)*.13||Math.max(Math.abs(min)*.08,.01)
  const rate=m.unit==='%'&&min>=0&&max<=100
  const lo=rate?0:min>=0?Math.max(0,min-pad):min-pad
  const hi=rate?100:max+pad
  const x=(v:number)=>start+span*(v-lo)/(hi-lo)
  const bottom=y0+lines.length*57+8,h=bottom+71+axis.length*26
  const a='#415678',b='#007768'
  const text=(s:string,u:number,v:number,anchor='middle',size=19)=>
    '<text x="'+u+'" y="'+v+'" text-anchor="'+anchor+'" font-size="'+size+'">'+xml(s)+'</text>'
  const circle=(u:number,v:number)=>'<circle cx="'+u+'" cy="'+v+'" r="7" fill="'+a+'"/>'
  const diamond=(u:number,v:number)=>'<path d="M '+u+' '+(v-9)+' l9 9 -9 9 -9 -9Z" fill="'+b+'"/>'
  const parts=['<svg xmlns="http://www.w3.org/2000/svg" width="'+width+'" height="'+h+'" viewBox="0 0 '+width+' '+h+'">',
    '<title>'+xml(m.name)+' · '+m.n+'쌍</title><desc>'+[r.context,scopeName[m.scope]+' '+m.n+'/'+r.total+'쌍',caution(m),r.coverage||'',r.method,...r.alerts??[],...r.limits].map(xml).join(' · ')+'</desc><rect width="100%" height="100%" fill="white"/>',
    '<g font-family="Pretendard, Noto Sans CJK KR, Noto Sans CJK JP, Malgun Gothic, Apple SD Gothic Neo, sans-serif" fill="#193342">',circle(44,33),diamond(compact?44:506,33+(compact?labels[0].length*24:0))]
  labels.forEach((items,i)=>items.forEach((t,k)=>parts.push(text(t,63+(compact?0:i*462),40+(k+(compact?i*labels[0].length:0))*24,'start',18))))
  const ticks=compact?2:4
  for(let j=0;j<=ticks;j++){
    const u=start+span*j/ticks
    const v=lo+(hi-lo)*j/ticks
    const tick=hi-lo<.01?String(+v.toPrecision(7)):fmt(v)
    parts.push('<path d="M'+u+' '+y0+' V'+bottom+'" stroke="#dbe4e8"/>',text(tick,u,bottom+30,'middle',17))
  }
  lines.forEach((row,j)=>{
    const y=y0+30+57*j
    parts.push(text(row.name,16,y-1,'start',row.name.length>10?14:19),text((j?'':scopeName[m.scope]+' ')+row.n+'쌍',16,y+19,'start',15),
      '<path d="M'+x(row.left)+' '+(y-7)+' L'+x(row.right)+' '+(y+7)+'" stroke="#9fb1bc" stroke-width="3"/>',
      circle(x(row.left),y-7),diamond(x(row.right),y+7))
  })
  axis.forEach((s,i)=>parts.push(text(s,compact?240:522,bottom+66+26*i,'middle',21)))
  return parts.join('')+'</g></svg>'
}
