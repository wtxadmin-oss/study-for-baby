import {useEffect,useState,type FormEvent,type ReactNode} from 'react';
import type {Attempt,Draft,DraftActivity,Phase,WorkflowStep} from './api';
import './desk-panels.css';

type Stage='test'|'gray'|'formal';
type Decision='approved'|'rejected';
type Review={id:string;course_id:string;base_version:number;draft:Draft;status:'pending'|Decision;
  review_note?:string;preparation_id?:string|null;created_at?:string;course_paused:boolean;
  submitted_by_staff_id?:string|null;decided_by_staff_id?:string|null;
  submitted_by_alias?:string|null;decided_by_alias?:string|null;
  rehearsal:{stage:string;result:string}[];releases:{channel:Stage;version:number;released_by_alias?:string}[]};
type ReviewerSession={named_staff:boolean;authenticated:boolean;actor?:{id:string;alias:string;role:'reviewer'}};
const stages:Stage[]=['test','gray','formal'];
const stageName={test:'测试',gray:'灰度',formal:'正式'};
const stageHelp={test:'内部验课',gray:'小范围试用',formal:'用于正式课堂'};
const decisionName={pending:'待审核',approved:'已批准',rejected:'已驳回'};
const activities:Record<string,string>={
  demo:'示范',picture:'看图选择',letter:'字母练习',speaking:'开口练习',vision:'镜头找实物',
  listening:'听音',listening_choice:'听音选图',transfer:'换图再认',done:'结课',
};
const outcomes:Record<string,string>={
  demo_viewed:'完成示范',picture_correct:'图片选择正确',picture_other:'选择另一张图片',
  transfer_correct:'换图辨认正确',transfer_other:'换图选了另一项',
  audio_played:'播放完成',audio_unavailable:'跳过音频',listening_correct:'听音选图正确',
  listening_other:'听音选了另一张图',physical_correct:'镜头识别到目标（观察）',camera_unavailable:'摄像头不可用',
  timeout:'检测超时',practice_completed:'完成练习',practice_skipped:'跳过练习',
};
async function request<T>(path:string,key:string,reviewer=false,body?:unknown):Promise<T>{
  const headers=new Headers();
  if(body!==undefined) headers.set('Content-Type','application/json');
  if(key) headers.set(reviewer?'X-Reviewer-Key':'X-Editor-Key',key);
  const result=await fetch(path,{headers,cache:'no-store',...(body===undefined?{}:{method:'POST',body:JSON.stringify(body)})});
  if(!result.ok) throw new Error(String(result.status));
  return result.json();
}
function explain(e:unknown){
  const code=e instanceof Error?e.message:'';
  return code==='409'?'状态已变化或前置审核未完成，请刷新。':code==='401'?'凭证错误，请重新输入。':
    code==='404'?'试用版本不可用或课程已暂停，请刷新审核记录。':
    code==='422'?'请完整演练或填写审核说明。':code==='503'?'审核员凭证尚未配置。':'操作未完成，请检查服务。';
}
const reviewPath=(prefix:string,id:string,action:string)=>prefix+'/'+encodeURIComponent(id)+'/'+action;

export function ReviewControls({editorKey,previewToken,history,done,busy,onPublish}:{
  editorKey:string;previewToken:string;history:Attempt[];done:boolean;busy:boolean;onPublish:()=>void
}){
  const [required,setRequired]=useState<boolean|null>(null);
  const [sending,setSending]=useState(false),[notice,setNotice]=useState('');
  const [submittedToken,setSubmittedToken]=useState('');
  const submitted=Boolean(previewToken && submittedToken===previewToken);
  useEffect(()=>{
    let active=true;
    void request<{required:boolean}>('/api/studio/reviews/status',editorKey).then(x=>{
      if(active) setRequired(x.required);
    }).catch(()=>{if(active)setNotice('无法读取审核设置。');});
    return()=>{active=false;};
  },[editorKey]);
  async function send(){
    if(sending||submitted) return;
    setSending(true);setNotice('');
    try{
      await request('/api/studio/reviews',editorKey,false,{preview_token:previewToken,history});
      setSubmittedToken(previewToken);
      setNotice('已提交独立审核。审核员批准后才能分阶段发布。');
    }catch(e){setNotice(explain(e));}
    finally{setSending(false);}
  }
  return <div className="studio-form">
    {required===false&&<button disabled={busy} onClick={onPublish}>确认发布</button>}
    <button className="secondary" disabled={busy||sending||!done||submitted} onClick={()=>void send()}>提交人工审核</button>
    {!done&&<small>完整演练至课堂结束后可提交审核。</small>}
    {notice&&<p role="status">{notice}</p>}
  </div>;
}

function Stepper({row,action}:{row:Review;action?:(stage:Stage,unlocked:boolean,version?:number)=>ReactNode}) {
  const values=stages.map(stage=>row.releases.find(release=>release.channel===stage)?.version);
  return <ol className="desk-stepper" aria-label="课程审核和发布进度">
    <li data-state={row.status==='approved'?'done':row.status==='rejected'?'rejected':'active'}>
      <span className="desk-step-index">1</span><div><strong>独立审核</strong><small>{decisionName[row.status]}</small></div>
    </li>
    {stages.map((stage,index)=>{
      const unlocked=row.status==='approved'&&(index===0||values[index-1]!==undefined);
      const version=values[index];
      return <li key={stage} data-state={version!==undefined?'done':unlocked?'active':'locked'}>
        <span className="desk-step-index">{index+2}</span>
        <div><strong>{stageName[stage]}发布</strong><small>
          {version!==undefined?'V'+version:unlocked?'可发布':stageHelp[stage]+' · 等待前序'}
        </small>{version!==undefined&&<small>发布人：{row.releases.find(r=>r.channel===stage)?.released_by_alias??'旧记录 · 未记录个人账号'}</small>}{action?.(stage,unlocked,version)}</div>
      </li>;
    })}
  </ol>;
}

function courseSteps(draft:Draft):{id:string;kind:string;activity:DraftActivity;workflow?:WorkflowStep}[] {
  if(draft.workflow?.length) return draft.workflow.map(step=>({id:step.id,kind:step.kind,activity:step,workflow:step}));
  const ids:Exclude<Phase,'done'>[]=draft.order?.length?draft.order:
    draft.flow==='full'?['demo','vision','picture','transfer']:draft.flow==='single'?['vision','picture']:['listening','demo','picture','transfer'];
  return ids.flatMap(id=>{
    const activity=draft.activities[id];
    return activity?[{id,kind:id,activity}]:[];
  });
}
function LessonDetails({row}:{row:Review}) {
  const steps=courseSteps(row.draft);
  const stepNames=Object.fromEntries(steps.map((step,i)=>[step.id,'第 '+(i+1)+' 步 · '+(activities[step.kind]??step.kind)]));
  return <details className="desk-details">
    <summary>检查步骤、答案及演练记录 <span>{steps.length} 步</span></summary>
    {row.preparation_id&&<div className="desk-source">
      <strong>备课来源</strong><p>此快照关联知识中心备课记录。</p><code>{row.preparation_id}</code>
    </div>}
    <ol className="desk-lesson-steps">
      {steps.map(({id,kind,activity,workflow})=><li key={id}>
        <strong>{activities[kind]??kind}</strong>
        {activity.prompt&&<p lang="en">{activity.prompt}</p>}
        {activity.options?.length>0&&<ul className="desk-options">
          {activity.options.map(option=><li key={option.id} data-correct={option.id===activity.correct_option_id}>
            {option.label}{option.id===activity.correct_option_id&&<small>正确答案</small>}
          </li>)}
        </ul>}
        {(activity.asset_id||activity.audio_asset_id||workflow)&&<details className="desk-tech">
          <summary>素材与跳转详情</summary>
          {activity.asset_id&&<p>示范素材 <code>{activity.asset_id}</code></p>}
          {activity.audio_asset_id&&<p>音频素材 <code>{activity.audio_asset_id}</code></p>}
          {workflow?.competency_id&&<p>关联能力 <code>{workflow.competency_id}</code></p>}
          {workflow&&<ul>{([
            ['答对',workflow.on_correct,workflow.feedback_correct],['答错',workflow.on_other,workflow.feedback_other],
            ['跳过',workflow.on_skip,workflow.feedback_skip],['完成',null,workflow.feedback_completed],
          ] as const).filter(([,next,feedback])=>next||feedback).map(([label,next,feedback])=><li key={label}>
            {label}{next&&<span> → {stepNames[next]??activities[next]??next}</span>}{feedback&&<span> · {feedback}</span>}
          </li>)}</ul>}
        </details>}
      </li>)}
    </ol>
    <h4>演练结果</h4>
    {row.rehearsal.length?<ul className="desk-evidence">{row.rehearsal.map((x,i)=><li key={i}>
      {stepNames[x.stage]??activities[x.stage]??x.stage}：{outcomes[x.result]??x.result}
    </li>)}</ul>:<p className="desk-muted">暂无演练结果。</p>}
  </details>;
}

function ReviewCard({row,children}:{row:Review;children:ReactNode}) {
  return <article className="desk-surface desk-review-card">
    <div className="desk-card-heading">
      <div><h2>{row.draft.title}</h2><p className="desk-muted">{row.course_id} · {row.base_version?'基础 V'+row.base_version:'新课程'}</p></div>
      <span className="desk-badge" data-status={row.status}>{decisionName[row.status]}</span>
    </div>
    <p className="desk-muted">送审人：{row.submitted_by_alias??'旧记录 · 未记录个人账号'}
      {row.status!=='pending'&&<> · 审核人：{row.decided_by_alias??'旧记录 · 未记录个人账号'}</>}</p>
    <LessonDetails row={row}/>
    {row.review_note&&<div className="desk-note"><strong>审核意见</strong><p>{row.review_note}</p></div>}
    {children}
  </article>;
}

type ReviewFilter='all'|Review['status'];
function Filters({rows,value,onChange}:{rows:Review[];value:ReviewFilter;onChange:(value:ReviewFilter)=>void}) {
  return <div className="desk-filter" role="group" aria-label="按审核状态筛选">
    {(['all','pending','approved','rejected'] as const).map(status=><button type="button" key={status}
      aria-pressed={value===status} onClick={()=>onChange(status)}>
      {status==='all'?'全部':decisionName[status]} <span>{rows.filter(row=>status==='all'||row.status===status).length}</span>
    </button>)}
  </div>;
}
const filtered=(rows:Review[],value:ReviewFilter)=>rows.filter(row=>value==='all'||row.status===value);

export function TeacherReviewList({editorKey}:{editorKey:string}){
  const [rows,setRows]=useState<Review[]|null>(null),[status,setStatus]=useState('');
  const [busy,setBusy]=useState(false),[filter,setFilter]=useState<ReviewFilter>('all');
  const [link,setLink]=useState<{url:string;row:string;stage:Stage}|null>(null);
  useEffect(()=>{
    let live=true;
    setRows(null);setLink(null);setStatus('');
    void request<{reviews:Review[]}>('/api/studio/reviews',editorKey).then(data=>{
      if(live)setRows(data.reviews);
    }).catch(err=>{if(live)setStatus(explain(err));});
    return()=>{live=false;};
  },[editorKey]);
  async function run(fn:()=>Promise<void>){
    if(busy)return;
    setBusy(true);setStatus('');
    try{await fn();}catch(e){setStatus(explain(e));}finally{setBusy(false);}
  }
  async function load(){
    setRows((await request<{reviews:Review[]}>('/api/studio/reviews',editorKey)).reviews);
    setLink(null);
  }
  async function invite(row:Review,channel:Stage){
    const x=await request<{token:string}>(reviewPath('/api/studio/reviews',row.id,'invite'),editorKey,false,{channel});
    const url=new URL(location.pathname,location.origin);
    url.hash=new URLSearchParams({invite:x.token,course:row.course_id}).toString();
    setLink({url:url.href,row:row.id,stage:channel});
  }
  return <section className="desk-panel" aria-label="审核与试用发布">
    <div className="desk-page-heading">
      <div><p className="desk-eyebrow">教研交付</p><h1>审核与试用发布</h1>
      <p className="desk-muted">查看送审快照与评语，跟踪测试、灰度及正式发布。</p></div>
      <button className="secondary" disabled={busy} onClick={()=>void run(load)}>刷新审核记录</button>
    </div>
    {status&&<p role="status" className="desk-notice">{status}</p>}
    {rows&&<Filters rows={rows} value={filter} onChange={setFilter}/>}
    {!rows&&!status&&<p role="status" className="desk-empty">正在读取审核记录…</p>}
    {rows&&!filtered(rows,filter).length&&<p className="desk-empty">{rows.length?'没有符合当前筛选的记录。':'还没有送审记录。完成课程演练后，可从编课页提交审核。'}</p>}
    <div className="desk-review-list">{filtered(rows??[],filter).map(row=><ReviewCard key={row.id} row={row}>
      <Stepper row={row} action={(stage,_unlocked,version)=>version!==undefined&&stage!=='formal'&&
        <button className="secondary" disabled={busy||row.course_paused} onClick={()=>void run(()=>invite(row,stage))}>生成{stageName[stage]}邀请</button>}/>
      {row.course_paused&&<p className="desk-muted">已暂停开课，测试和灰度邀请也不可开启新课堂；已进入的课堂不受影响。</p>}
      {!row.course_paused&&link?.row===row.id&&<label className="desk-invitation">试用邀请链接
        <input readOnly value={link.url} onFocus={event=>event.currentTarget.select()}/>
        <small>{stageName[link.stage]}版 · 每个邀请只用于开启一次课堂</small>
      </label>}
    </ReviewCard>)}</div>
  </section>;
}

function ReviewerCase({row,busy,named,onDecide,onRelease}:{
  row:Review;busy:boolean;named:boolean;onDecide:(row:Review,status:Decision,note:string)=>void;onRelease:(row:Review,stage:Stage)=>void;
}) {
  const [note,setNote]=useState('');
  const compatible=named?Boolean(row.submitted_by_staff_id&&(row.status==='pending'||row.decided_by_staff_id)):!row.submitted_by_staff_id&&!row.decided_by_staff_id;
  return <ReviewCard row={row}>
    {!compatible&&<p className="desk-muted">{named?'此旧审核记录缺少个人归属；需要重新送审，已发布版本不受影响。':'此记录属于独立账号模式；切换回该模式后再处理。'}</p>}
    {compatible&&row.status==='pending'&&<div className="desk-review-decision">
      <label>审核说明<textarea value={note} maxLength={500} rows={3}
        placeholder="记录通过原因，或具体指出要修改的步骤。" onChange={e=>setNote(e.target.value)} disabled={busy}/></label>
      <div className="actions">
        <button disabled={busy||!note.trim()} onClick={()=>onDecide(row,'approved',note.trim())}>批准</button>
        <button className="secondary desk-danger" disabled={busy||!note.trim()} onClick={()=>onDecide(row,'rejected',note.trim())}>驳回</button>
      </div>
    </div>}
    <Stepper row={row} action={(channel,unlocked,version)=>compatible&&row.status==='approved'&&version===undefined&&
      <button disabled={busy||!unlocked} onClick={()=>onRelease(row,channel)}>发布{stageName[channel]}版</button>}/>
  </ReviewCard>;
}

export function ReviewDesk({embedded=false}:{embedded?:boolean}={}){
  const [key,setKey]=useState(''),[rows,setRows]=useState<Review[]|null>(null);
  const [status,setStatus]=useState(''),[busy,setBusy]=useState(false);
  const [filter,setFilter]=useState<ReviewFilter>('all');
  const [named,setNamed]=useState<boolean|null>(null),[alias,setAlias]=useState('');
  useEffect(()=>{
    let live=true;
    async function restore(){
      try{
        const info=await request<ReviewerSession>('/api/reviewer/session','');
        if(!live)return;
        setNamed(info.named_staff);
        if(info.named_staff&&info.authenticated&&info.actor){
          const current=await request<{reviews:Review[]}>('/api/reviewer/reviews','');
          if(live){setRows(current.reviews);setAlias(info.actor.alias);}
        }
      }catch{if(live){setStatus('无法读取审核会话，请刷新后重试。');}}
    }
    void restore();return()=>{live=false;};
  },[]);
  const authKey=()=>named?'':key.trim();
  async function load(){setRows((await request<{reviews:Review[]}>('/api/reviewer/reviews',authKey(),true)).reviews);}
  async function run(fn:()=>Promise<void>){
    if(busy)return;
    setBusy(true);setStatus('');
    try{await fn();}catch(e){
      if(e instanceof Error&&e.message==='401'){setKey('');setRows(null);setAlias('');}
      setStatus(explain(e));
    }finally{setBusy(false);}
  }
  function signIn(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    if(!key.trim()||named===null)return;
    void run(async()=>{
      if(named){
        const login=await request<{authenticated:boolean;actor:NonNullable<ReviewerSession['actor']>}>('/api/reviewer/login','',true,{key:key.trim()});
        setKey('');setAlias(login.actor.alias);
      }
      await load();
    });
  }
  function lock(){
    void run(async()=>{
      if(named){
        const result=await fetch('/api/reviewer/login',{method:'DELETE',cache:'no-store'});
        if(!result.ok)throw new Error(String(result.status));
      }
      setKey('');setRows(null);setAlias('');
    });
  }
  function decide(row:Review,decision:Decision,note:string){
    void run(async()=>{
      await request(reviewPath('/api/reviewer/reviews',row.id,'decision'),authKey(),true,{status:decision,note});
      await load();setStatus('审核意见已记录。');
    });
  }
  function release(row:Review,channel:Stage){
    if(!window.confirm('确认发布为'+stageName[channel]+'版本？'+(channel==='formal'?' 发布不会解除已暂停的开课状态。':'')))return;
    void run(async()=>{
      await request(reviewPath('/api/reviewer/reviews',row.id,'release'),authKey(),true,{channel});
      await load();setStatus(stageName[channel]+'版本已发布。'+(channel==='formal'?' 原暂停状态保持不变。':''));
    });
  }
  const content=<section className="desk-panel" aria-label="独立审核发布台">
    <div className="desk-page-heading">
      <div><p className="desk-eyebrow">独立审核</p><h1>独立审核发布台</h1>
      <p className="desk-muted">核对课程步骤、正确答案及演练记录，再决定是否进入发布流程。</p>
      {rows&&named&&<p className="desk-muted">当前审核员：{alias}</p>}</div>
      {rows&&<button className="secondary" disabled={busy} onClick={lock}>锁定审核台</button>}
    </div>
    {named===null?<p role="status">正在检查审核会话…</p>:!rows?<form className="desk-surface desk-auth-form" onSubmit={signIn}>
      <label>{named?'审核员凭证':'审核员密钥'}<input type="password" autoComplete="current-password" value={key} disabled={busy}
        onChange={e=>setKey(e.target.value)}/></label>
      <small>{named?'使用管理员分配的个人审核凭证。教研凭证不能用于审核或发布。':'审核员使用独立密钥，不需要先登录教研工作台。'}</small>
      <button disabled={!key.trim()||busy}>读取审核任务</button>
    </form>:<div className="desk-toolbar">
      <Filters rows={rows} value={filter} onChange={setFilter}/>
      <button className="secondary" disabled={busy} onClick={()=>void run(load)}>刷新审核任务</button>
    </div>}
    {status&&<p role="status" className="desk-notice">{status}</p>}
    {rows&&!filtered(rows,filter).length&&<p className="desk-empty">{rows.length?'没有符合当前筛选的记录。':'当前没有审核任务。'}</p>}
    <div className="desk-review-list">{filtered(rows??[],filter).map(row=><ReviewerCase key={row.id}
      row={row} busy={busy} named={named===true} onDecide={decide} onRelease={release}/>)}</div>
  </section>;
  return embedded?content:<main className="desk-standalone">
    <header><span>STUDY FOR BABY</span><a href="?mode=studio">教研工作台</a></header>{content}
  </main>;
}
