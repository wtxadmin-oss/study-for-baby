import {useEffect,useState} from 'react';
import {familyRequest} from './family-api';

type Book={id:string;title:string;edition:string;level:string;study_topics?:string[]};
type Target='ball'|'car'|'red'|'book'|'pencil';
const targets:Record<Target,string>={ball:'Ball · 球',car:'Car · 汽车',red:'Red · 红色',book:'Book · 书',pencil:'Pencil · 铅笔'};
type Source={title:string;edition:string;level:string;topic:string|null;source_url:string|null;source_kind:string};
type Media={id:string;name:string};
type Job={id:string;status:'queued'|'running'|'succeeded'|'failed';attempt:number;course_id:string|null;
  request:{source:Source;target:Target};result?:{draft:{title:string;workflow:{id:string;kind:string;prompt:string}[]};source:Source;voice_ready:number;voice_total:number}};
export type FamilyCourseProps={learners:{id:string;label:string}[];learnerId:string;onLearner:(id:string)=>void;
  onCreateLearner:()=>void;onStart:(courseId:string)=>Promise<void>;onPublished:()=>Promise<void>};

const root='family/authoring-jobs';
export function FamilyCourseAuthoring({books,learners,learnerId,onLearner,onCreateLearner,onStart,onPublished}:FamilyCourseProps&{books:Book[]}) {
  const [bookId,setBookId]=useState('');
  const [media,setMedia]=useState<Media[]>([]);
  const [mediaId,setMediaId]=useState('');
  const [sourceMode,setSourceMode]=useState<"book"|"media">("book");
  const [unit,setUnit]=useState('');
  const [target,setTarget]=useState<Target>('book');
  const [jobs,setJobs]=useState<Job[]>([]);
  const [available,setAvailable]=useState<boolean|null>(null);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const book=books.find(item=>item.id===bookId)||books[0];
  async function refresh(){
    const result=await familyRequest<{available:boolean;jobs:Job[]}>(root);
    setAvailable(result.available);setJobs(result.jobs);
  }
  useEffect(()=>{
    let active=true;
    const poll=async()=>{try{
      const result=await familyRequest<{available:boolean;jobs:Job[]}>(root);
      if(active){setAvailable(result.available);setJobs(result.jobs);}
      const files=await familyRequest<{items:Media[]}>('family/library/media');
      if(active)setMedia(files.items);
    }catch{if(active)setError('课程列表暂时无法读取。');}};
    void poll();const timer=window.setInterval(()=>void poll(),3000);
    return()=>{active=false;window.clearInterval(timer);};
  },[]);
  const material=media.find(m=>m.id===mediaId)||media[0];
  async function run(work:()=>Promise<void>){
    if(busy)return;
    setBusy(true);setError('');
    try{await work();}catch(e){const code=e instanceof Error?e.message:'';
      setError(code==='503'?'暂未配置个人千问模型。':code==='429'?'今日生成次数已达上限，稍后再试。':'操作未完成，请重新读取课程。');
    }finally{setBusy(false);}
  }
  return <section className="sfb-shelf" aria-label="家庭专属课程">
    <div className="sfb-section-head"><div><h3>为孩子生成小课</h3><p>选择教材来源和练习目标，AI 编排课堂。确认后仅当前家庭可学习。</p></div></div>
    <label>课程来源<select value={sourceMode} onChange={e=>{setSourceMode(e.target.value as "book"|"media");setUnit('');}}>
      <option value="book">网上找到的教材</option><option value="media">我上传的媒体</option></select></label>
    {(sourceMode==="book"?book:material)?<form className="sfb-form" onSubmit={e=>{e.preventDefault();void run(async()=>{
      const source=sourceMode==="book"?{book_id:book?.id,topic_index:unit===''?null:Number(unit)}:{media_id:material?.id};
      await familyRequest(root,'POST',{request_id:crypto.randomUUID(),...source,target});await refresh();
    });}}>
      {sourceMode==="book"&&book?<><label>教材<select value={book.id} onChange={e=>{setBookId(e.target.value);setUnit('');}}>
        {books.map(b=><option key={b.id} value={b.id}>{b.title} · {b.edition} · {b.level}</option>)}</select></label>
      <label>参考单元<select value={unit} onChange={e=>setUnit(e.target.value)}>
        <option value="">自主补充练习（不声称对应教材单元）</option>
        {book.study_topics?.map((topic,i)=><option key={i} value={i}>{topic}</option>)}</select></label></>:
        <><label>私有素材<select value={material?.id||''} onChange={e=>setMediaId(e.target.value)}>
          {media.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
          <small>选择与素材对应的练习目标。原视频、音频和文件名不会上传给模型，暂不自动解析媒体内容。</small></>}
      <label>本节练习目标<select value={target} onChange={e=>setTarget(e.target.value as Target)}>
        {Object.entries(targets).map(([id,label])=><option key={id} value={id}>{label}</option>)}</select></label>
      <small>当前支持已准备插画的 5 个词汇目标。教材目录只是参考，不复制课本或假称已读完整教材。</small>
      <button disabled={busy||available!==true}>生成互动课程</button>
      {available===false&&<small>当前模型尚未启用。</small>}
    </form>:<p>{sourceMode==="book"?'先从上方搜索结果加入一本教材。':'先到「我的素材」上传一个视频、音频或图片。'}</p>}
    {error&&<p role="status" className="sfb-alert">{error}</p>}
    {jobs.map(job=><article className="sfb-book" key={job.id}>
      <div className="sfb-book-info">
        <h3>{job.result?.draft.title||targets[job.request.target]}</h3>
        <p>{job.request.source.title} · {job.request.source.edition} · {job.request.source.level}</p>
        <p>{job.request.source.topic||'自主补充练习'}</p>
        <small>{job.course_id?'已保存到家庭课程':job.status==='queued'?'正在排队':job.status==='running'?'AI 正在编课':job.status==='failed'?'生成未完成':'等待家长确认'}</small>
        {job.result&&<details><summary>预览课堂内容</summary><ol>{job.result.draft.workflow.map(s=><li key={s.id}>{s.prompt}</li>)}</ol>
          <p>教师配音：{job.result.voice_ready}/{job.result.voice_total}，缺失时用设备语音或屏幕提示。</p>
          {job.result.source.source_url&&<a href={job.result.source.source_url} target="_blank" rel="noopener noreferrer">查看参考来源</a>}</details>}
      </div>
      {job.status==='failed'&&job.attempt<3&&<button disabled={busy} onClick={()=>void run(async()=>{await familyRequest(root+'/'+job.id+'/retry','POST');await refresh();})}>重试生成</button>}
      {job.status==='succeeded'&&!job.course_id&&<button disabled={busy} onClick={()=>void run(async()=>{
        await familyRequest(root+'/'+job.id+'/approve','POST');await refresh();await onPublished();
      })}>确认课程</button>}
      {job.course_id&&<div className="sfb-media-actions">
        {learners.length?<><label>学习档案<select aria-label="选择学习档案" value={learnerId} onChange={e=>onLearner(e.target.value)}>
          {learners.map(l=><option key={l.id} value={l.id}>{l.label}</option>)}</select></label>
          <button disabled={busy||!learnerId} onClick={()=>void run(()=>onStart(job.course_id||''))}>开始上课</button></>:
          <button onClick={onCreateLearner}>创建孩子的学习档案</button>}
      </div>}
    </article>)}
  </section>;
}
