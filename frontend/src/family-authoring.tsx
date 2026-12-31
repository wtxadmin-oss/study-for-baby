import {useEffect,useState} from 'react';
import {familyRequest} from './family-api';
import {useSourcePreparation,sourcePreparationKey,hasPendingSource,PreparationRecovery} from './source-preparation';
import {PrivateReader} from './private-reader';
import {CaptionLesson} from './caption-lesson';
import {SceneLesson} from './scene-lesson';
import {ImageLesson} from './image-lesson';

type Target='ball'|'car'|'red'|'book'|'pencil'|'phonics-book-1'|'phonics-book-2'|'full-reading'|'private-reading'|'caption-reading'|'transcript-reading'|'scene-reading'|'image-reading';
const targets:Record<Target,string>={ball:'Ball · 球',car:'Car · 汽车',red:'Red · 红色',book:'Book · 书',pencil:'Pencil · 铅笔',
  'phonics-book-1':'Book 1 · s / a / t / p','phonics-book-2':'Book 2 · i / n / m / d','full-reading':'整本读完 + 理解检查 + 课后练习','private-reading':'私有 PDF 完整原页课堂','caption-reading':'字幕共学 · 原素材 + 补充练习','transcript-reading':'语音转写共学 · 原素材 + 补充练习','scene-reading':'原视频画面共学 · 家长审核 + 补充练习','image-reading':'原图片共学 · 家长审核 + 补充练习'};
export type UnitObjective={index:number;unit_number?:number|null;topic:string;goals:{id:Target;label:string;description:string}[];reference_url?:string;reference_note?:string};
type Book={id:string;title:string;edition:string;level:string;study_topics?:string[];unit_objectives?:UnitObjective[]};
type TranscriptReview={original:{text:string;start_ms:number;end_ms:number};reviewed:{text:string};status:'guardian_confirmed'|'guardian_corrected'};
type WorkbookSourceExercise={label:string;audio?:{track_label:string;media_id:string|null}};
type Source={unit_objects?:import("./paired-draft").UnitObject[];reader_vocabulary?:import("./paired-draft").VocabularyNote[];unit_media_pins?:Record<string,{page:number;label:string;sha256:string;mime:string;scenes?:import("./paired-draft").UnitScene[];captions?:import("./paired-draft").UnitCaptionSelection;transcript?:import("./paired-draft").UnitVoiceRef;segment?:number;transcript_snapshot?:{window:{start_ms:number;end_ms:number};track:number;cues:{reviewed:import("./paired-draft").UnitCaptionCue}[]}}>;transcript_windows?:{start_ms:number;end_ms:number;audio_ms:number}[];scene_recipe?:string;scene_checks?:Record<string,{cue:{index:number;start_ms:number;text:string;frame_sha:string};question:{question:string;correct:string;alternate:string}}>;extra_teaching_cues?:{index:number;start_ms:number;end_ms:number;text:string}[];pupil_audio?:{page:number;track_label:string;media_id:string|null}[];pupil_audio_pins?:Record<string,{sha256:string;track_label:string}>;workbook?:WorkbookSourceExercise&{exercises?:WorkbookSourceExercise[]};workbook_audio_pins?:Record<string,{sha256:string;track_label:string}>;transcript_review_audit?:Record<string,TranscriptReview>;caption_track?:{index:number;language:string};media_sha?:string;title:string;edition:string;level:string;topic:string|null;source_url:string|null;source_kind:string;curriculum_reference?:{url:string;note:string}};
type Media={id:string;name:string;mime:string};
type Job={id:string;status:'queued'|'running'|'succeeded'|'failed';attempt:number;course_id:string|null;
  request:{source:Source;target:Target;mode?:'ai'|'template'};result?:{draft:{title:string;workflow:{id:string;kind:string;prompt:string;reader_page?:number|null;review_source_step?:string|null}[]};source:Source;voice_ready:number;voice_total:number}};
export type FamilyCourseProps={learners:{id:string;label:string}[];learnerId:string;onLearner:(id:string)=>void;
  onCreateLearner:()=>void;onStart:(courseId:string)=>Promise<void>;onStartUnit:(manifestId:string,courseId:string,version:number)=>Promise<void>;onResumeUnit:(manifestId:string,courseId:string,version:number,sessionId:string)=>Promise<void>;onPublished:()=>Promise<void>};

const root='family/authoring-jobs';
export function FamilyCourseAuthoring({books,bookSelection,manifestSelection,jobSelection,onManualSelection,learners,learnerId,onLearner,onCreateLearner,onStart,onPublished}:FamilyCourseProps&{
  books:Book[];bookSelection?:{bookId:string;unit:number|null;nonce:string}|null;
  manifestSelection?:{id:string;nonce:string}|null;jobSelection?:{id:string;nonce:string}|null;onManualSelection?:()=>void
}) {
  const [bookId,setBookId]=useState('');
  const [appliedSelection,setAppliedSelection]=useState('');
  const selectionPending=!!((bookSelection&&bookSelection.nonce!==appliedSelection)||(manifestSelection&&manifestSelection.nonce!==appliedSelection));
  const [media,setMedia]=useState<Media[]>([]);
  const [mediaId,setMediaId]=useState('');
  const [includedMediaId,setIncludedMediaId]=useState('');
  const [sourceMode,setSourceMode]=useState<"book"|"media"|"reader">("book");
  const [unit,setUnit]=useState('');
  const [target,setTarget]=useState<Target>('book');
  const [jobs,setJobs]=useState<Job[]>([]);
  const [focusedNonce,setFocusedNonce]=useState('');
  const [recoveredFocus,setRecoveredFocus]=useState('');
  const focusId=jobSelection?.id||recoveredFocus;
  const jobPath=root+(focusId?'?focus='+encodeURIComponent(focusId):'');
  const [available,setAvailable]=useState<boolean|null>(null);
  const [error,setError]=useState('');
  const [jobsUnavailable,setJobsUnavailable]=useState(false),[mediaUnavailable,setMediaUnavailable]=useState(false);
  const [working,setBusy]=useState(false);
  const book=books.find(item=>item.id===bookId)||books[0];
  const requestedNumber=bookSelection?.bookId===book?.id?bookSelection?.unit:null;
  const selectedUnit=book?.unit_objectives?.find(item=>String(item.index)===unit);
  const curated=sourceMode==="book"&&unit!=='';
  const goals=curated?(selectedUnit?.goals??[]):Object.entries(targets).filter(([id])=>!id.startsWith('phonics-')&&id!=='full-reading'&&id!=='private-reading'&&id!=='caption-reading'&&id!=='transcript-reading'&&id!=='scene-reading'&&id!=='image-reading').map(([id,label])=>({
    id:id as Target,label,description:'自主补充练习：辨认此单词及其图片，不声称覆盖教材课程。'}));
  const chosen=goals.find(item=>item.id===target)||goals[0];
  useEffect(()=>{
    if(bookSelection){setSourceMode('book');setBookId(bookSelection.bookId);
      const exact=books.find(b=>b.id===bookSelection.bookId)?.unit_objectives?.find(x=>x.unit_number===bookSelection.unit);
      setUnit(bookSelection.unit!=null?(exact?String(exact.index):'unverified'):'');setAppliedSelection(bookSelection.nonce);}
  },[bookSelection?.nonce]);
  useEffect(()=>{
    if(manifestSelection){setSourceMode('reader');setAppliedSelection(manifestSelection.nonce);}
  },[manifestSelection?.nonce]);
  useEffect(()=>{
    if(sourceMode!=="book"){setUnit('');return;}
    if(requestedNumber!=null){
      const exact=book?.unit_objectives?.find(x=>x.unit_number===requestedNumber);
      setUnit(exact?String(exact.index):'unverified');
    }else setUnit(book?.unit_objectives?.length?String(book.unit_objectives[0].index):'unverified');
  },[book?.id,sourceMode,bookSelection?.nonce,requestedNumber]);
  async function refresh(jobId?:string){
    const path=jobId?root+'?focus='+encodeURIComponent(jobId):jobPath;
    const result=await familyRequest<{available:boolean;jobs:Job[]}>(path);
    if(jobId&&!result.jobs.some(job=>job.id===jobId))throw new Error('confirmed job absent from list');
    setAvailable(result.available);setJobs(result.jobs);setJobsUnavailable(false);
    if(jobId)setRecoveredFocus(jobId);
  }
  useEffect(()=>{
    let active=true;
    const poll=()=>{
      void familyRequest<{available:boolean;jobs:Job[]}>(jobPath).then(result=>{
        if(active){setAvailable(result.available);setJobs(result.jobs);setJobsUnavailable(false);}
      }).catch(()=>{if(active)setJobsUnavailable(true);});
      void familyRequest<{items:Media[]}>('family/library/media').then(files=>{
        if(active){setMedia(files.items);setMediaUnavailable(false);}
      }).catch(()=>{if(active)setMediaUnavailable(true);});
    };
    poll();const timer=window.setInterval(poll,3000);
    return()=>{active=false;window.clearInterval(timer);};
  },[jobPath]);
  useEffect(()=>{
    if(!jobSelection||focusedNonce===jobSelection.nonce||!jobs.some(job=>job.id===jobSelection.id))return;
    const card=document.getElementById('family-job-'+jobSelection.id);
    if(card){card.scrollIntoView({block:'start'});card.focus({preventScroll:true});setFocusedNonce(jobSelection.nonce);}
  },[jobs,jobSelection,focusedNonce]);
  const material=media.find(m=>m.id===mediaId)||media[0];
  const includeMedia=!!material&&includedMediaId===material.id;
  const prepareKey=sourceMode==='book'&&book?sourcePreparationKey('catalog',book.id):sourceMode==='media'&&material?sourcePreparationKey('media-template',material.id):null;
  const preparation=useSourcePreparation(prepareKey,refresh,()=>setIncludedMediaId(''));
  const busy=working||preparation.busy;
  const pendingSources=[
    ...books.filter(b=>(sourceMode!=='book'||book?.id!==b.id)&&hasPendingSource('book',b.id))
      .map(b=>({kind:'book' as const,id:b.id,label:b.title})),
    ...media.filter(m=>(sourceMode!=='media'||material?.id!==m.id)&&hasPendingSource('media',m.id))
      .map(m=>({kind:'media' as const,id:m.id,label:m.name})),
  ];
  async function run(work:()=>Promise<void>){
    if(busy)return;
    setBusy(true);setError('');
    try{await work();}catch(e){const code=e instanceof Error?e.message:'';
      setError(code==='503'?'暂未配置个人千问模型。':code==='429'?'今日生成次数已达上限，稍后再试。':code==='409'?'原素材不可用或已变化，请重新选择文件。':'操作未完成，请重新读取课程。');
    }finally{setBusy(false);}
  }
  return <section className="sfb-shelf" aria-label="家庭专属课程">
    <div className="sfb-section-head"><div><h3>为孩子准备完整单元课堂</h3><p>有合法原书时，按原页共读、理解检查和课后练习；只有目录时，只能准备标明为补充的练习。</p></div></div>
    <label>课程来源<select disabled={busy} value={sourceMode} onChange={e=>{onManualSelection?.();setSourceMode(e.target.value as "book"|"media"|"reader");setUnit('');setIncludedMediaId('');}}>
      <option value="book">网上找到的教材</option><option value="reader">我已授权的原书 PDF</option><option value="media">我上传的媒体</option></select></label>
    {!!pendingSources.length&&<aside className="sfb-form" aria-label="其他待核对备课来源">
      <p>这些来源还有上次未核对的备课任务。先查看原任务，避免重复生成。</p>
      {pendingSources.map(source=><button type="button" className="secondary" key={source.kind+':'+source.id} disabled={busy}
        onClick={()=>{onManualSelection?.();setSourceMode(source.kind);setUnit('');setIncludedMediaId('');
          if(source.kind==='book')setBookId(source.id);else setMediaId(source.id);}}>查看待核对备课：{source.label}</button>)}
    </aside>}
    {sourceMode==='media'&&mediaUnavailable&&<p role="status" className="sfb-alert">素材列表暂时无法读取，稍后再试。</p>}
    {sourceMode==="reader"?<PrivateReader onQueued={refresh} manifestSelection={manifestSelection}/>:((sourceMode==="book"?book:material)?<form className="sfb-form" onSubmit={e=>{e.preventDefault();
      if(selectionPending||!chosen)return;
      const mode=(e.nativeEvent as SubmitEvent).submitter?.getAttribute('data-mode')==='template'?'template':'ai';
      void run(async()=>{
      const source=sourceMode==="book"?{book_id:book?.id,topic_index:unit===''?null:Number(unit)}:{media_id:material?.id,include_media:includeMedia};
      if(includeMedia)setIncludedMediaId('');
      await preparation.submit(root,{...source,target:chosen.id,mode});
    });}}>
      {sourceMode==="book"&&book?<><label>教材<select disabled={busy} value={book.id} onChange={e=>{onManualSelection?.();setBookId(e.target.value);setUnit('');}}>
        {books.map(b=><option key={b.id} value={b.id}>{b.title} · {b.edition} · {b.level}</option>)}</select></label>
      <label>参考单元<select disabled={busy} value={unit} onChange={e=>{onManualSelection?.();setUnit(e.target.value);}}>
        {(!book.unit_objectives?.length||unit==='unverified')&&<option value="unverified">{requestedNumber!=null?'Unit '+requestedNumber+' 尚未核实':'尚未核实教材单元'}</option>}
        <option value="">自主补充练习（不声称对应教材单元）</option>
        {book.unit_objectives?.map(item=><option key={item.index} value={item.index}>{item.topic}</option>)}</select></label></>:
        <><label>私有素材<select disabled={busy} value={material?.id||''} onChange={e=>{setMediaId(e.target.value);setIncludedMediaId('');}}>
          {media.map(m=><option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
          <label className="sfb-check"><input type="checkbox" disabled={busy} checked={includeMedia} onChange={e=>setIncludedMediaId(e.target.checked?material?.id||'':'')}/>
            我有权在家庭课堂使用这份原素材，先播放或查看，再做补充练习</label>
          <small>原素材和文件名不会发送给模型。可先在「我的素材」本地分析；补充目标仍由家长选择，尚不自动提取语义。</small></>}
      {curated&&<p><strong>本单元课程目标：</strong>{selectedUnit?.topic??'暂未核实'}</p>}
      {selectedUnit?.reference_note&&<small>{selectedUnit.reference_note} {selectedUnit.reference_url&&
        <a href={selectedUnit.reference_url} target="_blank" rel="noopener noreferrer">查看教学进度来源</a>}</small>}
      {book&&/Oxford Reading Tree/i.test(book.title)&&sourceMode==='book'&&<p className="sfb-alert">尚未取得原书。<a href="https://home.oxfordowl.co.uk/reading/free-ebooks/" target="_blank" rel="noopener noreferrer">打开牛津官方免费电子书库（需登录）</a>。下方仅提供明确标注的补充练习，不代替原书共读。</p>}
      {chosen?.id==='full-reading'?<p><strong>整本原书共读</strong> · 8 个正文页 + 理解检查 + 课后练习</p>:
      <label>{curated?'单元补充练习目标':'自主补充练习目标'}<select value={chosen?.id||''} onChange={e=>setTarget(e.target.value as Target)} disabled={busy||!chosen}>
        {goals.length?goals.map(goal=><option key={goal.id} value={goal.id}>{goal.label}</option>):<option value="">暂未配置对应互动目标</option>}</select></label>}
      {chosen?<small>{chosen.description}{curated&&chosen.id!=='full-reading'?' 这是单元主题下的补充练习，尚未获得原书页面。':''}</small>:
        <small>暂无与该单元匹配的已核实互动活动，不能随机套用其他目标。</small>}
      {!curated&&sourceMode==="book"&&<small>此模式是自主补充练习，尚未与教材单元建立对应关系。</small>}
      <button data-mode="ai" disabled={busy||selectionPending||!chosen||available!==true}>{chosen?.id==='full-reading'?'生成整本共读课堂':sourceMode==='media'&&includeMedia?'生成原素材 + 补充练习':'生成补充练习（不含原书）'}</button>
      {available===false&&<><small>AI 编课模型尚未配置，可先用课程模板体验真实课堂。</small>
        <button data-mode="template" className="secondary" disabled={busy||selectionPending||!chosen}>{sourceMode==='media'&&includeMedia?'使用原素材课堂模板':'使用标准课程模板'}</button></>}
      <PreparationRecovery preparation={preparation} disabled={working}/>
    </form>:<p>{sourceMode==="book"?'先从上方搜索结果加入一本教材。':'先到「我的素材」上传一个视频、音频或图片。'}</p>)}
    {sourceMode==="media"&&material&&<>
      <ImageLesson key={material.id+':image'} id={material.id} mime={material.mime} onQueued={refresh}/>
      <SceneLesson key={material.id+':scene'} id={material.id} mime={material.mime} onQueued={refresh}/>
      <CaptionLesson key={material.id+':caption'} id={material.id} mime={material.mime} onQueued={refresh}/>
      <CaptionLesson key={material.id+':transcript'} id={material.id} mime={material.mime} mode="transcript" onQueued={refresh}/>
    </>}
    {error&&<p role="status" className="sfb-alert">{error}</p>}
    {jobsUnavailable&&<p role="status" className="sfb-alert">课程列表暂时无法读取，可按来源查询上次备课任务。</p>}
    <h3 className="sfb-course-list-heading">已准备的课堂</h3>
    {!jobs.length&&<p className="sfb-library-empty">准备好一个单元后，课堂会出现在这里。</p>}
    {jobs.map(job=><article className="sfb-book" key={job.id} id={'family-job-'+job.id} tabIndex={-1}
      aria-label={jobSelection?.id===job.id?'本次找到的已有备课':undefined}>
      <div className="sfb-book-info">
        <h3>{job.result?.draft.title||targets[job.request.target]}</h3>
        <p>{job.request.source.title} · {job.request.source.edition} · {job.request.source.level}</p>
        <p>{job.request.source.transcript_windows?'只播放已审核的原音选段，再做独立练习':job.request.source.media_sha?'先播放原素材，再做自主补充练习':job.request.source.topic||'自主补充练习'}</p>
        <small>{job.request.mode==='template'?'标准课程模板 · ':''}{job.course_id?'已保存到家庭课程':job.status==='queued'?'正在排队':job.status==='running'?'正在准备课程':job.status==='failed'?'生成未完成':'等待家长确认'}</small>
        {job.result&&<details open={jobSelection?.id===job.id?true:undefined}><summary>预览课堂内容</summary><ol>{job.result.draft.workflow.map(s=>{
          const sourcePage=job.result?.draft.workflow.find(step=>step.id===s.review_source_step)?.reader_page;
          const label=job.request.target!=='private-reading'?null:
            s.kind==='reading'?'原书第 '+s.reader_page+' 页 · 带读':
            s.kind==='pupil_activity'?'学生用书课堂原题第 '+s.reader_page+' 页 · 未评分':
            s.kind==='workbook'?'原练习册第 '+s.reader_page+' 页 · 未评分':
            sourcePage?(s.kind==='comprehension'?'理解检查':'补充练习')+' · 原书第 '+sourcePage+' 页':null;
          return <li key={s.id}>{label&&<><small>{label}</small><br/></>}<span>{s.prompt}</span></li>;
        })}</ol>
          <p>{['private-reading','caption-reading','transcript-reading','scene-reading','image-reading'].includes(job.request.target)?'私有来源使用设备本地语音或屏幕提示，不上传原文或派生题目。':'教师配音：'+job.result.voice_ready+'/'+job.result.voice_total+'，缺失时用设备语音或屏幕提示。'}</p>
          {job.result.source.scene_checks&&<section aria-label="已固定的画面审核依据">
            <h4>本课画面与审核答案（不代表机器识别）</h4>
            {Object.values(job.result.source.scene_checks).sort((a,b)=>a.cue.start_ms-b.cue.start_ms).map(v=><div key={v.cue.index}>
              <small>{job.result?.source.scene_recipe==='original-image-v1'?'原图审核 '+(v.cue.index+1):(v.cue.start_ms/1000).toFixed(3)+' 秒'} · 固定画面 {v.cue.frame_sha.slice(0,12)}</small>
              <p lang="en">{v.cue.text}</p><p>{v.question.question} · {v.question.correct} / {v.question.alternate}</p>
            </div>)}</section>}
          {!!job.result.source.extra_teaching_cues?.length&&<section aria-label="补充带读依据"><h4>补充带读（不出题）</h4>
            {[...job.result.source.extra_teaching_cues].sort((a,b)=>a.start_ms-b.start_ms||a.index-b.index).map(c=><p key={c.index}>{(c.start_ms/1000).toFixed(3)}–{(c.end_ms/1000).toFixed(3)} 秒 · <span lang="en">{c.text}</span></p>)}
          </section>}
          {job.result.source.transcript_windows&&<section aria-label="已固定的原音选段">
            <h4>本课原音范围（未选时段不播放）</h4>
            {job.result.source.transcript_windows.map((w,i)=><p key={w.start_ms}>选段 {i+1} · {(w.start_ms/1000).toFixed(3)}–{(w.end_ms/1000).toFixed(3)} 秒</p>)}
          </section>}
          {job.result.source.transcript_review_audit&&<section aria-label="已固定的转写校对记录">
            <h4>原音校对记录（本课固定版本）</h4>
            {Object.entries(job.result.source.transcript_review_audit).map(([step,review])=><div key={step} className="sfb-form">
              <strong>{(review.original.start_ms/1000).toFixed(3)}–{(review.original.end_ms/1000).toFixed(3)} 秒 · {review.status==='guardian_corrected'?'家长已校对':'家长已确认'}</strong>
              <p>模型原稿：<span lang="en">{review.original.text}</span></p>
              <p>课堂使用：<span lang="en">{review.reviewed.text}</span></p>
            </div>)}</section>}
          {!!job.result.source.reader_vocabulary?.length&&<section aria-label="已固定的原页词汇讲解"><h4>原页词汇补充讲解（不计分）</h4>
            {job.result.source.reader_vocabulary.map(n=><p key={n.page+":"+n.phrase}>PDF {n.page} · <strong lang="en">{n.phrase}</strong> · <span lang="en">{n.explanation}</span></p>)}
          </section>}
          {job.result.source.unit_objects&&<section aria-label="原书实物互动来源"><h4>原书实物互动（本地观察，不计分）</h4>
            {job.result.source.unit_objects.map(item=><p key={item.page}>PDF 第 {item.page} 页 · <span lang="en">Show me the {item.target.replace('-',' ')}.</span></p>)}</section>}
          {job.result.source.unit_media_pins&&<section aria-label="家庭补充素材来源">
            <h4>家庭补充素材（不计分）</h4>
            {Object.entries(job.result.source.unit_media_pins).sort(([,a],[,b])=>a.page-b.page||(a.segment??0)-(b.segment??0)).map(([step,pin])=><article key={step}>
              <p>PDF 第 {pin.page} 页之后{pin.segment?" · 第 "+pin.segment+" 段":""} · {pin.label} · 固定版本 {pin.sha256.slice(0,12)}{pin.scenes?.length?" · "+pin.scenes.length+" 个审核画面":""}{pin.captions?" · "+pin.captions.cues.length+" 条审核原字幕":""}{pin.transcript_snapshot?" · "+pin.transcript_snapshot.cues.length+" 句审核转写":""}</p>
              {pin.transcript_snapshot&&<small>原音轨 {pin.transcript_snapshot.track} · {(pin.transcript_snapshot.window.start_ms/1000).toFixed(3)}–{(pin.transcript_snapshot.window.end_ms/1000).toFixed(3)} 秒</small>}
              {pin.transcript_snapshot?.cues.map(({reviewed:c})=><p key={c.index}>所选原音 · <span lang="en">{c.text}</span></p>)}
              {pin.captions?.cues.map(c=><p key={c.index}>原字幕 {(c.start_ms/1000).toFixed(3)}–{(c.end_ms/1000).toFixed(3)} 秒 · <span lang="en">{c.text}</span></p>)}
            </article>)}
          </section>}
          {!!job.result.source.pupil_audio?.length&&<section aria-label="学生用书原音来源">
            {job.result.source.pupil_audio.map(a=><p key={a.page}>学生用书第 {a.page} 页 · {a.track_label} · {job.result!.source.pupil_audio_pins?.['w-read-'+a.page]?'原音固定 SHA-256 '+job.result!.source.pupil_audio_pins['w-read-'+a.page].sha256.slice(0,12):'原音未提供（未验证，保留阅读）'}</p>)}
          </section>}
          {job.result.source.workbook&&(job.result.source.workbook.exercises??[job.result.source.workbook]).some(exercise=>exercise.audio)&&<section aria-label="原练习册音频来源">
            {(job.result.source.workbook.exercises??[job.result.source.workbook]).map((exercise,i)=>{
              if(!exercise.audio)return null;
              const step=job.result!.source.workbook!.exercises?'w-workbook-'+(i+1):'w-workbook';
              const pin=job.result!.source.workbook_audio_pins?.[step];
              return <p key={step}>{exercise.label} · {exercise.audio.track_label} · {pin?'原音固定 SHA-256 '+pin.sha256.slice(0,12):'原音未提供（未验证）'}</p>;
            })}
          </section>}
          {job.result.source.source_url&&<a href={job.result.source.source_url} target="_blank" rel="noopener noreferrer">查看教材书目</a>}
          {job.result.source.curriculum_reference&&<p><a href={job.result.source.curriculum_reference.url} target="_blank" rel="noopener noreferrer">核对教学目标来源</a> · {job.result.source.curriculum_reference.note}</p>}</details>}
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
