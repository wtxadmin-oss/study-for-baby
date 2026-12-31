import {useEffect, useRef, useState, useSyncExternalStore} from 'react';
import {isUnitCaptionCue} from './paired-draft';
import type {Classroom,SourceReview,CaptionReview} from './api';
import {Asset} from './toys';
import {MultiTranscriptMedia} from './multi-transcript-media';
import {teacherAudio} from './teacher-audio';
import {TeacherAvatar} from './teacher-avatar';

export const isListening = (room: Classroom) => room.phase === 'listening' || room.phase === 'listening_choice' || room.activity?.kind === 'listening';
export const isListeningChoice = (room: Classroom) => room.phase === 'listening_choice' ||
  (room.activity?.kind === 'listening' && room.phase.endsWith('-choice'));

export const roomPrompt = (room: Classroom) => isListening(room) ? null : room.phase === 'done' && room.course.flow === 'single' ?
  room.course.prompt : room.activity ? room.activity.prompt :
  room.phase === 'demo' ? 'This is a ball.' : room.phase === 'transfer' ? 'Which one is a ball?' : room.course.prompt;

function useProtectedMaterial(room:Classroom,id:string,editorKey?:string) {
  const dynamic=/^asset-[a-f0-9]{64}$/.test(id);
  const teacher=room.session_id==='rehearsal';
  const route=teacher ? '/api/studio/materials/'+encodeURIComponent(id)+'/content' :
    '/api/classrooms/'+encodeURIComponent(room.session_id)+'/materials/'+encodeURIComponent(id);
  const [preview,setPreview]=useState<{route:string;url:string}|null>(null);
  useEffect(()=>{
    if (!dynamic || !teacher || !editorKey) return;
    const abort=new AbortController();
    let url:string|undefined;
    void fetch(route,{headers:{'X-Editor-Key':editorKey},signal:abort.signal}).then(response=>{
      if(!response.ok)throw new Error('Unavailable');
      return response.blob();
    }).then(blob=>{
      if(abort.signal.aborted)return;
      url=URL.createObjectURL(blob);setPreview({route,url});
    }).catch(()=>{});
    return ()=>{abort.abort();if(url)URL.revokeObjectURL(url);};
  },[dynamic,teacher,editorKey,route]);
  return teacher && editorKey ? (preview?.route===route ? preview.url : undefined) : route;
}
export function classroomAudioUrl(room:Classroom,id:string) {
  if(/^asset-[a-f0-9]{64}$/.test(id))
    return '/api/classrooms/'+encodeURIComponent(room.session_id)+'/materials/'+encodeURIComponent(id);
  return import.meta.env.BASE_URL+'audio/'+encodeURIComponent(id)+'.mp3';
}
export function LessonAudio({room,id,editorKey}: {room:Classroom;id:string;editorKey?:string}) {
  const url=useProtectedMaterial(room,id,editorKey);
  const src=id.startsWith('asset-')?url:classroomAudioUrl(room,id);
  return src?<audio controls preload="none" aria-label="演练英语音频" src={src}/>:<span>音频暂未加载</span>;
}
function LessonImage({room,id,editorKey}: {room:Classroom;id:string;editorKey?:string}) {
  const src=useProtectedMaterial(room,id,editorKey);
  if(!/^asset-[a-f0-9]{64}$/.test(id))return <Asset id={id}/>;
  return src ? <img src={src} alt="" style={{maxWidth:'100%',maxHeight:'14rem',objectFit:'contain'}}/> : <span>素材预览暂不可用</span>;
}
export function readerPageUrl(room:Classroom) {
  const kind=room.activity?.kind;
  return (kind==='reading'||kind==='workbook'||kind==='pupil_activity')&&room.activity?.reader_page
    ? '/api/classrooms/'+encodeURIComponent(room.session_id)+(kind==='workbook'?'/workbook-page/':kind==='pupil_activity'?'/pupil-activity-page/':'/reader-page/')+room.activity.reader_page : null;
}

export function readerPageIdentity(room:Classroom) {
  const src=readerPageUrl(room);
  return src?src+'#'+room.phase:null;
}

export type ReaderPageStatus={identity:string;state:'loading'|'ready'|'failed'};

function OriginalPage({room,src,onReaderStatus}: {room:Classroom;src:string;onReaderStatus?:(status:ReaderPageStatus)=>void}) {
  const [state,setState]=useState<ReaderPageStatus['state']>('loading');
  const [attempt,setAttempt]=useState(0);
  const report=(next:ReaderPageStatus['state'])=>{
    setState(next);
    const identity=readerPageIdentity(room);
    if(identity)onReaderStatus?.({identity,state:next});
  };
  const fail=()=>report('failed');
  const retry=()=>{report('loading');setAttempt(n=>n+1);};
  const page=room.activity!.reader_page;
  const workbook=room.activity?.kind==="workbook",pupil=room.activity?.kind==="pupil_activity",label=workbook?"原练习册":pupil?"学生用书课堂原题":"原书";
  const region=workbook||pupil?room.activity?.workbook_region:undefined;
  return <figure style={{margin:'12px 0',width:'100%'}}>
    <div style={{position:'relative',display:region?'inline-block':'block',maxWidth:'100%',lineHeight:0}}>
    <img key={attempt} style={{display:state==='failed'?'none':'block',width:region?'auto':'100%',maxWidth:'100%',height:'auto',maxHeight:'60vh',objectFit:'contain',borderRadius:'12px'}}
      src={attempt?src+'?retry='+attempt:src} alt={label+'第 '+page+' 页'}
      onLoad={e=>{if(e.currentTarget.naturalWidth>0)report('ready');else fail();}}
      onError={fail}/>
    {region&&state==='ready'&&<span aria-label="家长核对的原题范围" style={{position:'absolute',pointerEvents:'none',boxSizing:'border-box',
      border:'3px solid #e89b15',background:'#f5b83b22',left:region.left/10+'%',top:region.top/10+'%',
      width:(region.right-region.left)/10+'%',height:(region.bottom-region.top)/10+'%'}}/>}
    </div>
    {region&&state==='ready'&&<p>黄色框是家长核对的原练习位置。</p>}
    <figcaption>{label}第 {page} 页 {(workbook||pupil)&&room.activity?.printed_page!=null&&<span>（印刷页 {room.activity.printed_page}）</span>} {room.activity?.teacher_note&&<span>· Momo：{room.activity.teacher_note}</span>}</figcaption>
    {state==='loading'&&<p role="status">正在加载{label}页面…</p>}
    {state==='failed'&&<div role="alert"><p>{label}页面暂不可用。请重试，或返回家长端恢复原文件；{workbook||pupil?"不会记录为已尝试。":"不会记录为已阅读。"}</p>
      <button className="secondary" onClick={retry}>重试加载{label}页</button></div>}
    {state==='ready'&&room.activity?.reader_id==='family-pdf'&&room.activity.reader_text&&<p lang="en">{room.activity.reader_text}</p>}
  </figure>;
}

export function ReaderSourceReview({room,source,onSpeak,onClose}:{
  room:Classroom;source:SourceReview;onSpeak:()=>void;onClose:()=>void
}) {
  const [state,setState]=useState<'loading'|'ready'|'failed'>('loading');
  const [attempt,setAttempt]=useState(0);
  const src='/api/classrooms/'+encodeURIComponent(room.session_id)+'/reader-review/'+encodeURIComponent(source.question_id);
  return <section aria-label="Momo 原书回看" className="studio-current">
    <h2>和 Momo 回看原书第 {source.page} 页</h2>
    <p>这是刚才那道题的原书依据。一起找一找，不会再计分。</p>
    {source.text_origin==='guardian_reviewed_scan'&&<small>文字由家长对照扫描原页校对，请以原页为准。</small>}
    <figure style={{margin:'12px 0',width:'100%'}}>
      <img key={attempt} style={{width:'100%',maxHeight:'60vh',objectFit:'contain',borderRadius:'12px'}}
        src={attempt?src+'?retry='+attempt:src} alt={'回看原书第 '+source.page+' 页'}
        onLoad={e=>setState(e.currentTarget.naturalWidth>0?'ready':'failed')} onError={()=>setState('failed')}/>
      {state==='loading'&&<p role="status">正在加载原书依据…</p>}
      {state==='failed'&&<div role="alert"><p>原书依据暂不可用，请重试或返回课堂。不会记录新成绩。</p>
        <button className="secondary" onClick={()=>{setState('loading');setAttempt(n=>n+1);}}>重试原书回看</button></div>}
      {state==='ready'&&<p lang="en">{source.reader_text}</p>}
    </figure>
    <div className="actions"><button className="secondary" disabled={state!=='ready'} onClick={onSpeak}>听 Momo 读这一页</button>
      <button onClick={onClose}>返回课堂（不计分）</button></div>
  </section>;
}

/** Play the original family upload, not a model-generated replacement.
 * Loading/ending media is an observation only, never proof of understanding.
 */
// Decode only a server-authorized, exact reviewed scene. A changed FFmpeg
// result is unavailable, never silently replaced by a different frame.
export function ReviewedScene({room,cue,onReady,unitCompanion=false}:{room:Classroom;cue:CaptionReview;onReady?:()=>void;unitCompanion?:boolean}){
  const [retry,setRetry]=useState(0);
  const [failed,setFailed]=useState(false);
  const url='/api/classrooms/'+encodeURIComponent(room.session_id)+(unitCompanion?'/source-unit-scene/'+encodeURIComponent(room.phase)+'/':'/source-scene/')+cue.index+'?retry='+retry;
  return <div className="reviewed-scene">
    {failed?<div role="alert">审核画面暂不可用。<button type="button" className="secondary" onClick={()=>{setFailed(false);setRetry(v=>v+1);}}>重试审核画面</button></div>:
      <img key={url} src={url} alt={room.timed_source_kind==="image"?"家长审核的原图":"家长审核的原视频画面"} style={{width:'100%',maxHeight:220,objectFit:'contain'}}
        onLoad={e=>{if(e.currentTarget.naturalWidth>0)onReady?.();else setFailed(true);}} onError={()=>setFailed(true)}/>}
  </div>;
}

function UnitSceneCoach({text,waitingLabel="Momo 等你看完"}:{text:string;waitingLabel?:string}){
  const cue=useSyncExternalStore(teacherAudio.subscribe,teacherAudio.snapshot);
  return <div className="unit-scene-coach">
    <TeacherAvatar action="show" waiting cue={cue} waitingLabel={waitingLabel}/>
    <p lang="en">{text}</p>
  </div>;
}

export function OriginalMedia(props:Parameters<typeof SingleOriginalMedia>[0]){
  return props.room.transcript_windows?.length?<MultiTranscriptMedia {...props}/>:<SingleOriginalMedia {...props}/>;
}

function SingleOriginalMedia({room,busy,onStopPlayback,onReadCaption,onContinue,onSkip}:{
  room:Classroom;busy:boolean;onStopPlayback:()=>void;onReadCaption:(text:string)=>void;onContinue:()=>void;onSkip:()=>void
}){
  const [attempt,setAttempt]=useState(0);
  const [state,setState]=useState<'loading'|'ready'|'complete'|'failed'>('loading');
  const player=useRef<HTMLMediaElement|null>(null);
  const [mediaTime,setMediaTime]=useState(0);
  const companion=room.activity?.unit_companion===true;
  const unitScenes=room.activity?.unit_scenes??[];
  const unitVisual=companion&&unitScenes.length>0;
  const unitVoice=companion&&(room.activity?.unit_voice_count??0)>0;
  const unitCaptionCount=companion?(unitVoice?room.activity?.unit_voice_count??0:room.activity?.unit_caption_count??0):0;
  const unitCaption=unitCaptionCount>0;
  const [unitCues,setUnitCues]=useState<CaptionReview[]>([]);
  const [captionState,setCaptionState]=useState<'loading'|'ready'|'failed'>('loading');
  useEffect(()=>{
    if(!unitCaption)return;
    const controller=new AbortController();
    setCaptionState('loading');setUnitCues([]);
    void fetch('/api/classrooms/'+encodeURIComponent(room.session_id)+(unitVoice?'/source-unit-voice/':'/source-unit-captions/')+encodeURIComponent(room.phase),
      {cache:'no-store',signal:controller.signal}).then(async r=>{
      if(!r.ok)throw new Error('captions unavailable');
      const result:unknown=await r.json();
      if(controller.signal.aborted)return;
      if(typeof result!=='object'||result===null||!('cues' in result)||!Array.isArray(result.cues)||
        result.cues.length!==unitCaptionCount||!result.cues.every(isUnitCaptionCue))throw new Error('captions changed');
      setUnitCues(result.cues);setCaptionState('ready');
    }).catch(()=>{if(!controller.signal.aborted)setCaptionState('failed');});
    return ()=>controller.abort();
  },[unitCaption,unitVoice,unitCaptionCount,room.session_id,room.phase,attempt]);
  const cues:CaptionReview[]=unitVisual?unitScenes.map((cue,index)=>({index,start_ms:cue.at_ms,end_ms:cue.at_ms,text:cue.description,frame_sha:cue.frame_sha})):
    unitCaption?unitCues:room.caption_teaching??[];
  const transcript=room.timed_source_kind==="transcript";
  const image=room.timed_source_kind==="image";
  const visual=room.timed_source_kind==="scene"||image||unitVisual;
  const [sceneIndex,setSceneIndex]=useState(0);
  const [seenScenes,setSeenScenes]=useState<number[]>([]);
  const allScenesReady=unitCaption?captionState==='ready'&&cues.length===unitCaptionCount&&cues.every(c=>seenScenes.includes(c.index)):
    !visual||cues.every(c=>seenScenes.includes(c.index));
  const clip=room.transcript_window;
  const clipStart=(clip?.start_ms??0)/1000,clipEnd=(clip?.end_ms??0)/1000;
  const source='/api/classrooms/'+encodeURIComponent(room.session_id)+'/source-media?retry='+attempt+
    (companion?'&step_id='+encodeURIComponent(room.phase):'');
  const kind=room.activity?.media_kind;
  const companionPrompt=companion?room.activity?.prompt:null;
  const narrated=useRef(false);
  useEffect(()=>{
    if(!companionPrompt||unitVisual||unitCaption||narrated.current||busy||document.hidden||!['ready','complete'].includes(state)
      ||player.current&&!player.current.paused)return;
    narrated.current=true;
    onReadCaption(companionPrompt);
  },[companionPrompt,unitVisual,unitCaption,state,busy,onReadCaption]);
  useEffect(()=>{
    const media=player.current;
    const pause=()=>media?.pause();
    const hidden=()=>{if(document.hidden)pause();};
    document.addEventListener('visibilitychange',hidden);
    window.addEventListener('pagehide',pause);
    return ()=>{
      document.removeEventListener('visibilitychange',hidden);
      window.removeEventListener('pagehide',pause);
      if(media){media.pause();media.removeAttribute('src');media.load();}
    };
  },[attempt,unitVoice&&captionState==='ready']);
  const fail=()=>{onStopPlayback();setState('failed');};
  const playing=()=>{
    onStopPlayback();
    if(document.hidden){player.current?.pause();return;}
    const media=player.current;
    if(clip&&media&&(media.currentTime<clipStart||media.currentTime>=clipEnd))media.currentTime=clipStart;
    setState('ready');
  };
  const ended=()=>{
    const media=player.current;
    if(!document.hidden&&media?.ended&&(!clip||media.currentTime>=clipEnd-.05))setState('complete');
  };
  const loaded=()=>{
    const media=player.current;
    if(clip&&media){
      if(!Number.isFinite(media.duration)||media.duration<clipEnd-.05){fail();return;}
      media.currentTime=clipStart;setMediaTime(clipStart*1000);
    }
    setState(old=>old==='loading'?'ready':old);
  };
  const position=()=>{
    const media=player.current;
    if(!media)return;
    if(clip){
      if(media.currentTime<clipStart-.05){media.currentTime=clipStart;return;}
      if(media.currentTime>=clipEnd){
        const played=!media.paused&&!media.seeking&&!document.hidden;
        media.pause();
        if(media.currentTime>clipEnd+.005)media.currentTime=clipEnd;
        if(played)setState('complete');
      }
    }
    setMediaTime(media.currentTime*1000);
  };
  const seek=(cue:CaptionReview)=>{
    const media=player.current;
    if(!media||media.readyState<1||document.hidden)return;
    media.pause();onStopPlayback();media.currentTime=cue.start_ms/1000;setMediaTime(cue.start_ms);
  };
  const read=(cue:CaptionReview)=>{
    if(document.hidden)return;
    player.current?.pause();
    // The classroom's single speech owner animates Momo and is stopped by
    // video Play, navigation or hidden-page cleanup. No provider call.
    onReadCaption(cue.text);
  };
  const narratedFrames=useRef<number[]>([]);
  useEffect(()=>{
    const current=unitCaption&&captionState==='ready'&&['ready','complete'].includes(state)?unitCues[sceneIndex]:undefined;
    if(!current||busy||document.hidden)return;
    setSeenScenes(old=>old.includes(current.index)?old:[...old,current.index]);
    if(player.current?.paused&&!narratedFrames.current.includes(current.index)){
      narratedFrames.current.push(current.index);onReadCaption(current.text);
    }
  },[unitCaption,captionState,state,unitCues,sceneIndex,busy,onReadCaption]);
  const props={controls:true,preload:'metadata',src:source,onPlay:playing,onEnded:ended,onError:fail,
    onSeeking:unitVisual||unitCaption?onStopPlayback:undefined,
    onTimeUpdate:position,onSeeked:position,
    onLoadedMetadata:loaded,style:{width:'100%',maxHeight:'55vh'},'aria-label':'家庭原素材'};
  const mediaElement=kind==='video'?<video key={attempt} ref={node=>{player.current=node;}} {...props} playsInline/>:
      kind==='audio'?<audio key={attempt} ref={node=>{player.current=node;}} {...props}/>:
      kind==='image'?<img key={attempt} src={source} alt="家庭原素材" style={{width:'100%',maxHeight:'55vh',objectFit:'contain'}}
        onLoad={e=>{if(e.currentTarget.naturalWidth>0){setState('complete');if(image&&cues.length)setSeenScenes([cues[0].index]);}else fail();}} onError={fail}/>:<p>素材类型不可用。</p>;
  return <section aria-label="原素材共学" className="studio-current">
    <h2>{companion?'和 Momo 看补充素材':'和 Momo 看原素材'}</h2>
    <p>{companion?'这是家长选的补充素材，不是教材原页；看完、听完或跳过都能继续原书课堂。':'先看或听家长选好的内容，之后再做对应的补充练习。素材不会发给模型。'}</p>
    {companionPrompt&&<div>
      {(unitVisual||unitCaption)&&(state==='loading'||state==='failed'||unitCaption&&captionState!=='ready')?<UnitSceneCoach text={companionPrompt} waitingLabel={unitVoice?"Momo 等原音准备好":unitCaption?"Momo 等原字幕准备好":"Momo 等画面准备好"}/>:
        <p lang="en" className="prompt">{companionPrompt}</p>}
      <button type="button" className="secondary" disabled={busy||state==='loading'||state==='failed'}
        onClick={()=>{player.current?.pause();narrated.current=true;onReadCaption(companionPrompt);}}>听 Momo 说</button>
    </div>}
    {clip&&<p role="status">本课只学习原素材 {clipStart.toFixed(3)}–{clipEnd.toFixed(3)} 秒选段，未转写其余内容。</p>}
    {!unitVisual&&!unitCaption&&mediaElement}
    {visual&&cues.length>0&&(state==='ready'||state==='complete')&&<section aria-label="Momo 审核画面带学" className="studio-current">
      <h3>{image?"和 Momo 一起看原图":"和 Momo 看这 "+cues.length+" 个画面"}</h3>
      <p>{unitVisual?"先跟 Momo 看全部审核画面，再播放原视频到结束。两部分都完成才继续原书；不计分。":image?"观察原图，逐条听家长审核的描述；不代表机器识别。":"逐张看家长核对的原视频画面，再听 Momo 读描述。画面附近时间仅为定位，不代表机器理解。"}</p>
      <article className="caption-teaching-card">
        <small>{image?"原图观察":"画面"} {sceneIndex+1} / {cues.length}{!image&&" · "+(cues[sceneIndex].start_ms/1000).toFixed(3)+" 秒"}</small>
        {!image&&<ReviewedScene key={cues[sceneIndex].index} room={room} cue={cues[sceneIndex]} unitCompanion={unitVisual} onReady={()=>{
          const cue=cues[sceneIndex];
          setSeenScenes(old=>old.includes(cue.index)?old:[...old,cue.index]);
          if(unitVisual&&!busy&&!document.hidden&&player.current?.paused&&!narratedFrames.current.includes(cue.index)){
            narratedFrames.current.push(cue.index);read(cue);
          }
        }}/>}
        {unitVisual?<UnitSceneCoach text={seenScenes.includes(cues[sceneIndex].index)?cues[sceneIndex].text:"Let's wait for the picture."}/>:
          seenScenes.includes(cues[sceneIndex].index)&&<p lang="en">{cues[sceneIndex].text}</p>}
        {seenScenes.includes(cues[sceneIndex].index)&&<>
          <div className="actions">{!image&&<button type="button" className="secondary" onClick={()=>seek(cues[sceneIndex])}>定位原视频</button>}
          <button type="button" onClick={()=>read(cues[sceneIndex])}>听 Momo 描述画面</button></div></>}
        <div className="actions">
          <button type="button" className="secondary" disabled={sceneIndex===0} onClick={()=>{if(unitVisual)player.current?.pause();onStopPlayback();setSceneIndex(i=>i-1);}}>{image?"上一条描述":"上一张画面"}</button>
          <button type="button" disabled={sceneIndex===cues.length-1||!seenScenes.includes(cues[sceneIndex].index)} onClick={()=>{if(unitVisual)player.current?.pause();onStopPlayback();if(image)setSeenScenes(old=>old.includes(cues[sceneIndex+1].index)?old:[...old,cues[sceneIndex+1].index]);setSceneIndex(i=>i+1);}}>{image?"下一条描述":"下一张画面"}</button>
        </div>
      </article>
      {!allScenesReady&&<p role="status">{image?"请先查看所有审核描述。":"请先查看所有审核画面。"}</p>}
    </section>}
    {unitCaption&&captionState==='ready'&&cues[sceneIndex]&&(state==='ready'||state==='complete')&&<section aria-label={unitVoice?"Momo 核对后原音陪学":"Momo 原字幕陪学"} className="studio-current">
      {unitVoice&&room.activity?.unit_voice_segment&&<p role="status">原音第 {room.activity.unit_voice_segment.index} / {room.activity.unit_voice_segment.total} 段</p>}
      <h3>和 Momo 读这 {cues.length} 句{unitVoice?"核对后的转写":"原字幕"}</h3>
      <p>{unitVoice?"家长核对的本机转写，只播放选定原音轨片段；时间相对选段，不验证发音或理解，不计分。":"先逐句看家长核对的原字幕，再播放补充视频到结束。字幕不是机器转写或听懂证明，不计分。"}</p>
      <article className="caption-teaching-card">
        <small>{unitVoice?"转写":"字幕"} {sceneIndex+1} / {cues.length} · {(cues[sceneIndex].start_ms/1000).toFixed(3)}–{(cues[sceneIndex].end_ms/1000).toFixed(3)} 秒</small>
        <UnitSceneCoach text={cues[sceneIndex].text} waitingLabel="Momo 等你跟读"/>
        <div className="actions"><button type="button" className="secondary" disabled={busy} onClick={()=>seek(cues[sceneIndex])}>{unitVoice?"定位选段原音":"定位原字幕"}</button>
          <button type="button" disabled={busy} onClick={()=>read(cues[sceneIndex])}>{unitVoice?"听 Momo 读转写":"听 Momo 读字幕"}</button></div>
        <div className="actions"><button type="button" className="secondary" disabled={busy||sceneIndex===0} onClick={()=>{player.current?.pause();onStopPlayback();setSceneIndex(i=>i-1);}}>{unitVoice?"上一句转写":"上一句字幕"}</button>
          <button type="button" disabled={busy||sceneIndex===cues.length-1} onClick={()=>{player.current?.pause();onStopPlayback();setSceneIndex(i=>i+1);}}>{unitVoice?"下一句转写":"下一句字幕"}</button></div>
      </article>
      {!allScenesReady&&<p role="status">请先查看全部审核{unitVoice?"转写":"字幕"}。</p>}
    </section>}
    {unitCaption&&captionState==='loading'&&<p role="status">正在核对固定{unitVoice?"原音":"原字幕"}…</p>}
    {unitCaption&&captionState==='failed'&&<div role="alert">固定{unitVoice?"原音":"原字幕"}暂不可用，请重试或跳过补充素材。<button type="button" className="secondary" onClick={()=>{
      player.current?.pause();onStopPlayback();setSeenScenes([]);setSceneIndex(0);narratedFrames.current=[];setState('loading');setCaptionState('loading');setAttempt(n=>n+1);
    }}>{unitVoice?"重试核对原音":"重试核对原字幕"}</button></div>}
    {(unitVisual||unitCaption)&&<div><h3>{unitVoice?"听所选原音片段":"观看原视频"}</h3>{(!unitVoice||captionState==='ready')&&mediaElement}</div>}
    {!visual&&!unitCaption&&cues.length>0&&(state==='ready'||state==='complete')&&<section aria-label={transcript?"Momo 核对后的转写带读":"Momo 原字幕带读"} className="studio-current">
      <h3>和 Momo 一起读这 {cues.length} 段</h3>
      <p>{transcript?"家长听原音确认或校对后的离线转写。可定位对应时间并听 Momo 读，不代表已验证发音或画面。":"家长核对的原字幕。可定位到对应位置，或暂停视频听 Momo 读；字幕不代表已验证声音和画面。"}</p>
      {cues.map((cue,i)=><article key={cue.index} className={'caption-teaching-card'+(mediaTime>=cue.start_ms&&mediaTime<cue.end_ms?' is-current':'')}>
        <small>第 {i+1} 句 · {(cue.start_ms/1000).toFixed(3)}–{(cue.end_ms/1000).toFixed(3)} 秒</small>
        <p lang="en">{cue.text}</p>
        <div className="actions"><button type="button" className="secondary" disabled={busy} onClick={()=>seek(cue)}>定位第 {i+1} 句</button>
          <button type="button" disabled={busy} onClick={()=>read(cue)}>听 Momo 读第 {i+1} 句</button></div>
      </article>)}
    </section>}
    {state==='loading'&&<p role="status">正在加载原素材…</p>}
    {state==='ready'&&<p>{clip?'播放到选段结束后再继续。':'播放到结束后再继续。'}</p>}
    {state==='failed'&&<div role="alert">原素材暂不可用，可重试或跳过，不会记录为已观看。{room.caption_course&&(visual?' 本次画面理解题将保持未验证。':transcript?' 本次语音转写理解题将保持未验证。':' 本次字幕理解题将保持未验证。')}
      <button type="button" className="secondary" onClick={()=>{onStopPlayback();setMediaTime(0);setSeenScenes([]);setSceneIndex(0);narratedFrames.current=[];setState('loading');if(unitVoice)setCaptionState('loading');setAttempt(n=>n+1);}}>重试加载原素材</button></div>}
    {state==='complete'&&<p role="status">{unitVoice?'所选原音已播放到结束。':unitVisual||unitCaption?'补充视频已播放到结束。':companion?'补充素材已显示或播放到结束。':clip?'所选原素材片段已播放到结束。':'原素材已显示或播放到结束。'}还不能判断是否理解。</p>}
    <div className="actions"><button disabled={busy||state!=='complete'||!allScenesReady} onClick={()=>{player.current?.pause();onContinue();}}>{companion?'看完了，继续原书课堂':'看完了，继续练习'}</button>
      <button disabled={busy} className="secondary" onClick={()=>{player.current?.pause();onSkip();}}>{room.caption_course?(visual?'结束本次课堂（画面未验证）':transcript?'结束本次课堂（转写未验证）':'结束本次课堂（字幕未验证）'):companion?'跳过补充素材，继续课堂':'跳过原素材（未验证）'}</button></div>
  </section>;
}

export function StageVisual({room,editorKey,onReaderStatus}: {room: Classroom;editorKey?:string;onReaderStatus?:(status:ReaderPageStatus)=>void}) {
  const src=readerPageUrl(room);
  if(src)return <OriginalPage key={readerPageIdentity(room)} room={room} src={src} onReaderStatus={onReaderStatus}/>;
  const asset = isListening(room) ? null : room.activity ? room.activity.asset_id : room.phase === 'demo' ? 'soccer-ball' : null;
  return asset ? <div className="stage-asset"><LessonImage room={room} id={asset} editorKey={editorKey}/></div> : null;
}

export function Choices({room, disabled, choose,editorKey}: {room: Classroom; disabled?: boolean; choose: (id:string)=>void;editorKey?:string}) {
  const options = room.activity ? room.activity.options : room.phase === 'picture' ?
    [{id:'ball',label:'球',asset_id:'soccer-ball'}, {id:'other',label:'汽车',asset_id:'car'}] :
    [{id:'other',label:'蓝色玩具卡车',asset_id:'toy-truck'}, {id:'ball',label:'红色游戏球',asset_id:'playground-ball'}];
  const textChoice=['comprehension','exercise'].includes(room.activity?.kind||'');
  return <div className="actions">{options.map((option,index) =>
    <button key={option.id} className={textChoice?'choice':'choice toy-choice'} style={textChoice?{minWidth:0,flex:'1 1 42%',padding:'14px 12px',fontSize:'1.05rem',whiteSpace:'normal'}:undefined} aria-label={isListening(room) ? `选择第 ${index+1} 张图` : `选择${option.label}`}
      disabled={disabled} onClick={()=>choose(option.id)}><span aria-hidden={isListening(room) || undefined}>{['letter','comprehension','exercise'].includes(room.activity?.kind||'') ? option.label : <LessonImage room={room} id={option.asset_id} editorKey={editorKey}/>}</span></button>)}</div>;
}
