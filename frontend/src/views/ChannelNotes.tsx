import {useState} from 'react'
import {Button,ErrorMessage,Select} from '../components/ui'
import {annotate,type Annotation} from './tensorRanges'

export function loadNotes(key:string,width:number):Annotation[]{
  try{
    const parsed=JSON.parse(localStorage.getItem(key)||'[]')
    return parsed.reduce((a:Annotation[],n:Annotation)=>annotate(a,n,width),[])
  }catch{return []}
}

export function ChannelNotes({id,width,notes,update}:{id:string,width:number,notes:Annotation[],update:()=>void}){
  const next=String(Math.min(width-1,(notes.at(-1)?.end??-1)+1))
  const [start,from]=useState(next),[end,to]=useState(next),[label,name]=useState(''),[unit,setUnit]=useState('')
  const [parts,axes]=useState(''),[mode,change]=useState<Annotation['transform']>('미확인')
  const [scaled,setScaled]=useState(''),[error,fail]=useState('')
  function save(items:Annotation[]){
    try{
      localStorage.setItem(id,JSON.stringify(items))
      update();fail('')
      const i=String(Math.min(width-1,(items.at(-1)?.end??-1)+1))
      from(i);to(i);name('');setUnit('');change('미확인');setScaled('');axes('')
    }catch{fail('브라우저에 저장할 수 없습니다. 저장 공간을 확인하세요.')}
  }
  function add(){
    try{
      save(annotate(notes,{start:start===''?NaN:+start,end:end===''?NaN:+end,
        quantity:label.trim(),unit:unit.trim(),transform:mode,tensor_unit:scaled.trim(),
        components:parts.trim()?parts.split(',').map(s=>s.trim()):[]},width))
    }catch(e:any){fail(e.message)}
  }
  return <details className="mi-fold">
    <summary>차원별 의미 직접 입력{notes.length?' · '+notes.length+'개 항목':''}</summary>
    <p className="muted">이 브라우저에서 현재 프로젝트와 모델에만 표시됩니다. 모델 파일이 바뀌면 이전 기록을 사용하지 않습니다.</p>
    {notes.map((n,i)=><div className="mi-line" key={n.start}>
      <span>{n.start}–{n.end}　{n.quantity} {n.unit}</span>
      <Button kind="quiet" onClick={()=>save(notes.filter((_,j)=>i!==j))}>기록 지우기</Button>
    </div>)}
    <div className="mi-edit">
      <label className="input-field"><span>시작 번호</span><input type="number" min={0} max={width-1} value={start} onChange={e=>from(e.target.value)}/></label>
      <label className="input-field"><span>끝 번호 포함</span><input type="number" min={0} max={width-1} value={end} onChange={e=>to(e.target.value)}/></label>
      <label className="input-field"><span>물리량</span><input value={label} placeholder="몸통 각속도" maxLength={80} onChange={e=>name(e.target.value)}/></label>
      <label className="input-field"><span>물리 단위</span><input value={unit} placeholder="rad/s" maxLength={32} onChange={e=>setUnit(e.target.value)}/></label>
      <label className="input-field"><span>축 · 관절 (선택)</span><input value={parts} placeholder="x, y, z" onChange={e=>axes(e.target.value)}/></label>
      <Select label="변환" value={mode} onChange={e=>change(e.target.value as Annotation['transform'])}>
        {['미확인','원값','표준화','배율 적용'].map(s=><option key={s}>{s}</option>)}
      </Select>
      {mode==='배율 적용'&&<label className="input-field"><span>모델 값 단위</span><input value={scaled} onChange={e=>setScaled(e.target.value)}/></label>}
      <Button onClick={add}>항목 저장</Button>
    </div>
    <ErrorMessage error={error}/>
  </details>
}
