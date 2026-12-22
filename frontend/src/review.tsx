import {useEffect,useState} from 'react';
import type {Attempt,Draft} from './api';

type Stage='test'|'gray'|'formal';
type Review={id:string;course_id:string;base_version:number;draft:Draft;status:'pending'|'approved'|'rejected';
  review_note?:string;rehearsal:{stage:string;result:string}[];releases:{channel:Stage;version:number}[]};
const stageName={test:'测试',gray:'灰度',formal:'正式'};
const decisionName={pending:'待审核',approved:'已批准',rejected:'已驳回'};
async function request<T>(path:string,key:string,reviewer=false,body?:unknown):Promise<T>{
  const headers=new Headers({'Content-Type':'application/json'});
  if(key)headers.set(reviewer?'X-Reviewer-Key':'X-Editor-Key',key);
  const result=await fetch(path,{headers,cache:'no-store',...(body===undefined?{}:{method:'POST',body:JSON.stringify(body)})});
  if(!result.ok)throw new Error(String(result.status));
  return result.json();
}
function explain(e:unknown){
  const code=e instanceof Error?e.message:'';
  return code==='409'?'状态已变化或前置审核未完成，请刷新。':code==='401'?'凭证错误，请重新输入。':
    code==='422'?'请完整演练或填写审核说明。':'操作未完成，请检查服务。';
}
export function ReviewControls({editorKey,previewToken,history,done,busy,onPublish}:{
  editorKey:string;previewToken:string;history:Attempt[];done:boolean;busy:boolean;onPublish:()=>void
}){
  const [required,setRequired]=useState<boolean|null>(null);
  const [sending,setSending]=useState(false),[notice,setNotice]=useState('');
  useEffect(()=>{let active=true;void request<{required:boolean}>('/api/studio/reviews/status',editorKey).then(x=>{if(active)setRequired(x.required)}).catch(()=>{if(active)setNotice('无法读取审核设置。')});return()=>{active=false}},[editorKey]);
  async function send(){
    setSending(true);setNotice('');
    try{
      await request('/api/studio/reviews',editorKey,false,{preview_token:previewToken,history});
      setNotice('已提交独立审核。审核员批准后才能分阶段发布。');
    }catch(e){setNotice(explain(e))}finally{setSending(false)}
  }
  return <div className="studio-form">
    {required===false&&<button disabled={busy} onClick={onPublish}>确认发布</button>}
    <button className="secondary" disabled={busy||sending||!done} onClick={()=>void send()}>提交人工审核</button>
    {!done&&<small>完整演练至课堂结束后可提交审核。</small>}
    {notice&&<p role="status">{notice}</p>}
  </div>;
}
export function TeacherReviewList({editorKey}:{editorKey:string}){
  const [rows,setRows]=useState<Review[]|null>(null),[status,setStatus]=useState(''),[link,setLink]=useState('');
  async function load(){try{setRows((await request<{reviews:Review[]}>('/api/studio/reviews',editorKey)).reviews)}catch(e){setStatus(explain(e))}}
  async function invite(row:Review,channel:Stage){
    try{
      const x=await request<{token:string}>('/api/studio/reviews/'+row.id+'/invite',editorKey,false,{channel});
      const url=new URL(location.pathname,location.origin);url.hash=new URLSearchParams({invite:x.token,course:row.course_id}).toString();
      setLink(url.href)
    }catch(e){setStatus(explain(e))}
  }
  return <section className="card"><h2>审核与试用发布</h2><button className="secondary" onClick={()=>void load()}>刷新审核记录</button>
    {rows?.map(row=><article key={row.id}><strong>{row.draft.title} · {decisionName[row.status]}</strong>
      {row.review_note&&<p>{row.review_note}</p>}
      {row.releases.map(x=><div key={x.channel}>{stageName[x.channel]} V{x.version}
        {x.channel!=='formal'&&<button className="secondary" onClick={()=>void invite(row,x.channel)}>生成{stageName[x.channel]}邀请</button>}</div>)}
    </article>)}
    {link&&<label>试用邀请链接<input readOnly value={link}/></label>}{status&&<p role="status">{status}</p>}
  </section>;
}
export function ReviewDesk(){
 const [key,setKey]=useState(''),[rows,setRows]=useState<Review[]>([]),[status,setStatus]=useState(''),[busy,setBusy]=useState(false),[note,setNote]=useState('');
 async function load(){setRows((await request<{reviews:Review[]}>('/api/reviewer/reviews',key,true)).reviews)}
 async function run(fn:()=>Promise<void>){setBusy(true);setStatus('');try{await fn()}catch(e){setStatus(explain(e))}finally{setBusy(false)}}
 async function decide(row:Review,status:'approved'|'rejected'){await request('/api/reviewer/reviews/'+row.id+'/decision',key,true,{status,note});setNote('');await load()}
 async function release(row:Review,channel:Stage){if(!window.confirm('确认发布为'+stageName[channel]+'版本？'))return;await request('/api/reviewer/reviews/'+row.id+'/release',key,true,{channel});await load()}
 return <main><header><span>STUDY FOR BABY</span><a href="?mode=studio">教研工作台</a></header>
 <section className="card studio"><h1>独立审核发布台</h1><label>审核员密钥<input type="password" value={key} onChange={e=>{setKey(e.target.value);setRows([])}}/></label>
 <button disabled={!key.trim()||busy} onClick={()=>void run(load)}>读取审核任务</button>
 {status&&<p role="status">{status}</p>}
 {rows.map(row=><section key={row.id} className="studio-current"><h2>{row.draft.title} · {decisionName[row.status]}</h2>
 <p>{row.course_id} · 基础版本 {row.base_version}</p><details><summary>检查步骤、答案及演练记录</summary><pre>{JSON.stringify(row.draft,null,2)}</pre><ul>{row.rehearsal.map((x,i)=><li key={i}>{x.stage}: {x.result}</li>)}</ul></details>
 {row.status==='pending'&&<><label>审核说明<textarea value={note} onChange={e=>setNote(e.target.value)}/></label>
 <button disabled={busy||!note.trim()} onClick={()=>void run(()=>decide(row,'approved'))}>批准</button>
 <button className="secondary" disabled={busy||!note.trim()} onClick={()=>void run(()=>decide(row,'rejected'))}>驳回</button></>}
 {row.review_note&&<p>{row.review_note}</p>}
 {row.status==='approved'&&(['test','gray','formal'] as Stage[]).map((channel,index)=>{
   const released=row.releases.find(x=>x.channel===channel);
   return released?<p key={channel}>{stageName[channel]} V{released.version}</p>:<button key={channel} disabled={busy||index>0&&!row.releases.some(x=>x.channel===(['test','gray'] as Stage[])[index-1])} onClick={()=>void run(()=>release(row,channel))}>发布{stageName[channel]}版</button>
 })}
 </section>)}
 </section></main>
}
