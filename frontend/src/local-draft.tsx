import {useState} from 'react';
import type {Draft} from './api';

type Saved={draft:Draft;revision:number;base_version:number};
export function LocalDraftControls({editorKey,courseId,baseVersion,draft,onRestore,disabled,compact=false}:{
  editorKey:string;courseId:string;baseVersion:number;draft:Draft;onRestore:(draft:Draft)=>void;disabled:boolean;compact?:boolean
}){
  const [seen,setSeen]=useState<{course:string;revision:number}|null>(null),[busy,setBusy]=useState(false),[status,setStatus]=useState('');
  const path='/api/studio/drafts/'+encodeURIComponent(courseId);
  async function req(body?:unknown):Promise<Saved|null>{
    const response=await fetch(path,{headers:{'X-Editor-Key':editorKey,'Content-Type':'application/json'},cache:'no-store',
       ...(body===undefined?{}:{method:'PUT',body:JSON.stringify(body)})});
    if(!response.ok)throw new Error(String(response.status));return response.json()
  }
  async function run(action:()=>Promise<void>){setBusy(true);setStatus('');try{await action()}catch(e){
    setStatus(e instanceof Error&&e.message==='409'?'草稿已变化，请重新读取再保存。':'草稿未保存，请核对参数或服务。');
  }finally{setBusy(false)}}
  return <section className={compact?"draft-inline":"studio-current"}>{!compact&&<h3>本机持久化草稿</h3>}<div className="actions">
    <button type="button" className="secondary" disabled={disabled||busy||!courseId}
      onClick={()=>void run(async()=>{
        const saved=await req();if(!saved){setSeen({course:courseId,revision:0});setStatus('暂无草稿。');return}
        setSeen({course:courseId,revision:saved.revision});
        if(confirm('读取已保存草稿会替换当前编辑内容，继续？')){onRestore(saved.draft);setStatus('已恢复草稿，请重新演练。')}
      })}>读取本机草稿</button>
    <button type="button" className="secondary" disabled={disabled||busy||!courseId}
      onClick={()=>void run(async()=>{
        const saved=await req({draft,base_version:baseVersion,revision:seen?.course===courseId?seen.revision:0});
        if(saved){setSeen({course:courseId,revision:saved.revision});setStatus('草稿已写入 PostgreSQL，尚未发布。')}
      })}>保存本机草稿</button>
  </div>{status&&<small role="status">{status}</small>}</section>
}