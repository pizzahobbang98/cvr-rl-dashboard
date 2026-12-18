import {useState} from 'react'
import {ChannelNotes,loadNotes} from './ChannelNotes'
import {expandNotes} from './tensorRanges'
import {Download,Search} from 'lucide-react'
import {Button,Empty,Section,Select} from '../components/ui'
import type {Dict} from '../api'

function noteKey(policy:Dict,side:string,t:Dict){
  const project=new URLSearchParams(location.search).get('project')||''
  return JSON.stringify(['tensor-units',project,policy.id,policy.model_source?.sha256,side,t.name,t.shape])
}
function template(policy:Dict){
  function tensors(side:string){
    const items:Dict[]=policy.channels[side]
    return Object.fromEntries(items.filter(t=>t.width).map(t=>{
      const notes=loadNotes(noteKey(policy,side,t),t.width)
      const rows:Dict[]=t.rows.length?t.rows:notes.length?expandNotes(t.width,notes):[]
      return [t.name,rows.length?
      rows.map((r:Dict)=>({name:r.quantity||'',components:r.component?[r.component]:undefined,unit:r.unit||'',
        transform:({'원값':'identity','배율 적용':'scaled','표준화':'standardized'} as Dict)[r.transform]||'',tensor_unit:r.tensor_unit})):
      [{name:'',size:t.width,unit:'',transform:''}]]}))
  }
  const json={model_sha256:policy.model_source.sha256,inputs:tensors('inputs'),outputs:tensors('outputs')}
  const a=document.createElement('a')
  a.download='model_io.json';a.href=URL.createObjectURL(new Blob([JSON.stringify(json,null,2)],{type:'application/json'}))
  a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
export default function ModelChannels({policy}:{policy:Dict}){
  const [side,setSide]=useState('inputs'),[index,setIndex]=useState(0),[q,filter]=useState(''),[limit,more]=useState(48)
  const channels=policy.channels||{},list:Dict[]=channels[side]||[],t=list[index]
  function reset(){filter('');more(48)}
  const [,refresh]=useState(0)
  const key=t?.width&&policy.model_source?.sha256&&!t.rows.length?noteKey(policy,side,t):''
  const notes=key?loadNotes(key,t.width):[]
  const rows:Dict[]=t?.rows.length?t.rows:expandNotes(t?.width||0,notes)
  const shown=rows.filter(r=>Object.values(r).join(' ').toLowerCase().includes(q.trim().toLowerCase()))
  return <Section title="차원별 물리량과 단위" action={policy.model_source?.sha256&&channels.inputs&&
    <Button onClick={()=>template(policy)}><Download size={15}/>명세 양식</Button>}>
    <div className="mi-line">
      <div className="mi-switch">{['inputs','outputs'].map(s=><button type="button" key={s} aria-pressed={side===s}
        onClick={()=>{setSide(s);setIndex(0);reset()}}>{s==='inputs'?'입력':'출력'}</button>)}</div>
      {list.length>1?<Select label="텐서" value={index} onChange={e=>{setIndex(+e.target.value);reset()}}>
        {list.map((v,i)=><option key={v.name} value={i}>{v.name}</option>)}</Select>:<strong>{t?.name}</strong>}
      {t&&<span className="muted">{t.shape.join(' × ')}　{t.dtype}</span>}
      {!!rows.length&&<label className="search-box"><Search size={15}/><input value={q} aria-label="차원 검색" placeholder="번호, 관절, 단위 검색" onChange={e=>{filter(e.target.value);more(48)}}/></label>}
    </div>
    {!t?<Empty title="텐서 정보가 없습니다"/>:<>
      <p className="muted">{notes.length?'직접 기록 · 이 브라우저에서만 표시':t.message}</p>
      {key&&<ChannelNotes key={key} id={key} width={t.width} notes={notes} update={()=>refresh(n=>n+1)}/>}
      {!!rows.length&&<div className="table-scroll mi-channels"><table>
        <thead><tr>{['번호 (0부터)','물리량','축 · 관절','물리 단위','변환','모델 값 단위'].map(k=><th key={k}>{k}</th>)}</tr></thead>
        <tbody>{shown.slice(0,limit).map(r=><tr key={r.index}>
          <th>{r.index}</th><td>{r.quantity||'미확인'}</td><td>{r.component||'—'}</td><td>{r.unit||'미확인'}</td>
          <td>{r.transform||'미확인'}</td><td>{r.tensor_unit||'미확인'}</td>
        </tr>)}</tbody>
      </table>{!shown.length&&<p>일치하는 항목이 없습니다.</p>}
      {shown.length>limit&&<Button onClick={()=>more(limit+48)}>더 보기 · {limit} / {shown.length}</Button>}</div>}
      {policy.model_source?.sha256&&<details className="mi-fold"><summary>다른 컴퓨터에서도 명세 사용하기</summary>
        <p>명세 양식에 텐서 순서대로 물리량(name), 물리 단위(unit), 개수(size) 또는 축 목록(components)을 적으세요. 빈 이름을 모두 채우고 텐서별 차원 합을 맞추세요.</p>
        <p>transform은 원값이면 identity, 표준화하면 standardized, 배율을 곱하면 scaled와 tensor_unit을 적습니다. 모르는 항목은 빈칸으로 두세요.</p>
        <p>모델 폴더에 model_io.json으로 저장한 뒤 다시 연결하세요. 기존 명세가 있다면 보존하세요.</p>
      </details>}
    </>}
  </Section>
}
