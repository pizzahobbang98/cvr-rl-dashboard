import {Dict} from '../api';
import {human,readable} from '../present';
export function Facts({value,keys}:{value:Dict|undefined,keys?:string[]}){
 const entries=(keys||Object.keys(value||{})).filter(k=>value?.[k]!=null&&!['func','class_type','original','path','source','debug_vis'].includes(k));
 return entries.length?<dl className="readable-facts">{entries.map(k=><div key={k}><dt>{human(k)}</dt><dd>{readable(value![k])}</dd></div>)}</dl>:<p className="muted">보존된 설정이 없습니다.</p>;
}
export function Settings({value}:{value:Dict|undefined}){return <div className="readable-settings">{Object.entries(value||{}).filter(([k])=>!['class_type','func'].includes(k)).map(([k,v])=>v&&typeof v==='object'&&!Array.isArray(v)?<details key={k} className="readable-detail"><summary>{human(k)}</summary><Facts value={v as Dict}/></details>:<Facts key={k} value={{[k]:v}}/>)}</div>;}
