import {useEffect,useRef,useState,useSyncExternalStore,type RefObject} from 'react';
import {coachIntent,coachReply,sourceCoachReply,sourcePassages,sourceVoiceRequestIntent,guidedCoachIntent,guidedCoachReply,vocabularyIntent,vocabularyReply,type VocabularyCue,type SourceCoachMode,type CoachAction,type CoachPace,type CoachReply} from './speaking-coach';
import {spokenChoice} from './spoken-choice';
import {pageConversationPlan,startPageConversation,advancePageConversation,pausePageConversation,conversationLabels,conversationHint,type PageConversation,type PageConversationPlan} from './page-conversation';
import {teacherAudio} from './teacher-audio';
import {TeacherAvatar} from './teacher-avatar';
import {createNativeRecorder,nativeRecordingMime,supportedNativeFormats} from './native-recording-format';
import {monitorVoiceTurn} from './voice-turn-end';

type SpeechPanelProps={
  sessionId:string;activityId:string;approvedPrompt:string;onTranscript?:(value:string)=>void;
  choiceOptions?:readonly {id:string;label:string}[];onChoice?:(id:string)=>void;
  sourceMode?:SourceCoachMode;disabled?:boolean;initialGuided?:boolean;conversationPlan?:PageConversationPlan;onCloseConversation?:()=>void;vocabulary?:readonly VocabularyCue[];
  onRead:(text:string,pace?:CoachPace)=>void;onStopRead:()=>void;onPauseTeacher:()=>void;onCaptureChange:(active:boolean)=>void
};

function GuidedTeacher({waiting}:{waiting:boolean}){
  const cue=useSyncExternalStore(teacherAudio.subscribe,teacherAudio.snapshot);
  return <div className="guided-reading-teacher" aria-hidden="true"><TeacherAvatar action="show" waiting={waiting} cue={cue}/></div>;
}

export function SourceCoach(props:SpeechPanelProps & {sourceMode:SourceCoachMode}) {
  const [open,setOpen]=useState<'help'|'guided'|'conversation'|null>(null);
  const passages=props.sourceMode==='reading'?sourcePassages(props.approvedPrompt):[];
  const conversationPlan=props.sourceMode==='reading'?pageConversationPlan(props.approvedPrompt,passages,props.vocabulary??[]):null;
  return <section className="studio-current" aria-label="原书课堂互动">
    <div className="coach-actions source-coach-actions">
      {!open&&conversationPlan&&<button type="button" disabled={props.disabled} onClick={()=>{
        if(document.hidden)return;props.onPauseTeacher();setOpen('conversation');props.onRead(startPageConversation(conversationPlan).prompt);
      }}>和 Momo 聊聊这页</button>}
      {!open&&passages.length>1&&<button type="button" disabled={props.disabled} onClick={()=>{
        props.onPauseTeacher();setOpen('guided');props.onRead(passages[0]);
      }}>Momo 分句带读</button>}
      {!open&&!!props.vocabulary?.length&&<button type="button" className="secondary" disabled={props.disabled} onClick={()=>setOpen('help')}>Momo 讲词汇</button>}
      <button type="button" className="secondary" disabled={props.disabled} aria-expanded={open!==null}
        onClick={()=>setOpen(value=>value?null:'help')}>{open==='conversation'?'结束这次交流':open?'收起 Momo 互动':'请 Momo 帮忙'}</button>
    </div>
    {open&&<SpeechPanel {...props} initialGuided={open==='guided'} conversationPlan={open==='conversation'?conversationPlan??undefined:undefined} onCloseConversation={()=>setOpen(null)}/>}
  </section>;
}

export function SpeechPanel({sessionId,activityId,approvedPrompt,onTranscript,onRead,onStopRead,onPauseTeacher,onCaptureChange,sourceMode,choiceOptions,onChoice,disabled=false,initialGuided=false,conversationPlan,onCloseConversation,vocabulary=[]}:SpeechPanelProps) {
  const choiceMode=choiceOptions!==undefined;
  const conversationMode=!!conversationPlan&&sourceMode==='reading'&&!choiceMode;
  const [conversation,setConversation]=useState<PageConversation|null>(()=>conversationMode?startPageConversation(conversationPlan!):null);
  const conversationRef=useRef(conversation);
  type VoiceDraft={target:'own_computer'|'private_server';revision:string};
  const [voiceDraft,setVoiceDraftState]=useState<VoiceDraft|null>(null);
  const voiceDraftRef=useRef<VoiceDraft|null>(null);
  const setVoiceDraft=(next:VoiceDraft|null)=>{voiceDraftRef.current=next;setVoiceDraftState(next);};
  const confirmAbort=useRef<AbortController|null>(null);
  const [confirming,setConfirming]=useState(false);
  const setPageConversation=(next:PageConversation|null)=>{conversationRef.current=next;setConversation(next);};
  const abortConfirm=()=>{confirmAbort.current?.abort();confirmAbort.current=null;setConfirming(false);};
  const passages=sourceMode==='reading'?sourcePassages(approvedPrompt):[];
  const [guideIndex,setGuideIndex]=useState<number|null>(()=>initialGuided&&passages.length>1?0:null);
  const currentPassage=guideIndex===null?null:passages[guideIndex]??null;
  const [speechMode,setSpeechMode]=useState<'local'|'provider'|null>(null);
  const [speechTarget,setSpeechTarget]=useState<'own_computer'|'private_server'>('own_computer');
  const [capabilityLoaded,setCapabilityLoaded]=useState(false);
  const [coach,setCoach]=useState<CoachReply|null>(null);
  const vocabularyCard=useRef<HTMLDivElement|null>(null);
  useEffect(()=>{if(coach?.action==='vocabulary')vocabularyCard.current?.scrollIntoView({block:'nearest'});},[coach]);
  const [usedAsRequest,setUsedAsRequest]=useState(false);
  const [paused,setPaused]=useState(false);
  const [recording,setRecording]=useState(false);
  const [capturing,setCapturing]=useState(false);
  const [capturePurpose,setCapturePurpose]=useState<'draft'|'request'|null>(null);
  const requestDetails=useRef<HTMLDetailsElement>(null);
  const [dialogue,setDialogue]=useState(false);
  const [feedback,setFeedback]=useState('');
  const [waiting,setWaiting]=useState(false);
  const [text,setText]=useState('');
  const [choiceDraft,setChoiceDraft]=useState(false);
  const [notice,setNotice]=useState('');
  const run=useRef(0);
  const dialogueAbort=useRef<AbortController|null>(null);
  const speechRun=useRef(0);
  const captureActive=useRef(false);
  const cleanup=useRef<()=>void>(()=>{});
  const stop=useRef<()=>void>(()=>{});
  const base='/api/classrooms/'+encodeURIComponent(sessionId)+'/media';
  const conversationUrl=base+'/conversation?activity_id='+encodeURIComponent(activityId);
  async function conversationGrant(signal:AbortSignal){
    const bounded=new AbortController();
    const abort=()=>bounded.abort();
    if(signal.aborted)abort();else signal.addEventListener('abort',abort,{once:true});
    const timer=window.setTimeout(abort,5000);
    try{
      const r=await fetch(conversationUrl,{cache:'no-store',signal:bounded.signal});
      const data=r.ok?await r.json():null;
      return data?.available===true&&(data.target==='private_server'||data.target==='own_computer')&&typeof data.revision==='string'&&
        /^[0-9]{1,19}$/.test(data.revision)?{target:data.target as 'own_computer'|'private_server',revision:data.revision}:null;
    }finally{clearTimeout(timer);signal.removeEventListener('abort',abort);}
  }
  const clearVoiceDraft=(message:string)=>{
    setVoiceDraft(null);setText('');setNotice(message);abortConfirm();onStopRead();
  };
  const invalidateDialogue=()=>{run.current++;dialogueAbort.current?.abort();dialogueAbort.current=null;};
  const clearDialogue=()=>{invalidateDialogue();setWaiting(false);setFeedback('');};
  const resetCapture=()=>{
    speechRun.current++;
    const wasActive=captureActive.current;
    captureActive.current=false;
    const release=cleanup.current;
    cleanup.current=()=>{};
    stop.current=()=>{};
    try{release();}catch{/* Generation has already been invalidated. */}
    if(wasActive)onCaptureChange(false);
  };
  const cancelCapture=()=>{
    resetCapture();
    setCapturing(false);setRecording(false);setCapturePurpose(null);
    if(conversationMode){setVoiceDraft(null);setText('');}
    setNotice('录音已取消，回到课堂后可重新开始。');
  };
  useEffect(()=>{
    let active=true;
    setSpeechMode(null);setSpeechTarget('own_computer');setCapabilityLoaded(false);
    fetch(base,{cache:'no-store'}).then(r=>r.ok?r.json():{}).then((x:{speech?:boolean;local_speech?:boolean;local_speech_target?:string;choice_speech?:boolean;choice_speech_target?:string})=>{
      if(active){
        if(choiceMode){
          const target=x.choice_speech_target;
          setSpeechTarget(target==='private_server'?'private_server':'own_computer');
          setSpeechMode(x.choice_speech===true&&(target===undefined||target==='private_server')?'local':null);return;
        }
        setSpeechTarget(x.local_speech_target==='private_server'?'private_server':'own_computer');
        const recognizedTarget=x.local_speech_target===undefined||x.local_speech_target==='private_server';
        setSpeechMode(x.local_speech===true?(recognizedTarget?'local':null):!sourceMode&&x.speech===true?'provider':null);
      }
    }).catch(()=>{}).finally(()=>{if(active)setCapabilityLoaded(true);});
    return ()=>{active=false;invalidateDialogue();resetCapture();};
  },[base,sourceMode,choiceMode]);
  useEffect(()=>{
    setCapturing(false);setRecording(false);setCapturePurpose(null);setNotice('');setText('');setChoiceDraft(false);setCoach(null);setUsedAsRequest(false);setPaused(false);clearDialogue();
    if(conversationMode){setVoiceDraft(null);abortConfirm();}
    return ()=>{invalidateDialogue();confirmAbort.current?.abort();resetCapture();onStopRead();};
  },[base,activityId]);
  useEffect(()=>{
    const pause=()=>{clearDialogue();if(captureActive.current)cancelCapture();if(choiceMode){setText('');setChoiceDraft(false);setNotice('');}
      if(conversationMode){clearVoiceDraft('已清除本轮文字，回来后可继续。');
        if(conversationRef.current)setPageConversation(pausePageConversation(conversationRef.current,true));}
    };
    const onVisibility=()=>{if(document.hidden)pause();};
    document.addEventListener('visibilitychange',onVisibility);
    window.addEventListener('pagehide',pause);
    return ()=>{
      document.removeEventListener('visibilitychange',onVisibility);
      window.removeEventListener('pagehide',pause);
      confirmAbort.current?.abort();resetCapture();
    };
  },[]);
  useEffect(()=>{
    if(!conversationMode||!voiceDraft)return;
    let active=true,checking=false;const controller=new AbortController();
    const check=async()=>{if(checking)return;checking=true;try{const grant=await conversationGrant(controller.signal);
      if(active&&voiceDraftRef.current===voiceDraft&&(!grant||grant.target!==voiceDraft.target||grant.revision!==voiceDraft.revision))clearVoiceDraft('语音授权已变化，本轮识别文字已清除。可重新录音或输入文字。');
    }catch{if(active&&voiceDraftRef.current===voiceDraft&&!controller.signal.aborted)clearVoiceDraft('无法核对语音授权，本轮识别文字已清除。');}finally{checking=false;}};
    const timer=window.setInterval(()=>void check(),3000);
    return ()=>{active=false;clearInterval(timer);controller.abort();};
  },[voiceDraft,conversationMode,conversationUrl]);
  async function begin(purpose:'draft'|'request'='draft') {
    if(disabled||captureActive.current||document.hidden||!speechMode||conversationMode&&(conversationRef.current!==conversation||confirmAbort.current!==null||conversationRef.current?.paused||conversationRef.current?.turn===3||speechMode!=='local'))return;
    const local=speechMode==='local';
    const privateServer=local&&speechTarget==='private_server';
    const destination=privateServer?'通过 HTTPS 发给私有试点服务器离线转写（不是手机本地识别）':'发送给自己的电脑离线转写（不是手机本地识别）';
    if(purpose==='request'&&(!local||sourceMode!=='reading'))return;
    const unsupported='当前浏览器不支持兼容的离线录音格式，可使用文字或求助按钮。';
    const candidates=local?supportedNativeFormats(mime=>MediaRecorder.isTypeSupported(mime)):[];
    if(local&&!candidates.length){setNotice(unsupported);return;}
    if(!window.confirm(conversationMode?'本轮最多录音 5 秒，说完稍停可自动结束，也可手动结束。'+destination+'。不外发、不保存。核对文字后才继续这次交流，不评分、不翻页。':choiceMode?'本次最多录音 5 秒，'+destination+'。不外发、不保存录音或识别文字。只有你确认选择后才会提交答案。':purpose==='request'
      ?(privateServer?'本次私有试点服务器英文语音求助，':'本次本机英文语音求助，')+'最多录音 5 秒，'+destination+'。仅明确称呼 Momo 的重复、慢读、求助、等待指令会直接回应。不交给外部服务、不保存录音或转写、不评分、不翻页。'
      :local?(privateServer?'本次最多录音 5 秒，'+destination+'，不交给外部服务、不保存录音或转写记录。可以改用文字。':'本次最多录音 5 秒，发送给你自己的电脑上的离线语音模型（不是手机本地识别），不交给外部服务、不保存录音或转写记录。可以改用文字。'):'允许本次将最多 5 秒的麦克风录音发送给已配置的个人语音服务？不录制则可直接输入文字。'))return;
    if(document.hidden)return;
    resetCapture();
    const current=speechRun.current;
    captureActive.current=true;
    onCaptureChange(true);
    setCapturing(true);setCapturePurpose(purpose);setText('');setVoiceDraft(null);setChoiceDraft(false);setCoach(null);setUsedAsRequest(false);clearDialogue();setNotice('正在请求麦克风权限…');
    const live=()=>speechRun.current===current&&!document.hidden;
    const finish=(message:string)=>{
      if(!live())return;
      resetCapture();
      setCapturing(false);setRecording(false);setCapturePurpose(null);setNotice(message);
    };
    try {
      let privateTicket:string|undefined;
      let turnGrant:{target:'own_computer'|'private_server';revision:string}|null=null;
      if(conversationMode){
        const abort=new AbortController();cleanup.current=()=>abort.abort();
        turnGrant=await conversationGrant(abort.signal);
        if(!live())return;
        if(!turnGrant||turnGrant.target!==speechTarget){
          setSpeechMode(null);finish('本轮未获当前离线语音授权，可以输入文字。');return;
        }
      }
      if(choiceMode){
        const abort=new AbortController();
        cleanup.current=()=>abort.abort();
        const response=await fetch(base,{cache:'no-store',signal:abort.signal});
        const capability=response.ok?await response.json():null;
        if(!live())return;
        if(capability?.choice_speech!==true||
           (privateServer?capability.choice_speech_target!=='private_server':capability.choice_speech_target!==undefined)){
          setSpeechMode(null);finish(privateServer?'私有试点语音选择未获当前授权，请直接点选答案。':'本机语音选择未获当前授权，请直接点选答案。');return;
        }
      }
      if(privateServer){
        // Guardian session cookie is scoped to /api/family. A short one-use
        // ticket binds this consent to the current room without widening it.
        const abort=new AbortController();
        cleanup.current=()=>abort.abort();
        setNotice('正在核对家长的私有试点授权…');
        const response=await fetch('/api/family/classrooms/'+encodeURIComponent(sessionId)+(choiceMode?'/private-choice-speech-ticket':'/private-speech-ticket'),{
          method:'POST',signal:abort.signal,cache:'no-store',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({activity_id:activityId})
        });
        if(!live())return;
        if(!response.ok){finish('私有试点录音未获当前家长授权，可返回家长端检查。');return;}
        const grant=await response.json();
        if(!live())return;
        if(typeof grant.ticket!=='string'||!(/^[A-Za-z0-9_-]{43}$/).test(grant.ticket)){
          finish('私有试点录音授权不可用，可输入文字。');return;
        }
        privateTicket=grant.ticket;
        setNotice('正在请求麦克风权限…');
      }
      const stream=await navigator.mediaDevices.getUserMedia({audio:local?{
        echoCancellation:purpose==='request',noiseSuppression:purpose==='request',autoGainControl:false
      }:true,video:false});
      if(!live()){stream.getTracks().forEach(t=>t.stop());return;}
      cleanup.current=()=>stream.getTracks().forEach(t=>t.stop());
      const selected=local?createNativeRecorder(stream,candidates):null;
      if(local&&!selected){finish(unsupported);return;}
      const recorder=selected?.recorder??new MediaRecorder(stream);
      const chunks:Blob[]=[];
      recorder.ondataavailable=e=>{if(live()&&e.data.size)chunks.push(e.data);};
      let stopMeter=()=>{};
      let released=false;
      const release=()=>{
        if(released)return;released=true;
        clearTimeout(timer);stopMeter();
        try{if(recorder.state!=='inactive')recorder.stop();}
        finally{stream.getTracks().forEach(t=>t.stop());}
      };
      stop.current=release;
      const timer=window.setTimeout(release,5000);
      cleanup.current=release;
      recorder.onstop=async()=>{
        clearTimeout(timer);stopMeter();released=true;
        stream.getTracks().forEach(t=>t.stop());
        if(!live())return;
        setRecording(false);setNotice('正在转写录音…');
        try{
          const mime=selected?nativeRecordingMime(selected.format,[recorder.mimeType,...chunks.map(chunk=>chunk.type)]):recorder.mimeType.split(';')[0];
          if(!mime){finish(unsupported);return;}
          const bytes=new Uint8Array(await new Blob(chunks).arrayBuffer());
          if(!live())return;
          if(!bytes.length||bytes.length>400000){finish('录音不可用，可输入文字。');return;}
          const ws=new WebSocket(location.origin.replace(/^http/,'ws')+base+(choiceMode?'/choice-speech':local?'/local-speech':'/live'));
          const deadline=window.setTimeout(()=>finish(local?(privateServer?'私有试点转写超时，可输入文字。':'本机转写超时，可输入文字。'):'语音服务响应超时，可输入文字。'),local?35000:15000);
          cleanup.current=()=>{clearTimeout(deadline);ws.close();};
          ws.onopen=()=>{
            if(!live()){ws.close();return;}
            try{ws.send(JSON.stringify({kind:'speech',consent:true,mime,payload:btoa(Array.from(bytes,b=>String.fromCharCode(b)).join('')),...(local?{activity_id:activityId}:{}),...(turnGrant?{conversation_revision:turnGrant.revision}:{}),...(privateTicket?{private_ticket:privateTicket}:{})}));}
            catch{finish('语音服务不可用，可输入文字。');}
          };
          ws.onmessage=e=>{
            if(!live())return;
            try{
              const result=JSON.parse(e.data);
              if(local&&result.status==='draft'&&typeof result.text==='string'){
                setText(result.text);
                if(conversationMode&&turnGrant)setVoiceDraft(turnGrant);
                if(choiceMode)setChoiceDraft(true);
                if(purpose==='request'){
                  const note=vocabularyIntent(result.text,vocabulary,approvedPrompt,true);
                  const action=sourceVoiceRequestIntent(result.text,approvedPrompt);
                  if(note){finish('');localVocabulary(note,true);setNotice('Momo 已回应本页词汇求助，不计分、不翻页。');}
                  else if(action){
                    // Release the microphone and invalidate this result before
                    // starting the teacher response; a late callback cannot act.
                    finish('');
                    localCoach(action,true);
                    setNotice('Momo 已回应本次语音求助，不计分、不翻页。');
                  }else{
                    finish('没有自动执行课堂请求。可核对本机转写，或使用上方求助按钮。');
                    if(requestDetails.current)requestDetails.current.open=true;
                  }
                }else finish(choiceMode?(privateServer?'这是私有试点服务器转写草稿，核对后再确认选择。':'这是本机转写草稿，核对后再确认选择。'):privateServer?'这是私有试点服务器转写草稿，可以修改；不代表发音正确。':'这是本机转写草稿，可以修改；不代表发音正确。');
              }else if(!local&&result.status==='observed'&&typeof result.observation?.text==='string'){
                setText(result.observation.text);finish('这是转写建议，可以修改。');
              }else if(local&&result.status==='busy')finish(privateServer?'私有试点语音模型正忙，可稍后重试或输入文字。':'本机语音模型正忙，可稍后重试或输入文字。');
              else finish('没有听清，不算答错。');
            }catch{finish('语音服务不可用，可输入文字。');}
          };
          ws.onerror=()=>finish('语音服务不可用，可输入文字。');
          ws.onclose=()=>finish('语音服务已断开，可输入文字。');
        }catch{finish('录音不可用，可输入文字。');}
      };
      recorder.onerror=()=>finish('无法录音，可输入文字。');
      recorder.start();
      if(conversationMode)stopMeter=monitorVoiceTurn(stream,()=>{if(live())release();});
      setRecording(true);setNotice(conversationMode?'正在听你说，稍停可自动结束，最长 5 秒。':purpose==='request'?'正在听你的英文求助，最长 5 秒。':'正在录音，最长 5 秒。');
    }catch{finish('无法录音，可输入文字。');}
  }
  const dialogueUrl=base.replace(/\/media$/,'/dialogue');
  useEffect(()=>{
    let active=true;
    setDialogue(false);
    if(sourceMode||choiceMode)return;
    fetch(dialogueUrl).then(r=>r.ok?r.json():{}).then((x:{enabled?:boolean})=>{
      if(active)setDialogue(x.enabled===true);
    }).catch(()=>{});
    return ()=>{active=false;};
  },[dialogueUrl,sourceMode,choiceMode]);
  async function askTeacher(){
    if(sourceMode||choiceMode||disabled||!capabilityLoaded||speechMode==='local'||!dialogue||captureActive.current||document.hidden||!text.trim()||waiting||!window.confirm('将已确认的练习文字交给本次老师反馈功能？已配置个人模型时文字可能发给模型。请不要输入姓名或其他私人信息。'))return;
    clearDialogue();setCoach(null);onPauseTeacher();
    const current=run.current;
    const abort=new AbortController();dialogueAbort.current=abort;
    setWaiting(true);
    try{
      const r=await fetch(dialogueUrl,{method:'POST',signal:abort.signal,headers:{'Content-Type':'application/json'},
        body:JSON.stringify({text:text.trim(),activity_id:activityId,consent:true})});
      if(!r.ok)throw Error();
      const result=await r.json();
      if(current===run.current&&typeof result.feedback==='string')setFeedback(result.feedback);
    }catch{if(current===run.current)setNotice('老师反馈暂不可用，可以继续练习。');}
    finally{if(current===run.current){dialogueAbort.current=null;setWaiting(false);}}
  }
  function localCoach(action:CoachAction,fromText=false){
    if(disabled||captureActive.current||document.hidden)return;
    clearDialogue();setNotice('');onPauseTeacher();
    if(action==='wait')setPaused(true);
    else if(action==='ready')setPaused(false);
    const reply=currentPassage?guidedCoachReply(action,currentPassage):
      sourceMode?sourceCoachReply(action,sourceMode,approvedPrompt):coachReply(action,approvedPrompt);
    setCoach(reply);
    if(fromText)setUsedAsRequest(true);
    if(reply.speak)onRead(reply.text,reply.pace);
  }
  function localVocabulary(note:VocabularyCue,fromText=false){
    if(sourceMode!=='reading'||disabled||captureActive.current||document.hidden)return;
    clearDialogue();setNotice('');setPaused(false);onPauseTeacher();
    const reply=vocabularyReply(note);
    setCoach(reply);if(fromText)setUsedAsRequest(true);
    onRead(reply.text,reply.pace);
  }
  function guideTo(index:number,fromText=false){
    if(disabled||captureActive.current||document.hidden||sourceMode!=='reading'||passages.length<2)return;
    clearDialogue();setCoach(null);onPauseTeacher();
    if(fromText)setUsedAsRequest(true);
    if(index<0||index>=passages.length){
      setNotice(index<0?'已经是本页第一句。':'已经是本页最后一句；读完后请选择课堂的继续按钮。');
      return;
    }
    setNotice('');setPaused(false);setGuideIndex(index);onRead(passages[index]);
  }
  function wholePage(){
    if(disabled||captureActive.current||document.hidden)return;
    clearDialogue();setCoach(null);setPaused(false);setGuideIndex(null);setNotice('');onPauseTeacher();onRead(approvedPrompt);
  }
  function respondToText(){
    const note=sourceMode==='reading'?vocabularyIntent(text,vocabulary,approvedPrompt):null;
    if(note){localVocabulary(note,true);return;}
    const action=currentPassage?guidedCoachIntent(text):coachIntent(text);
    if(action==='next_passage'||action==='previous_passage'){
      if(guideIndex!==null)guideTo(guideIndex+(action==='next_passage'?1:-1),true);
      return;
    }
    localCoach(action,true);
  }
  function changeText(value:string){
    clearDialogue();setCoach(null);setUsedAsRequest(false);onStopRead();setText(value);
  }
  function conversationAction(action:'repeat'|'slow'|'help'|'wait'|'ready'){
    const current=conversationRef.current;
    if(!current||current.turn===3||disabled||captureActive.current||confirmAbort.current||document.hidden)return;
    onPauseTeacher();
    if(action==='wait'){setPageConversation(pausePageConversation(current,true));setNotice('Momo 在等你，准备好再继续。');return;}
    if(action==='ready'){setPageConversation(pausePageConversation(current,false));setNotice('');onRead(current.prompt);return;}
    if(current.paused)return;
    setNotice('');onRead(action==='help'?conversationHint(current):current.prompt,action==='slow'?'slow':'normal');
  }
  function applyConversationTurn(kind:'confirm'|'skip',value:string,expected:PageConversation){
    if(conversationRef.current!==expected||disabled||captureActive.current||document.hidden)return;
    const next=advancePageConversation(expected,kind,value);
    if(next===expected)return;
    setPageConversation(next);setText('');setVoiceDraft(null);setNotice(kind==='confirm'?'本轮文字已确认并清除（不计分）。':'这一轮先跳过，不算答错。');
    onPauseTeacher();onRead(next.prompt);
  }
  async function submitConversation(){
    const current=conversationRef.current;
    if(!current||current!==conversation||current.paused||current.turn===3||disabled||captureActive.current||confirmAbort.current||document.hidden||!text.trim())return;
    const value=text;
    if(voiceDraft){
      const controller=new AbortController();confirmAbort.current=controller;setConfirming(true);
      try{
        const grant=await conversationGrant(controller.signal);
        if(confirmAbort.current!==controller||voiceDraftRef.current!==voiceDraft||document.hidden)return;
        if(!grant||grant.target!==voiceDraft.target||grant.revision!==voiceDraft.revision){
          clearVoiceDraft('语音授权已变化，本轮识别文字已清除。可重新输入文字。');return;
        }
      }catch{
        if(confirmAbort.current===controller)clearVoiceDraft('无法核对语音授权，本轮识别文字已清除。');
        return;
      }finally{if(confirmAbort.current===controller){confirmAbort.current=null;setConfirming(false);}}
      if(controller.signal.aborted||document.hidden)return;
    }
    applyConversationTurn('confirm',value,current);
  }
  function readText(value=text){
    if(!captureActive.current&&!document.hidden&&value.trim())onRead(value.trim());
  }
  if(conversationMode&&conversation){
    const ended=conversation.turn===3;
    const blocked=disabled||capturing||confirming||conversation.paused||ended;
    return <section className="speaking-coach page-conversation" aria-label="Momo 三轮原页交流">
      <div className="guided-reading-head"><GuidedTeacher waiting={capturing||conversation.paused}/><div>
        <strong>{ended?'和 Momo 聊完啦':conversationLabels[conversation.turn as 0|1|2]}</strong>
        <small>{ended?'回到原书后继续本节课':'第 '+(conversation.turn+1)+' / 3 轮 · 当前原页 · 不计分'}</small></div></div>
      <div className="conversation-steps" aria-label="交流进度">{conversationLabels.map((label,index)=><span key={label}
        className={index<conversation.turn?'done':index===conversation.turn?'active':''} aria-current={index===conversation.turn?'step':undefined}>{index+1}</span>)}</div>
      <p className="conversation-prompt" lang="en" aria-live="polite">{conversation.prompt}</p>
      <small>这次交流基于原页与已核对的词汇；本地引导，不判断发音或理解，不改变课堂步骤。</small>
      {!ended&&<>
        <div className="coach-actions">
          {(['repeat','slow','help'] as const).map((a,i)=><button key={a} type="button" className="secondary" disabled={blocked} onClick={()=>conversationAction(a)}>{['再听本轮','慢一点','给我提示'][i]}</button>)}
          <button type="button" className="secondary" disabled={disabled||capturing||confirming} onClick={()=>conversationAction(conversation.paused?'ready':'wait')}>{conversation.paused?'我准备好了':'等一下'}</button>
        </div>
        {conversation.paused?<p role="status">交流已暂停。Momo 不会自动录音。</p>:<>
          {speechMode==='local'?<div className="actions"><button type="button" disabled={disabled||confirming||capturing&&!recording}
            onClick={()=>recording?stop.current():void begin()}>{recording?'结束本轮录音':capturing?'正在处理本轮…':'说给 Momo 听'}</button>
            {capturing&&<button type="button" className="secondary" onClick={cancelCapture}>取消本轮录音</button>}</div>:<small>没有当前离线语音授权或兼容能力时，可以直接打字。</small>}
          <label>本轮文字（可修改）<input maxLength={300} value={text} disabled={disabled||capturing||confirming} onChange={e=>changeText(e.target.value)}/></label>
          {voiceDraft&&<small>仅识别草稿；核对后确认。确认会清除文字，不保存学习记录。</small>}
          <div className="coach-actions">
            <button type="button" disabled={blocked||!text.trim()} onClick={()=>void submitConversation()}>{confirming?'核对语音授权…':'确认本轮并继续'}</button>
            <button type="button" className="secondary" disabled={blocked} onClick={()=>applyConversationTurn('skip','',conversation)}>本轮先跳过</button>
            {text&&<button type="button" className="secondary" disabled={blocked} onClick={()=>clearVoiceDraft('本轮文字已清除。')}>清除本轮文字</button>}
          </div>
        </>}
      </>}
      {ended&&<><p>本次确认 {conversation.confirmed} 轮，跳过 {conversation.skipped} 轮（仅在当前页面显示）。</p><button type="button" onClick={onCloseConversation} disabled={disabled}>回到原书课堂</button></>}
      {notice&&<p role="status">{notice}</p>}
    </section>;
  }
  if(choiceMode){
    if(!speechMode)return notice?<p role="status">{notice}</p>:null;
    const selected=spokenChoice(text,choiceOptions);
    return <section className="studio-current speaking-coach" aria-label="和 Momo 语音选择">
      <strong>Momo 听你选</strong>
      <small>{speechTarget==='private_server'?'私有试点服务器离线转写（经 HTTPS，不是手机本地识别）。':''}说出一个完整选项。听错时可以修改或直接点选；识别本身不计分。</small>
      <div className="actions">
        <button type="button" disabled={disabled||capturing&&!recording} onClick={()=>recording?stop.current():void begin()}>
          {recording?'停止录音':capturing?'正在处理录音…':'用语音回答'}</button>
        {capturing&&<button type="button" className="secondary" onClick={cancelCapture}>取消录音</button>}
      </div>
      {notice&&<p role="status">{notice}</p>}
      {!capturing&&choiceDraft&&<>
        <label>核对识别文字<input maxLength={300} value={text} disabled={disabled} onChange={e=>setText(e.target.value)}/></label>
        {selected?<button type="button" disabled={disabled} onClick={()=>{if(!document.hidden)onChoice?.(selected.id);}}>确认选择 {selected.label}</button>:
          <p role="status">还没有唯一匹配的选项，不算答错。可重新录音或直接点选。</p>}
        <button type="button" className="secondary" disabled={disabled} onClick={()=>{setText('');setChoiceDraft(false);setNotice('');}}>清除识别文字</button>
      </>}
    </section>;
  }
  const quickActions:[CoachAction,string][]=[['repeat','再说一遍'],['slow','慢一点'],['help','帮帮我'],['wait','等一下']];
  return <section className="speaking-coach" aria-label="和 Momo 互动练习">
    <div className="speaking-coach-intro"><strong>和 Momo 说一说</strong><small>{sourceMode?'在当前原页请求帮助。不作答、不计分，不会自动翻页。':'可以让老师重复、慢读或等你准备好。'}</small></div>
    {sourceMode==='reading'&&passages.length>1&&(currentPassage!==null&&guideIndex!==null?
      <section className="guided-reading" aria-label="本页分句带读">
        <div className="guided-reading-head">{coach?.action!=='vocabulary'&&<GuidedTeacher waiting={capturing||paused}/>}<div><strong>跟 Momo 读</strong><small>本页 {guideIndex+1} / {passages.length} 句（或短段）</small></div></div>
        <p lang="en" aria-live="polite">{currentPassage}</p>
        <div className="coach-actions">
          <button type="button" className="secondary" disabled={disabled||capturing||guideIndex===0} onClick={()=>guideTo(guideIndex-1)}>上一句</button>
          <button type="button" disabled={disabled||capturing} onClick={()=>guideTo(guideIndex)}>听这一句</button>
          <button type="button" disabled={disabled||capturing||guideIndex===passages.length-1} onClick={()=>guideTo(guideIndex+1)}>下一句</button>
          <button type="button" className="secondary" disabled={disabled||capturing} onClick={wholePage}>整页带读</button>
        </div>
        <small>{guideIndex===passages.length-1?'本页最后一句。读完后自己点继续。':'慢慢读，准备好了再点下一句。'}这是当前原页的已核对文字，不自动翻页或计分。</small>
      </section>:<button type="button" className="secondary" disabled={disabled||capturing} onClick={()=>guideTo(0)}>开始分句带读</button>)}
    {sourceMode==='reading'&&vocabulary.length>0&&<section className="reader-vocabulary" aria-label="当前原页词汇">
      <strong>这一页的词</strong><small>点一个词，Momo 用家长核对的解释讲给你听。</small>
      <div className="coach-actions">{vocabulary.map(note=><button key={note.phrase} type="button" className="secondary" disabled={disabled||capturing}
        onClick={()=>localVocabulary(note)}>{note.phrase}</button>)}</div>
      {coach?.action==='vocabulary'&&<div ref={vocabularyCard} className="coach-reply vocabulary-reply" aria-live="polite">
        <div className="guided-reading-head"><GuidedTeacher waiting={capturing||paused}/><div><strong>Momo 讲给你听</strong><p lang="en">{coach.text}</p></div></div>
        <small>家长核对的原页补充讲解 · 不计分、不改变课程步骤。</small>
        <div className="coach-actions"><button type="button" className="secondary" aria-label="重听 Momo" disabled={disabled||capturing} onClick={()=>onRead(coach.text,coach.pace)}>重听</button>
          <button type="button" className="secondary" aria-label="停止 Momo" onClick={onStopRead}>停止</button></div>
        <button type="button" disabled={disabled||capturing} onClick={()=>guideIndex===null?wholePage():guideTo(guideIndex)}>回到原书带读</button>
      </div>}
    </section>}
    <div className="coach-actions">
      {quickActions.map(([action,label])=><button key={action} type="button" className="secondary" disabled={disabled||capturing}
        onClick={()=>localCoach(action)}>{label}</button>)}
      {paused&&<button type="button" disabled={disabled||capturing} onClick={()=>localCoach('ready')}>我准备好了</button>}
    </div>
    {sourceMode==='reading'&&speechMode==='local'&&<div className="voice-request-control">
      <button type="button" disabled={disabled||capturing&&!(capturePurpose==='request'&&recording)}
        onClick={()=>capturePurpose==='request'&&recording?stop.current():void begin('request')}>
        {capturePurpose==='request'?(recording?'结束求助录音':'正在处理求助…'):'向 Momo 语音求助'}
      </button>
      {capturePurpose==='request'&&<button type="button" className="secondary" onClick={cancelCapture}>取消求助录音</button>}
      <small>{speechTarget==='private_server'?'私有试点服务器离线英文求助，不是手机本地识别。':'英文求助，不是朗读课文。'} 比如 “Momo, please wait.” 或 “Momo, please repeat.” {vocabulary.length>0&&'也可问 “Momo, what does '+vocabulary[0].phrase+' mean?” '}一次录音，明确指令直接回应。</small>
    </div>}
    {paused&&<p role="status">Momo 正在等你，不会自动开始下一题。</p>}
    {coach&&coach.action!=='vocabulary'&&<div className="coach-reply" aria-live="polite">
      <p lang="en">{coach.text}</p>
      <small>本地课堂助手 · 不计分、不改变课程步骤。</small>
      {coach.speak&&<div className="coach-actions"><button type="button" className="secondary" disabled={disabled||capturing} onClick={()=>onRead(coach.text,coach.pace)}>重听 Momo</button>
        <button type="button" className="secondary" onClick={onStopRead}>停止 Momo</button></div>}
    </div>}
    <details ref={requestDetails} onToggle={e=>{
      if(!e.currentTarget.open){
        clearDialogue();onStopRead();
        if(captureActive.current)cancelCapture();
      }
    }}><summary>{sourceMode?'用语音或文字请老师帮忙':'语音与文字练习'}</summary>
    {speechMode==='local'&&<p>{speechTarget==='private_server'?'私有试点服务器离线转写（不是手机本地识别）':'本机离线转写'} · 录音与文字不会保存为学习记录。不判断发音，也不会自动转发给外部服务。</p>}
    {speechMode&&<div className="actions"><button type="button" disabled={disabled||capturePurpose==='request'||capturing&&!recording} onClick={()=>recording?stop.current():void begin()}>
      {capturePurpose==='request'?'求助录音进行中':recording?'停止录音':capturing?'正在处理录音…':speechMode==='local'?(speechTarget==='private_server'?'开始私有试点录音':'开始本机录音'):'开始录音'}</button>
      {capturing&&capturePurpose!=='request'&&<button type="button" className="secondary" onClick={cancelCapture}>取消录音</button>}</div>}
    {!speechMode&&<small>语音服务未启用或未授权，可进行文字练习。</small>}
    <label>{sourceMode?'课堂请求':'练习文字'}<input disabled={disabled||capturing} maxLength={300} value={text} onChange={e=>changeText(e.target.value)}/></label>
    <button type="button" disabled={disabled||capturing||!text.trim()} onClick={respondToText}>让 Momo 回应（本地）</button>
    <small>核对刚才录到或输入的文字后再让 Momo 回应。只识别明确的课堂请求；不判断发音或答案。{currentPassage&&' 分句带读中也可以说 Next sentence 或 Previous sentence。'}</small>
    {!sourceMode&&<><button type="button" onClick={()=>readText()} disabled={capturing||!text.trim()}>本地朗读</button>
    <button type="button" onClick={onStopRead}>停止朗读</button></>}
    {!sourceMode&&capabilityLoaded&&speechMode!=='local'&&dialogue&&<button type="button" disabled={capturing||waiting||!text.trim()} onClick={()=>void askTeacher()}>请求云端老师反馈</button>}
    {feedback&&<p aria-live="polite" lang="en">{feedback} <button type="button" disabled={capturing} onClick={()=>readText(feedback)}>朗读反馈</button></p>}
    {onTranscript&&<button type="button" disabled={capturing||usedAsRequest||!text.trim()} onClick={()=>onTranscript(text.trim())}>确认文字</button>}
    {usedAsRequest&&<small>{sourceMode?'这句话仅用于本地课堂请求，未记录为学习证据。':'这句话已作为互动请求，未记录为练习。重新输入或录音后可确认练习。'}</small>}
  </details>
  {notice&&<p role="status">{notice}</p>}
  </section>;
}

export function VisionAssist({sessionId,video,onObservation}:{
  sessionId:string;video:RefObject<HTMLVideoElement|null>;onObservation:(label:'ball'|'other'|'uncertain',confidence:number)=>void
}){
  const [enabled,setEnabled]=useState(false),[busy,setBusy]=useState(false),[notice,setNotice]=useState('');
  const socket=useRef<WebSocket|null>(null),alive=useRef(true);
  const base='/api/classrooms/'+encodeURIComponent(sessionId)+'/media';
  useEffect(()=>{alive.current=true;void fetch(base).then(r=>r.ok?r.json():{}).then((x:{vision?:boolean})=>{if(alive.current)setEnabled(x.vision===true)}).catch(()=>{});
    return()=>{alive.current=false;socket.current?.close()};
  },[base]);
  async function capture(){
    if(!enabled||busy||!video.current||video.current.readyState<2)return;
    if(!window.confirm('仅本次发送一张低分辨率画面给已配置的个人视觉服务？画面不保存。'))return;
    setBusy(true);setNotice('');
    const frame=video.current,canvas=document.createElement('canvas');
    canvas.width=Math.min(480,frame.videoWidth);canvas.height=Math.max(1,Math.round(canvas.width*frame.videoHeight/frame.videoWidth));
    try{
      const context=canvas.getContext('2d');if(!context)throw new Error('canvas');
      context.drawImage(frame,0,0,canvas.width,canvas.height);
      const payload=canvas.toDataURL('image/jpeg',.65).split(',')[1];canvas.width=0;canvas.height=0;
      if(!payload||payload.length>530000)throw new Error('frame');
      const ws=new WebSocket(location.origin.replace(/^http/,'ws')+base+'/live');socket.current=ws;
      ws.onopen=()=>alive.current&&ws.send(JSON.stringify({kind:'vision',consent:true,mime:'image/jpeg',payload}));
      ws.onmessage=e=>{if(!alive.current)return;const r=JSON.parse(e.data);
        const label=r.observation?.label,confidence=r.observation?.confidence;
        if(r.status==='observed'&&['ball','other'].includes(label)&&typeof confidence==='number')onObservation(label,confidence);
        else {setNotice('云端也没有看清，本次不算答错。');onObservation('uncertain',0)}
      };
      ws.onerror=()=>{if(alive.current)setNotice('视觉服务不可用，仍可用本地识别或图片。')};
      ws.onclose=()=>{if(alive.current)setBusy(false)};
    }catch{setBusy(false);setNotice('画面不可用。')}
  }
  return enabled?<div><button type="button" disabled={busy} onClick={()=>void capture()}>云端补充识别（需本次授权）</button>{notice&&<small>{notice}</small>}</div>:null
}
