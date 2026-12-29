import {useRef,useState} from 'react';
import {familyRequest} from './family-api';

type Track={index:number;codec:string;language:string;supported:boolean};
type Cue={index:number;start_ms:number;end_ms:number;text:string};
type Question={cue_index:number;question:string;correct:string;alternate:string};
type Captions={track:Track;track_sha:string;media_sha:string;duration_ms:number;caption_covered_ms:number;cues:Cue[];suggestions:Question[];receipt?:string|null;transcript_status?:string;audio_ms?:number;selected_window?:{start_ms:number;end_ms:number}};
const span=(cue:Cue)=>`${(cue.start_ms/1000).toFixed(3)}–${(cue.end_ms/1000).toFixed(3)} 秒`;
const empty=(index=-1):Question=>({cue_index:index,question:'',correct:'',alternate:''});

export function CaptionLesson({id,mime,onQueued,mode='caption'}:{id:string;mime:string;onQueued:()=>Promise<void>;mode?:'caption'|'transcript'}){
  const transcript=mode==='transcript';
  const label=transcript?'语音转写':'字幕';
  const [capable,setCapable]=useState<boolean|null>(null);
  const [tracks,setTracks]=useState<Track[]|null>(null);
  const [trackIndex,setTrackIndex]=useState('');
  const [duration,setDuration]=useState(0);
  const [windowed,setWindowed]=useState(false);
  const [from,setFrom]=useState('0');
  const [to,setTo]=useState('');
  const startMs=Math.round(Number(from)*1000),endMs=Math.round(Number(to)*1000);
  const windowValid=!!from.trim()&&!!to.trim()&&Number.isFinite(startMs)&&Number.isFinite(endMs)&&
    startMs>=0&&endMs<=duration&&endMs-startMs>=100&&endMs-startMs<=90000;
  const [captions,setCaptions]=useState<Captions|null>(null);
  const [understanding,setUnderstanding]=useState<Question>(empty());
  const [homework,setHomework]=useState<Question>(empty());
  const [corrections,setCorrections]=useState<Record<number,string>>({});
  const [reviewed,setReviewed]=useState(false);
  const [busy,setBusy]=useState(false);
  const [status,setStatus]=useState('');
  const player=useRef<HTMLMediaElement|null>(null);
  const root='family/library/media/'+encodeURIComponent(id);
  async function run(work:()=>Promise<void>){
    if(busy)return;
    setStatus('');setBusy(true);
    try{await work();}catch(error){
      const code=error instanceof Error?error.message:'';
      setStatus(code==='409'?'原文件、转写模型或审核凭证已变化，请重新提取并审核。':code==='422'?'文件、时间轴或所选依据不支持/超出限制；不会伪造文字稿。请核对选项与时间段。':
        code==='503'?'本地 FFmpeg/FFprobe 或离线语音模型暂不可用。':code==='429'?'本地处理繁忙或已达上限，请稍后重试。':'操作未完成，请重试。');
    }finally{setBusy(false);}
  }
  function clear(){setCaptions(null);setUnderstanding(empty());setHomework(empty());setCorrections({});setReviewed(false);}
  function choose(index:number,set:(q:Question)=>void){
    set(transcript&&corrections[index]!==undefined?empty(index):captions?.suggestions.find(q=>q.cue_index===index)||empty(index));setReviewed(false);
  }
  function seek(cue:Cue){
    const video=player.current;
    if(!video||video.readyState<1){setStatus('请先等待原素材加载。');return;}
    video.pause();video.currentTime=cue.start_ms/1000;setStatus('已定位到所选时间，可自行播放核对。');
  }
  function questionFields(heading:string,value:Question,set:(q:Question)=>void){
    const cue=captions?.cues.find(c=>c.index===value.cue_index);
    return <fieldset className="sfb-form"><legend>{heading}</legend>
      <label>{transcript?'依据转写':'依据字幕'}<select value={value.cue_index} disabled={busy} onChange={e=>choose(Number(e.target.value),set)}>
        <option value="-1">选择时间段</option>{captions?.cues.map(c=><option key={c.index} value={c.index}>{span(c)} · {c.text.slice(0,100)}</option>)}</select></label>
      {cue&&<div><p>{span(cue)} · <span lang="en">{cue.text}</span></p>
        <button type="button" className="secondary" onClick={()=>seek(cue)}>{transcript?'定位原音频段':'定位原字幕段'}</button>
        {transcript&&<label>听原音校对后的文字<textarea disabled={busy} maxLength={600}
          value={corrections[cue.index]??cue.text} onChange={e=>{
            setCorrections(old=>({...old,[cue.index]:e.target.value}));setReviewed(false);
            // Do not carry a question or answer generated from an obsolete recognition.
            if(understanding.cue_index===cue.index)setUnderstanding(empty(cue.index));
            if(homework.cue_index===cue.index)setHomework(empty(cue.index));
          }}/><small>模型原稿保留；只修改所选时间内听到的文字，不能更改时间戳。改字后需重新核对题目。</small></label>}</div>}
      {(['question','correct','alternate'] as const).map((key,i)=><label key={key}>{['英语问题','正确选项（必须在该'+label+'中）','其他选项（不在该'+label+'中）'][i]}
        <input disabled={busy} value={value[key]} maxLength={160} onChange={e=>{set({...value,[key]:e.target.value});setReviewed(false);}}/></label>)}
    </fieldset>;
  }
  if(!mime?.startsWith('video/')&&!(transcript&&mime?.startsWith('audio/')))return null;
  const valid=reviewed&&captions&&(!transcript||!!captions.receipt)&&understanding.cue_index>=0&&homework.cue_index>=0&&understanding.cue_index!==homework.cue_index&&
    [understanding,homework].every(q=>q.question.trim()&&q.correct.trim()&&q.alternate.trim()&&
      (!transcript||!!(corrections[q.cue_index]??captions.cues.find(c=>c.index===q.cue_index)?.text)?.trim()));
  return <section className="sfb-shelf" aria-label={transcript?"按本地转写编课":"按原字幕编课"}>
    <h3>{transcript?'无字幕也能编课 · 本地语音转写':'按原字幕编课（本地）'}</h3>
    <p>{transcript?'仅在个人机器上调用已配置的离线英语语音模型，短素材可完整转写，长素材可选择最多 90 秒的原始时间段；时间戳和文字均需家长听原音核对，不分析画面。':'提取视频自带的文字字幕，选择两处真实时间段审核题目。不是自动听写或画面理解，无需模型账户。'}</p>
    <button type="button" className="secondary" disabled={busy} onClick={()=>void run(async()=>{
      clear();setTrackIndex('');
      if(transcript){
        const capability=await familyRequest<{available:boolean}>('family/library/transcription-capability');
        setCapable(capability.available);
        if(!capability.available){setTracks(null);return;}
      }
      const data=await familyRequest<{caption_tracks:Track[];audio_tracks:Track[];duration_seconds:number}>(root+'/analyze','POST',{confirm:true});
      const total=Math.floor(data.duration_seconds*1000);
      setDuration(total);setWindowed(total>90000);setFrom('0');setTo(String(Math.min(90000,total)/1000));
      setTracks(transcript?data.audio_tracks.map(t=>({...t,supported:true})):data.caption_tracks);
    })}>{transcript?'检查本地转写能力与音轨':'检查文字字幕轨'}</button>
    {transcript&&capable===false&&<p role="status">尚未配置离线语音模型，无法进行本地语音转写；不会自动调用外部服务。</p>}
    {tracks&&tracks.length===0&&<p role="status">{transcript?'没有可用音轨，无法转写；不能据此判断画面内容。':'没有内嵌字幕轨，暂不能从这个视频生成字幕依据；不是已理解视频内容。'}</p>}
    {tracks&&tracks.length>0&&<>
      <label>{transcript?'选择原音轨':'选择原字幕轨'}<select disabled={busy} value={trackIndex} onChange={e=>{setTrackIndex(e.target.value);clear();}}>
        <option value="">请选择</option>{tracks.map(track=><option key={track.index} value={track.index} disabled={!track.supported}>{track.language} · {track.codec} · 轨 {track.index}{track.supported?'':'（不支持文字提取）'}</option>)}</select></label>
      {transcript&&<>
        <p>原素材时长 {(duration/1000).toFixed(3)} 秒。</p>
        {duration<=90000&&<label className="sfb-check"><input type="checkbox" checked={windowed} disabled={busy}
          onChange={e=>{setWindowed(e.target.checked);clear();}}/>仅转写指定选段</label>}
        {windowed&&<fieldset className="sfb-form"><legend>选择原素材时间段（最长 90 秒）</legend>
          <label>开始时间（秒）<input type="number" min="0" max={duration/1000} step="0.001" value={from} disabled={busy} onChange={e=>{setFrom(e.target.value);clear();}}/></label>
          <label>结束时间（秒）<input type="number" min="0" max={duration/1000} step="0.001" value={to} disabled={busy} onChange={e=>{setTo(e.target.value);clear();}}/></label>
          <p>{windowValid?`所选 ${((endMs-startMs)/1000).toFixed(3)} 秒，其他时段不转写、不纳入本课。`:'请输入素材范围内 0.1–90 秒的时间段。'}</p>
          {!captions&&(mime.startsWith('audio/')?<audio key={id+'-preview'} src={'/api/'+root+'/content'} controls preload="metadata" aria-label="预听选段原音频" style={{width:'100%'}}/>:
            <video key={id+'-preview'} src={'/api/'+root+'/content'} controls playsInline preload="metadata" aria-label="预览选段原视频" style={{width:'100%',maxHeight:'30vh'}}/>)}
        </fieldset>}
      </>}
      <button type="button" disabled={busy||!trackIndex||(transcript&&windowed&&!windowValid)} onClick={()=>void run(async()=>{
        clear();const result=await familyRequest<Captions>(root+(transcript?'/transcriptions':'/captions'),'POST',{confirm:true,track:Number(trackIndex),...(transcript&&windowed?{start_ms:startMs,end_ms:endMs}:{})});setCaptions(result);
      })}>{transcript?(windowed?'本地转写所选原音片段':'本地转写完整短音频'):'提取完整字幕轨'}</button>
    </>}
    {captions&&<>
      {transcript&&captions.selected_window&&<p role="status">仅转写原素材 {(captions.selected_window.start_ms/1000).toFixed(3)}–{(captions.selected_window.end_ms/1000).toFixed(3)} 秒；课程依据仅为该选段。</p>}
      {transcript?<p>离线模型生成 {captions.cues.length} 段候选转写 · 原音 {(Number(captions.audio_ms||0)/1000).toFixed(2)} 秒。{captions.receipt?'时间戳与文字均为待核对草稿；模型可能漏听或误写。':'没有可供审核的文字，不据此生成课程。'}</p>:
        <p>提取 {captions.cues.length} 条字幕 · 时间覆盖 {(captions.caption_covered_ms/1000).toFixed(2)} / {(captions.duration_ms/1000).toFixed(2)} 秒。未覆盖时段与画面、发音均未验证。</p>}
      {mime.startsWith('audio/')?<audio ref={node=>{player.current=node;}} src={'/api/'+root+'/content'} controls preload="metadata" aria-label="核对原音频" style={{width:'100%'}}/>:
        <video ref={node=>{player.current=node;}} src={'/api/'+root+'/content'} controls playsInline preload="metadata" aria-label="核对原视频" style={{width:'100%',maxHeight:'35vh'}}/>}
      {captions.cues.length<2&&<p>不足两段可审核依据，暂不编造补充题，可用更多清晰素材。</p>}
      {questionFields(transcript?'理解检查（审核转写依据）':'理解检查（审核字幕依据）',understanding,setUnderstanding)}
      {questionFields(transcript?'课后补充练习（不同转写依据）':'课后补充练习（不同字幕依据）',homework,setHomework)}
      <label className="sfb-check"><input type="checkbox" checked={reviewed} disabled={busy} onChange={e=>setReviewed(e.target.checked)}/>{transcript?'我有权使用该素材，已听原音核对两段转写、时间和答案；校对后的文字用于编课。':'我有权使用该素材，已核对字幕时间、原视频和两道题的答案。'}</label>
      <button type="button" disabled={!valid||busy} onClick={()=>void run(async()=>{
        await familyRequest(root+(transcript?'/transcript-authoring-jobs':'/caption-authoring-jobs'),'POST',{
          request_id:crypto.randomUUID(),...(transcript?{receipt:captions.receipt,corrections:[understanding,homework].filter(q=>corrections[q.cue_index]!==undefined).map(q=>({cue_index:q.cue_index,text:corrections[q.cue_index]}))}:{media_sha:captions.media_sha,track:captions.track.index,track_sha:captions.track_sha}),
          understanding,homework,confirm_reviewed:true,
        });
        await onQueued();setStatus('已加入待确认课程。');setReviewed(false);
      })}>{transcript?'准备转写共学课堂':'准备字幕共学课堂'}</button>
    </>}
    {status&&<p role="status">{status}</p>}
  </section>;
}
