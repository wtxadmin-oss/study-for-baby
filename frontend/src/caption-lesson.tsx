import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {useSourcePreparation,sourcePreparationKey,PreparationRecovery} from './source-preparation';

type Track={index:number;codec:string;language:string;supported:boolean};
type Cue={index:number;start_ms:number;end_ms:number;text:string};
import {captionPacket,fromDraft,type Question} from './caption-draft';
import {CaptionDraftActions,useCaptionDraft} from './caption-draft-controller';
import {selectionKey,parseSelection,parseLocators,transcriptPacket,type Window,type DraftLocator,type TranscriptReceipt} from './transcript-draft';
import {TranscriptDraftActions,useTranscriptDraft} from './transcript-draft-controller';
type Captions={track:Track;track_sha:string;media_sha:string;duration_ms:number;caption_covered_ms:number;cues:Cue[];suggestions:Question[];receipt?:string|null;transcript_status?:string;audio_ms?:number;selected_window?:Window;selected_windows?:Window[]};
const span=(cue:Cue)=>`${(cue.start_ms/1000).toFixed(3)}–${(cue.end_ms/1000).toFixed(3)} 秒`;
const empty=(index=-1):Question=>({cue_index:index,question:'',correct:'',alternate:''});
const windowLabel=(w:Window)=>`${(w.start_ms/1000).toFixed(3)}–${(w.end_ms/1000).toFixed(3)} 秒`;

function SignedSegmentPreview({root,index,receipt}:{root:string;index:number;receipt:string}){
  const [url,setUrl]=useState<string|null>(null),[status,setStatus]=useState('');
  const controller=useRef<AbortController|null>(null),objectUrl=useRef<string|null>(null);
  useEffect(()=>()=>{controller.current?.abort();if(objectUrl.current)URL.revokeObjectURL(objectUrl.current);},[]);
  async function load(){
    if(controller.current)return;
    const abort=new AbortController();controller.current=abort;setStatus('正在载入原音…');
    try{
      const response=await fetch('/api/'+root+'/transcription-segment',{method:'POST',cache:'no-store',
        headers:{'Content-Type':'application/json'},body:JSON.stringify({receipt,index,confirm:true}),signal:abort.signal});
      if(!response.ok||!response.headers.get('content-type')?.startsWith('audio/wav'))throw new Error('unavailable');
      const blob=await response.blob();if(abort.signal.aborted)return;
      if(objectUrl.current)URL.revokeObjectURL(objectUrl.current);
      objectUrl.current=URL.createObjectURL(blob);setUrl(objectUrl.current);setStatus('');
    }catch{if(!abort.signal.aborted)setStatus('原音暂不可用或审核凭证已过期，请重新转写。');}
    finally{controller.current=null;}
  }
  return <div><button type="button" className="secondary" onClick={()=>void load()}>载入并核对原音选段 {index+1}</button>
    {url&&<audio controls preload="metadata" src={url} aria-label={'核对原音选段 '+(index+1)} style={{width:'100%'}}/>}
    {status&&<p role="status">{status}</p>}</div>;
}


export function CaptionLesson({id,mime,onQueued,mode='caption'}:{id:string;mime:string;onQueued:(jobId:string)=>Promise<void>;mode?:'caption'|'transcript'}){
  const transcript=mode==='transcript';
  const label=transcript?'语音转写':'字幕';
  const [capable,setCapable]=useState<boolean|null>(null);
  const [tracks,setTracks]=useState<Track[]|null>(null);
  const [savedLocators,setSavedLocators]=useState<DraftLocator[]>([]);
  const [trackIndex,setTrackIndex]=useState('');
  const [duration,setDuration]=useState(0);
  const [windowed,setWindowed]=useState(false);
  const [multi,setMulti]=useState(false);
  const [moreWindows,setMoreWindows]=useState<{from:string;to:string}[]>([{from:'',to:''}]);
  const [from,setFrom]=useState('0');
  const [to,setTo]=useState('');
  const startMs=Math.round(Number(from)*1000),endMs=Math.round(Number(to)*1000);
  const windowValid=!!from.trim()&&!!to.trim()&&Number.isFinite(startMs)&&Number.isFinite(endMs)&&
    startMs>=0&&endMs<=duration&&endMs-startMs>=100&&endMs-startMs<=90000;
  const windows:Window[]=[{start_ms:startMs,end_ms:endMs},...moreWindows.map(w=>({start_ms:Math.round(Number(w.from)*1000),end_ms:Math.round(Number(w.to)*1000)}))];
  const ordered=[...windows].sort((a,b)=>a.start_ms-b.start_ms);
  const multiValid=windowValid&&moreWindows.every(w=>w.from.trim()&&w.to.trim())&&
    ordered.every((w,i)=>Number.isFinite(w.start_ms)&&Number.isFinite(w.end_ms)&&w.start_ms>=0&&w.end_ms<=duration&&
      w.end_ms-w.start_ms>=100&&w.end_ms-w.start_ms<=90000&&(!i||ordered[i-1].end_ms<=w.start_ms))&&
    ordered.reduce((sum,w)=>sum+w.end_ms-w.start_ms,0)<=180000;
  const [captions,setCaptions]=useState<Captions|null>(null);
  const [understanding,setUnderstanding]=useState<Question>(empty());
  const [homework,setHomework]=useState<Question>(empty());
  const [additional,setAdditional]=useState<Question[]>([]);
  const [teaching,setTeaching]=useState<number[]>([]);
  const [teachingChoice,setTeachingChoice]=useState("-1");
  const [corrections,setCorrections]=useState<Record<number,string>>({});
  const [reviewed,setReviewed]=useState(false);
  const [working,setBusy]=useState(false);
  const [status,setStatus]=useState('');
  const player=useRef<HTMLMediaElement|null>(null);
  const root='family/library/media/'+encodeURIComponent(id);
  const preparation=useSourcePreparation(sourcePreparationKey(mode,id),onQueued,()=>setReviewed(false));
  const draft=useCaptionDraft(id,trackIndex,!transcript,captions,captionPacket(understanding,homework,additional,teaching),clear,()=>setReviewed(false));
  const selection=transcript?(windowed?(multi?multiValid?selectionKey(ordered):null:windowValid?selectionKey([{start_ms:startMs,end_ms:endMs}]):null):'full'):null;
  const audioDraft=useTranscriptDraft(id,trackIndex,selection,transcript?captions:null,
    transcriptPacket(captionPacket(understanding,homework,additional,teaching),corrections),clear,()=>setReviewed(false));
  useEffect(()=>{
    if(!transcript||!trackIndex||selection===null||!audioDraft.revision||!audioDraft.updatedAt)return;
    const locator={track:Number(trackIndex),selection,revision:audioDraft.revision,updated_at:audioDraft.updatedAt};
    setSavedLocators(old=>[locator,...old.filter(d=>d.track!==locator.track||d.selection!==locator.selection)]);
  },[transcript,trackIndex,selection,audioDraft.revision,audioDraft.updatedAt]);
  const busy=working||preparation.busy||draft.busy||audioDraft.busy;
  const running=useRef(false);
  async function run(work:()=>Promise<void>){
    if(busy||running.current)return;
    running.current=true;setStatus('');setBusy(true);
    try{await work();}catch(error){
      const code=error instanceof Error?error.message:'';
      setStatus(code==='409'?'原文件、转写模型或审核凭证已变化，请重新提取并审核。':code==='422'?'文件、时间轴或所选依据不支持/超出限制；不会伪造文字稿。请核对选项与时间段。':
        code==='503'?'本地 FFmpeg/FFprobe 或离线语音模型暂不可用。':code==='429'?'本地处理繁忙或已达上限，请稍后重试。':'操作未完成，请重试。');
    }finally{running.current=false;setBusy(false);}
  }
  function clear(){setCaptions(null);setUnderstanding(empty());setHomework(empty());setAdditional([]);setTeaching([]);setTeachingChoice("-1");setCorrections({});setReviewed(false);}
  function leaveDraft(){return !(transcript?audioDraft.dirty:draft.dirty)||window.confirm('尚有未保存的编辑。确定离开当前原素材选段？');}
  function selectSaved(value:string){
    const locator=savedLocators.find(d=>d.track+':'+d.selection===value);
    if(!locator||!leaveDraft())return;
    const segments=parseSelection(locator.selection);
    if(!segments)return;
    clear();setTrackIndex(String(locator.track));setWindowed(segments.length>0);setMulti(segments.length>1);
    setFrom(segments.length?String(segments[0].start_ms/1000):'0');
    setTo(segments.length?String(segments[0].end_ms/1000):String(Math.min(90000,duration)/1000));
    setMoreWindows(segments.length>1?segments.slice(1).map(w=>({from:String(w.start_ms/1000),to:String(w.end_ms/1000)})):[{from:'',to:''}]);
  }
  function acceptTranscript(receipt:TranscriptReceipt,result:Captions){
    if(!audioDraft.accept(receipt,result))return;
    if(!captions&&receipt.draft){
      setUnderstanding(fromDraft(receipt.draft.understanding));setHomework(fromDraft(receipt.draft.homework));
      setAdditional(receipt.draft.additional_checks.map(fromDraft));setTeaching(receipt.draft.additional_teaching_cues);
      setCorrections(Object.fromEntries(receipt.draft.corrections.map(c=>[c.cue_index,c.text])));
    }
    setCaptions(result);setStatus('');
  }
  function choose(index:number,set:(q:Question)=>void){
    set(transcript&&corrections[index]!==undefined?empty(index):captions?.suggestions.find(q=>q.cue_index===index)||empty(index));
    setTeaching(old=>old.filter(i=>i!==index));setTeachingChoice("-1");setReviewed(false);
  }
  function seek(cue:Cue){
    const video=player.current;
    if(!video||video.readyState<1){setStatus('请先等待原素材加载。');return;}
    video.pause();video.currentTime=cue.start_ms/1000;setStatus('已定位到所选时间，可自行播放核对。');
  }
  const questions=[understanding,...additional,homework];
  const used=new Set(questions.filter(q=>q.cue_index>=0).map(q=>q.cue_index));
  const extraOptions=captions?.cues.filter(c=>!used.has(c.index)&&!teaching.includes(c.index))??[];
  const selectedCount=used.size+teaching.length;
  function editText(cue:Cue,value:string){
    setCorrections(old=>({...old,[cue.index]:value}));setReviewed(false);
    // Any reviewed question linked to changed text must be re-entered.
    if(understanding.cue_index===cue.index)setUnderstanding(empty(cue.index));
    if(homework.cue_index===cue.index)setHomework(empty(cue.index));
    setAdditional(old=>old.map(q=>q.cue_index===cue.index?empty(cue.index):q));
  }
  function questionFields(heading:string,value:Question,set:(q:Question)=>void){
    const cue=captions?.cues.find(c=>c.index===value.cue_index);
    return <fieldset className="sfb-form"><legend>{heading}</legend>
      <label>{transcript?'依据转写':'依据字幕'}<select value={value.cue_index} disabled={busy} onChange={e=>choose(Number(e.target.value),set)}>
        <option value="-1">选择时间段</option>{captions?.cues.map(c=><option key={c.index} value={c.index} disabled={c.index!==value.cue_index&&used.has(c.index)}>{span(c)} · {c.text.slice(0,100)}</option>)}</select></label>
      {cue&&<div><p>{span(cue)} · <span lang="en">{cue.text}</span></p>
        {captions?.selected_windows?<small>请核对上方原音选段 {captions.selected_windows.findIndex(w=>w.start_ms<=cue.start_ms&&cue.end_ms<=w.end_ms)+1}。</small>:<button type="button" className="secondary" onClick={()=>seek(cue)}>{transcript?'定位原音频段':'定位原字幕段'}</button>}
        {transcript&&<label>听原音校对后的文字<textarea disabled={busy} maxLength={600}
          value={corrections[cue.index]??cue.text} onChange={e=>editText(cue,e.target.value)}/><small>模型原稿保留；只修改所选时间内听到的文字，不能更改时间戳。改字后需重新核对题目。</small></label>}</div>}
      {(['question','correct','alternate'] as const).map((key,i)=><label key={key}>{['英语问题','正确选项（必须在该'+label+'中）','其他选项（不在该'+label+'中）'][i]}
        <input disabled={busy} value={value[key]} maxLength={160} onChange={e=>{set({...value,[key]:e.target.value});setReviewed(false);}}/></label>)}
    </fieldset>;
  }
  if(!mime?.startsWith('video/')&&!(transcript&&mime?.startsWith('audio/')))return null;
  const valid=reviewed&&captions&&(!transcript||!!captions.receipt)&&(!captions.selected_windows||captions.selected_windows.every(w=>captions.cues.some(c=>c.start_ms>=w.start_ms&&c.end_ms<=w.end_ms&&(used.has(c.index)||teaching.includes(c.index)))))&&questions.every(q=>q.cue_index>=0)&&used.size===questions.length&&selectedCount<=12&&
    questions.every(q=>q.question.trim()&&q.correct.trim()&&q.alternate.trim()&&
      (!transcript||!!(corrections[q.cue_index]??captions.cues.find(c=>c.index===q.cue_index)?.text)?.trim()))&&teaching.every(i=>!!(corrections[i]??captions.cues.find(c=>c.index===i)?.text)?.trim());
  return <section className="sfb-shelf" aria-label={transcript?"按本地转写编课":"按原字幕编课"}>
    <h3>{transcript?'无字幕也能编课 · 本地语音转写':'按原字幕编课（本地）'}</h3>
    <p>{transcript?'仅在个人机器上调用已配置的离线英语语音模型，短素材可完整转写，长素材可选择最多 90 秒的原始时间段；时间戳和文字均需家长听原音核对，不分析画面。':'提取视频自带的文字字幕，选择真实时间段带读并审核题目。不是自动听写或画面理解，无需模型账户。'}</p>
    <button type="button" className="secondary" disabled={busy} onClick={()=>void run(async()=>{
      if(!leaveDraft())return;
      clear();setTrackIndex('');setSavedLocators([]);
      if(transcript){
        const capability=await familyRequest<{available:boolean}>('family/library/transcription-capability');
        setCapable(capability.available);
        if(!capability.available){setTracks(null);return;}
      }
      const data=await familyRequest<{caption_tracks:Track[];audio_tracks:Track[];duration_seconds:number}>(root+'/analyze','POST',{confirm:true});
      const total=Math.floor(data.duration_seconds*1000);
      setDuration(total);setWindowed(total>90000);setMulti(false);setMoreWindows([{from:'',to:''}]);setFrom('0');setTo(String(Math.min(90000,total)/1000));
      setTracks(transcript?data.audio_tracks.map(t=>({...t,supported:true})):data.caption_tracks);
      if(transcript){
        try{setSavedLocators(parseLocators(await familyRequest<unknown>(root+'/transcript-drafts')));}
        catch{setStatus('暂时无法读取已保存的选段列表，可选择原音轨和时间后重试。');}
      }
    })}>{transcript?'检查本地转写能力与音轨':'检查文字字幕轨'}</button>
    {transcript&&capable===false&&<p role="status">尚未配置离线语音模型，无法进行本地语音转写；不会自动调用外部服务。</p>}
    {tracks&&tracks.length===0&&<p role="status">{transcript?'没有可用音轨，无法转写；不能据此判断画面内容。':'没有内嵌字幕轨，暂不能从这个视频生成字幕依据；不是已理解视频内容。'}</p>}
    {tracks&&tracks.length>0&&<>
      <label>{transcript?'选择原音轨':'选择原字幕轨'}<select disabled={busy} value={trackIndex} onChange={e=>{if(leaveDraft()){setTrackIndex(e.target.value);clear();}}}>
        <option value="">请选择</option>{tracks.map(track=><option key={track.index} value={track.index} disabled={!track.supported}>{track.language} · {track.codec} · 轨 {track.index}{track.supported?'':'（不支持文字提取）'}</option>)}</select></label>
      {transcript&&<>
        <p>原素材时长 {(duration/1000).toFixed(3)} 秒。</p>
        {!!savedLocators.length&&<label>从已保存的原音选段继续<select disabled={busy} value={savedLocators.some(d=>String(d.track)===trackIndex&&d.selection===selection)?trackIndex+':'+selection:''} onChange={e=>selectSaved(e.target.value)}>
          <option value="">选择已保存草稿</option>{savedLocators.map(d=><option key={d.track+':'+d.selection} value={d.track+':'+d.selection} disabled={!tracks.some(t=>t.index===d.track)}>
            轨 {d.track} · {d.selection==='full'?'完整短音频':parseSelection(d.selection)?.map(windowLabel).join('；')} · V{d.revision}
          </option>)}</select></label>}
        {duration<=90000&&<label className="sfb-check"><input type="checkbox" checked={windowed} disabled={busy}
          onChange={e=>{if(leaveDraft()){setWindowed(e.target.checked);setMulti(false);clear();}}}/>仅转写指定选段</label>}
        {windowed&&<fieldset className="sfb-form"><legend>选择原素材时间段（最长 90 秒）</legend>
          <label>开始时间（秒）<input type="number" min="0" max={duration/1000} step="0.001" value={from} disabled={busy} onChange={e=>{if(leaveDraft()){setFrom(e.target.value);clear();}}}/></label>
          <label>结束时间（秒）<input type="number" min="0" max={duration/1000} step="0.001" value={to} disabled={busy} onChange={e=>{if(leaveDraft()){setTo(e.target.value);clear();}}}/></label>
          <p>{windowValid?`所选 ${((endMs-startMs)/1000).toFixed(3)} 秒，其他时段不转写、不纳入本课。`:'请输入素材范围内 0.1–90 秒的时间段。'}</p>
          <label className="sfb-check"><input type="checkbox" checked={multi} disabled={busy}
            onChange={e=>{if(leaveDraft()){setMulti(e.target.checked);clear();}}}/>选择多个不连续原音选段</label>
          {multi&&<div className="sfb-form"><p>最多三段，每段 0.1–90 秒，总计最多 180 秒；未选时段完全不转写。</p>
            {moreWindows.map((w,i)=><fieldset className="sfb-form" key={i}><legend>额外原音选段 {i+2}</legend>
              <label>开始时间（秒）<input type="number" min="0" max={duration/1000} step="0.001" value={w.from} disabled={busy}
                onChange={e=>{if(leaveDraft()){setMoreWindows(old=>old.map((v,j)=>i===j?{...v,from:e.target.value}:v));clear();}}}/></label>
              <label>结束时间（秒）<input type="number" min="0" max={duration/1000} step="0.001" value={w.to} disabled={busy}
                onChange={e=>{if(leaveDraft()){setMoreWindows(old=>old.map((v,j)=>i===j?{...v,to:e.target.value}:v));clear();}}}/></label>
              {i>0&&<button type="button" className="secondary" disabled={busy} onClick={()=>{if(leaveDraft()){setMoreWindows(old=>old.filter((_,j)=>i!==j));clear();}}}>移除选段</button>}
            </fieldset>)}
            {moreWindows.length<2&&<button type="button" className="secondary" disabled={busy} onClick={()=>{if(leaveDraft()){setMoreWindows(old=>[...old,{from:'',to:''}]);clear();}}}>添加原音选段</button>}
            <p>{multiValid?'各选段不重叠，按原音时间顺序学习。':'请选择不重叠、在素材范围内且总长不超过 180 秒的选段。'}</p>
          </div>}
          {!captions&&!multi&&(mime.startsWith('audio/')?<audio key={id+'-preview'} src={'/api/'+root+'/content'} controls preload="metadata" aria-label="预听选段原音频" style={{width:'100%'}}/>:
            <video key={id+'-preview'} src={'/api/'+root+'/content'} controls playsInline preload="metadata" aria-label="预览选段原视频" style={{width:'100%',maxHeight:'30vh'}}/>)}
        </fieldset>}
      </>}
      {!transcript&&trackIndex&&!captions&&<CaptionDraftActions draft={draft} disabled={working||preparation.busy}/>}
      {transcript&&trackIndex&&selection!==null&&!captions&&<TranscriptDraftActions draft={audioDraft} disabled={working||preparation.busy}/>}
      <button type="button" disabled={busy||!trackIndex||(!transcript&&draft.blocked)||(transcript&&windowed&&!(multi?multiValid:windowValid))} onClick={()=>void run(async()=>{
        setReviewed(false);
        const original=transcript?await audioDraft.read():null;
        if(transcript&&!original)return;
        if(transcript&&windowed&&multi){
          const receipts:string[]=[];
          for(const [i,w] of ordered.entries()){
            setStatus('正在本地转写第 '+(i+1)+' / '+ordered.length+' 段…');
            const result=await familyRequest<Captions>(root+'/transcriptions','POST',{confirm:true,track:Number(trackIndex),...w});
            if(!result.receipt){setStatus('第 '+(i+1)+' 段没有可审核的语音，请调整选段。');return;}
            receipts.push(result.receipt);
          }
          const result=await familyRequest<Captions>(root+'/combine-transcriptions','POST',{confirm:true,receipts});
          if(original)acceptTranscript(original,result);
        }else{
          const result=await familyRequest<Captions>(root+(transcript?'/transcriptions':'/captions'),'POST',{confirm:true,track:Number(trackIndex),...(transcript&&windowed?{start_ms:startMs,end_ms:endMs}:{})});
          if(!transcript){
            const receipt=draft.accept(result);
            if(!receipt)return;
            if(!captions&&receipt.draft){
              setUnderstanding(fromDraft(receipt.draft.understanding));setHomework(fromDraft(receipt.draft.homework));
              setAdditional(receipt.draft.additional_checks.map(fromDraft));setTeaching(receipt.draft.additional_teaching_cues);
            }
          }
          if(transcript&&original)acceptTranscript(original,result);else setCaptions(result);
        }
      })}>{transcript?(windowed?(multi?'本地转写多个原音选段':'本地转写所选原音片段'):'本地转写完整短音频'):'提取完整字幕轨'}</button>
    </>}
    {captions&&<>
      {transcript&&captions.selected_window&&<p role="status">仅转写原素材 {(captions.selected_window.start_ms/1000).toFixed(3)}–{(captions.selected_window.end_ms/1000).toFixed(3)} 秒；课程依据仅为该选段。</p>}
      {transcript?<p>离线模型生成 {captions.cues.length} 段候选转写 · 原音 {(Number(captions.audio_ms||0)/1000).toFixed(2)} 秒。{captions.receipt?'时间戳与文字均为待核对草稿；模型可能漏听或误写。':'没有可供审核的文字，不据此生成课程。'}</p>:
        <p>提取 {captions.cues.length} 条字幕 · 时间覆盖 {(captions.caption_covered_ms/1000).toFixed(2)} / {(captions.duration_ms/1000).toFixed(2)} 秒。未覆盖时段与画面、发音均未验证。</p>}
      {captions.selected_windows&&captions.receipt?<section aria-label="逐段核对已固定原音">
        <p>课程只包含以下 {captions.selected_windows.length} 段原音，每段至少选一条已核对的带读或题目依据；其他时段不纳入课堂。</p>
        {captions.selected_windows.map((w,i)=><article key={captions.receipt+':'+i} className="sfb-form">
          <strong>原音选段 {i+1} · {windowLabel(w)}</strong>
          <SignedSegmentPreview root={root} index={i} receipt={captions.receipt!}/>
        </article>)}</section>:mime.startsWith('audio/')?<audio ref={node=>{player.current=node;}} src={'/api/'+root+'/content'} controls preload="metadata" aria-label="核对原音频" style={{width:'100%'}}/>:
        <video ref={node=>{player.current=node;}} src={'/api/'+root+'/content'} controls playsInline preload="metadata" aria-label="核对原视频" style={{width:'100%',maxHeight:'35vh'}}/>}
      {captions.cues.length<2&&<p>不足两段可审核依据，暂不编造补充题，可用更多清晰素材。</p>}
      {questionFields(transcript?'理解检查（审核转写依据）':'理解检查（审核字幕依据）',understanding,setUnderstanding)}
      {additional.map((q,i)=><div key={i} className="sfb-form">
        {questionFields('补充理解检查 '+(i+2),q,value=>{setAdditional(old=>old.map((a,j)=>i===j?value:a));setReviewed(false);})}
        <button type="button" className="secondary" disabled={busy} onClick={()=>{setAdditional(old=>old.filter((_,j)=>j!==i));setReviewed(false);}}>移除补充理解检查 {i+2}</button>
      </div>)}
      <button type="button" className="secondary" disabled={busy||additional.length>=6||questions.length+teaching.length>=Math.min(12,captions.cues.length)}
        onClick={()=>{setAdditional(old=>[...old,empty()]);setReviewed(false);}}>添加理解检查</button>
      {questionFields(transcript?'课后补充练习（不同转写依据）':'课后补充练习（不同字幕依据）',homework,setHomework)}
      <details className="sfb-form"><summary>补充带读段落（不出题）</summary>
        <p>已选 {selectedCount} / 12 段，理解检查与课后练习的依据会自动纳入带读。其他段落须核对后单独加入；不把整部视频标为已理解。</p>
        <label>选择补充带读段<select disabled={busy||questions.length+teaching.length>=12} value={teachingChoice} onChange={e=>setTeachingChoice(e.target.value)}>
          <option value="-1">请选择</option>{extraOptions.map(c=><option key={c.index} value={c.index}>{span(c)} · {c.text.slice(0,100)}</option>)}</select></label>
        <button type="button" className="secondary" disabled={busy||teachingChoice==="-1"||questions.length+teaching.length>=12}
          onClick={()=>{const index=Number(teachingChoice);if(extraOptions.some(c=>c.index===index)){setTeaching(old=>[...old,index]);setReviewed(false);}setTeachingChoice("-1");}}>加入带读</button>
        {extraOptions.length>0&&questions.length+teaching.length+extraOptions.length<=12&&<button type="button" className="secondary" disabled={busy}
          onClick={()=>{setTeaching(old=>[...old,...extraOptions.map(c=>c.index)]);setTeachingChoice("-1");setReviewed(false);}}>加入其余全部段落</button>}
        {captions.cues.filter(c=>teaching.includes(c.index)).map(cue=><article key={cue.index} className="sfb-result">
          <p>{span(cue)} · <span lang="en">{cue.text}</span></p>
          {captions?.selected_windows?<small>请核对上方原音选段 {captions.selected_windows.findIndex(w=>w.start_ms<=cue.start_ms&&cue.end_ms<=w.end_ms)+1}。</small>:<button type="button" className="secondary" onClick={()=>seek(cue)}>{transcript?'定位原音频段':'定位原字幕段'}</button>}
          {transcript&&<label>带读段落校对文字<textarea disabled={busy} maxLength={600} value={corrections[cue.index]??cue.text}
            onChange={e=>editText(cue,e.target.value)}/><small>只校对原音文字，不修改时间戳。原模型稿仍保留。</small></label>}
          <button type="button" className="secondary" disabled={busy} onClick={()=>{setTeaching(old=>old.filter(i=>i!==cue.index));setReviewed(false);}}>移除此带读段</button>
        </article>)}
      </details>
      {!transcript&&<CaptionDraftActions draft={draft} disabled={working||preparation.busy}/>}
      {transcript&&selection!==null&&<TranscriptDraftActions draft={audioDraft} disabled={working||preparation.busy}/>}
      <label className="sfb-check"><input type="checkbox" checked={reviewed} disabled={busy} onChange={e=>setReviewed(e.target.checked)}/>{additional.length||teaching.length?(transcript?'我有权使用该素材，已逐段听原音核对所有所选转写、时间和答案；校对后的文字用于编课。':'我有权使用该素材，已逐段核对全部所选字幕、原视频时间和题目答案。'):(transcript?'我有权使用该素材，已听原音核对两段转写、时间和答案；校对后的文字用于编课。':'我有权使用该素材，已核对字幕时间、原视频和两道题的答案。')}</label>
      <button type="button" disabled={!valid||busy||(transcript?audioDraft.blocked:draft.blocked)} onClick={()=>void run(async()=>{
        setReviewed(false);
        await preparation.submit(root+(transcript?'/transcript-authoring-jobs':'/caption-authoring-jobs'),{
          ...(transcript?{receipt:captions.receipt,corrections:[...used,...teaching].filter(i=>corrections[i]!==undefined).map(i=>({cue_index:i,text:corrections[i]}))}:{media_sha:captions.media_sha,track:captions.track.index,track_sha:captions.track_sha}),
          understanding,homework,...(additional.length?{additional_checks:additional}:{}),...(teaching.length?{additional_teaching_cues:teaching}:{}),confirm_reviewed:true,
        });
      })}>{transcript?'准备转写共学课堂':'准备字幕共学课堂'}</button>
    </>}
    <PreparationRecovery preparation={preparation} disabled={working}/>
    {status&&<p role="status">{status}</p>}
  </section>;
}
