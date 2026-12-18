// An explicit import may be inspected before the researcher decides to link it.
// Never treat a saved preference or an arbitrary URL as a new import.
type Model={id:string,featured?:boolean}
export function chooseModel(models:Model[],urlId:string|null,opened:string,current:string,preferred:string|null,project:boolean){
  if(urlId){
    if(models.some(m=>m.id===urlId)||urlId===opened)return urlId
    if(project)return ''
  }
  if(current&&models.some(m=>m.id===current))return current
  if(preferred&&models.some(m=>m.id===preferred))return preferred
  return models.find(m=>m.featured)?.id||models[0]?.id||''
}
