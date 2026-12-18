import type {Dict as D} from '../api'

export function finished(e:D){
  return e.jobs.length>0&&e.jobs.every((j:D)=>j.state==='done'&&Object.keys(j.summary||{}).length>0)
}
export function compatible(a:D,b:D){
  if(a.id===b.id||a.protocol!==b.protocol)return false
  return a.jobs.some((l:D)=>l.state==='done'&&b.jobs.some((r:D)=>r.state==='done'&&
    (l.seed==null||r.seed==null||l.seed===r.seed)&&Object.keys(l.summary).some(c=>r.summary[c])))
}
export function latest(p:D,a:D){
  return p.experiments.filter((e:D)=>finished(e)&&compatible(a,e))
    .sort((l:D,r:D)=>r.added-l.added||r.id.localeCompare(l.id))[0]
}
export function resolveLink(p:D,policy:string,tid:string){
  const link=p.model_links?.find((l:D)=>l.policy_id===policy&&l.trial===tid)
  const source=link&&p.experiments.find((e:D)=>e.id===link.experiment)
  const run=source?.jobs.find((j:D)=>j.id===tid&&j.seed===link.seed&&j.state==='done')
  if(!run)return null
  const eligible=!!run.checkpoint&&run.seed!=null&&(!link.checkpoint_sha256||link.checkpoint_sha256===run.checkpoint)
  return {link,source,run,eligible}
}
export function linkedForm(p:D,q:URLSearchParams){
  const mode=q.get('plan'),policy=q.get('fromModel'),tid=q.get('trial')
  if(!policy||!tid||!['evaluate','finetune'].includes(mode||''))return null
  const found=resolveLink(p,policy,tid)
  if(!found?.eligible||q.get('project')!==p.id||q.get('generation')!==(p.generation||''))return null
  const {source,run}=found
  return {source,mode:mode!,draft:{seeds:[run.seed],question:source.question,
    origin:{trial:run.id,checkpoint:run.checkpoint,policy_id:policy}}}
}

export function parseTarget(text:string){
  if(!text.trim()||/(^|,)\s*(,|$)/.test(text))return null
  const ids=new Set<number>()
  for(const part of text.trim().split(/[,\s]+/)){
    const m=/^(\d+)(?:-(\d+))?$/.exec(part)
    if(!m)return null
    const lo=Number(m[1]),hi=Number(m[2]??m[1])
    if(hi<lo||hi>=2**31||hi-lo>=1000)return null
    for(let i=lo;i<=hi;i++){
      if(ids.has(i)||ids.size===1000)return null
      ids.add(i)
    }
  }
  return [...ids].sort((a,b)=>a-b)
}
export function ranges(ids:number[]){
  const parts:string[]=[]
  for(let i=0;i<ids.length;i++){
    const start=ids[i]
    while(i+1<ids.length&&ids[i+1]===ids[i]+1)i++
    parts.push(start===ids[i]?String(start):start+'-'+ids[i])
  }
  return parts.join(', ')||'—'
}
