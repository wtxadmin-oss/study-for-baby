import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {isUnitCaptionCue,type UnitMedia,type UnitVoiceRevision,type UnitVoiceRef,type UnitCaptionCue} from './paired-draft';

import {voiceRefs,sameRef,validVoiceSeries,withVoiceRefs} from './unit-voice-series';

type Tracks={duration_seconds:number;audio_tracks:{index:number;language:string;codec:string}[]};
type Draft={media_sha:string;receipt:string|null;track:{index:number};selected_window:{start_ms:number;end_ms:number};cues:UnitCaptionCue[];target?:'private_server'};
type Pending=Draft&{receipt:string};
type Props={item:UnitMedia;maxSegments:number;disabled:boolean;onResolving:(busy:boolean)=>void;onChange:(item:UnitMedia)=>void};

const ms=(value:string)=>Math.round(Number(value)*1000);
const span=(start:number,end:number)=>(start/1000).toFixed(3)+'–'+(end/1000).toFixed(3)+' 秒';

export function UnitVoicePicker({item,maxSegments,disabled,onResolving,onChange}:Props){
  const root='family/library/media/'+encodeURIComponent(item.media_id);
  const [tracks,setTracks]=useState<Tracks|null>(null),[track,setTrack]=useState('');
  const [destination,setDestination]=useState<'own_computer'|'private_server'|null>(null);
  const [start,setStart]=useState('0'),[end,setEnd]=useState('');
  const [pending,setPending]=useState<Pending|null>(null);
  const [revisions,setRevisions]=useState<UnitVoiceRevision[]>([]),[choice,setChoice]=useState('');
  const [edits,setEdits]=useState<Record<number,string>>({}),[reviewed,setReviewed]=useState(false);
  const [preview,setPreview]=useState(''),[heard,setHeard]=useState(false);
  const [status,setStatus]=useState(''),[working,setWorking]=useState(false);
  const lock=useRef(false),generation=useRef(0),previewRef=useRef('');
  const player=useRef<HTMLAudioElement|null>(null);
  const [failedAudio,setFailedAudio]=useState<string[]>([]);
  const [retryAudio,setRetryAudio]=useState<Record<string,number>>({});
  const play=(node:HTMLAudioElement)=>{if(player.current!==node)player.current?.pause();player.current=node;};
  useEffect(()=>()=>{generation.current++;player.current?.pause();if(previewRef.current)URL.revokeObjectURL(previewRef.current);},[]);
  const refs=voiceRefs(item);
  const selected=refs.map(ref=>revisions.find(r=>sameRef(ref,r))).filter((r):r is UnitVoiceRevision=>!!r);
  const loaded=selected.length===refs.length;
  const canAdd=refs.length<maxSegments&&loaded;
  const accept=(next:UnitVoiceRevision)=>{
    if(!canAdd||!validVoiceSeries([...selected,next],item.sha256,maxSegments)){
      setStatus('只能按原音顺序加入不同、不重叠的同一音轨片段，累计不超过 180 秒。');return false;
    }
    onChange(withVoiceRefs(item,[...refs,next]));setChoice('');return true;
  };
  const remove=(ref:UnitVoiceRef)=>{onChange(withVoiceRefs(item,refs.filter(r=>!sameRef(r,ref))));setChoice('');clearDraft();};
  const clearPreview=()=>{
    if(previewRef.current)URL.revokeObjectURL(previewRef.current);
    previewRef.current='';setPreview('');setHeard(false);
  };
  const clearDraft=()=>{setPending(null);setEdits({});setReviewed(false);clearPreview();};
  async function run(work:(live:()=>boolean)=>Promise<void>){
    if(disabled||lock.current)return;
    lock.current=true;player.current?.pause();setWorking(true);onResolving(true);setStatus('');
    const id=++generation.current,live=()=>generation.current===id;
    try{await work(live);}catch{if(live())setStatus('无法核对固定原音。请检查当前离线转写服务、所选音轨和时间段，再重试。');}
    finally{if(live()){lock.current=false;setWorking(false);onResolving(false);}}
  }
  async function load(){
    await run(async live=>{
      const result=await familyRequest<{revisions:UnitVoiceRevision[]}>(root+'/unit-voice');
      if(!live())return;
      if(result.revisions.some(r=>r.source_sha256!==item.sha256||!r.cues.every(isUnitCaptionCue)))throw new Error('revision');
      setRevisions(result.revisions);
      if(refs.some(ref=>!result.revisions.some(r=>sameRef(r,ref))))throw new Error('missing');
      setStatus(result.revisions.length?'已读取固定转写版本，可复听选段原音。':'暂无固定审核版本，可检查当前可用的离线转写。');
    });
  }
  async function analyze(){
    await run(async live=>{
      const [local,remote]=await Promise.all([
        familyRequest<{available:boolean}>('family/library/transcription-capability'),
        familyRequest<{available:boolean;target:string}>('family/library/private-unit-voice-capability')
      ]);
      if(!live())return;
      const target=local.available?'own_computer':remote.available&&remote.target==='private_server'?'private_server':null;
      setDestination(target);
      if(!target){setTracks(null);clearDraft();setStatus('当前未启用原音转写。仍可使用已有审核原音。');return;}
      const data=await familyRequest<Tracks>(root+'/analyze','POST',{confirm:true});
      if(!live())return;
      clearDraft();setTracks(data);const last=selected.at(-1);const nextStart=(last?.end_ms??0)/1000;
      setTrack(last?String(last.track):data.audio_tracks.length===1?String(data.audio_tracks[0].index):'');
      setStart(String(nextStart));setEnd(String(Math.floor(Math.min(nextStart+90,data.duration_seconds)*1000)/1000));
      if(!data.audio_tracks.length)setStatus('此素材没有可用音轨。');
    });
  }
  const validWindow=tracks&&track!==''&&start!==''&&end!==''&&Number.isFinite(ms(start))&&Number.isFinite(ms(end))&&
    ms(start)>=0&&ms(end)<=Math.floor(tracks.duration_seconds*1000)&&ms(end)-ms(start)>=100&&ms(end)-ms(start)<=90000&&
    (!selected.length||Number(track)===selected[0].track&&ms(start)>=selected[selected.length-1].end_ms)&&
    selected.reduce((sum,r)=>sum+r.end_ms-r.start_ms,0)+ms(end)-ms(start)<=180000;
  async function transcribe(){
    if(!validWindow||!canAdd||!destination)return;
    const remote=destination==='private_server';
    if(remote&&!window.confirm('确认在独立私有试点服务器离线处理所选原音 '+span(ms(start),ms(end))+'？不是手机本机处理，不向外部模型发送；仅生成待家长复听、核对的草稿。'))return;
    await run(async live=>{
      clearDraft();
      const data=await familyRequest<Draft>(root+(remote?'/private-unit-voice-transcribe':'/transcriptions'),'POST',{confirm:true,track:Number(track),start_ms:ms(start),end_ms:ms(end),...(remote?{target:'private_server'}:{})});
      if(!live())return;
      if((remote?data.target!=='private_server':data.target!==undefined)||data.media_sha!==item.sha256||data.track.index!==Number(track)||data.selected_window?.start_ms!==ms(start)||
        data.selected_window?.end_ms!==ms(end)||!data.receipt||!data.cues.length||!data.cues.every(isUnitCaptionCue))
        throw new Error('no transcript');
      const response=await fetch('/api/'+root+(remote?'/private-unit-voice-segment':'/transcription-segment'),{method:'POST',cache:'no-store',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({receipt:data.receipt,confirm:true,...(remote?{target:'private_server'}:{index:0})})});
      if(!response.ok)throw new Error('preview unavailable');
      const blob=await response.blob();if(!live())return;
      previewRef.current=URL.createObjectURL(blob);setPreview(previewRef.current);
      setPending({...data,receipt:data.receipt});
      setStatus((remote?'私有服务器':'本机')+'识别完成。请复听选段、选择需要陪读的句子并校正。');
    });
  }
  const keys=Object.keys(edits).map(Number).sort((a,b)=>a-b);
  const canReview=heard&&keys.length>0&&keys.length<=3&&keys.every(i=>edits[i].trim()&&edits[i].length<=600&&!/[<>\u0000-\u001f]|:\/\//.test(edits[i]));
  async function save(){
    if(!pending||!canReview||!reviewed||!canAdd)return;
    await run(async live=>{
      const result=await familyRequest<UnitVoiceRevision>(root+(pending.target==='private_server'?'/private-unit-voice-review':'/unit-voice'),'POST',{
        ...(pending.target==='private_server'?{target:'private_server'}:{}),receipt:pending.receipt,confirm_reviewed:true,indexes:keys,
        corrections:keys.filter(i=>edits[i]!==pending.cues.find(c=>c.index===i)?.text).map(i=>({cue_index:i,text:edits[i]}))});
      if(!live())return;
      if(result.source_sha256!==item.sha256||!result.cues.every(isUnitCaptionCue))throw new Error('revision');
      setRevisions(old=>[...old.filter(r=>r.id!==result.id),result]);
      const added=accept(result);clearDraft();
      if(added){setStart(String(result.end_ms/1000));setEnd(String(Math.floor(Math.min((tracks?.duration_seconds??result.end_ms/1000),result.end_ms/1000+90)*1000)/1000));setStatus('已固定家长核对的原音片段，可保存备课草稿。');}
    });
  }
  const existing=revisions.find(r=>r.id===choice);
  const eligible=revisions.filter(r=>validVoiceSeries([...selected,r],item.sha256,maxSegments));
  return <details><summary>Momo 原音转写陪学（可选{refs.length?' · 已固定':''}）</summary>
    <p>每段最多 90 秒；可依原音时间顺序加入最多 {maxSegments} 段（累计最多 180 秒），离线转写，家长复听并校对；不发送给外部模型、不计分。</p>
    <button type="button" className="secondary" disabled={disabled||working} onClick={()=>void load()}>{refs.length?'重新核对固定原音':'读取已有审核原音'}</button>
    {!!refs.length&&<p>{refs.length} 段固定原音，依次独立播放和记录，不替代出版社原题。</p>}
    {refs.map((ref,i)=>{
      const row=selected.find(r=>sameRef(ref,r));
      return <article key={ref.id} className="caption-teaching-card">
        <p>第 {i+1} 段 · 固定审核版本 {ref.digest.slice(0,12)}</p>
        {row&&<><small>音轨 {row.track} · 原音 {span(row.start_ms,row.end_ms)}</small>
          <audio key={row.id+':'+(retryAudio[row.id]??0)} controls preload="none" aria-label="固定审核原音"
            src={'/api/'+root+'/unit-voice/'+encodeURIComponent(row.id)+'/audio?digest='+row.digest} style={{width:'100%'}}
            onPlay={e=>play(e.currentTarget)} onError={()=>setFailedAudio(old=>old.includes(row.id)?old:[...old,row.id])}/>
          {failedAudio.includes(row.id)&&<button type="button" className="secondary" onClick={()=>{player.current?.pause();setFailedAudio(old=>old.filter(id=>id!==row.id));setRetryAudio(old=>({...old,[row.id]:(old[row.id]??0)+1}));}}>重试加载第 {i+1} 段原音</button>}
          {row.cues.map(c=><p lang="en" key={c.index}>{c.text}</p>)}</>}
        <button type="button" className="secondary" disabled={disabled||working} onClick={()=>remove(ref)}>移除{refs.length>1?'第 '+(i+1)+' 段':''}原音审核版本</button>
      </article>;
    })}
    {refs.length>0&&!loaded&&<p>先重新核对固定原音，再选择下一段。</p>}
    {canAdd&&<>
      {!!eligible.length&&<><label>选择已审核原音<select disabled={disabled||working} value={choice} onChange={e=>setChoice(e.target.value)}>
        <option value="">选择固定原音片段</option>{eligible.map(r=><option key={r.id} value={r.id}>{span(r.start_ms,r.end_ms)} · {r.cues[0]?.text}</option>)}</select></label>
        {existing&&eligible.some(r=>sameRef(r,existing))&&<article className="caption-teaching-card"><audio controls preload="none" aria-label="复听固定原音" onPlay={e=>play(e.currentTarget)} src={'/api/'+root+'/unit-voice/'+encodeURIComponent(existing.id)+'/audio?digest='+existing.digest} style={{width:'100%'}}/>
          {existing.cues.map(c=><p key={c.index} lang="en">{c.text}</p>)}
          <button type="button" disabled={disabled||working} onClick={()=>{if(accept(existing))clearDraft();}}>使用此固定原音</button></article>}</>}
      <button type="button" className="secondary" disabled={disabled||working} onClick={()=>void analyze()}>检查原音轨</button>
      {tracks&&<><label>原音轨<select disabled={disabled||working} value={track} onChange={e=>{setTrack(e.target.value);clearDraft();}}>
        <option value="">选择音轨</option>{tracks.audio_tracks.map(t=><option key={t.index} value={t.index}>{t.index} · {t.language} · {t.codec}</option>)}</select></label>
        <label>开始秒数<input type="number" min="0" step=".001" value={start} disabled={disabled||working} onChange={e=>{setStart(e.target.value);clearDraft();}}/></label>
        <label>结束秒数<input type="number" min=".1" max={tracks.duration_seconds} step=".001" value={end} disabled={disabled||working} onChange={e=>{setEnd(e.target.value);clearDraft();}}/></label>
        <button type="button" className="secondary" disabled={disabled||working||!validWindow||!destination} onClick={()=>void transcribe()}>{destination==='private_server'?'私有试点服务器转写选段':'本机转写选段'}</button></>}
      {pending&&<><audio controls preload="metadata" src={preview} aria-label="复听选段原音" onPlay={e=>play(e.currentTarget)} onEnded={()=>setHeard(true)} onError={()=>{setHeard(false);setReviewed(false);}} style={{width:'100%'}}/>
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
    {working&&<p role="status">正在核对原音…</p>}{status&&<p role="status">{status}</p>}
  </details>;
}
