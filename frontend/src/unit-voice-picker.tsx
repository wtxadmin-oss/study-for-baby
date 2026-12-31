import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {isUnitCaptionCue,type UnitMedia,type UnitVoiceRevision,type UnitCaptionCue} from './paired-draft';

type Tracks={duration_seconds:number;audio_tracks:{index:number;language:string;codec:string}[]};
type Draft={media_sha:string;receipt:string|null;track:{index:number};selected_window:{start_ms:number;end_ms:number};cues:UnitCaptionCue[]};
type Pending=Draft&{receipt:string};
type Props={item:UnitMedia;disabled:boolean;onResolving:(busy:boolean)=>void;onChange:(item:UnitMedia)=>void};

const ms=(value:string)=>Math.round(Number(value)*1000);
const span=(start:number,end:number)=>(start/1000).toFixed(3)+'–'+(end/1000).toFixed(3)+' 秒';

export function UnitVoicePicker({item,disabled,onResolving,onChange}:Props){
  const root='family/library/media/'+encodeURIComponent(item.media_id);
  const [tracks,setTracks]=useState<Tracks|null>(null),[track,setTrack]=useState('');
  const [start,setStart]=useState('0'),[end,setEnd]=useState('');
  const [pending,setPending]=useState<Pending|null>(null);
  const [revisions,setRevisions]=useState<UnitVoiceRevision[]>([]),[choice,setChoice]=useState('');
  const [edits,setEdits]=useState<Record<number,string>>({}),[reviewed,setReviewed]=useState(false);
  const [preview,setPreview]=useState(''),[heard,setHeard]=useState(false);
  const [status,setStatus]=useState(''),[working,setWorking]=useState(false);
  const lock=useRef(false),generation=useRef(0),previewRef=useRef('');
  useEffect(()=>()=>{generation.current++;if(previewRef.current)URL.revokeObjectURL(previewRef.current);},[]);
  const update=(next:UnitVoiceRevision|null)=>{
    const {transcript:old,...rest}=item;
    onChange(next?{...rest,transcript:{id:next.id,digest:next.digest}}:rest);
  };
  const clearPreview=()=>{
    if(previewRef.current)URL.revokeObjectURL(previewRef.current);
    previewRef.current='';setPreview('');setHeard(false);
  };
  const clearDraft=()=>{setPending(null);setEdits({});setReviewed(false);clearPreview();};
  async function run(work:(live:()=>boolean)=>Promise<void>){
    if(disabled||lock.current)return;
    lock.current=true;setWorking(true);onResolving(true);setStatus('');
    const id=++generation.current,live=()=>generation.current===id;
    try{await work(live);}catch{if(live())setStatus('无法核对固定原音。请检查本机离线转写服务、所选音轨和时间段，再重试。');}
    finally{if(live()){lock.current=false;setWorking(false);onResolving(false);}}
  }
  async function load(){
    await run(async live=>{
      const result=await familyRequest<{revisions:UnitVoiceRevision[]}>(root+'/unit-voice');
      if(!live())return;
      if(result.revisions.some(r=>r.source_sha256!==item.sha256||!r.cues.every(isUnitCaptionCue)))throw new Error('revision');
      setRevisions(result.revisions);
      if(item.transcript&&!result.revisions.some(r=>r.id===item.transcript?.id&&r.digest===item.transcript.digest))throw new Error('missing');
      setStatus(result.revisions.length?'已读取固定转写版本，可复听选段原音。':'暂无固定审核版本，可先本地转写。');
    });
  }
  async function analyze(){
    await run(async live=>{
      const data=await familyRequest<Tracks>(root+'/analyze','POST',{confirm:true});
      if(!live())return;
      clearDraft();setTracks(data);setTrack(data.audio_tracks.length===1?String(data.audio_tracks[0].index):'');
      setStart('0');setEnd(String(Math.floor(Math.min(90,data.duration_seconds)*1000)/1000));
      if(!data.audio_tracks.length)setStatus('此素材没有可用音轨。');
    });
  }
  const validWindow=tracks&&track!==''&&start!==''&&end!==''&&Number.isFinite(ms(start))&&Number.isFinite(ms(end))&&
    ms(start)>=0&&ms(end)<=Math.floor(tracks.duration_seconds*1000)&&ms(end)-ms(start)>=100&&ms(end)-ms(start)<=90000;
  async function transcribe(){
    if(!validWindow)return;
    await run(async live=>{
      clearDraft();
      const data=await familyRequest<Draft>(root+'/transcriptions','POST',{confirm:true,track:Number(track),start_ms:ms(start),end_ms:ms(end)});
      if(!live())return;
      if(data.media_sha!==item.sha256||data.track.index!==Number(track)||data.selected_window?.start_ms!==ms(start)||
        data.selected_window?.end_ms!==ms(end)||!data.receipt||!data.cues.length||!data.cues.every(isUnitCaptionCue))
        throw new Error('no transcript');
      const response=await fetch('/api/'+root+'/transcription-segment',{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({receipt:data.receipt,index:0,confirm:true})});
      if(!response.ok)throw new Error('preview unavailable');
      const blob=await response.blob();if(!live())return;
      previewRef.current=URL.createObjectURL(blob);setPreview(previewRef.current);
      setPending({...data,receipt:data.receipt});
      setStatus('本机识别完成。请复听选段、选择需要陪读的句子并校正。');
    });
  }
  const keys=Object.keys(edits).map(Number).sort((a,b)=>a-b);
  const canReview=heard&&keys.length>0&&keys.length<=3&&keys.every(i=>edits[i].trim()&&edits[i].length<=600&&!/[<>\u0000-\u001f]|:\/\//.test(edits[i]));
  async function save(){
    if(!pending||!canReview||!reviewed)return;
    await run(async live=>{
      const result=await familyRequest<UnitVoiceRevision>(root+'/unit-voice','POST',{
        receipt:pending.receipt,confirm_reviewed:true,indexes:keys,
        corrections:keys.filter(i=>edits[i]!==pending.cues.find(c=>c.index===i)?.text).map(i=>({cue_index:i,text:edits[i]}))});
      if(!live())return;
      if(result.source_sha256!==item.sha256||!result.cues.every(isUnitCaptionCue))throw new Error('revision');
      setRevisions(old=>[...old.filter(r=>r.id!==result.id),result]);update(result);clearDraft();
      setStatus('已固定家长核对的原音片段，可保存备课草稿。');
    });
  }
  const selected=revisions.find(r=>r.id===item.transcript?.id&&r.digest===item.transcript.digest);
  const existing=revisions.find(r=>r.id===choice);
  return <details><summary>Momo 原音转写陪学（可选{item.transcript?' · 已固定':''}）</summary>
    <p>选择一段不超过 90 秒的原音。本机识别，家长复听并校对最多三句；不上传模型，也不计分。</p>
    <button type="button" className="secondary" disabled={disabled||working} onClick={()=>void load()}>{item.transcript?'重新核对固定原音':'读取已有审核原音'}</button>
    {item.transcript?<><p>固定审核版本 {item.transcript.digest.slice(0,12)}</p>
      {selected&&<article className="caption-teaching-card"><small>音轨 {selected.track} · 原音 {span(selected.start_ms,selected.end_ms)}</small>
        <audio controls preload="metadata" aria-label="固定审核原音" src={'/api/'+root+'/unit-voice/'+encodeURIComponent(selected.id)+'/audio?digest='+selected.digest} style={{width:'100%'}}/>
        {selected.cues.map(c=><p lang="en" key={c.index}>{c.text}</p>)}</article>}
      <button type="button" className="secondary" disabled={disabled||working} onClick={()=>{update(null);setChoice('');}}>移除原音审核版本</button>
    </>:<>
      {!!revisions.length&&<><label>选择已审核原音<select disabled={disabled||working} value={choice} onChange={e=>setChoice(e.target.value)}>
        <option value="">选择固定原音片段</option>{revisions.map(r=><option key={r.id} value={r.id}>{span(r.start_ms,r.end_ms)} · {r.cues[0]?.text}</option>)}</select></label>
        {existing&&<article className="caption-teaching-card"><audio controls preload="metadata" aria-label="复听固定原音" src={'/api/'+root+'/unit-voice/'+encodeURIComponent(existing.id)+'/audio?digest='+existing.digest} style={{width:'100%'}}/>
          {existing.cues.map(c=><p key={c.index} lang="en">{c.text}</p>)}
          <button type="button" disabled={disabled||working} onClick={()=>{update(existing);clearDraft();}}>使用此固定原音</button></article>}</>}
      <button type="button" className="secondary" disabled={disabled||working} onClick={()=>void analyze()}>检查原音轨</button>
      {tracks&&<><label>原音轨<select disabled={disabled||working} value={track} onChange={e=>{setTrack(e.target.value);clearDraft();}}>
        <option value="">选择音轨</option>{tracks.audio_tracks.map(t=><option key={t.index} value={t.index}>{t.index} · {t.language} · {t.codec}</option>)}</select></label>
        <label>开始秒数<input type="number" min="0" step=".001" value={start} disabled={disabled||working} onChange={e=>{setStart(e.target.value);clearDraft();}}/></label>
        <label>结束秒数<input type="number" min=".1" max={tracks.duration_seconds} step=".001" value={end} disabled={disabled||working} onChange={e=>{setEnd(e.target.value);clearDraft();}}/></label>
        <button type="button" className="secondary" disabled={disabled||working||!validWindow} onClick={()=>void transcribe()}>本机转写选段</button></>}
      {pending&&<><audio controls preload="metadata" src={preview} aria-label="复听选段原音" onEnded={()=>setHeard(true)} onError={()=>{setHeard(false);setReviewed(false);}} style={{width:'100%'}}/>
        <small>原音必须播放到结束，随后确认选择和校对。不代表机器判断听懂。</small>
        {pending.cues.map(c=><article key={c.index} className="caption-teaching-card">
          <label><input type="checkbox" checked={c.index in edits} disabled={disabled||working||(!(c.index in edits)&&keys.length>=3)} onChange={e=>{
            setReviewed(false);setEdits(old=>{const next={...old};if(e.target.checked)next[c.index]=c.text;else delete next[c.index];return next;});}}/>
            {span(c.start_ms,c.end_ms)} · <span lang="en">{c.text}</span></label>
          {c.index in edits&&<label>核对转写 {c.index+1}<input maxLength={600} value={edits[c.index]} disabled={disabled||working} onChange={e=>{setReviewed(false);setEdits(old=>({...old,[c.index]:e.target.value}));}}/></label>}
        </article>)}
        <label><input type="checkbox" checked={reviewed} disabled={disabled||working||!canReview} onChange={e=>setReviewed(e.target.checked)}/>我复听了所选原音，并核对以上句子。</label>
        <button type="button" disabled={disabled||working||!canReview||!reviewed} onClick={()=>void save()}>固定审核原音</button></>}
    </>}
    {working&&<p role="status">本机正在核对原音…</p>}{status&&<p role="status">{status}</p>}
  </details>;
}
