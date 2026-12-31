import './classroom-layout.css';
import {useEffect, useRef, useState, useSyncExternalStore} from 'react';
import {createRoot} from 'react-dom/client';
import {LocalVisionWorker} from './vision-worker-client';
import {ApiError, getStudioSession, restore, listCourses, start, submit, type Classroom, type Attempt, type CourseSummary} from './api';
import {Studio} from './studio';
import {Family,FamilyProvision} from './family';
import {Analytics} from './analytics';
import {AdminHome} from './admin-home';
import {TeacherAvatar} from './teacher-avatar';
import {activeCue,cueLabel,takeFamilyGreeting,teacherAudio,type AudioCue} from './teacher-audio';
import {ReviewDesk,TeacherReviewList} from './review';
import {Materials} from './materials';
import {TeacherShell} from './teacher-shell';
import {SourceCoach,SpeechPanel,VisionAssist} from './media-runtime';
import {holdVisionFrame,observeVisionFrame,stableVisionHold,visionFreshMs,visionTiming,isVisionTarget,isUnitObjectTarget,unitObjectWords,unitVisionTargets,type VisionHold} from './vision-targets';
import {KnowledgeCenter} from './knowledge';
import {Choices, StageVisual, readerPageIdentity, roomPrompt, isListening, ReaderSourceReview, OriginalMedia, ReviewedScene, type ReaderPageStatus} from './room-view';
import {isListeningChoice} from './room-view';
import {classroomAudioUrl} from './room-view';
import './style.css';
import {readClassroomHistory,roomRestoreId,roomHistory,unavailableRoomNotice,type ClassroomHistory,type RoomHistory} from './room-history';
import {decodeInvitation,readPendingInvitation,withOpeningProof,type PendingInvitation} from './invite-opening';

const sessionKey = 'study-for-baby-s04';
const invitationKey = 'study-for-baby-pending-invitation';
const pageMode = new URLSearchParams(window.location.search).get('mode');
const studioMode = pageMode === 'studio';
const knowledgeMode = pageMode === 'knowledge';
function readInvitation(entry:ClassroomHistory|null,allowLegacy:boolean): {pending: PendingInvitation|null; invalid: boolean} {
  if (studioMode || knowledgeMode) return {pending:null,invalid:false};
  const fragment = new URLSearchParams(window.location.hash.slice(1));
  if (fragment.has('invite')) {
    const pending = decodeInvitation(fragment.get('invite'), fragment.get('course'));
    // Tokens never go to the server via the page URL or linger in the address bar.
    if(pending){
      const id=crypto.randomUUID();
      window.history.replaceState({sfb:'invitation',id},'',window.location.pathname+window.location.search);
      const current={...pending,entryId:id};
      try{sessionStorage.setItem(invitationKey,JSON.stringify(current));}catch{/* begin fails closed if storage is unavailable */}
      return {pending:current,invalid:false};
    }else{
      window.history.replaceState({sfb:'lobby'},'',window.location.pathname+window.location.search);
      sessionStorage.removeItem(invitationKey);
    }
    return {pending,invalid:!pending};
  }
  if(entry?.sfb!=='invitation'&&!allowLegacy)return {pending:null,invalid:false};
  try {
    return {pending:readPendingInvitation(sessionStorage.getItem(invitationKey),entry?.sfb==='invitation'?entry.id:undefined),invalid:false};
  } catch { return {pending:null,invalid:false}; }
}
const modelURL = import.meta.env.VITE_DETECTOR_MODEL_URL ??
  import.meta.env.BASE_URL + 'vendor/ball-detector.tflite';
const wasmURL = import.meta.env.VITE_VISION_WASM_URL ??
  import.meta.env.BASE_URL + 'vendor/wasm';
// Permission prompts are user-paced. Only the post-grant startup is bounded.
const cameraStartupMs = 20_000;
const captions: Record<string,string> = {
  physical_correct:'Yes! A ball! 镜头识别到球了。',
  unit_object_observed:'Momo 看到了匹配物品！继续原书课堂（观察，不计分）。',
  unit_object_unverified:'这次没有验证到目标，没关系，继续原书课堂。',
  picture_correct:'Yes! A ball! 本次是图片指认。',
  picture_other:'This is the ball. 我们下次再试。',
  other_object:'That looks like something else. 试试看图片。',
  vision_uncertain:'镜头没看清，我们改用图片。',
  camera_unavailable:'摄像头或识别模型暂不可用，我们用图片继续。',
  timeout:'本次未识别到球，我们用图片继续。',
  transfer_correct:'Yes! A ball! 你找到了另一种球。',
  listening_correct:'这次听音选图答对了。继续下一步。',
  listening_other:'这次听音选了另一张图。继续下一步。',
  audio_unavailable:'已跳过听音题，继续下一步。',
  transfer_other:'This is a ball. 红色圆圆的是球。',
};

function Takeaways({room}: {room: Classroom}) {
  const workflowEvidence=room.evidence?.filter(e=>e.stage.startsWith('w-'))??[];
  if(workflowEvidence.length){
    const description:Record<string,string>={pupil_audio_completed:'学生用书原音已完整播放（观察，不代表听懂）',pupil_audio_unavailable:'学生用书原音跳过（未验证，保留阅读）',workbook_audio_completed:'原练习册原音已播放结束（观察记录，未验证听懂）',pupil_activity_audio_completed:'课堂原题原音已播放结束（观察，不代表听懂）',pupil_activity_attempted:'学生用书课堂原题 · 已尝试（本人报告，未评分）',pupil_activity_unavailable:'学生用书课堂原题跳过或不可用（未验证）',workbook_attempted:'原练习册 · 已尝试（本人报告，未评分）',workbook_unavailable:'原练习册跳过或不可用（未验证）',comprehension_unverified:'阅读理解未回答（未验证）',reading_viewed:'已跟读原书这一页（观察记录）',media_viewed:'原素材已查看或播放结束（观察记录）',media_unavailable:'原素材跳过或不可用（未验证）',caption_unverified:(room.timed_source_kind==="scene"||room.timed_source_kind==="image")?'无原素材观察，画面理解未验证':room.timed_source_kind==="transcript"?'无原素材观察，转写理解未验证':'无原素材观察，字幕理解未验证',comprehension_correct:'理解检查答对',comprehension_other:'理解题选了其他答案',exercise_correct:'课后练习答对',exercise_other:'课后练习需复习',audio_completed:'音频已播放（未证明听懂）',audio_unavailable:'听音未验证',listening_correct:'本次听音选图答对',listening_other:'本次听音选了另一张图',picture_correct:'本次图卡答对',picture_other:'选了另一张图',letter_correct:'本次字母选择答对',letter_other:'选了另一个字母',speaking_practiced_unverified:'已练习表达，未验证发音',speaking_skipped:'跳过表达练习',demo_viewed:'看过示范',physical_correct:'镜头识别到目标（观察，不证明是实物或已掌握）',unit_object_observed:'原页实物活动：镜头匹配目标（观察，不代表掌握）',unit_object_unverified:'原页实物活动未验证（不计分）',vision_uncertain:'识别不确定，未验证',camera_unavailable:'摄像头不可用，未验证',timeout:'等待超时，未验证',other_object:'识别到其他物体'};
    return <section className="studio-current" aria-label="课堂回顾"><strong>课堂回顾</strong>
      <ol>{workflowEvidence.map((e,i)=><li key={i}>{description[e.result]??e.result}</li>)}</ol>
      {room.caption_course&&workflowEvidence.some(e=>e.result==='media_unavailable'||e.result==='caption_unverified')&&
        <p role="status">本次未完成的{(room.timed_source_kind==="scene"||room.timed_source_kind==="image")?'画面':room.timed_source_kind==="transcript"?'转写':'字幕'}理解题保持未验证，不计答对或答错。可在原素材恢复后重新学习。</p>}
      {room.reading_check_progress&&<p>本次 {room.reading_check_progress.total} 道理解题：答对 {room.reading_check_progress.correct}，需复习 {room.reading_check_progress.incorrect}，未验证 {room.reading_check_progress.unverified}。</p>}
      {room.pupil_activity_progress&&<p>学生用书课堂原题：{room.pupil_activity_progress.attempted} / {room.pupil_activity_progress.total} 道尝试（未评分），{room.pupil_activity_progress.unverified} 道未验证。{room.pupil_activity_progress.audio_played!==undefined&&'课堂原题原音播放结束 '+room.pupil_activity_progress.audio_played+' 道。'}</p>}
      {room.workbook_progress&&<p>已尝试 {room.workbook_progress.attempted} / {room.workbook_progress.total} 道原题（未评分）；{room.workbook_progress.unverified} 道未验证。</p>}
      <p>单次表现不代表长期掌握。</p></section>;
  }

  const outcome = (stage: 'vision' | 'picture' | 'transfer') =>
    room.evidence?.find(entry => entry.stage === stage)?.result;
  const listening = room.evidence?.find(entry=>entry.result === 'listening_correct' ||
    entry.result === 'listening_other' || entry.result === 'audio_unavailable')?.result;
  const vision = outcome('vision');
  const picture = outcome('picture');
  const transfer = outcome('transfer');
  const pictureOnly = room.course.flow === 'picture';
  const generic = pictureOnly || room.course.customized;
  const classified = (result?: string) => result?.endsWith('_correct') ? '本次选对了。' :
    result?.endsWith('_other') ? '本次选了另一张图。' : '没有记录。';
  const physicalText: Record<string, string> = {
    physical_correct: '镜头识别到了球（观察记录，不证明是实物或已掌握）。',
    camera_unavailable: '没有使用可用的摄像头，未验证实物。',
    vision_uncertain: '镜头没看清，未验证实物。',
    timeout: '时间内未识别到球，不能判断有没有拿对。',
    other_object: '镜头识别到了其他物体，没有验证到球。',
  };
  return <section className="studio-current" aria-label="课堂回顾">
    <strong>课堂回顾</strong>
    <dl className="takeaways">
      {listening && <><dt>听音选图</dt><dd>{listening === 'audio_unavailable'
        ? '本次跳过，没有验证听音表现。' : classified(listening)}</dd></>}
      {!pictureOnly && <><dt>实物找球</dt><dd>{(vision && physicalText[vision]) || '未验证实物。'}</dd></>}
      <dt>{pictureOnly ? '图片练习' : '图片补做'}</dt><dd>{generic && picture ? classified(picture) : picture === 'picture_correct' ? '选对了图片里的足球。' :
        picture === 'picture_other' ? '选了另一张图片。' : vision === 'physical_correct'
        ? '不需要补做。' : '没有记录。'}</dd>
      <dt>换图再认</dt><dd>{generic ? classified(transfer) : transfer === 'transfer_correct' ? '认出了另一种球。' :
        transfer === 'transfer_other' ? '选了另一件玩具。' : '没有记录。'}</dd>
    </dl>
  </section>;
}

function App({initialRoom=null,entry,allowLegacy,onFamily,onBindRoom,onMissingRoom,onClearRoom}:{
  initialRoom?:Classroom|null;entry:ClassroomHistory|null;allowLegacy:boolean;onFamily:(learning?:boolean)=>void;
  onBindRoom:(id:string,source:RoomHistory['source'])=>void;onMissingRoom:(id:string,source:RoomHistory['source'])=>void;onClearRoom:(id:string)=>void;
}) {
  const [initialInvitation]=useState(()=>initialRoom?{pending:null,invalid:false}:readInvitation(entry,allowLegacy));
  const [room, setRoom] = useState<Classroom|null>(initialRoom);
  const [readerPageStatus,setReaderPageStatus]=useState<ReaderPageStatus|null>(null);
  const currentReaderPage=room?readerPageIdentity(room):null;
  const activeReaderPage=useRef(currentReaderPage);
  activeReaderPage.current=currentReaderPage;
  const originalPageReady=currentReaderPage!==null&&readerPageStatus?.identity===currentReaderPage&&readerPageStatus.state==='ready';
  const [status, setStatus] = useState(!initialRoom&&initialInvitation.invalid ? '邀请链接不完整，请向老师索取新的链接。' : '');
  const [invitation,setInvitation] = useState(initialRoom?null:initialInvitation.pending);
  const [pilot,setPilot] = useState<boolean|null>(null);
  const [busy, setBusy] = useState(false);
  const beginning=useRef(false);
  const [camera, setCamera] = useState(false);
  const [cameraReady, setCameraReady] = useState(false);
  const [cameraGuide,setCameraGuide]=useState('');
  const [otherReady,setOtherReady]=useState(false);
  const [openSourceReview,setOpenSourceReview]=useState<string|null>(null);
  const [openTimedReview,setOpenTimedReview]=useState<string|null>(null);
  const [courses, setCourses] = useState<CourseSummary[]|null>(null);
  const [catalogError, setCatalogError] = useState(false);
  const [restoreId, setRestoreId] = useState<string|null>(()=>initialRoom||initialInvitation.pending||initialInvitation.invalid
    ?null:roomRestoreId(entry,allowLegacy,sessionStorage.getItem(sessionKey)));
  const restoreSource=entry?.sfb==='room'?entry.source:'direct';
  const mounted=useRef(true);
  const [restoring, setRestoring] = useState(!initialRoom);
  const video = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream|null>(null);
  const detector = useRef<LocalVisionWorker|null>(null);
  const cameraDeadlineTimer = useRef<ReturnType<typeof setTimeout>|null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>|null>(null);
  const generation = useRef(0);
  const cameraRequested = useRef(false);
  const cameraAlternative=useRef<{generation:number;confidence:number;observedAt:number;deadline:number}|null>(null);
  const sending = useRef(false);
  const pending = useRef<Attempt|null>(null);
  const stopCamera = () => {
    generation.current++;
    cameraRequested.current = false;
    setCameraReady(false);
    setCameraGuide('');setOtherReady(false);cameraAlternative.current=null;
    if (timer.current !== null) clearTimeout(timer.current);
    timer.current = null;
    if(cameraDeadlineTimer.current!==null)clearTimeout(cameraDeadlineTimer.current);
    cameraDeadlineTimer.current=null;
    stream.current?.getTracks().forEach(track => track.stop());
    stream.current = null;
    if (video.current) video.current.srcObject = null;
    const previousDetector = detector.current; detector.current = null;
    try {previousDetector?.stop();} catch { /* Video and tracks are already released. */ }
  };
  function accessGone(error:unknown){return error instanceof ApiError&&[401,403,404,410].includes(error.status);}
  function restoreFailure(error: unknown) {
    return accessGone(error)
      ? '原课堂已过期或当前浏览器无法访问，可以开始新课堂。'
      : '暂时无法连接，答题进度尚未恢复。请重试原课堂。';
  }
  useEffect(() => {
    let alive = true;
    // A same-document family handoff already authenticated the room and
    // carries its full snapshot. Refresh/Forward still restore from the API.
    mounted.current=true;
    const id=restoreId;
    if (!id) setRestoring(false);
    else restore(id).then(r => {
      if(r.session_id!==id)throw new Error('Wrong classroom response');
      if (alive) {onBindRoom(id,restoreSource);setRoom(r);setRestoreId(null);}
    }).catch(error => {
      if (alive) {
        if(accessGone(error)){onMissingRoom(id,restoreSource);setRestoreId(null);}
        setStatus(restoreFailure(error));
      }
    }).finally(() => {if (alive) setRestoring(false);});
    void getStudioSession().then(async settings=>{
      if (!alive) return;
      setPilot(settings.pilot);
      if (!settings.pilot && (initialRoom||!initialInvitation.pending)) setCourses(await listCourses());
    }).catch(()=>{if (alive) setCatalogError(true);});
    const pause = () => {
      if (!stream.current && !cameraRequested.current) return;
      stopCamera();
      setCamera(false);
      setStatus('摄像头已暂停，点按钮可重新开始。');
    };
    const pauseWhenHidden = () => {if (document.hidden) pause();};
    document.addEventListener('visibilitychange', pauseWhenHidden);
    window.addEventListener('pagehide', pause);
    // Same-document history traversal can leave this room before React's
    // effect cleanup. Invalidate its camera synchronously with navigation.
    window.addEventListener('popstate',pause);
    const openNewInvite = () => {
      // Opening a second fragment on this tab does not load a new document.
      if (new URLSearchParams(window.location.hash.slice(1)).has('invite')) window.location.reload();
    };
    window.addEventListener('hashchange', openNewInvite);
    return () => {
      alive = false;mounted.current=false;
      document.removeEventListener('visibilitychange', pauseWhenHidden);
      window.removeEventListener('pagehide', pause);
      window.removeEventListener('popstate',pause);
      window.removeEventListener('hashchange', openNewInvite);
      stopCamera();
    };
  }, []);

  async function retryRestore() {
    if (!restoreId) return;
    setRestoring(true);setStatus('');
    const id=restoreId;
    try {
      const next=await restore(id);
      if(next.session_id!==id)throw new Error('Wrong classroom response');
      if(mounted.current){onBindRoom(id,restoreSource);setRoom(next);setRestoreId(null);}
    }catch (error) {
      if(mounted.current){
        if(accessGone(error)){onMissingRoom(id,restoreSource);setRestoreId(null);}
        setStatus(restoreFailure(error));
      }
    }
    finally {if(mounted.current)setRestoring(false);}
  }

  async function retryCatalog() {
    setCatalogError(false);
    try {
      const settings = await getStudioSession(); setPilot(settings.pilot);
      if (!settings.pilot) setCourses(await listCourses());
    } catch {setCatalogError(true);}
  }

  async function begin(courseId: string) {
    if(beginning.current || (invitation&&courseId!==invitation.courseId))return;
    beginning.current=true;
    stopCamera(); setCamera(false); pending.current = null; setBusy(true); setStatus('');
    try {
      const opening=invitation?withOpeningProof(invitation):null;
      if(opening){
        // Persist original-tab continuity before sending the mutating request.
        try{sessionStorage.setItem(invitationKey,JSON.stringify(opening));}
        catch{setStatus('无法暂存课堂邀请，请启用此浏览器的会话存储后再试。');return;}
        setInvitation(opening);
      }
      const next = await start(courseId,opening?.token,opening?.openingProof);
      if(!mounted.current)return;
      onBindRoom(next.session_id,'direct');
      sessionStorage.removeItem(invitationKey);
      setInvitation(null);setRoom(next);setRestoreId(null);
    } catch (err) {
      if(!mounted.current)return;
      if (invitation && err instanceof ApiError && [400,401,403,404,409,410,422].includes(err.status)) {
        sessionStorage.removeItem(invitationKey);setInvitation(null);
        onClearRoom('');setRestoreId(null);
        setStatus('这条邀请已失效或不能用于这节课，请向老师索取新的邀请。');
      } else setStatus(invitation?'连接中断，邀请已保留。点击继续即可恢复原课堂或首次进入。':'无法连接教学服务，请重试。');
    }
    finally {beginning.current=false;setBusy(false);}
  }

  async function record(kind: Attempt['kind'], choice?: Attempt['choice'], confidence?: number, source?: 'local'|'cloud') {
    if (!room || sending.current || micActive.current) return;
    // An unreadable original page must not create a reading_viewed event.
    // Preserve an already sent event's idempotent retry after a lost response.
    if(!pending.current&&(((kind==='continue'||kind==='pupil_audio_played')&&room.activity?.kind==='reading')||((kind==='workbook_attempt'||kind==='workbook_audio_played')&&room.activity?.kind==='workbook')||((kind==='pupil_activity_attempt'||kind==='pupil_activity_audio_played')&&room.activity?.kind==='pupil_activity'))&&!originalPageReady)return;
    sending.current = true;
    stopPlayback();
    stopCamera(); setCamera(false); setBusy(true); setStatus('');
    const attempt = pending.current ?? {event_id:crypto.randomUUID(),...(room.activity ? {activity_id:room.activity.id} : {step_id:'S04'}),kind,choice,confidence,source};
    pending.current = attempt;
    try {
      setRoom(await submit(room.session_id, attempt));
      pending.current = null;
    } catch (err) {
      if (err instanceof Error && err.message === '409') {
        try { setRoom(await restore(room.session_id)); pending.current = null; } catch { /* keep retry */ }
      }
      setStatus(pending.current ? '记录暂未确认。恢复网络后重试，不会重复计分。' : '课堂已同步到最新步骤。');
    } finally {sending.current = false; setBusy(false);}
  }

  const sourceReview=room?.source_review;
  const reviewIdentity=sourceReview&&room?room.session_id+':'+room.phase+':'+sourceReview.question_id:null;
  const reviewing=!!reviewIdentity&&openSourceReview===reviewIdentity;
  const coaching=room?.review_coaching;
  const timedReviewIdentity=room&&coaching?.kind==='timed'&&room.caption_review
    ?room.session_id+':'+coaching.stage+':'+room.caption_review.index:null;
  const reviewingTimed=!!timedReviewIdentity&&openTimedReview===timedReviewIdentity;
  const full = room?.course.flow === 'full';
  const displayedPrompt = room ? roomPrompt(room) : null;
  const pictureOnly = room?.course.flow === 'picture';
  const workflowResult = room?.evidence?.some(e=>e.stage.startsWith('w-'));
  const caption = workflowResult && room?.result === 'physical_correct' ? '镜头识别到目标！本次观察已记录。' :
    workflowResult && room?.result === 'timeout' ? '这次没有识别到目标，未验证实物。' : (pictureOnly || room?.course.customized) && room?.result && /^(picture|transfer)_/.test(room.result) ? ({picture_correct:'答对了！',picture_other:'选了另一张图片。',transfer_correct:'换一张图也认出来了！',transfer_other:'这次选了另一张图。'} as Record<string,string>)[room.result] : room?.result && captions[room.result];

  const cue=useSyncExternalStore(teacherAudio.subscribe,teacherAudio.snapshot);
  const audioOperation=useRef(0);
  const autoNarration=useRef<{sessionId:string;phase:string;readerPage:string|null;operation:number;greetingReady:boolean}|null>(null);
  const [greetingRevision,setGreetingRevision]=useState(0);
  const [narratedSource,setNarratedSource]=useState<string|null>(null);
  function readerPageChanged(status:ReaderPageStatus){
    if(status.identity!==activeReaderPage.current)return;
    // A retry is a new image request, not new permission to speak.
    if(status.state!=='ready'&&autoNarration.current?.readerPage===status.identity)autoNarration.current=null;
    setReaderPageStatus(status);
  }
  const practiceOperation=useRef<number|null>(null);
  const micActive=useRef(false);
  const [micBusy,setMicBusy]=useState(false);
  const [workbookAudioPlaying,setWorkbookAudioPlaying]=useState(false);
  function captureChanged(active:boolean){
    micActive.current=active;
    if(active)stopPlayback();
    setMicBusy(active);
  }
  function stopPractice(){
    if(practiceOperation.current===audioOperation.current)stopPlayback('paused');
  }
  function readPractice(text:string,pace:'normal'|'slow'='normal'){
    if(micActive.current||document.hidden||sending.current)return;
    stopPlayback();
    practiceOperation.current=audioOperation.current;
    void teacherAudio.local(text,pace);
  }
  const [initialGreeting]=useState(()=>initialRoom?takeFamilyGreeting():null);
  const greeting=useRef(initialGreeting);
  function stopPlayback(next:AudioCue='idle') {
    autoNarration.current=null;
    audioOperation.current++;
    practiceOperation.current=null;
    setWorkbookAudioPlaying(false);
    teacherAudio.stop(next);
  }
  useEffect(()=>{
    const pauseHidden = () => {
      if(document.hidden)stopPlayback(activeCue(teacherAudio.snapshot())?'paused':'idle');
    };
    const pausePage = () => {
      stopPlayback(activeCue(teacherAudio.snapshot())?'paused':'idle');
    };
    document.addEventListener('visibilitychange',pauseHidden);
    window.addEventListener('pagehide',pausePage);
    return ()=>{document.removeEventListener('visibilitychange',pauseHidden);
      window.removeEventListener('pagehide',pausePage);stopPlayback();};
  },[room?.session_id,room?.phase]);

  function playWorkbookAudio(){
    const pupil=room?.activity?.kind==='reading';
    const pupilActivity=room?.activity?.kind==='pupil_activity';
    const audio=pupil?room?.activity?.pupil_audio:pupilActivity?room?.activity?.pupil_activity_audio:room?.activity?.workbook_audio;
    if(!room||!room.activity||!audio?.available||
      !originalPageReady||sending.current||micActive.current||document.hidden)return;
    stopPlayback();setStatus('');setWorkbookAudioPlaying(true);
    const operation=audioOperation.current;
    const url='/api/classrooms/'+encodeURIComponent(room.session_id)+(pupil?'/pupil-audio/':pupilActivity?'/pupil-activity-audio/':'/workbook-audio/')+encodeURIComponent(room.activity.id);
    void teacherAudio.play(url).then(outcome=>{
      if(operation!==audioOperation.current)return;
      setWorkbookAudioPlaying(false);
      if(outcome==='finished'&&!document.hidden){
        if(!audio.played)void record(pupil?'pupil_audio_played':pupilActivity?'pupil_activity_audio_played':'workbook_audio_played');
      }else if(outcome==='failed'||outcome==='blocked')setStatus('原音未完整播放，可重新播放或跳过（未验证）。');
    });
  }

  function playListening() {
    if (!room || !isListening(room) || sending.current || micActive.current || document.hidden) return;
    stopPlayback();setStatus('');
    const operation=audioOperation.current;
    const asset=room.activity?.audio_asset_id;
    if(!asset||!/^[-a-z0-9]+$/.test(asset)){
      teacherAudio.stop('failed');return;
    }
    // Only this exact scored clip may unlock the options, on its real end.
    // A greeting, fallback, failed/blocked playback or skip never earns it.
    void teacherAudio.play(classroomAudioUrl(room,asset)).then(outcome=>{
      if (operation!==audioOperation.current) return;
      if(outcome==='finished'&&!isListeningChoice(room))void record('audio_played');
    });
  }

  function speak(){
    if(!room||!displayedPrompt||room.caption_source_missing||room.activity?.kind==='media'||micActive.current||document.hidden||sending.current||
      (currentReaderPage!==null&&!originalPageReady))return;
    if(currentReaderPage)setNarratedSource(currentReaderPage);
    stopPlayback();const operation=audioOperation.current;
    const asset=room.activity?.audio_asset_id;
    const familyCourse=room.course.course_id.startsWith('family-');
    // Private uploaded original reader text must never go to a provider.
    // The immutable rendered page is still the source of truth.
    const privateText=room.activity?.reader_id==='family-pdf'&&'reader_text' in room.activity
      &&typeof room.activity.reader_text==='string'?room.activity.reader_text:null;
    if(room.narration_local_only||room.activity?.reader_id==='family-pdf'){void teacherAudio.local(privateText||displayedPrompt);return;}
    const url=familyCourse&&room.activity?.id?
      '/api/classrooms/'+encodeURIComponent(room.session_id)+'/narration/'+encodeURIComponent(room.activity.id):
      asset&&/^[a-z0-9-]+$/i.test(asset)?classroomAudioUrl(room,asset):null;
    if(!url){void teacherAudio.local(displayedPrompt);return;}
    // An unavailable asset may have a local-device speech fallback. A policy
    // rejection requires a fresh tap: don't pretend it played.
    void teacherAudio.play(url).then(outcome=>{
      if(operation===audioOperation.current&&outcome==='failed'&&familyCourse)
        void teacherAudio.local(displayedPrompt);
    });
  }
  useEffect(()=>{
    const pendingGreeting=greeting.current;greeting.current=null;
    if(room?.activity?.kind==='media'||pendingGreeting&&(!room||room.phase==='done')){stopPlayback();return;}
    // A phase gets one automatic attempt. The welcome may already be playing;
    // source narration waits for BOTH its completion and the exact decoded page.
    if(!room||(!pendingGreeting&&!room.course.course_id.startsWith('family-'))||
      room.phase==='done'||!displayedPrompt||document.hidden)return;
    const ticket={sessionId:room.session_id,phase:room.phase,readerPage:currentReaderPage,
      operation:audioOperation.current,greetingReady:!pendingGreeting};
    autoNarration.current=ticket;
    if(pendingGreeting)void pendingGreeting.then(()=>{
      if(autoNarration.current!==ticket)return;
      ticket.greetingReady=true;setGreetingRevision(n=>n+1);
    });
    return()=>{if(autoNarration.current===ticket)autoNarration.current=null;};
  },[room?.session_id,room?.phase]);

  useEffect(()=>{
    const ticket=autoNarration.current;
    if(!ticket||ticket.sessionId!==room?.session_id||ticket.phase!==room?.phase||ticket.readerPage!==currentReaderPage)return;
    if(ticket.operation!==audioOperation.current||document.hidden||reviewing||reviewingTimed||
      (readerPageStatus?.identity===ticket.readerPage&&readerPageStatus?.state==='failed')){
      autoNarration.current=null;return;
    }
    if(!ticket.greetingReady||(ticket.readerPage!==null&&!originalPageReady))return;
    // Consume before attempting playback: a blocked/failed/late voice needs a
    // deliberate replay, not a retry driven by a later render or voice event.
    autoNarration.current=null;
    speak();
  },[room?.session_id,room?.phase,currentReaderPage,readerPageStatus,originalPageReady,greetingRevision,reviewing,reviewingTimed]);

  async function enableCamera() {
    if (!room || cameraRequested.current || pending.current) return;
    cameraRequested.current = true;
    const target = room.activity?.kind==='vision' ? room.activity.target : 'ball';
    const unitObject=room.activity?.unit_object;
    if (!isUnitObjectTarget(target)||(unitObject?unitObject.word!==unitObjectWords[target]:!isVisionTarget(target))) {
      setStatus('当前识别目标不受支持，将跳过识别。');
      await record('camera_unavailable'); return;
    }
    const token = ++generation.current;
    setCamera(true); setStatus(room.activity?.unit_object?'请允许本地摄像头，画面不会上传；也可以跳过。':'请允许使用摄像头，也可以直接用图片继续。');
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !window.Worker || !window.createImageBitmap) {
      await record('camera_unavailable'); return;
    }
    try {
      const selected = await navigator.mediaDevices.getUserMedia({
        audio:false,
        video:{facingMode:{ideal:'environment'},width:{ideal:640},height:{ideal:480}},
      });
      if (token !== generation.current) {selected.getTracks().forEach(t=>t.stop()); return;}
      stream.current = selected;
      setStatus('正在加载本地识别模型…');
      const startupDeadline = performance.now() + cameraStartupMs;
      const startupExpired = () => {
        if (token === generation.current) void record('camera_unavailable');
      };
      // A stalled video, import, WASM resolver or detector must not keep the
      // camera open forever. A late grant/model is disposed by its generation.
      timer.current = setTimeout(startupExpired, cameraStartupMs);
      const startupCurrent = () => {
        if (token !== generation.current) return false;
        if (performance.now() >= startupDeadline) {
          startupExpired();
          return false;
        }
        return true;
      };
      const v = video.current;
      if (!v) throw new Error('No video element');
      v.srcObject = selected;
      await v.play();
      if (!startupCurrent()) return;
      const absoluteModel=new URL(modelURL,location.href);
      const absoluteWasm=new URL(wasmURL,location.href);
      if(absoluteModel.origin!==location.origin||absoluteWasm.origin!==location.origin)throw new Error('Local assets must be same-origin');
      const model=new LocalVisionWorker(new URL(import.meta.env.BASE_URL+'vendor/vision-worker.js',location.href).href);
      detector.current=model;
      await model.start(absoluteModel.href,absoluteWasm.href);
      if(!startupCurrent())return;
      if(timer.current!==null)clearTimeout(timer.current);
      timer.current=null;
      setCameraReady(true);
      // The child's answer window begins only after the detector is ready.
      setStatus('把'+unitVisionTargets[target].label+'举到镜头前。'+(room.activity?.kind==='vision'?'也可以跳过识别。':'也可以随时切到图片。'));
      const deadline = performance.now() + 1000 * room.course.timeout_seconds;
      let hold:VisionHold|null=null,lastFrame=-1,lastPresented=-1,lastFreshAt=performance.now(),weakTarget=0;
      const label=unitVisionTargets[target].label;
      const resetAlternative=()=>{cameraAlternative.current=null;setOtherReady(false);};
      const guides={search:'把'+label+'放进镜头中央的框里。',move:'把物品移到框中央，靠近一些，别挡住它。',one:'一次只举一个物品，让 Momo 看清楚。',clear:'Momo 还没看清，稳稳举住试试。'};
      const finishUnverified=()=>{
        if(room.course.customized&&weakTarget>0)void record('vision',target,weakTarget,'local');
        else void record('timeout');
      };
      const slowGuide='设备识别较慢，Momo 暂时没看清。'+(room.activity?.kind==='vision'?'也可以跳过识别。':'也可以用图片继续。');
      // This deadline is independent of the worker and the frame-capture
      // promise. A stalled inference must never prolong the camera session.
      cameraDeadlineTimer.current=setTimeout(()=>{
        if(token===generation.current)finishUnverified();
      },Math.max(0,deadline-performance.now()));
      const sample=async()=>{
        if(token!==generation.current)return;
        const now=performance.now();
        if(now>=deadline){finishUnverified();return;}
        try {
          const presented=v.getVideoPlaybackQuality?.().totalVideoFrames;
          if(v.readyState>=2&&v.currentTime>lastFrame&&(presented===undefined||presented>lastPresented)){
            const gap=now-lastFreshAt;
            lastFrame=v.currentTime;lastPresented=presented??lastPresented;lastFreshAt=now;
            // One snapshot in flight. Capture time (not worker wall clock)
            // is the evidence time; close an orphaned snapshot on cancellation.
            const bitmap=await createImageBitmap(v);
            if(token!==generation.current){bitmap.close();return;}
            const captured=visionTiming(now,performance.now(),deadline);
            if(captured.kind==='deadline'){bitmap.close();finishUnverified();return;}
            if(captured.kind==='stale'){
              bitmap.close();hold=null;resetAlternative();setCameraGuide(slowGuide);
              timer.current=setTimeout(sample,captured.delayMs);return;
            }
            const width=bitmap.width,height=bitmap.height;
            const {detections}=await model.detect(bitmap,now);
            if(token!==generation.current)return;
            const timing=visionTiming(now,performance.now(),deadline);
            if(timing.kind==='deadline'){finishUnverified();return;}
            if(timing.kind==='stale'){
              hold=null;resetAlternative();setCameraGuide(slowGuide);
              timer.current=setTimeout(sample,timing.delayMs);return;
            }
            const frame=observeVisionFrame(detections,target,Boolean(room.course.customized&&!room.activity?.unit_object),width,height);
            const classified=visionTiming(now,performance.now(),deadline);
            if(classified.kind==='deadline'){finishUnverified();return;}
            if(classified.kind==='stale'){
              hold=null;resetAlternative();setCameraGuide(slowGuide);
              timer.current=setTimeout(sample,classified.delayMs);return;
            }
            hold=holdVisionFrame(hold,frame,now);
            if(frame.kind==='guide'){
              weakTarget=Math.max(weakTarget,frame.weak);
              resetAlternative();setCameraGuide(guides[frame.reason]);
            }else if(stableVisionHold(hold)){
              if(hold.candidate.choice===target){void record('vision',target,hold.confidence,'local');return;}
              // Another object may be background scenery rather than the child's
              // answer. A fresh, explicit confirmation is needed for that branch.
              cameraAlternative.current={generation:token,confidence:hold.confidence,observedAt:hold.lastAt,deadline};
              setOtherReady(true);setCameraGuide('Momo 看到了别的物品。再找找'+label+'吧！');
            }else{
              resetAlternative();setCameraGuide(gap>visionFreshMs?slowGuide:'稳稳举住，Momo 正在看…');
            }
          }else if(now-lastFreshAt>visionFreshMs){
            hold=null;resetAlternative();setCameraGuide('镜头画面暂时没有更新，请重新举起物品。');
          }
          const timing=visionTiming(now,performance.now(),deadline);
          if(timing.kind==='deadline'){finishUnverified();return;}
          timer.current=setTimeout(sample,timing.delayMs);
        } catch {if(token===generation.current)void record('camera_unavailable');}
      };
      sample();
    } catch {if (token === generation.current) void record('camera_unavailable');}
  }

  const sourceCoach=room?.activity&&(room.activity.kind==='reading'||room.activity.kind==='workbook'||room.activity.kind==='pupil_activity')&&originalPageReady&&!pending.current?
    <SourceCoach key={'source-coach:'+room.session_id+':'+room.activity.id} sessionId={room.session_id} activityId={room.activity.id}
      sourceMode={room.activity.kind} disabled={busy} vocabulary={room.activity.kind==='reading'?room.activity.reader_vocabulary:undefined}
      approvedPrompt={room.activity.kind==='reading'&&'reader_text' in room.activity&&typeof room.activity.reader_text==='string'?room.activity.reader_text:''}
      onRead={readPractice} onStopRead={stopPractice} onPauseTeacher={()=>stopPlayback('paused')} onCaptureChange={captureChanged}/>:null;

  return <main className="classroom-page">
    <header><span className="class-brand">STUDY FOR BABY</span><nav><a href="?mode=studio">教研工作台</a> · <a href="?mode=family" onClick={e=>{e.preventDefault();stopCamera();setCamera(false);onFamily();}}>家长端</a></nav></header>
    <section className="card class-surface">
      <div className="class-banner"><div><span className="class-kicker">{room ? (room.phase==='done' ? '课堂回顾' : '英语练习') : '英语小课堂'}</span>
      <h1>{room?.course.title ?? (room ? 'My Toys' : invitation || pilot ? '课堂入口' : '选一节课')}</h1>{!room && <p>听一听、看一看，选一节课开始吧。</p>}</div>
      {!room && <div className="class-welcome-owl"><TeacherAvatar action="wave"/></div>}</div>
      <div className="class-body">
      {!room ? <>
        {restoring && <p>正在恢复…</p>}
        {restoreId && !restoring && <button onClick={retryRestore} disabled={busy}>重试恢复原课堂</button>}
        {invitation && <p>{busy?'正在连接老师的课堂…':invitation.openingProof?'上次连接未完成，可继续原邀请。':'你收到了老师的邀请。'}</p>}
        {invitation && <button onClick={()=>begin(invitation.courseId)} disabled={busy || restoring}>{busy?'正在连接…':invitation.openingProof?'继续受邀课堂':'进入受邀课堂'}</button>}
        {!invitation && pilot && !restoreId && !restoring && <p>请使用老师发来的课堂邀请链接。</p>}
        {!invitation && catalogError && <p>课程列表加载失败。 <button className="secondary" onClick={retryCatalog}>重试加载课程</button></p>}
        {courses && courses.length === 0 && <p>暂无已发布课程。</p>}
        <div className="class-course-grid">{courses?.map(course=><button className="class-course" key={course.course_id} onClick={()=>begin(course.course_id)}
          disabled={busy || restoring}>{restoreId ? '开始新课堂：' : ''}{course.title}</button>)}</div>
      </> : <>
        {reviewing&&sourceReview?<><div className="class-instruction"><TeacherAvatar action="show" cue={cue}/><p role="status">{cueLabel(cue,'一起找答案，不计分。',false)}</p></div>
          <ReaderSourceReview key={reviewIdentity} room={room} source={sourceReview}
            onSpeak={()=>{stopPlayback();void teacherAudio.local(sourceReview.reader_text);}}
            onClose={()=>{stopPlayback();setReaderPageStatus(null);setOpenSourceReview(null);}}/></>:reviewingTimed&&room.caption_review?<section className="studio-current" aria-label="Momo 错题陪讲">
        <TeacherAvatar action="show" cue={cue}/>
        <h2>和 Momo 回顾刚才的题</h2>
        <p>再读一遍刚才题目的审核依据，找一找线索。这次回顾不计分。</p>
        <p>{(room.timed_source_kind==='scene'||room.timed_source_kind==='image')?'画面依据':room.timed_source_kind==='transcript'?'转写依据':'原字幕依据'}{room.timed_source_kind!=="image"&&" · "+(room.caption_review.start_ms/1000).toFixed(3)+"–"+(room.caption_review.end_ms/1000).toFixed(3)+" 秒"}</p>
        {(room.timed_source_kind==='scene'||room.timed_source_kind==='image')&&<ReviewedScene key={room.caption_review.index} room={room} cue={room.caption_review}/>}
        <p lang="en">{room.caption_review.text}</p>
        <small>{(room.timed_source_kind==='scene'||room.timed_source_kind==='image')?(room.timed_source_kind==='image'?'家长审核的原图与描述，不是机器视觉识别。':'家长审核的原视频画面与描述，不是机器视觉识别。'):'依据来自家长审核的文本，不代表验证了发音或画面。'}</small>
        <div className="actions"><button className="secondary" onClick={()=>readPractice(room.caption_review!.text)}>听 Momo 读这一段</button>
          <button onClick={()=>{stopPlayback();setOpenTimedReview(null);}}>返回课堂（不计分）</button></div>
        </section>:<>
        {!((room.activity?.unit_scenes?.length||room.activity?.unit_caption_count||room.activity?.unit_voice_count)&&!pending.current)&&<div className="class-instruction"><TeacherAvatar action={room.caption_source_missing?"show":room.result?.endsWith("_correct") ? "celebrate" : room.activity?.teacher_action} waiting={cameraReady||workbookAudioPlaying||micBusy||room.activity?.kind==='speaking'||isListeningChoice(room)} cue={micBusy||workbookAudioPlaying?'idle':cue} scored={isListening(room)}/><div className="class-question"><span className="class-lesson-label" role="status">{cueLabel(micBusy||workbookAudioPlaying?'idle':cue,workbookAudioPlaying?'正在播放教材原音':micBusy?'Momo 在等你说':room.phase==='done'?'我们做完啦':room.caption_source_missing?((room.timed_source_kind==='scene'||room.timed_source_kind==='image')?'本次画面未验证':room.timed_source_kind==='transcript'?'本次转写未验证':'本次字幕未验证'):isListening(room)&&!isListeningChoice(room)?'先听 Momo 读':room.activity?.kind==='reading'?'读完这页，继续':'轮到你啦',isListening(room))}</span>
        {displayedPrompt && !room.caption_source_missing && room.activity?.kind!=='media' && (room.phase !== 'done' || !full) && <>
          <p className="prompt" lang="en">{room.activity?.kind==='reading'?'Read along with Momo.':displayedPrompt}</p>
          <button className="secondary" disabled={workbookAudioPlaying||micBusy||busy||(currentReaderPage!==null&&!originalPageReady)} onClick={speak}>{room.activity?.pupil_activity_audio?'听 Momo 读题（非原音）':currentReaderPage!==null&&narratedSource!==currentReaderPage?'播放英语':cue==='blocked'?'听 Momo 说':activeCue(cue)?'重新播放':cue==='finished'||cue==='paused'?'再听一次':'播放英语'}</button>
          {currentReaderPage!==null&&!originalPageReady&&<small>原页显示后才带读。</small>}
        </>}
        {!displayedPrompt && !room.caption_source_missing && room.phase !== 'done' && <p className="class-question-copy">{isListening(room) ? (isListeningChoice(room) ? '你听到了哪一个？' : '先听 Momo 老师说一句。') : '准备好就开始吧！'}</p>}
        </div></div>}
        {sourceReview&&reviewIdentity&&!pending.current&&<div className="class-feedback">
          <p>{room.feedback||'我们一起看看刚才的原书依据。'}</p>
          {coaching?.kind==='reader'&&<p role="status">Momo：刚才这道题仍需练习。我们回到原书找线索吧，不再计分。</p>}
          <button disabled={busy} className="secondary" onClick={()=>{stopPlayback();setReaderPageStatus(null);setOpenSourceReview(reviewIdentity);}}>和 Momo 回看原书第 {sourceReview.page} 页</button>
        </div>}
        {room.activity?.kind==='media'&&!pending.current?<OriginalMedia key={room.session_id+':'+room.phase}
          room={room} busy={busy} onStopPlayback={()=>stopPlayback()} onReadCaption={text=>{stopPlayback();void teacherAudio.local(text);}} onContinue={()=>record('continue')} onSkip={()=>record('media_skip')}/>:
          <StageVisual room={room} onReaderStatus={readerPageChanged}/>}
        {!room.caption_source_missing && caption && <p className={'class-feedback'+(/uncertain|timeout|unavailable|other/.test(room.result ?? '') ? ' is-uncertain' : '')} role="status">{caption}</p>}
        {isListening(room) && !pending.current && <>
          <p>{!isListeningChoice(room) ? '先听完，再选图。' : '请选一张图。也可以再听一次。'}</p>
          <div className="actions">
            <button disabled={busy} onClick={playListening}>{!isListeningChoice(room) ? '播放题目' : '重播题目'}</button>
            <button disabled={busy} className="secondary" onClick={()=>record('audio_fallback')}>跳过听音题</button>
          </div>
          {isListeningChoice(room) && <Choices room={room} disabled={busy} choose={id=>record('listening',id)}/>}
        </>}
        {room.activity?.kind === 'demo' && room.phase !== 'demo' && !pending.current && <button disabled={busy} onClick={()=>record('continue')}>继续</button>}
        {room.activity?.kind === 'reading' && !pending.current && <>
          {room.activity.pupil_audio&&<section className="studio-current" aria-label="学生用书原音">
            <strong>学生用书原音 · {room.activity.pupil_audio.track_label}</strong>
            <p>{room.activity.pupil_audio.played?'原音已完整播放（不代表听懂）。':room.activity.pupil_audio.skipped?'原音未验证，可正常带读原页。':room.activity.pupil_audio.available?'先听原版录音，也可以明确跳过后跟读原书。':'原音未提供或固定文件不可用，请跳过原音，继续带读原书。'}</p>
            <div className="actions">{room.activity.pupil_audio.available&&<button disabled={busy||micBusy||!originalPageReady} onClick={workbookAudioPlaying?()=>stopPlayback('paused'):playWorkbookAudio}>{workbookAudioPlaying?'停止学生用书原音':room.activity.pupil_audio.played?'重听学生用书原音':'播放学生用书原音'}</button>}
            {!room.activity.pupil_audio.played&&!room.activity.pupil_audio.skipped&&<button className="secondary" disabled={busy||micBusy} onClick={()=>record('pupil_audio_skip')}>跳过学生用书原音（未验证）</button>}</div>
          </section>}
          {sourceCoach}
          <button disabled={busy||micBusy||workbookAudioPlaying||!originalPageReady||!!room.activity.pupil_audio&&!room.activity.pupil_audio.played&&!room.activity.pupil_audio.skipped} onClick={()=>record('continue')}>读完这一页，继续</button>
        </>}
        {room.activity?.kind==='pupil_activity'&&!pending.current&&<section className="studio-current" aria-label="学生用书课堂原题陪伴">
          <strong>课堂原题 {room.pupil_activity_progress?.index} / {room.pupil_activity_progress?.total}</strong>
          <p>在学生用书原页上找到这道题，和 Momo 一起做。原题尝试不自动评分。</p>
          {room.activity.pupil_activity_audio&&<section aria-label="课堂原题听音">
            <strong>课堂原题原音 · {room.activity.pupil_activity_audio.track_label}</strong>
            {room.activity.pupil_activity_audio.available?<><p>{room.activity.pupil_activity_audio.played?'原音已完整播放（不代表听懂），可重听。':'先完整播放这道原题的对应原音。'}</p>
            <button type="button" disabled={busy||micBusy||!originalPageReady} onClick={workbookAudioPlaying?()=>stopPlayback('paused'):playWorkbookAudio}>{workbookAudioPlaying?'停止课堂原题原音':room.activity.pupil_activity_audio.played?'重听课堂原题原音':'播放课堂原题原音'}</button></>:<p role="status">对应原音未提供或固定文件不可用，本题只能跳过（未验证）。</p>}
          </section>}
          {originalPageReady&&room.activity.workbook_hint&&<details key={'pupil-hint:'+room.session_id+':'+room.phase}><summary>需要 Momo 的提示？</summary>
            <p lang="en">{room.activity.workbook_hint}</p>
            <button className="secondary" disabled={busy||micBusy||workbookAudioPlaying} onClick={()=>{stopPlayback();void teacherAudio.local(room.activity!.workbook_hint!);}}>听 Momo 提示</button>
          </details>}
          {sourceCoach}
          <div className="actions">
            <button disabled={busy||micBusy||workbookAudioPlaying||!originalPageReady||!!room.activity.pupil_activity_audio&&(!room.activity.pupil_activity_audio.available||!room.activity.pupil_activity_audio.played)} onClick={()=>record('pupil_activity_attempt')}>课堂原题我尝试了（未评分）</button>
            <button className="secondary" disabled={busy||micBusy} onClick={()=>record('pupil_activity_skip')}>跳过课堂原题（未验证）</button>
          </div>
        </section>}
        {room.activity?.kind==='workbook'&&!pending.current&&<section className="studio-current" aria-label="原练习册陪伴">
          {room.workbook_progress&&<strong>原练习册第 {room.workbook_progress.index} / {room.workbook_progress.total} 题</strong>}
          <p>找到原练习册上的这道题，在书上或纸上做。Momo 陪着你；本次不自动评分。</p>
          {room.activity.workbook_audio&&<section aria-label="原练习册听音">
            <strong>原音 · {room.activity.workbook_audio.track_label}</strong>
            {room.activity.workbook_audio.available?<>
              <p>{room.activity.workbook_audio.played?'原音已完整播放（不代表听懂），可重听或报告已尝试。':'先完整播放对应原音，再报告尝试。'}</p>
              <button type="button" disabled={busy||micBusy||!originalPageReady} onClick={workbookAudioPlaying?()=>stopPlayback('paused'):playWorkbookAudio}>
                {workbookAudioPlaying?'停止原音':room.activity.workbook_audio.played?'重听原音':'播放原音'}
              </button>
            </>:<p role="status">对应原音未提供或固定文件不可用。本题只能跳过（未验证）。</p>}
          </section>}

          {originalPageReady&&room.activity.workbook_hint&&<details key={'workbook-hint:'+room.session_id+':'+room.phase}><summary>需要 Momo 的提示？</summary>
            <p lang="en">{room.activity.workbook_hint}</p>
            <button className="secondary" disabled={busy||micBusy||workbookAudioPlaying} onClick={()=>{stopPlayback();void teacherAudio.local(room.activity!.workbook_hint!);}}>听 Momo 提示</button>
          </details>}
          {sourceCoach}
          <div className="actions">
            <button disabled={busy||micBusy||workbookAudioPlaying||!originalPageReady||!!room.activity.workbook_audio&&(!room.activity.workbook_audio.available||!room.activity.workbook_audio.played)} onClick={()=>record('workbook_attempt')}>我尝试了（未评分）</button>
            <button className="secondary" disabled={busy||micBusy} onClick={()=>record('workbook_skip')}>跳过或无法打开（未验证）</button>
          </div>
        </section>}
        {(room.workbook_course||room.reading_check_progress)&&room.activity?.kind==='comprehension'&&!pending.current&&<button className="secondary" disabled={busy||micBusy} onClick={()=>record('comprehension_skip')}>暂不回答（未验证）</button>}
        {!room.caption_source_missing&&room.activity?.kind === 'exercise'&&<p>课后练习 · 根据故事回答</p>}
        {!room.caption_source_missing&&room.activity?.kind === 'comprehension'&&<p>{room.reading_check_progress?.index?'理解检查第 '+room.reading_check_progress.index+' / '+room.reading_check_progress.total+' 题':'理解检查'} · 想一想刚才读过的内容</p>}
        {room.review_guidance?.current_focus&&!pending.current&&!room.caption_source_missing&&
          <p role="status" className="class-feedback">Momo：这一步上次需要练习。慢慢想，先自己试一试，再一起核对。</p>}
        {!room.caption_source_missing&&(['picture','letter','comprehension','exercise'].includes(room.activity?.kind||'')) && room.phase !== 'picture' && room.phase !== 'transfer' && !pending.current &&
          <Choices room={room} disabled={busy||micBusy} choose={id=>record('picture',id)}/>}
        {!room.caption_source_missing&&room.activity&&['comprehension','exercise'].includes(room.activity.kind||'')&&!pending.current&&
          <SpeechPanel key={'choice-speech:'+room.session_id+':'+room.activity.id} sessionId={room.session_id} activityId={room.activity.id}
            approvedPrompt={room.activity.prompt??''} choiceOptions={room.activity.options} onChoice={id=>record('picture',id)} disabled={busy}
            onRead={readPractice} onStopRead={stopPractice} onPauseTeacher={()=>stopPlayback('paused')} onCaptureChange={captureChanged}/>}
        {room.activity?.kind === 'speaking' && <div className="actions">
          <SpeechPanel key={room.session_id+':'+room.activity.id} sessionId={room.session_id} activityId={room.activity.id} approvedPrompt={room.activity.prompt??''} disabled={busy}
            onRead={readPractice} onStopRead={stopPractice} onPauseTeacher={()=>stopPlayback('paused')} onCaptureChange={captureChanged}
            onTranscript={()=>record('practice_done')}/>
          <button disabled={busy||micBusy} onClick={()=>record('practice_done')}>我练习了</button>
          <button disabled={busy||micBusy} onClick={()=>record('practice_skip')}>跳过跟读</button>
        </div>}
        {room.phase === 'demo' && !pending.current && <div className="actions">
          <button disabled={busy} onClick={()=>record('continue')}>{room.activity ? '继续' : '我看好了，去找球'}</button>
        </div>}
        {room.activity?.unit_object&&!pending.current&&<p className="camera-tip">原书 PDF 第 {room.activity.unit_object.page} 页 · <span lang="en">{room.activity.unit_object.word}</span>。仅在设备上识别，不上传画面，不计分。</p>}
        <div className={camera?'camera-frame':'hidden'}>
          <video ref={video} className="camera" muted autoPlay playsInline />
          {cameraReady&&<div className={'camera-guide'+(otherReady?' is-retry':'')} aria-hidden="true"/>}
        </div>
        {cameraReady&&cameraGuide&&<p className="camera-tip" role="status">{cameraGuide}</p>}
        {cameraReady&&otherReady&&<button type="button" className="secondary" onClick={()=>{
          const seen=cameraAlternative.current;
          const now=performance.now();
          if(!seen||seen.generation!==generation.current||now>=seen.deadline||now-seen.observedAt>=visionFreshMs){
            cameraAlternative.current=null;setOtherReady(false);setCameraGuide('Momo 暂时没看清，请把物品重新举到框里。');return;
          }
          void record('vision','other',seen.confidence,'local');
        }}>确认这是我找到的其他物品</button>}
        {!room.activity?.unit_object && (room.phase==='vision'||(room.activity?.kind==='vision'&&room.activity.target==='ball')) && cameraReady &&
          <VisionAssist key={room.session_id+':'+room.phase} sessionId={room.session_id} video={video}
            onObservation={(label,confidence)=>record('vision',label==='ball'?'ball':'other',confidence,'cloud')}/>}
        {(room.phase === 'vision' || room.activity?.kind === 'vision') && !pending.current && <div className="actions">
          <button onClick={enableCamera} disabled={busy || camera}>打开摄像头</button>
          {camera && <button className="secondary" onClick={()=>{stopCamera();setCamera(false);setStatus('摄像头已停止。');}}>停止摄像头</button>}
          <button className="secondary" disabled={busy} onClick={()=>record('camera_unavailable')}>{room.activity?.kind==='vision'?'跳过识别，继续':'用图片继续'}</button>
        </div>}
        {(room.phase === 'picture' || room.phase === 'transfer') && !pending.current &&
          <Choices room={room} disabled={busy} choose={id=>record(room.phase === 'transfer' ? 'transfer' : 'picture',id)}/>}
        {room.caption_source_missing&&!pending.current&&<div className="studio-current"><p>原素材曾跳过，本次不进行独立{(room.timed_source_kind==="scene"||room.timed_source_kind==="image")?'画面':room.timed_source_kind==="transcript"?'转写':'字幕'}理解检查。</p>
          <button disabled={busy} onClick={()=>record('media_skip')}>{(room.timed_source_kind==="scene"||room.timed_source_kind==="image")?'结束本次课堂（画面未验证）':room.timed_source_kind==="transcript"?'结束本次课堂（转写未验证）':'结束本次课堂（字幕未验证）'}</button></div>}
        {room.feedback&&!sourceReview&&<p className="status" role="status">{room.feedback}</p>}
        {coaching?.kind==='timed'&&timedReviewIdentity&&!pending.current&&<aside className="studio-current" aria-label="Momo 错题陪讲邀请">
          <p role="status">Momo：刚才这道题仍需练习。我们回到刚才的依据找线索吧，不再计分。</p>
          <button disabled={busy||micBusy} className="secondary" onClick={()=>{stopPlayback();setOpenTimedReview(timedReviewIdentity);}}>和 Momo 回顾刚才的题</button>
        </aside>}
        {coaching?.kind==='unavailable'&&<p role="status">原素材暂不可用，先继续课堂；恢复原素材后可以回看。不会增加新成绩。</p>}
        {room.caption_review&&coaching?.kind!=='timed'&&<aside className="studio-current" aria-label={(room.timed_source_kind==="scene"||room.timed_source_kind==="image")?"本题画面依据":room.timed_source_kind==="transcript"?"本题转写依据":"本题字幕依据"}>
          <strong>刚才问题的{(room.timed_source_kind==="scene"||room.timed_source_kind==="image")?'画面依据':room.timed_source_kind==="transcript"?'转写依据':'原字幕依据'}{room.timed_source_kind!=="image"&&" · "+(room.caption_review.start_ms/1000).toFixed(3)+"–"+(room.caption_review.end_ms/1000).toFixed(3)+" 秒"}</strong>
          {(room.timed_source_kind==='scene'||room.timed_source_kind==='image')&&<ReviewedScene key={room.caption_review.index} room={room} cue={room.caption_review}/>}
        <p lang="en">{room.caption_review.text}</p><small>{(room.timed_source_kind==="scene"||room.timed_source_kind==="image")?(room.timed_source_kind==='image'?'家长审核的原图与描述，不是机器视觉识别。':'家长审核的原视频画面与描述，不是机器视觉识别。'):'这是家长审核的'+(room.timed_source_kind==="transcript"?'离线语音转写文字':'字幕')+'，不代表已验证发音或画面。'}</small>
        </aside>}
        {room.phase === 'done' && (full || pictureOnly) && <Takeaways room={room} />}
        {pending.current && <button disabled={busy} onClick={()=>record(pending.current!.kind)}>重试发送结果</button>}
        {room.phase === 'done' && room.course.course_id.startsWith('family-')&&<a className="secondary" href="?mode=family&tab=learning" onClick={e=>{e.preventDefault();onFamily(true);}}>回家长端查看学习记录</a>}
        {room.phase === 'done' && pilot === false && !room.course.course_id.startsWith('family-')&&<button className="secondary" onClick={()=>begin(room.course.course_id)} disabled={busy}>再玩一次</button>}
        {room.phase === 'done' && pilot === false && !room.course.course_id.startsWith('family-')&&<button className="secondary" disabled={busy} onClick={()=>{onClearRoom(room.session_id);setRoom(null);}}>选其他课程</button>}
        </>}
        <footer>课程 V{room.course.version} · 默认镜头识别在设备本地；录音及可选云端媒体仅在本次明确授权后传输</footer>
      </>}
      {status && <p aria-live="polite" className="status">{status}</p>}
      </div>
    </section>
  </main>;
}

type View={mode:string|null;entry:ClassroomHistory|null;initialRoom:Classroom|null;allowLegacy:boolean;revision:number};
function Root(){
  const revision=useRef(0);
  function currentView(traversal:boolean):View{
    const mode=new URLSearchParams(location.search).get('mode');
    let entry=readClassroomHistory(history.state);
    // A legacy null entry reached by Back/Forward has no reliable room identity.
    // It must not use another room's tab-wide compatibility pointer.
    if(!mode&&traversal&&!entry){
      entry={sfb:'lobby'};history.replaceState(entry,'',location.pathname+location.search+location.hash);
    }
    return {mode,entry,initialRoom:null,allowLegacy:!traversal&&history.state===null,revision:revision.current};
  }
  const [view,setView]=useState<View>(()=>currentView(
    (performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming|undefined)?.type==='back_forward'));
  useEffect(()=>{
    const read=()=>{revision.current++;setView(currentView(true));};
    window.addEventListener('popstate',read);
    return()=>window.removeEventListener('popstate',read);
  },[]);
  const mode=view.mode;
  const teacherMode=mode&&['admin','studio','knowledge','materials','reviews','analytics','family-admin'].includes(mode);
  function enterRoom(room:Classroom){
    if(view.revision!==revision.current)return;
    // Keep the parent's gesture greeting in the same document. Save only
    // room ID/source on this entry, not the cookie, snapshot or learner data.
    sessionStorage.removeItem(invitationKey);
    sessionStorage.setItem(sessionKey,room.session_id);
    const entry=roomHistory(room.session_id,'family');
    history.pushState(entry,'',location.pathname);
    setView({mode:null,entry,initialRoom:room,allowLegacy:false,revision:++revision.current});
  }
  function openFamily(learning=false){
    if(view.revision!==revision.current)return;
    history.pushState(null,'',location.pathname+'?mode=family'+(learning?'&tab=learning':''));
    setView({mode:'family',entry:null,initialRoom:null,allowLegacy:false,revision:++revision.current});
  }
  function bindRoom(id:string,source:RoomHistory['source']){
    if(view.revision!==revision.current)return;
    sessionStorage.setItem(sessionKey,id);
    history.replaceState(roomHistory(id,source),'',location.pathname+location.search);
  }
  function clearRoom(id:string){
    if(view.revision!==revision.current)return;
    if(sessionStorage.getItem(sessionKey)===id)sessionStorage.removeItem(sessionKey);
    history.replaceState({sfb:'lobby'},'',location.pathname+location.search);
  }
  function missingRoom(id:string,source:RoomHistory['source']){
    if(view.revision!==revision.current)return;
    if(source!=='family'){clearRoom(id);return;}
    if(sessionStorage.getItem(sessionKey)===id)sessionStorage.removeItem(sessionKey);
    const entry={sfb:'unavailable'} as const;
    history.replaceState(entry,'',location.pathname+'?mode=family&tab=learning');
    setView({mode:'family',entry,initialRoom:null,allowLegacy:false,revision:++revision.current});
  }
  if(mode==='family')return <Family key={view.revision} initialNotice={view.entry?.sfb==='unavailable'?unavailableRoomNotice:''} onClassroom={enterRoom}/>;
  if(mode==='review')return <ReviewDesk/>;
  if(!teacherMode)return <App key={view.revision} initialRoom={view.initialRoom} entry={view.entry} allowLegacy={view.allowLegacy}
    onFamily={openFamily} onBindRoom={bindRoom} onMissingRoom={missingRoom} onClearRoom={clearRoom}/>;
  const content=mode==='studio' ? <Studio embedded/> : mode==='knowledge' ? <KnowledgeCenter embedded/> :
    mode==='analytics' ? <Analytics embedded/> : mode==='materials' ? <Materials editorKey=""/> :
    mode==='reviews' ? <TeacherReviewList editorKey=""/> :
    mode==='family-admin' ? <FamilyProvision editorKey=""/> : <AdminHome/>;
  return <TeacherShell mode={mode!}>{content}</TeacherShell>;
}
createRoot(document.getElementById('root')!).render(<Root/>);
