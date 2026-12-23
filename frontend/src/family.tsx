import './family-layout.css';
import {useEffect,useState} from 'react';
import {familyRequest} from './family-api';
import {FamilyMedia,TextbookShelf} from './family-library';

const familyTabs={textbooks:'我的教材',media:'我的素材',learning:'学习记录'} as const;
type FamilyTab=keyof typeof familyTabs;

type Learner={id:string;label:string;media_consent:boolean};
type Catalog={course_id:string;title:string;version:number};
type RecentRoom={session_id:string;course_id:string;title:string;version:number;phase:string;resumable:boolean};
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
  const [selected,setSelected]=useState('');
  const [name,setName]=useState('');
  const [consent,setConsent]=useState(false);
  const [courses,setCourses]=useState<Catalog[]>([]);
  const [course,setCourse]=useState('');
  const [progress,setProgress]=useState<{id:string;data:Progress}|null>(null);
  const [status,setStatus]=useState('');
  const [busy,setBusy]=useState(false);
  const [adding,setAdding]=useState(false);
  const [activeTab,setActiveTab]=useState<FamilyTab>(()=>new URLSearchParams(location.search).get('tab')==='learning'?'learning':'textbooks');
  const [recent,setRecent]=useState<{id:string;rooms:RecentRoom[]}|null>(null);
  const learner=learners?.find(x=>x.id===selected);
  const data=progress?.id===selected?progress?.data:undefined;
  async function load(){
    const rows=await familyRequest<{learners:Learner[]}>('family/learners');
    const available=await familyRequest<Catalog[]>('family/courses');
    setLearners(rows.learners);setCourses(available);
    setSelected(current=>rows.learners.some(x=>x.id===current)?current:rows.learners[0]?.id||'');
    setCourse(current=>available.some(x=>x.course_id===current)?current:available[0]?.course_id||'');
  }
  useEffect(()=>{void load().catch(()=>{});},[]);
  useEffect(()=>{
    if(!selected)return;
    let live=true;
    void familyRequest<{rooms:RecentRoom[]}>('family/learners/'+selected+'/classrooms').then(r=>{
      if(live)setRecent({id:selected,rooms:r.rooms});
    }).catch(()=>{if(live)setRecent(null);});
    return()=>{live=false;};
  },[selected,activeTab]);
  async function run(fn:()=>Promise<void>){
    if(busy)return;
    setBusy(true);setStatus('');
    try{await fn();}catch{setStatus('没有完成这次操作。请检查网络或重新登录。');}finally{setBusy(false);}
  }
  async function open(path:string,body?:unknown){
    const room=await familyRequest<{session_id:string}>(path,'POST',body);
    sessionStorage.setItem('study-for-baby-s04',room.session_id);location.assign('?');
  }
  const path=learner?'family/learners/'+learner.id:'';
  return <main className="sfb-family">
    <header className="sfb-family-head"><div><span>STUDY FOR BABY</span><h1>家长管理端</h1><p>查看学习记录，安排下一次练习。</p></div>
      <nav><a href="?">儿童课堂</a>{learners!==null&&<button className="secondary" disabled={busy} onClick={()=>void run(async()=>{
        await familyRequest('family/login','DELETE');setLearners(null);setSelected('');setProgress(null);setAdding(false);setActiveTab('textbooks');
      })}>退出家长端</button>}</nav></header>
    {status&&<p className="sfb-alert" role="status">{status}</p>}
    {learners===null?<section className="sfb-panel sfb-login"><h2>登录家长端</h2><p>使用教研工作台签发的专用家长凭证。它与教研密钥不同。</p>
      <form onSubmit={e=>{e.preventDefault();void run(async()=>{await familyRequest('family/login','POST',{key:key.trim()});setKey('');await load();});}}>
        <label>家长凭证<input type="password" value={key} onChange={e=>setKey(e.target.value)} required autoComplete="current-password"/></label>
        <button disabled={busy}>{busy?'正在连接…':'家长登录'}</button>
      </form></section>:<>
      <div className="sfb-library-tabs" role="group" aria-label="家长工作区">
        {(Object.keys(familyTabs) as FamilyTab[]).map(tab=><button type="button" className="secondary" key={tab}
          aria-pressed={tab===activeTab} onClick={()=>setActiveTab(tab)}>{familyTabs[tab]}</button>)}
      </div>
      <div hidden={activeTab!=='textbooks'}><TextbookShelf learners={learners} learnerId={selected}
        onLearner={setSelected} onCreateLearner={()=>{setActiveTab('learning');setAdding(true);}}
        onStart={async id=>{await open('family/learners/'+selected+'/classrooms',{course_id:id});}}
        onPublished={load}/></div>
      <div hidden={activeTab!=='media'}>{activeTab==='media'&&<FamilyMedia/>}</div>
      <div hidden={activeTab!=='learning'}><div className="sfb-family-grid">
      <aside className="sfb-panel"><h2>学习档案</h2>
        {learners.length===0&&<p>还没有档案。用昵称创建即可。</p>}
        <div className="sfb-profile-list">{learners.map(l=><button key={l.id} type="button" className="secondary" aria-pressed={l.id===selected} disabled={busy}
          onClick={()=>{setSelected(l.id);setProgress(null);setStatus('');}}>{l.label}</button>)}</div>
        <button className="secondary" disabled={busy} onClick={()=>setAdding(v=>!v)}>{adding?'取消添加':'添加学习档案'}</button>
        {adding&&<form className="sfb-form" onSubmit={e=>{e.preventDefault();void run(async()=>{
          const created=await familyRequest<Learner>('family/learners','POST',{label:name,consent});setName('');setConsent(false);setAdding(false);
          await load();setSelected(created.id);setProgress(null);
        });}}>
          <label>儿童昵称（无需真实姓名）<input maxLength={50} required value={name} onChange={e=>setName(e.target.value)}/></label>
          <label className="sfb-check"><input type="checkbox" required checked={consent} onChange={e=>setConsent(e.target.checked)}/>我同意保留此档案的课堂事件和复习记录。</label>
          <button disabled={busy}>保存新档案</button>
        </form>}
      </aside>
      <div className="sfb-workspace">
        {!learner?<section className="sfb-panel"><h2>开始第一节课</h2><p>先添加或选择学习档案，再把课堂记录归入该档案。</p></section>:<>
          <section className="sfb-panel"><span className="sfb-kicker">当前学习档案</span><h2>{learner.label}</h2>
            <div className="sfb-actions"><label>选择课程<select value={course} onChange={e=>setCourse(e.target.value)}>
              {!courses.length&&<option value="">暂无可用课程</option>}
              {courses.map(c=><option key={c.course_id} value={c.course_id}>{c.title} · V{c.version}</option>)}
            </select></label><button disabled={busy||!course} onClick={()=>void run(()=>open(path+'/classrooms',{course_id:course}))}>开始关联课堂</button></div>
          </section>
          <section className="sfb-panel"><h2>最近课堂</h2>
            {recent?.id===selected&&recent.rooms.length?recent.rooms.map(r=><article className="sfb-result" key={r.session_id}>
              <strong>{r.title} · V{r.version}</strong><p>{r.phase==='done'?'已完成':r.resumable?'可以继续':'已过期'}</p>
              {r.resumable&&<button disabled={busy} onClick={()=>void run(()=>open(path+'/classrooms/'+r.session_id+'/resume'))}>{r.phase==='done'?'查看课堂':'继续学习'}</button>}
            </article>):<p>还没有课堂记录。</p>}
          </section>
          <section className="sfb-panel"><div className="sfb-section-head"><div><h2>学习与复习</h2><p>未验证不等于答错；单次表现不能判定掌握。</p></div>
            <button className="secondary" disabled={busy} onClick={()=>void run(async()=>{setProgress({id:learner.id,data:await familyRequest<Progress>(path+'/progress')});})}>查看学习记录</button></div>
            {!data?<p>打开记录后，即可查看复习任务和能力证据。</p>:<>
              <h3>复习任务</h3>{!data.reviews.length&&<p>完成课程后会生成第 1 和第 7 天复习。</p>}
              <ul className="sfb-review-list">{data.reviews.map(r=><li key={r.id}><div><strong>{r.course_id} · V{r.version}</strong><div>第 {r.delay_days} 天 · {r.status==='completed'?'已完成':r.status==='started'?'已开始':r.due?'现在可复习':new Date(r.due_at).toLocaleString()}</div></div>
                {r.due&&r.status==='pending'&&<button disabled={busy} onClick={()=>void run(()=>open(path+'/reviews/'+r.id))}>开始复习</button>}</li>)}</ul>
              <h3>跨课程能力记录</h3>{!data.competencies.length&&<p>当前没有绑定能力点的证据。</p>}
              {data.competencies.map(x=><article className="sfb-result" key={x.competency_id+':'+x.review_days}><strong>{x.term}</strong>
                <p>{x.review_days?'第 '+x.review_days+' 天复习':'常规课堂'} · {x.courses.join('、')} · 最近记录 {new Date(x.latest).toLocaleString()}</p>
                <p>答对 {x.correct}/{x.valid} · 答错 {x.incorrect} · 未验证 {x.unverified} · 观察 {x.observation}</p>
                {x.advisory&&<small>下一步建议：{{
                  practice:'换一组同类例子练习，再单独观察。',
                  check_observation:'先检查设备或交互是否可用，再观察。',
                  vary_examples:'试不同场景复测；不能据此认定已经掌握。',
                }[x.advisory]}</small>}
              </article>)}
              {!!data.evidence.length&&<details><summary>查看活动证据明细</summary>{data.evidence.map(e=><p key={JSON.stringify(e)}>{e.course_id} V{e.version} · {e.review_days?'第 '+e.review_days+' 天复习':'常规课堂'} · {e.stage} · {e.result}：{e.count} 次</p>)}</details>}
            </>}
          </section>
          <details className="sfb-panel" key={learner.id}><summary>档案设置与隐私</summary>
            <p>云端语音和视觉补充默认关闭，需要单独授权。不影响本地课堂。</p>
            <label className="sfb-check"><input type="checkbox" checked={learner.media_consent} disabled={busy} onChange={e=>{
              const media=e.target.checked;
              if(media&&!confirm('允许这个档案在明确开启云端语音或视觉补充时发送必要音频或画面？'))return;
              void run(async()=>{await familyRequest(path+'/media-consent','PUT',{consent:media});await load();});
            }}/>允许云端媒体处理</label>
            <button className="secondary sfb-danger" disabled={busy} onClick={()=>{
              if(!confirm('永久删除该档案和关联课堂、答题及复习记录？'))return;
              void run(async()=>{await familyRequest(path,'DELETE',{confirm:true});setProgress(null);await load();});
            }}>删除档案</button>
          </details>
        </>}
      </div>
    </div></div></>}
  </main>;
}
