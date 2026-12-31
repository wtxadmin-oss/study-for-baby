import './family-layout.css';
import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import type {Classroom} from './api';
import {beginFamilyGreeting,cancelFamilyGreeting} from './teacher-audio';
import {FamilyMedia,TextbookShelf} from './family-library';

const familyTabs={textbooks:'我的教材',media:'我的素材',learning:'学习记录'} as const;
type FamilyTab=keyof typeof familyTabs;

type Learner={id:string;label:string;media_consent:boolean;local_speech_consent?:boolean;private_speech_consent?:boolean;choice_speech_consent?:boolean;private_choice_speech_consent?:boolean};
type Catalog={course_id:string;title:string;version:number};
type UnitReviewComparison={stage:string;original_correct:boolean;previous_correct:boolean;current_correct:boolean;
  previous_is_original:boolean;previous_at:string;answered_at:string;elapsed_seconds:number;spaced:boolean};
type UnitProgress={series:string;edition:string;level:string;unit_number:string;unit_title:string;coverage:string;review_days:number|null;
  review_comparisons?:UnitReviewComparison[];
  media?:{total:number;viewed:number;unverified:number};
  objects?:{total:number;observed:number;unverified:number};
  pupil_activities?:{total:number;attempted:number;unverified:number;audio_played?:number};
  reading:{total:number;viewed:number;audio_played:number;audio_skipped:number};
  understanding:{total:number;correct:number;incorrect:number;unverified:number};
  workbook:{total:number;attempted:number;unverified:number;audio_played:number}};
type RecentRoom={unit_progress?:UnitProgress;started_at?:string;session_id:string;course_id:string;title:string;version:number;phase:string;result?:string|null;workbook_attempted?:number;workbook_unverified?:number;workbook_audio_played?:number;pupil_audio_played?:number;pupil_audio_unverified?:number;resumable:boolean;is_review?:boolean;scored_completion?:boolean};
type Competency={competency_id:string;term:string;review_days:number|null;latest:string;courses:string[];
  correct:number;incorrect:number;unverified:number;observation:number;valid:number;advisory:"practice"|"check_observation"|"vary_examples"|null};
type Review={id:string;course_id:string;version:number;delay_days:number;due_at:string;started_at?:string|null;completed_at?:string|null;ended_at?:string|null;terminal_result?:string|null;workbook_attempted?:number;workbook_unverified?:number;workbook_audio_played?:number;pupil_audio_played?:number;pupil_audio_unverified?:number;due:boolean;status:"pending"|"started"|"completed"|"ended_unverified"};
type ReviewPage={reviews:Review[];next:string|null};
type NextReview={review_id:string;title:string;course_id:string;version:number;delay_days:number;due_at:string;
  action:"start"|"resume"|"wait";reason:"unfinished"|"recent_missed"|"scheduled_due"|"long_overdue"|"not_due"|"varied_recent";focus_count:number;competency_terms?:string[]};
type ReviewInterval={competency_id:string;term:string;spaced_correct:number;spaced_incorrect:number;
  short_correct:number;short_incorrect:number;spaced_sessions:number;review_sessions:number;
  latest_seconds:number;latest_correct:boolean;latest_at:string};
type PracticeRecovery={learnerId:string;course_id:string;version:number;knownRoomIds:string[]};
type AlternatePractice={course_id:string;version:number;title:string;competency_id:string;term:string};
type TodayAction=
  | {kind:"review";review:NextReview}
  | {kind:"resume_classroom";room:Pick<RecentRoom,"session_id"|"course_id"|"title"|"version">}
  | {kind:"choose_course";planned_review:NextReview|null};
type Progress={next_action:TodayAction;alternate_practice?:AlternatePractice[];competencies:Competency[];actual_review_intervals?:ReviewInterval[];evidence:{course_id:string;version:number;stage:string;result:string;count:number;review_days:number|null}[];
  reviews:Review[];reviews_next:string|null;completed_reviews:Review[];completed_reviews_next:string|null;next_review?:NextReview|null;review_plan?:NextReview[]};

function TodayCard({action,disabled,onOpen}:{action:TodayAction;disabled:boolean;onOpen:(action:TodayAction)=>void}){
  const review=action.kind==='review'?action.review:null;
  const title=action.kind==='resume_classroom'?action.room:review;
  const reason=action.kind==='resume_classroom'?'上次课堂还没结束，继续原来的版本和进度。':
    action.kind==='choose_course'?(action.planned_review?
      '下次计划复习 '+action.planned_review.title+' · '+new Date(action.planned_review.due_at).toLocaleString()+'，现在可以选择其他课程。':
      '选一本教材，和 Momo 开始新的学习。'):
    action.review.reason==='unfinished'?'先继续未完成的复习。':
    action.review.reason==='recent_missed'?'根据最近可计分回答，优先复习仍有答错记录的活动。':
    action.review.reason==='long_overdue'?'这次复习逾期较久，优先补做。':
    action.review.reason==='varied_recent'?'最近 24 小时已完成另一课程的复习，先换一个到期课程。':
    '按计划进行下一次复习。';
  const button=action.kind==='resume_classroom'?'继续上次课堂':
    action.kind==='choose_course'?'选择教材或新课程':action.review.action==='resume'?'继续推荐复习':'开始推荐复习';
  return <section className="sfb-today" aria-label="Momo 推荐的下一步">
    <small>今日建议 · 一次只做一件事</small>
    <h3>{title?'下一步：'+title.title+' · V'+title.version:'选择下一节课'}</h3>
    <p>{reason}</p>
    {!!review?.competency_terms?.length&&<p>关联能力点：{review.competency_terms.join('、')}</p>}
    <button disabled={disabled} onClick={()=>onOpen(action)}>{button}</button>
  </section>;
}

function UnitProgressCard({unit}:{unit:UnitProgress}) {
  const {reading,understanding,workbook}=unit;
  const pendingChecks=understanding.total-understanding.correct-understanding.incorrect-understanding.unverified;
  const pendingWorkbook=workbook.total-workbook.attempted-workbook.unverified;
  return <section className="sfb-unit-progress" aria-label="原书单元学习证据">
    <div className="sfb-unit-heading">
      <div><small>{unit.series} · {unit.edition} · Level {unit.level}</small>
        <h3>Unit {unit.unit_number} · {unit.unit_title}</h3></div>
      <span>{unit.review_days===null?'常规课堂':`计划第 ${unit.review_days} 天复习`}</span>
    </div>
    <p>{unit.coverage==='guardian_reviewed_full'?'家长已核对教材单元范围':'部分原书范围'} · 本次课堂选定活动，不代表全部原书习题</p>
    <div className="sfb-unit-metrics">
      <div><small>原页共读</small><strong>{reading.viewed} / {reading.total} 页</strong><progress max={Math.max(1,reading.total)} value={reading.viewed} aria-label="原页浏览"/></div>
      <div><small>独立理解题</small><strong>{understanding.correct} / {understanding.total} 题答对</strong>
        <p>答错 {understanding.incorrect} · 未验证 {understanding.unverified} · 未答 {pendingChecks}</p></div>
      {unit.pupil_activities&&<div><small>学生用书课堂原题</small><strong>{unit.pupil_activities.attempted} / {unit.pupil_activities.total} 道尝试（未评分）</strong><p>未验证 {unit.pupil_activities.unverified} · 未尝试 {unit.pupil_activities.total-unit.pupil_activities.attempted-unit.pupil_activities.unverified}</p>{unit.pupil_activities.audio_played!==undefined&&<p>课堂原题原音播放结束 {unit.pupil_activities.audio_played} 道（观察记录）</p>}</div>}
      <div><small>原练习册</small><strong>{workbook.attempted} / {workbook.total} 道尝试（未评分）</strong>
        <p>未验证 {workbook.unverified} · 未尝试 {pendingWorkbook}</p></div>
    </div>
    {unit.objects&&<p>原页实物互动：{unit.objects.observed} / {unit.objects.total} 项镜头匹配，{unit.objects.unverified} 项未验证（观察，不代表实物或掌握，不计分）。</p>}
    {unit.media&&<p>家庭补充素材：{unit.media.viewed} / {unit.media.total} 项已查看或播放，{unit.media.unverified} 项未验证（不计分）。</p>}
    {(reading.audio_played>0||reading.audio_skipped>0||workbook.audio_played>0)&&<p>原音观察：学生用书播放结束 {reading.audio_played} 页、仅跳过 {reading.audio_skipped} 页；练习册播放结束 {workbook.audio_played} 道。</p>}
    {unit.review_days!==null&&<section className="sfb-unit-interval" aria-label="原书理解题实际复习间隔">
      <h4>同一道原书理解题 · 实际答题间隔</h4>
      {!unit.review_comparisons?.length?<p>本次尚无可比较的已结束复习答题证据。</p>:
        unit.review_comparisons.map(item=><div key={item.stage}>
          <strong>{item.spaced?'相隔满 24 小时':'相隔不足 24 小时'}</strong>
          <p>实际间隔 {Math.floor(item.elapsed_seconds/86400)} 天 {Math.floor(item.elapsed_seconds/3600)%24} 小时 {Math.floor(item.elapsed_seconds/60)%60} 分钟</p>
          <p>{item.previous_is_original?'原课堂':'上一次同题'}{item.previous_correct?'答对':'答错'} · 本次{item.current_correct?'答对':'答错'}</p>
          <small>同一原课堂、同一发布版本、同一道理解题；不是新情境迁移或掌握评估。</small>
        </div>)}
    </section>}
    <small>仅本次固定发布版本的已记录事实。浏览、播放和纸面尝试不代表听懂或掌握。</small>
  </section>;
}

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

export function Family({onClassroom,initialNotice=""}:{onClassroom:(room:Classroom)=>void;initialNotice?:string}) {
  const [key,setKey]=useState('');
  const [learners,setLearners]=useState<Learner[]|null>(null);
  const [privateSpeechAvailable,setPrivateSpeechAvailable]=useState(false);
  const [selected,setSelected]=useState('');
  const [name,setName]=useState('');
  const [consent,setConsent]=useState(false);
  const [courses,setCourses]=useState<Catalog[]>([]);
  const [course,setCourse]=useState('');
  const [progress,setProgress]=useState<{id:string;refresh:number;data:Progress}|null>(null);
  const [progressLoading,setProgressLoading]=useState(false);
  const [progressVersion,setProgressVersion]=useState(0);
  const [status,setStatus]=useState(initialNotice);
  const [busy,setBusy]=useState(false);
  const [adding,setAdding]=useState(false);
  const [activeTab,setActiveTab]=useState<FamilyTab>(()=>new URLSearchParams(location.search).get('tab')==='learning'?'learning':'textbooks');
  const [recent,setRecent]=useState<{id:string;refresh:number;rooms:RecentRoom[]}|null>(null);
  const [practiceRecovery,setPracticeRecovery]=useState<PracticeRecovery|null>(null);
  const recoveredMatches=practiceRecovery?.learnerId===selected&&recent?.id===selected&&recent.refresh===progressVersion
    ?recent.rooms.filter(r=>r.resumable&&!r.is_review&&r.phase!=='done'&&r.course_id===practiceRecovery.course_id&&
      r.version===practiceRecovery.version&&!practiceRecovery.knownRoomIds.includes(r.session_id)):[];
  const recoveredRoom=recoveredMatches.length===1?recoveredMatches[0]:null;
  const learner=learners?.find(x=>x.id===selected);
  const data=progress?.id===selected&&progress.refresh===progressVersion?progress.data:undefined;
  const loadGeneration=useRef(0);
  async function load(){
    const generation=++loadGeneration.current;
    const rows=await familyRequest<{learners:Learner[];private_speech_available?:boolean}>('family/learners');
    const available=await familyRequest<Catalog[]>('family/courses');
    // Older publication refreshes must not replace a newly created learner.
    if(generation!==loadGeneration.current)return;
    setLearners(rows.learners);setPrivateSpeechAvailable(rows.private_speech_available===true);setCourses(available);
    setSelected(current=>rows.learners.some(x=>x.id===current)?current:rows.learners[0]?.id||'');
    setCourse(current=>available.some(x=>x.course_id===current)?current:available[0]?.course_id||'');
  }
  useEffect(()=>{void load().catch(()=>{});},[]);
  useEffect(()=>{
    if(!selected)return;
    let live=true;
    void familyRequest<{rooms:RecentRoom[]}>('family/learners/'+selected+'/classrooms').then(r=>{
      if(live)setRecent({id:selected,refresh:progressVersion,rooms:r.rooms});
    }).catch(()=>{if(live)setRecent(null);});
    return()=>{live=false;};
  },[selected,activeTab,progressVersion]);
  useEffect(()=>{
    if(!selected||activeTab!=='learning')return;
    let live=true;
    setProgressLoading(true);
    void familyRequest<Progress>('family/learners/'+selected+'/progress').then(result=>{
      if(live)setProgress({id:selected,refresh:progressVersion,data:result});
    }).catch(()=>{if(live){setProgress(null);setStatus('无法加载学习记录，请重试。');}})
      .finally(()=>{if(live)setProgressLoading(false);});
    return()=>{live=false;};
  },[selected,activeTab,progressVersion]);
  async function run(fn:()=>Promise<void>){
    if(busy)return;
    setBusy(true);setStatus('');
    try{await fn();}catch{setStatus('没有完成这次操作。请检查网络或重新登录。');}finally{setBusy(false);}
  }
  const opening=useRef<object|null>(null);
  const [roomOpening,setRoomOpening]=useState(false);
  const selectedRef=useRef(selected);selectedRef.current=selected;
  useEffect(()=>()=>{if(opening.current){opening.current=null;cancelFamilyGreeting();}},[]);
  async function open(path:string,body?:unknown){
    if(opening.current)return;
    const token={};opening.current=token;setRoomOpening(true);
    const owner=selectedRef.current;
    // Start the reusable audio element before the first await, while the actual
    // parent gesture is still active. Navigation stays in the same document.
    beginFamilyGreeting();
    const hide=()=>{if(document.hidden)cancelFamilyGreeting();};
    document.addEventListener('visibilitychange',hide);
    const leave=()=>{if(opening.current===token){opening.current=null;cancelFamilyGreeting();}};
    window.addEventListener('pagehide',leave);
    try {
      const room=await familyRequest<Classroom>(path,'POST',body);
      if(opening.current!==token)return;
      if(selectedRef.current!==owner)throw new Error('Learner changed');
      opening.current=null;
      onClassroom(room);
    } catch(error){if(opening.current===token){opening.current=null;cancelFamilyGreeting();throw error;}}
    finally{setRoomOpening(false);document.removeEventListener('visibilitychange',hide);window.removeEventListener('pagehide',leave);}
  }
  const path=learner?'family/learners/'+learner.id:'';
  async function moreReviews(completed:boolean,cursor:string){
    const page=await familyRequest<ReviewPage>(path+'/reviews?completed='+completed+'&after='+encodeURIComponent(cursor));
    const listKey=completed?'completed_reviews':'reviews';
    const nextKey=completed?'completed_reviews_next':'reviews_next';
    setProgress(current=>{
      if(current?.id!==selected||current.refresh!==progressVersion||current.data[nextKey]!==cursor)return current;
      const existing=new Set(current.data[listKey].map(r=>r.id));
      return {...current,data:{...current.data,[listKey]:[...current.data[listKey],...page.reviews.filter(r=>!existing.has(r.id))],[nextKey]:page.next}};
    });
  }
  async function openAlternate(r:AlternatePractice){
    const learnerId=selected;
    const knownRoomIds=recent?.id===learnerId?recent.rooms.map(room=>room.session_id):[];
    setPracticeRecovery(null);
    try{await open(path+'/alternate-practice',{course_id:r.course_id,version:r.version,competency_id:r.competency_id});}
    catch{
      // A transport failure does not prove the POST rolled back. Refresh
      // both reads; the guardian can explicitly resume a unique candidate.
      // Never automatically replay the state-changing start request.
      setPracticeRecovery({learnerId,course_id:r.course_id,version:r.version,knownRoomIds});
      setRecent(null);
      setProgress(null);
      setProgressVersion(v=>v+1);
      setStatus('暂时无法确认课堂是否已开始。请根据刷新后的记录继续已有课堂，或在仍有推荐时再开始。');
    }
  }
  async function openRecommended(r:NextReview){
    if(r.action==='wait')return;
    try{await open(path+'/reviews/'+r.review_id+(r.action==='resume'?'/resume':''));}
    catch(error){setProgressVersion(v=>v+1);throw error;}
  }
  async function openToday(action:TodayAction){
    if(action.kind==='choose_course'){setActiveTab('textbooks');return;}
    try{
      if(action.kind==='review')await openRecommended(action.review);
      else await open(path+'/classrooms/'+action.room.session_id+'/resume?unfinished=true');
    }catch{
      setProgressVersion(v=>v+1);
      setStatus('这项学习可能已在其他设备完成或失效。已重新查询，请选择更新后的下一步。');
    }
  }
  const reviewRows=(rows:Review[])=><ul className="sfb-review-list">{rows.map(r=><li key={r.id}><div>
    <strong>{r.course_id} · V{r.version}</strong>
    <div>计划第 {r.delay_days} 天复习 · {r.status==='completed'?'已完成':r.status==='ended_unverified'?'已结束 · 未验证':r.status==='started'?'已开始':r.due?'现在可复习':'待复习'}</div>
    <small>计划时间 {new Date(r.due_at).toLocaleString()}</small>
    {r.status==='completed'&&<div><small>{r.completed_at?'实际完成 '+new Date(r.completed_at).toLocaleString():'实际完成时间未记录'}</small></div>}
    {r.status==='ended_unverified'&&<div><small>{r.ended_at?'实际结束 '+new Date(r.ended_at).toLocaleString():'实际结束时间未记录'} · 不计为已完成复习</small></div>}
    {!!((r.workbook_attempted??0)+(r.workbook_unverified??0))&&<p>原练习册：{r.workbook_attempted??0} 道已尝试（未评分），{r.workbook_unverified??0} 道未验证。已有阅读理解证据仍保留。</p>}
    {(!!r.pupil_audio_played||!!r.pupil_audio_unverified)&&<p>学生用书原音：播放结束 {r.pupil_audio_played||0} 次，跳过 {r.pupil_audio_unverified||0} 次（非听懂或掌握证据）。</p>}
    {!!r.workbook_audio_played&&<p>原音播放结束：{r.workbook_audio_played} 道（观察记录，不代表听懂）。</p>}
    {r.status==='started'&&r.started_at&&<div><small>实际开始 {new Date(r.started_at).toLocaleString()}</small></div>}
    </div>
    {r.status==='started'&&<button className="secondary" disabled={busy} onClick={()=>void run(()=>open(path+'/reviews/'+r.id+'/resume'))}>继续复习</button>}
    {r.due&&r.status==='pending'&&<button className="secondary" disabled={busy} onClick={()=>void run(()=>open(path+'/reviews/'+r.id))}>开始复习</button>}
  </li>)}</ul>;
  return <main className="sfb-family">
    <header className="sfb-family-head"><div><span>STUDY FOR BABY</span><h1>家长管理端</h1><p>查看学习记录，安排下一次练习。</p></div>
      <nav><a href="?">儿童课堂</a>{learners!==null&&<button className="secondary" disabled={busy||roomOpening} onClick={()=>void run(async()=>{
        ++loadGeneration.current;await familyRequest('family/login','DELETE');++loadGeneration.current;setLearners(null);setSelected('');setProgress(null);setPracticeRecovery(null);setAdding(false);setActiveTab('textbooks');
      })}>退出家长端</button>}</nav></header>
    {status&&<p className="sfb-alert" role="status">{status}</p>}
    {learners===null?<section className="sfb-panel sfb-login"><h2>登录家长端</h2><p>使用教研工作台签发的专用家长凭证。它与教研密钥不同。</p>
      <form onSubmit={e=>{e.preventDefault();void run(async()=>{await familyRequest('family/login','POST',{key:key.trim()});setKey('');await load();});}}>
        <label>家长凭证<input type="password" value={key} onChange={e=>setKey(e.target.value)} required autoComplete="current-password"/></label>
        <button disabled={busy}>{busy?'正在连接…':'家长登录'}</button>
      </form></section>:<>
      <div className="sfb-library-tabs" role="group" aria-label="家长工作区">
        {(Object.keys(familyTabs) as FamilyTab[]).map(tab=><button type="button" className="secondary" key={tab}
          aria-pressed={tab===activeTab} disabled={roomOpening} onClick={()=>{if(tab==='learning'&&tab!==activeTab)setProgressVersion(v=>v+1);setActiveTab(tab);}}>{familyTabs[tab]}</button>)}
      </div>
      <div hidden={activeTab!=='textbooks'}><TextbookShelf learners={learners} learnerId={selected}
        onLearner={id=>{if(!opening.current)setSelected(id);}} onCreateLearner={()=>{setActiveTab('learning');setAdding(true);}}
        onStart={async id=>{await open('family/learners/'+selected+'/classrooms',{course_id:id});}}
        onStartUnit={async(manifest_id,course_id,version)=>{await open('family/learners/'+selected+'/unit-classrooms',{manifest_id,course_id,version});}}
        onResumeUnit={async(manifest_id,course_id,version,sid)=>{await open('family/learners/'+selected+'/unit-classrooms/'+sid+'/resume',{manifest_id,course_id,version});}}
        onPublished={load}/></div>
      <div hidden={activeTab!=='media'}>{activeTab==='media'&&<FamilyMedia/>}</div>
      <div hidden={activeTab!=='learning'}><div className="sfb-family-grid">
      <aside className="sfb-panel"><h2>学习档案</h2>
        {learners.length===0&&<p>还没有档案。用昵称创建即可。</p>}
        <div className="sfb-profile-list">{learners.map(l=><button key={l.id} type="button" className="secondary" aria-pressed={l.id===selected} disabled={busy||roomOpening}
          onClick={()=>{if(l.id===selected){setProgressVersion(v=>v+1);setStatus('');return;}setSelected(l.id);setProgress(null);setPracticeRecovery(null);setStatus('');}}>{l.label}</button>)}</div>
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
          <section className="sfb-panel sfb-today-panel"><div className="sfb-section-head"><div><span className="sfb-kicker">当前学习档案 · {learner.label}</span><h2>今天学什么</h2><p>先做一件事，Momo 会根据学习记录安排下一步。</p></div>
            <button className="secondary" disabled={busy||progressLoading} onClick={()=>{setStatus('');setProgressVersion(v=>v+1);}}>查看学习记录</button></div>
            {!data?<p role="status">{progressLoading?'正在加载学习记录…':'点击查看学习记录重试。'}</p>:<>
              <TodayCard action={data.next_action} disabled={busy||progressLoading||roomOpening}
                onOpen={action=>void run(()=>openToday(action))}/>
              <h3 className="sfb-learning-detail">学习记录与复习计划</h3>
              <p>未验证不等于答错；单次表现不能判定掌握。</p>
              {!!data.review_plan&&data.review_plan.length>1&&<section className="sfb-review-plan" aria-label="本次复习路线">
                <h3>本次复习路线</h3>
                <p>最多推荐 3 个不同的到期复习课程。完成当前学习后，再按这里的顺序复习；返回后按最新证据重新排列。</p>
                <ol>{data.review_plan.map((r,index)=><li key={r.review_id}>
                  <div><strong>{r.title} · V{r.version}</strong>
                    <small>计划第 {r.delay_days} 天 · {r.reason==='long_overdue'?'逾期较久':r.focus_count?'最近有 '+r.focus_count+' 道需复习的活动':'到期复习'}</small>
                    {!!r.competency_terms?.length&&<small>能力点：{r.competency_terms.join('、')}</small>}
                  </div><span>{index===0?'先做':'随后'}</span>
                </li>)}</ol>
              </section>}
              {recoveredRoom&&<section className="sfb-result" aria-label="拓展练习恢复">
                <strong>找到可以继续的同版本课堂：{recoveredRoom.title} · V{recoveredRoom.version}</strong>
                <p>无需重新创建课堂。继续之前的进度。</p>
                <button className="secondary" disabled={busy||progressLoading} onClick={()=>void run(()=>open(path+'/classrooms/'+recoveredRoom.session_id+'/resume'))}>继续刚才的拓展练习</button>
              </section>}
              {!!data.alternate_practice?.length&&<section aria-label="同能力点拓展练习">
                <h3>同能力点拓展练习</h3>
                <p>根据已完成的答题记录，挑选教师已发布、使用其他答案图片的课程。正常跟着 Momo 学习，不替代到期复习，也不是独立掌握测验。</p>
                {data.alternate_practice.map(r=><article key={r.course_id} className="sfb-result">
                  <strong>{r.title} · V{r.version}</strong><p>练习能力点：{r.term}</p>
                  <button className="secondary" disabled={busy||progressLoading} onClick={()=>void run(()=>openAlternate(r))}>开始拓展练习</button>
                </article>)}
              </section>}
              <h3>复习任务</h3><p>计划天数不是实际间隔。可以在同一天补做多次复习，但不代表在不同日期独立记住。</p>{!data.reviews.length&&<p>{data.completed_reviews.length?'当前没有待复习任务。':'完成课程且有可计分的回答后，会生成计划第 1 天和第 7 天的复习任务。未验证不计为完成。'}</p>}
              {reviewRows(data.reviews)}
              {data.reviews_next&&<button className="secondary" disabled={busy||progressLoading} onClick={()=>void run(()=>moreReviews(false,data.reviews_next!))}>加载更多未完成复习</button>}
              {!!data.completed_reviews.length&&<details key={learner.id}><summary>已结束复习记录</summary>
                {reviewRows(data.completed_reviews)}
                {data.completed_reviews_next&&<button className="secondary" disabled={busy||progressLoading} onClick={()=>void run(()=>moreReviews(true,data.completed_reviews_next!))}>加载更多历史记录</button>}
              </details>}
            </>}
          </section>
          <section className="sfb-panel"><span className="sfb-kicker">当前学习档案</span><h2>{learner.label}</h2>
            <div className="sfb-actions"><label>选择课程<select value={course} onChange={e=>setCourse(e.target.value)}>
              {!courses.length&&<option value="">暂无可用课程</option>}
              {courses.map(c=><option key={c.course_id} value={c.course_id}>{c.title} · V{c.version}</option>)}
            </select></label><button className="secondary" disabled={busy||!course} onClick={()=>void run(()=>open(path+'/classrooms',{course_id:course}))}>开始关联课堂</button></div>
          </section>
          <section className="sfb-panel"><h2>最近课堂</h2><p>最近 20 次，每次课堂独立记录，复习与不同版本不合并。</p>
            {recent?.id!==selected||recent.refresh!==progressVersion?<p>最近课堂尚未加载。可点击“查看学习记录”重新加载。</p>:recent.rooms.length?recent.rooms.map(r=><article className="sfb-result" key={r.session_id}>
              <strong>{r.title} · V{r.version}{r.is_review?' · 复习':''}</strong><p>{r.phase==='done'?((r.workbook_unverified??0)>0?'已结束 · 原练习册含未验证':(r.workbook_attempted??0)>0?'已结束 · 原练习册尝试未评分':r.scored_completion?'已完成':r.result==='physical_correct'?'已结束 · 镜头观察（未计分）':'已结束 · 未验证'):r.resumable?'可以继续':'已过期'}</p>
              {r.started_at&&<small>{new Date(r.started_at).toLocaleString()}</small>}
              {r.unit_progress&&<UnitProgressCard unit={r.unit_progress}/>}
              {!r.unit_progress&&!!((r.workbook_attempted??0)+(r.workbook_unverified??0))&&<p>原练习册：{r.workbook_attempted??0} 道已尝试（未评分），{r.workbook_unverified??0} 道未验证。</p>}
              {!r.unit_progress&&(!!r.pupil_audio_played||!!r.pupil_audio_unverified)&&<p>学生用书原音：播放结束 {r.pupil_audio_played||0} 次，跳过 {r.pupil_audio_unverified||0} 次（非听懂或掌握证据）。</p>}
    {!r.unit_progress&&!!r.workbook_audio_played&&<p>原音播放结束：{r.workbook_audio_played} 道（观察记录，不代表听懂）。</p>}
              {r.resumable&&<button className="secondary" disabled={busy} onClick={()=>void run(()=>open(path+'/classrooms/'+r.session_id+'/resume'))}>{r.phase==='done'?'查看课堂':'继续学习'}</button>}
            </article>):<p>还没有课堂记录。</p>}
          </section>
          {data&&<section className="sfb-panel">
              <section aria-label="实际间隔复习证据">
                <h3>实际间隔复习证据</h3>
                <p>只比较同一原课堂、同版本、同一道已绑定能力点的计分选择题。以实际答题间隔满 24 小时为界，不以计划第 1/7 天判断；不是掌握或变式迁移评估。</p>
                {!data.actual_review_intervals?.length&&<p>暂无可比较的同题复习答题证据。</p>}
                {data.actual_review_intervals?.map(x=><article className="sfb-result" key={x.competency_id}>
                  <strong>{x.term}</strong>
                  <p>满 24 小时：答对 {x.spaced_correct} 题次 · 答错 {x.spaced_incorrect} 题次（{x.spaced_sessions} 次课堂）</p>
                  <p>不足 24 小时：答对 {x.short_correct} 题次 · 答错 {x.short_incorrect} 题次</p>
                  <p>最近同题答题相隔 {Math.floor(x.latest_seconds/86400)} 天 {Math.floor(x.latest_seconds/3600)%24} 小时 {Math.floor(x.latest_seconds/60)%60} 分钟 · {x.latest_correct?'答对':'答错'}</p>
                  <small>共 {x.review_sessions} 次有可比较答题的复习课堂；{x.spaced_incorrect>0?'较长间隔仍有错题，建议继续练习。':x.spaced_correct>0?'已有间隔答对记录，仍需不同例子检验。':'目前仅有不足 24 小时的重复答题记录。'}</small>
                </article>)}
              </section>
              <h3>跨课程能力记录</h3><p>镜头识别、跟读与原音播放属于观察记录，不记为答对或证明已掌握。</p>{!data.competencies.length&&<p>当前没有绑定能力点的证据。</p>}
              {data.competencies.map(x=><article className="sfb-result" key={x.competency_id+':'+x.review_days}><strong>{x.term}</strong>
                <p>{x.review_days?'计划第 '+x.review_days+' 天复习':'常规课堂'} · {x.courses.join('、')} · 最近记录 {new Date(x.latest).toLocaleString()}</p>
                <p>答对 {x.correct}/{x.valid} · 答错 {x.incorrect} · 未验证 {x.unverified} · 观察 {x.observation}</p>
                {x.advisory&&<small>下一步建议：{{
                  practice:'换一组同类例子练习，再单独观察。',
                  check_observation:'先检查设备或交互是否可用，再观察。',
                  vary_examples:'试不同场景复测；不能据此认定已经掌握。',
                }[x.advisory]}</small>}
              </article>)}
              {!!data.evidence.length&&<details><summary>查看活动证据明细</summary>{data.evidence.map(e=><p key={JSON.stringify(e)}>{e.course_id} V{e.version} · {e.review_days?'计划第 '+e.review_days+' 天复习':'常规课堂'} · {e.stage} · {e.result==="physical_correct"?"镜头识别到目标（观察，不证明是实物或已掌握）":e.result==="workbook_audio_completed"?"练习册原音播放结束（未验证听懂）":e.result==="pupil_activity_audio_completed"?"课堂原题原音播放结束（未验证听懂）":e.result==="pupil_audio_completed"?"学生用书原音播放结束（未验证听懂）":e.result==="pupil_audio_unavailable"?"学生用书原音跳过（未验证）":e.result}：{e.count} 次</p>)}</details>}
          </section>}
          <details className="sfb-panel" key={learner.id}><summary>档案设置与隐私</summary>
            <p>录音分别授权；不影响不录音的课堂。离线录音需先在个人电脑安装并启用本机语音模型，不发送给外部语音服务。</p>
            <label className="sfb-check"><input type="checkbox" checked={learner.local_speech_consent===true} disabled={busy} onChange={e=>{
              const local=e.target.checked;
              if(local&&!confirm('允许这个档案在跟读、原书带读和原练习册互动中明确开始录音时，将最多 5 秒录音交给本机离线语音模型？录音和识别文字不保存为学习记录。'))return;
              void run(async()=>{await familyRequest(path+'/local-speech-consent','PUT',{consent:local});await load();});
            }}/>允许本机离线录音转写</label>
            <label className="sfb-check"><input type="checkbox" checked={learner.choice_speech_consent===true} disabled={busy} onChange={e=>{
              const allowed=e.target.checked;
              if(allowed&&!confirm('允许这个档案在文字选择题中明确开始录音时，最多 5 秒录音交给自己的电脑离线转写？不外发、不保存录音或识别文字，不自动评分；只有孩子确认选项才提交答案。'))return;
              void run(async()=>{await familyRequest(path+'/choice-speech-consent','PUT',{consent:allowed});await load();});
            }}/>允许本机语音选择题确认</label>
            {(privateSpeechAvailable||learner.private_speech_consent===true)&&<>
              <p>私有试点服务器离线转写：与个人电脑本机录音分开授权。录音会经 HTTPS 发给私有试点服务器，不是手机本地识别，不发送给外部语音服务。</p>
              <label className="sfb-check"><input type="checkbox" checked={learner.private_speech_consent===true}
                disabled={busy||(!privateSpeechAvailable&&!learner.private_speech_consent)} onChange={e=>{
                  const allowed=e.target.checked;
                  if(allowed&&!confirm('允许这个档案明确开启单次录音时，最多 5 秒英文录音通过 HTTPS 交给私有试点服务器的离线模型？服务器不保存录音或转写、不发给外部语音服务、不评分。可随时撤回。'))return;
                  void run(async()=>{await familyRequest(path+'/private-speech-consent','PUT',{consent:allowed});await load();});
                }}/>允许私有试点服务器离线转写</label>
              {!privateSpeechAvailable&&<small>试点转写当前未启用；仍可撤回旧授权。</small>}
            </>}
            {(privateSpeechAvailable||learner.private_choice_speech_consent===true)&&<>
              <label className="sfb-check"><input type="checkbox" checked={learner.private_choice_speech_consent===true}
                disabled={busy||(!privateSpeechAvailable&&!learner.private_choice_speech_consent)} onChange={e=>{
                  const allowed=e.target.checked;
                  if(allowed&&!confirm('允许这个档案明确开始文字选择题录音时，将最多 5 秒录音通过 HTTPS 发给私有试点服务器离线转写（不是手机本地识别）？不发送给外部服务、不保存录音或文字、不自动评分；只有确认选项才提交。可随时撤回。'))return;
                  void run(async()=>{await familyRequest(path+'/private-choice-speech-consent','PUT',{consent:allowed});await load();});
                }}/>允许私有试点服务器语音选择题确认</label>
              {!privateSpeechAvailable&&<small>试点转写当前未启用；仍可撤回选择题旧授权。</small>}
            </>}
            <p>云端语音和视觉补充默认关闭，需要另一项授权。</p>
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
