import {useMemo,useRef,useState} from 'react'
import {Download,Minus,Plus} from 'lucide-react'
import {Dict,fmt} from '../api'
import {Button,Empty,Section} from '../components/ui'
import {layout,boxWidth as w,boxHeight as h,type Op} from './modelLayout'

const concise=(s:string,n=17)=>s.length>n?s.slice(0,n-2)+'…':s
const size=(n:Op)=>n.shape?.join(' × ')||n.output_shapes?.map(s=>s?.join(' × ')||'?').join(' / ')||'크기 미확인'
function save(el:SVGSVGElement){
  const copy=el.cloneNode(true) as SVGSVGElement
  copy.removeAttribute('style')
  for(const g of copy.querySelectorAll('[role="button"]')){
    g.removeAttribute('tabindex');g.removeAttribute('role');g.removeAttribute('style')
  }
  const file=new Blob([new XMLSerializer().serializeToString(copy)],{type:'image/svg+xml;charset=utf-8'})
  const a=document.createElement('a')
  a.href=URL.createObjectURL(file);a.download='model.svg';a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
}
function Details({nodes}:{nodes:Op[]}){
  return <div className="mi-details">{nodes.map(n=><div key={n.id}>
    <strong>{n.op} · {n.name}</strong>
    <div>출력 크기　{size(n)}</div>
    {!!n.weight_shapes?.length&&<div>가중치 및 상수 크기　{n.weight_shapes.map(s=>s.join(' × ')||'스칼라').join(' / ')}</div>}
    {n.inputs&&<div>입력　{n.inputs.join(', ')}</div>}
    {n.outputs&&<div>출력　{n.outputs.join(', ')}</div>}
    {!!Object.keys(n.attributes||{}).length&&<code>{JSON.stringify(n.attributes)}</code>}
  </div>)}</div>
}

export default function ModelFigure({policy}:{policy:Dict}){
  const graph=policy.model, nodes:Op[]=graph?.nodes||[]
  const figure=useMemo(()=>layout(nodes,graph?.edges||[]),[graph])
  const svg=useRef<SVGSVGElement>(null)
  const [zoom,setZoom]=useState(1),[picked,pick]=useState(''),[count,more]=useState(30)
  const selected=figure?.blocks.find(b=>b.id===picked)
  return <Section title="모델 구조" className="mi-structure"
    meta={graph?[(policy.bundle?.model||'ONNX'),nodes.filter(n=>!['Input','Output'].includes(n.op)).length+'개 연산',
      graph.total_parameters!=null?'가중치·상수 '+fmt(graph.total_parameters)+'개':''].filter(Boolean).join(' · '):null}
    action={figure&&<>
      <Button aria-label="축소" disabled={zoom<=.5} onClick={()=>setZoom(zoom-.25)}><Minus size={15}/></Button>
      <Button aria-label="기본 크기" onClick={()=>setZoom(1)}>{Math.round(zoom*100)}%</Button>
      <Button aria-label="확대" disabled={zoom>=2} onClick={()=>setZoom(zoom+.25)}><Plus size={15}/></Button>
      <Button onClick={()=>svg.current&&save(svg.current)}><Download size={15}/>SVG 저장</Button>
    </>}>
    {figure?<div className="mi-canvas">
      <svg aria-label="ONNX 입력, 연산, 출력 연결도" ref={svg}
        width={figure.width} height={figure.height} viewBox={['0','0',figure.width,figure.height].join(' ')}
        style={{width:figure.width*zoom,height:'auto',minWidth:figure.width*.78*zoom,maxWidth:zoom>1?'none':'100%',display:'block',margin:'auto'}}
        fontFamily="Arial, Noto Sans CJK KR, sans-serif" textAnchor="middle">
        <defs><marker id="mi-arrow" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0 0L6 3L0 6Z" fill="#63748c"/></marker></defs>
        <rect width="100%" height="100%" fill="white"/>
        {figure.paths.map((p,i)=><path key={i} d={p.d} stroke="#63748c" fill="none" strokeWidth="1.7" markerEnd="url(#mi-arrow)"/>)}
        {figure.blocks.map(b=>{
          const n=b.ops[0],last=b.ops.at(-1)!,io=['Input','Output'].includes(n.op)
          const linear=['Gemm','MatMul','Conv','LSTM','GRU'].includes(n.op)
          const [ink,fill]=n.op==='Input'?['#12579a','#eaf4ff']:n.op==='Output'?['#086853','#e5f8f0']:
            linear?['#38458a','#f1f2ff']:['#48576c','#f8fafc']
          const opLabel=({Relu:'ReLU',Elu:'ELU',Gelu:'GELU',Selu:'SELU',LeakyRelu:'Leaky ReLU'} as Dict)[last.op]||last.op
          const names:Dict={MatMul:'행렬 곱',Add:'덧셈',Concat:'이어 붙이기',Conv:'합성곱'}
          if(n.op==='Gemm'&&n.weight_shapes?.some(s=>s.length===2))names.Gemm='선형층'
          const sub=io?(n.op==='Input'?'입력':'출력'):b.ops.length===2?n.op+' + '+opLabel:
            names[n.op]?n.op:['Tanh','Relu','Elu','Gelu','Sigmoid'].includes(n.op)?'활성화':'연산'
          const title=io?n.name:names[n.op]||n.op
          function activate(){pick(b.id===picked?'':b.id)}
          return <g key={b.id} transform={'translate('+b.x+' '+b.y+')'} role="button" tabIndex={0}
            aria-label={b.ops.map(o=>o.name).join(' → ')} onClick={activate}
            onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();activate()}}}>
            <title>{b.ops.map(o=>o.name).join(' → ')} · {size(last)}</title>
            <rect x="0" width={w} height={h} rx="10" fill={fill} stroke={ink} strokeWidth="1.4"/>
            <text x={w/2} y="24" fontSize="13" fill={ink}>{sub}</text>
            <text x={w/2} y="50" fontSize="17" fontWeight="700" fill={ink}>{concise(title,13)}</text>
            <text x={w/2} y="75" fontSize="14" fill="#29374e">{concise(size(last))}</text>
          </g>
        })}
      </svg>
    </div>:<Empty title={nodes.length?'연산 목록에서 구조를 확인하세요':'표시할 ONNX 구조가 없습니다'}>
      {nodes.length?'그래프가 크거나 연결을 확인할 수 없어 그림을 생략했습니다.':'ONNX 모델이 있는 폴더를 연결하세요. 체크포인트는 실행하지 않습니다.'}
    </Empty>}
    {selected&&<Details nodes={selected.ops}/>}
    {!!nodes.length&&<details className="mi-fold"><summary>연산별 상세 정보</summary>
      <Details nodes={nodes.slice(0,count)}/>{count<nodes.length&&<Button onClick={()=>more(count+30)}>더 보기</Button>}
    </details>}
  </Section>
}
