import {useRef,useState} from 'react';
import {familyRequest} from './family-api';

type Track={index:number;codec:string;language:string;supported:boolean};
type Cue={index:number;start_ms:number;end_ms:number;text:string};
type Question={cue_index:number;question:string;correct:string;alternate:string};
type Captions={track:Track;track_sha:string;media_sha:string;duration_ms:number;caption_covered_ms:number;cues:Cue[];suggestions:Question[]};
const span=(cue:Cue)=>`${(cue.start_ms/1000).toFixed(3)}–${(cue.end_ms/1000).toFixed(3)} 秒`;
const empty=(index=-1):Question=>({cue_index:index,question:'',correct:'',alternate:''});

export function CaptionLesson({id,mime,onQueued}:{id:string;mime:string;onQueued:()=>Promise<void>}){
  const [tracks,setTracks]=useState<Track[]|null>(null);
  const [trackIndex,setTrackIndex]=useState('');
  const [captions,setCaptions]=useState<Captions|null>(null);
  const [understanding,setUnderstanding]=useState<Question>(empty());
  const [homework,setHomework]=useState<Question>(empty());
  const [reviewed,setReviewed]=useState(false);
  const [busy,setBusy]=useState(false);
  const [status,setStatus]=useState('');
  const player=useRef<HTMLVideoElement|null>(null);
  const root='family/library/media/'+encodeURIComponent(id);
  async function run(work:()=>Promise<void>){
    if(busy)return;
    setStatus('');setBusy(true);
    try{await work();}catch(error){
      const code=error instanceof Error?error.message:'';
      setStatus(code==='409'?'原文件或字幕版本已变化，请重新提取并审核。':code==='422'?'字幕为空、不支持或超出完整轨限制；不会伪造文字稿。请核对选项与字幕依据。':
        code==='503'?'本地 FFmpeg/FFprobe 暂不可用。':code==='429'?'本地处理繁忙或已达上限，请稍后重试。':'操作未完成，请重试。');
    }finally{setBusy(false);}
  }
  function clear(){setCaptions(null);setUnderstanding(empty());setHomework(empty());setReviewed(false);}
  function choose(index:number,set:(q:Question)=>void){
    set(captions?.suggestions.find(q=>q.cue_index===index)||empty(index));setReviewed(false);
  }
  function seek(cue:Cue){
    const video=player.current;
    if(!video||video.readyState<1){setStatus('请先等待原视频加载。');return;}
    video.pause();video.currentTime=cue.start_ms/1000;setStatus('已定位到所选字幕时间，可自行播放核对。');
  }
  function questionFields(label:string,value:Question,set:(q:Question)=>void){
    const cue=captions?.cues.find(c=>c.index===value.cue_index);
    return <fieldset className="sfb-form"><legend>{label}</legend>
      <label>依据字幕<select value={value.cue_index} disabled={busy} onChange={e=>choose(Number(e.target.value),set)}>
        <option value="-1">选择时间段</option>{captions?.cues.map(c=><option key={c.index} value={c.index}>{span(c)} · {c.text.slice(0,100)}</option>)}</select></label>
      {cue&&<div><p>{span(cue)} · <span lang="en">{cue.text}</span></p>
        <button type="button" className="secondary" onClick={()=>seek(cue)}>定位原字幕段</button></div>}
      {(['question','correct','alternate'] as const).map((key,i)=><label key={key}>{['英语问题','正确选项（必须在该字幕中）','其他选项（不在该字幕中）'][i]}
        <input disabled={busy} value={value[key]} maxLength={160} onChange={e=>{set({...value,[key]:e.target.value});setReviewed(false);}}/></label>)}
    </fieldset>;
  }
  if(!mime?.startsWith('video/'))return null;
  const valid=reviewed&&captions&&understanding.cue_index>=0&&homework.cue_index>=0&&understanding.cue_index!==homework.cue_index&&
    [understanding,homework].every(q=>q.question.trim()&&q.correct.trim()&&q.alternate.trim());
  return <section className="sfb-shelf" aria-label="按原字幕编课">
    <h3>按原字幕编课（本地）</h3>
    <p>提取视频自带的文字字幕，选择两处真实时间段审核题目。不是自动听写或画面理解，无需模型账户。</p>
    <button type="button" className="secondary" disabled={busy} onClick={()=>void run(async()=>{
      clear();setTrackIndex('');
      const data=await familyRequest<{caption_tracks:Track[]}>(root+'/analyze','POST',{confirm:true});
      setTracks(data.caption_tracks);
    })}>检查文字字幕轨</button>
    {tracks&&tracks.length===0&&<p role="status">没有内嵌字幕轨，暂不能从这个视频生成字幕依据；不是已理解视频内容。</p>}
    {tracks&&tracks.length>0&&<>
      <label>选择原字幕轨<select disabled={busy} value={trackIndex} onChange={e=>{setTrackIndex(e.target.value);clear();}}>
        <option value="">请选择</option>{tracks.map(track=><option key={track.index} value={track.index} disabled={!track.supported}>{track.language} · {track.codec} · 轨 {track.index}{track.supported?'':'（不支持文字提取）'}</option>)}</select></label>
      <button type="button" disabled={busy||!trackIndex} onClick={()=>void run(async()=>{
        clear();const result=await familyRequest<Captions>(root+'/captions','POST',{confirm:true,track:Number(trackIndex)});setCaptions(result);
      })}>提取完整字幕轨</button>
    </>}
    {captions&&<>
      <p>提取 {captions.cues.length} 条字幕 · 时间覆盖 {(captions.caption_covered_ms/1000).toFixed(2)} / {(captions.duration_ms/1000).toFixed(2)} 秒。未覆盖时段与画面、发音均未验证。</p>
      <video ref={player} src={'/api/'+root+'/content'} controls playsInline preload="metadata" aria-label="核对原视频" style={{width:'100%',maxHeight:'35vh'}}/>
      {questionFields('理解检查（审核字幕依据）',understanding,setUnderstanding)}
      {questionFields('课后补充练习（不同字幕依据）',homework,setHomework)}
      <label className="sfb-check"><input type="checkbox" checked={reviewed} disabled={busy} onChange={e=>setReviewed(e.target.checked)}/>我有权使用该素材，已核对字幕时间、原视频和两道题的答案。</label>
      <button type="button" disabled={!valid||busy} onClick={()=>void run(async()=>{
        await familyRequest(root+'/caption-authoring-jobs','POST',{
          request_id:crypto.randomUUID(),media_sha:captions.media_sha,track:captions.track.index,track_sha:captions.track_sha,
          understanding,homework,confirm_reviewed:true,
        });
        await onQueued();setStatus('已加入待确认课程。');setReviewed(false);
      })}>准备字幕共学课堂</button>
    </>}
    {status&&<p role="status">{status}</p>}
  </section>;
}
