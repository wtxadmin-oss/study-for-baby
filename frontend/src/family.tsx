import {useEffect,useState} from 'react';
import {familyRequest} from './family-api';

type Learner={id:string;label:string;media_consent:boolean};
type Catalog={course_id:string;title:string;version:number};
type Competency={competency_id:string;term:string;review_days:number|null;latest:string;courses:string[];
  correct:number;incorrect:number;unverified:number;observation:number;valid:number;advisory:"practice"|"check_observation"|"vary_examples"|null};
type Progress={competencies:Competency[];evidence:{course_id:string;version:number;stage:string;result:string;count:number;review_days:number|null}[];
  reviews:{id:string;course_id:string;version:number;delay_days:number;due_at:string;due:boolean;status:"pending"|"started"|"completed"}[]};

export function FamilyProvision({editorKey}:{editorKey?:string}) {
  const [key,setKey]=useState('');
  const [status,setStatus]=useState('');
  const [busy,setBusy]=useState(false);
  return <section className="card"><h2>家长入口</h2><a href="?mode=family">打开家长端</a>
    <p>凭证只显示在本页。请私下交给家长，不要发到公开群聊。</p>
    <button disabled={busy} onClick={async()=>{
      setBusy(true);setStatus('');setKey('');
      try {setKey((await familyRequest<{key:string}>('studio/families','POST',{},editorKey)).key);}
      catch {setStatus('未能生成家长凭证。');} finally {setBusy(false);}
    }}>生成家长凭证</button>
    {key&&<label>家长凭证<input readOnly value={key}/></label>}{status&&<p role="status">{status}</p>}
  </section>;
}

export function Family() {
  const [key,setKey]=useState('');
  const [learners,setLearners]=useState<Learner[]|null>(null);
  const [name,setName]=useState('');
  const [consent,setConsent]=useState(false);
  const [courses,setCourses]=useState<Catalog[]>([]);
  const [course,setCourse]=useState('');
  const [progress,setProgress]=useState<{id:string;data:Progress}|null>(null);
  const [status,setStatus]=useState('');
  const [busy,setBusy]=useState(false);
  async function load(){
    const rows=await familyRequest<{learners:Learner[]}>('family/learners');
    const available=await familyRequest<Catalog[]>('courses');
    setLearners(rows.learners);setCourses(available);
    setCourse(current=>current||available[0]?.course_id||'');
  }
  useEffect(()=>{void load().catch(()=>{});},[]);
  async function run(fn:()=>Promise<void>){
    if(busy)return;
    setBusy(true);setStatus('');
    try{await fn();}catch{setStatus('操作失败，请检查网络和家长凭证。');}finally{setBusy(false);}
  }
  return <main><header><span>STUDY FOR BABY</span><a href="?">儿童课堂</a></header>
    <section className="card"><h1>家长管理端</h1>
    {status&&<p role="status">{status}</p>}
    {learners===null?<form onSubmit={e=>{e.preventDefault();void run(async()=>{
      await familyRequest('family/login','POST',{key:key.trim()});setKey('');await load();
    });}}><label>家长凭证<input type="password" value={key} onChange={e=>setKey(e.target.value)} required/></label>
      <button disabled={busy}>家长登录</button></form>:<>
      <button disabled={busy} onClick={()=>void run(async()=>{await familyRequest('family/login','DELETE');setLearners(null);setProgress(null);})}>退出家长端</button>
      <form onSubmit={e=>{e.preventDefault();void run(async()=>{await familyRequest('family/learners','POST',{label:name,consent});setName('');setConsent(false);await load();});}}>
        <label>儿童昵称（无需真实姓名）<input required maxLength={50} value={name} onChange={e=>setName(e.target.value)}/></label>
        <label><input type="checkbox" required checked={consent} onChange={e=>setConsent(e.target.checked)}/>我同意为这个档案保留课堂事件和复习记录。</label>
        <button disabled={busy}>添加学习档案</button>
      </form>
      <label>选择课程<select value={course} onChange={e=>setCourse(e.target.value)}>{courses.map(c=><option key={c.course_id} value={c.course_id}>{c.title}</option>)}</select></label>
      {learners.map(l=><section key={l.id}><h2>{l.label}</h2>
        <p>云端语音和视觉补充需要单独授权，默认不开启。不影响本地课堂。</p>
        <label><input type="checkbox" checked={l.media_consent} disabled={busy} onChange={e=>{
          const consent=e.target.checked;
          if(consent&&!confirm('允许这个档案在课堂中明确启用云端语音或视觉补充时发送必要音频或画面？'))return;
          void run(async()=>{await familyRequest('family/learners/'+l.id+'/media-consent','PUT',{consent});await load();});
        }}/>允许云端媒体处理</label>
        <button disabled={busy||!course} onClick={()=>void run(async()=>{
          const room=await familyRequest<{session_id:string}>('family/learners/'+l.id+'/classrooms','POST',{course_id:course});
          sessionStorage.setItem('study-for-baby-s04',room.session_id);location.assign('?');
        })}>开始关联课堂</button>
        <button disabled={busy} onClick={()=>void run(async()=>{setProgress({id:l.id,data:await familyRequest<Progress>('family/learners/'+l.id+'/progress')});})}>查看学习记录</button>
        <button disabled={busy} onClick={()=>{if(!confirm('永久删除该档案和关联课堂、答题及复习记录？'))return;
          void run(async()=>{await familyRequest('family/learners/'+l.id,'DELETE',{confirm:true});setProgress(null);await load();});
        }}>删除档案</button>
        {progress?.id===l.id&&<div><h3>学习证据</h3><p>未验证不等于答错；单次表现不代表掌握。</p>
          {progress.data.evidence.map(e=><p key={JSON.stringify(e)}>{e.course_id} V{e.version} · {e.review_days ? '第 '+e.review_days+' 天复习' : '常规课堂'} · {e.stage} · {e.result}：{e.count} 次</p>)}
          <h3>跨课程能力记录</h3>
          {progress.data.competencies.length===0&&<p>当前没有绑定能力点的答题证据。</p>}
          {progress.data.competencies.map(x=><section key={x.competency_id+':'+x.review_days}>
            <p><strong>{x.term}</strong> · {x.review_days ? '第 '+x.review_days+' 天复习' : '常规课堂'}
              · 课程 {x.courses.join('、')} · 答对 {x.correct}/{x.valid}，答错 {x.incorrect}，未验证 {x.unverified}，观察 {x.observation}。
              最近记录：{new Date(x.latest).toLocaleString()}</p>
            {x.advisory&&<small>下一步建议：{{
              practice:'换一组同类例子练习，再单独观察。',
              check_observation:'先检查设备或交互是否可用，再观察。',
              vary_examples:'试不同场景复测；不能据此认定已经掌握。',
            }[x.advisory]}</small>}
          </section>)}
          <h3>复习任务</h3>{progress.data.reviews.map(r=><p key={r.id}>
            {r.course_id} V{r.version} · 第 {r.delay_days} 天 · {r.status==='completed'?'已完成':r.status==='started'?'已开始':r.due?'现在可复习':new Date(r.due_at).toLocaleString()}
            {r.due&&r.status==='pending'&&<button disabled={busy} onClick={()=>void run(async()=>{
              const room=await familyRequest<{session_id:string}>('family/learners/'+l.id+'/reviews/'+r.id,'POST');
              sessionStorage.setItem('study-for-baby-s04',room.session_id);location.assign('?');
            })}>开始复习</button>}
          </p>)}
        </div>}
      </section>)}
    </>}
    </section></main>;
}
