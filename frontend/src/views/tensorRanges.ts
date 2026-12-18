export type Annotation={
  start:number,end:number,quantity:string,unit:string,components:string[],
  transform:'미확인'|'원값'|'표준화'|'배율 적용',tensor_unit:string
}

export function annotate(items:Annotation[],entry:Annotation,width:number){
  const {start,end,quantity,components}=entry
  if(!Number.isInteger(start)||!Number.isInteger(end)||start<0||end<start||end>=width)
    throw Error('번호를 0부터 '+(width-1)+' 사이로 입력하세요.')
  if(!quantity.trim())throw Error('물리량 이름을 입력하세요.')
  if(components.length&&(components.length!==end-start+1||components.some(s=>!s.trim())))
    throw Error('축 또는 관절 이름 개수가 선택한 차원 수와 다릅니다.')
  if(items.some(i=>i.start<=end&&i.end>=start))throw Error('기록한 범위와 겹칩니다. 해당 항목을 먼저 지워 주세요.')
  return [...items,entry].sort((a,b)=>a.start-b.start)
}

export function expandNotes(width:number,items:Annotation[]){
  return Array.from({length:width},(_,index)=>{
    const note=items.find(i=>i.start<=index&&index<=i.end)
    if(!note)return {index}
    const {quantity,unit,transform,components,start,end}=note
    const tensor_unit=transform==='원값'?unit:transform==='표준화'?'무차원':transform==='배율 적용'?note.tensor_unit:''
    return {index,quantity,unit,transform,tensor_unit,component:components[index-start]||(end===start?'—':String(index-start))}
  })
}
