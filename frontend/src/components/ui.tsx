import {useEffect,useId,useRef,useState} from 'react';
import type {ButtonHTMLAttributes,ReactNode,SelectHTMLAttributes} from 'react';
import {ArrowDownToLine,Check,ChevronDown,Database,Search,X} from 'lucide-react';
import {Dict,fmt} from '../api';

export function Button({children,kind='secondary',className='',...props}:ButtonHTMLAttributes<HTMLButtonElement>&{kind?:'primary'|'secondary'|'quiet',children:ReactNode}){
  return <button type="button" className={`btn ${kind} ${className}`} {...props}>{children}</button>;
}
export function IconButton({label,children,...props}:ButtonHTMLAttributes<HTMLButtonElement>&{label:string,children:ReactNode}){
  return <button type="button" aria-label={label} title={label} className="icon-button" {...props}>{children}</button>;
}
export function Select({label,children,...props}:SelectHTMLAttributes<HTMLSelectElement>&{label:string,children:ReactNode}){
  const id=useId();return <label className="select-field" htmlFor={id}><span>{label}</span><span className="select-wrap"><select id={id} aria-label={label} {...props}>{children}</select><ChevronDown size={14} aria-hidden="true"/></span></label>;
}
export function Section({title,meta,action,children,className=''}:{title:string,meta?:ReactNode,action?:ReactNode,children:ReactNode,className?:string}){
  return <section className={`section ${className}`}><div className="section-heading"><div><h2>{title}</h2>{meta&&<p>{meta}</p>}</div>{action&&<div className="section-actions">{action}</div>}</div>{children}</section>;
}
export function Empty({title,children,action}:{title:string,children?:ReactNode,action?:ReactNode}){
  return <div className="empty-state"><Database size={26} strokeWidth={1.4} aria-hidden="true"/><h2>{title}</h2>{children&&<p>{children}</p>}{action}</div>;
}
export function Notice({children}:{children:ReactNode}){return <p className="notice">{children}</p>;}
export function Loading(){return <div className="loading-state" role="status"><span className="spinner"/>불러오는 중</div>;}
export function ErrorMessage({error,retry}:{error:string,retry?:()=>void}){
  return error?<div className="error-message" role="alert"><span>{error}</span>{retry&&<Button kind="quiet" onClick={retry}>다시 시도</Button>}</div>:null;
}
export function JsonBlock({title,value,open=false}:{title:string,value:any,open?:boolean}){
  return <details className="disclosure" open={open||undefined}><summary>{title}</summary>{value==null?<p className="muted">저장된 정보가 없습니다.</p>:<pre>{JSON.stringify(value,null,2)}</pre>}</details>;
}
export function Dialog({title,children,onClose,footer,drawer=false,className=''}:{title:string,children:ReactNode,onClose:()=>void,footer?:ReactNode,drawer?:boolean,className?:string}){
  const element=useRef<HTMLDialogElement>(null);const titleId=useId();const closeRef=useRef(onClose);closeRef.current=onClose;
  useEffect(()=>{
    const dialog=element.current;if(!dialog)return;
    const previous=document.activeElement as HTMLElement|null;
    const overflow=document.body.style.overflow;document.body.style.overflow='hidden';dialog.showModal();
    dialog.querySelector<HTMLElement>('[data-autofocus]')?.focus();
    return ()=>{dialog.close();document.body.style.overflow=overflow;if(previous?.isConnected)previous.focus();};
  },[]);
  return <dialog ref={element} className={`${drawer?'drawer':'dialog'} ${className}`} aria-labelledby={titleId} onCancel={event=>{event.preventDefault();event.stopPropagation();closeRef.current();}} onKeyDown={event=>{
    if(event.key!=='Tab'||(event.target as Element).closest('dialog')!==event.currentTarget)return;
    const focusable=[...event.currentTarget.querySelectorAll<HTMLElement>('button:not([disabled]),a[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex]:not([tabindex="-1"])')].filter(node=>node.getClientRects().length>0&&getComputedStyle(node).visibility!=='hidden');
    const first=focusable[0],last=focusable[focusable.length-1];
    if(event.shiftKey&&document.activeElement===first){event.preventDefault();last?.focus();}
    else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first?.focus();}
  }} onClick={event=>{if(event.target===element.current)closeRef.current();}}>
    <div className="dialog-inner"><header className="dialog-heading"><h2 id={titleId}>{title}</h2><IconButton label="닫기" onClick={onClose}><X size={18}/></IconButton></header><div className="dialog-body">{children}</div>{footer&&<footer className="dialog-footer">{footer}</footer>}</div>
  </dialog>;
}
export function Downloads({href,formats=['csv','svg','pdf'],label='내보내기'}:{href:(format:string)=>string,formats?:string[],label?:string}){
  return <details className="download-menu" onKeyDown={event=>{if(event.key==='Escape'){event.currentTarget.removeAttribute('open');event.currentTarget.querySelector('summary')?.focus();}}}><summary className="btn secondary"><ArrowDownToLine size={15}/>{label}<ChevronDown size={13}/></summary><div className="dropdown-content">{formats.map(format=><a key={format} href={href(format)} download onClick={event=>event.currentTarget.closest('details')?.removeAttribute('open')}>{format.toUpperCase()}<ArrowDownToLine size={14}/></a>)}</div></details>;
}
export function SignalPicker({signals,selected,onChange,onClose,missing=[],max=6}:{signals:Dict[],selected:string[],onChange:(names:string[])=>void,onClose:()=>void,missing?:string[],max?:number}){
  const [search,setSearch]=useState('');const [category,setCategory]=useState('전체');const categories=['전체',...new Set<string>(signals.map(s=>s.category||'기타'))];
  const filtered=signals.filter(signal=>(category==='전체'||signal.category===category)&&`${signal.name} ${signal.display_name||''} ${signal.category||''} ${(signal.aliases||[]).join(' ')}`.toLowerCase().includes(search.toLowerCase()));
  return <Dialog title="확인할 신호 선택" onClose={onClose} footer={<><span className="muted">{selected.length} / {max}개 선택</span><Button kind="primary" onClick={onClose}>선택 완료</Button></>}>
    <label className="search-box"><Search size={16}/><input data-autofocus autoFocus aria-label="신호 검색" value={search} placeholder="이름으로 검색" onChange={event=>setSearch(event.target.value)}/></label>
    <div className="picker-categories" role="group" aria-label="신호 분류">{categories.map(name=><button key={name} aria-pressed={category===name} onClick={()=>setCategory(name)}>{name}</button>)}</div>
    {!filtered.length&&<div className="picker-empty"><strong>일치하는 신호가 없습니다.</strong><p>{missing.some(item=>item.includes(search)&&search.trim())?`이 실행에서 ${missing.filter(item=>item.includes(search)).join(', ')} 항목은 미수집입니다.`:'다른 검색어나 분류로 찾아보세요. 원본 이름과 한국어 별칭도 검색할 수 있습니다.'}</p></div>}
    <div className="signal-choices">{filtered.map(signal=>{
      const checked=selected.includes(signal.name);return <label className={`signal-choice ${checked?'checked':''}`} key={signal.name}><input type="checkbox" checked={checked} disabled={!checked&&selected.length>=max} onChange={()=>onChange(checked?selected.filter(name=>name!==signal.name):[...selected,signal.name])}/><span><strong>{signal.display_name||signal.name}</strong><small className="signal-meaning">{signal.category} · {signal.description||signal.name}</small>{signal.unit&&<small>{signal.unit}</small>}</span>{checked&&<Check size={15}/>}</label>;
    })}</div>
  </Dialog>;
}
export function ValuesTable({signals,values,selected,pendingLabel}:{signals:Dict[],values:Dict,selected:string[],pendingLabel?:string}){
  const [all,setAll]=useState(false);const shown=all?signals:signals.filter(signal=>selected.includes(signal.name));
  return <><div className="table-toolbar"><span className="muted">{shown.length}개 / 전체 {signals.length}개 신호</span><Button kind="quiet" onClick={()=>setAll(v=>!v)}>{all?'선택 신호만':'전체 값 보기'}</Button></div><div className="table-scroll"><table><thead><tr><th scope="col">신호</th><th scope="col" className="numeric">값</th><th scope="col">단위</th></tr></thead><tbody>{shown.map(signal=><tr key={signal.name}><td className="signal-name"><span>{signal.display_name||signal.name}</span><small className="cell-detail">{signal.description}</small><details><summary className="raw-name">원본 이름</summary><code>{signal.name}</code></details></td><td className="numeric">{!Object.hasOwn(values,signal.name)&&pendingLabel?pendingLabel:fmt(values[signal.name])}</td><td className="muted">{signal.unit||'—'}</td></tr>)}</tbody></table></div></>;
}
