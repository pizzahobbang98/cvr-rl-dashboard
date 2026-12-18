export type Dict = Record<string, any>;
export async function api<T=any>(path:string,options:RequestInit={}) : Promise<T> {
  const preview=(window as any).__RESEARCH_PREVIEW__;
  if(preview){
    if(options?.method||!Object.prototype.hasOwnProperty.call(preview,path)) throw Error("저장본에 없는 정보입니다.");
    if(preview[path]?.previewError)throw Error(preview[path].previewError);
    return preview[path] as T;
  }
  const response=await fetch(path==='/lab-evidence'?'./research-local/index.json':`/api${path}`,options);
  if((path==='/research-activity'||path==='/research-lineage')&&response.status===404){
    const saved=await fetch('./research-local/'+(path==='/research-lineage'?'lineage':'activity')+'.json',{...options,cache:'no-store'});
    if(saved.ok&&saved.headers.get('content-type')?.includes('application/json'))
      return {...await saved.json(),snapshot:true} as T;
    if(path==='/research-lineage')return {} as T;
    throw Error('서버를 다시 열면 학습 진행 상황을 볼 수 있어요.');
  }
  if(path==='/lab-evidence'&&(!response.ok||!response.headers.get('content-type')?.includes('application/json')))return {} as T;
  if(path==='/local-folders'&&[404,405].includes(response.status)){
    throw Error('실행 중인 서버가 이전 버전입니다. 대시보드 폴더에서 ./research.sh restart 를 한 번 실행하고 새 창에서 여세요.')
  }
  if((path.startsWith('/import/')||path.startsWith('/research-folders'))&&
      (response.status===405||response.status===404&&['/import/folders','/import/pick-folder','/import/preview','/research-folders/pick','/research-folders/preview'].includes(path))){
    throw Error('폴더 찾기를 지원하는 서버로 다시 열어 주세요. 대시보드 폴더의 터미널에서 ./research.sh restart 를 실행한 뒤 새 창에서 다시 시도하세요.')
  }
  if(path.endsWith('/render/cpu')&&[404,405].includes(response.status)){
    throw Error('CPU 영상 생성 요청을 처리할 수 없습니다. 대시보드 서버와 화면의 버전을 함께 확인하세요.')
  }
  if(!response.ok){const body=await response.json().catch(()=>({}));throw new Error(Array.isArray(body.detail)?body.detail.map((d:Dict)=>d.msg).join(' · '):body.detail||`요청 실패 (${response.status})`);}
  return response.json();
}
export function fmt(value:any,digits=4):string{
  if(value==null||typeof value==='number'&&!Number.isFinite(value))return '—';
  if(typeof value==='number')return Number.isInteger(value)?value.toLocaleString():Math.abs(value)<.0001&&value!==0?value.toExponential(2):value.toLocaleString(undefined,{maximumFractionDigits:digits});
  if(typeof value==='object')return JSON.stringify(value);
  return String(value);
}
export function short(name:string){return name.split('/').pop()||name;}
