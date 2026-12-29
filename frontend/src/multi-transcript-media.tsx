import {useEffect,useRef,useState} from 'react';
import type {Classroom} from './api';

type Props={room:Classroom;busy:boolean;onStopPlayback:()=>void;onReadCaption:(text:string)=>void;onContinue:()=>void;onSkip:()=>void};

/** Each WAV contains only the reviewed source track/interval, never the gap. */
export function MultiTranscriptMedia({room,busy,onStopPlayback,onReadCaption,onContinue,onSkip}:Props){
  const windows=room.transcript_windows!;
  const [index,setIndex]=useState(0),[attempt,setAttempt]=useState(0);
  const [status,setStatus]=useState<'loading'|'ready'|'playing'|'complete'|'failed'>('loading');
  const [completed,setCompleted]=useState<number[]>([]);
  const [position,setPosition]=useState(0);
  const audio=useRef<HTMLAudioElement|null>(null);
  const active=windows[index];
  const url='/api/classrooms/'+encodeURIComponent(room.session_id)+'/source-transcript-segment/'+index+'?retry='+attempt;
  useEffect(()=>{
    const el=audio.current;
    const pause=()=>el?.pause(),hidden=()=>{if(document.hidden)pause();};
    window.addEventListener('pagehide',pause);document.addEventListener('visibilitychange',hidden);
    return ()=>{window.removeEventListener('pagehide',pause);document.removeEventListener('visibilitychange',hidden);
      if(el){el.pause();el.removeAttribute('src');el.load();}};
  },[url]);
  function play(){
    if(document.hidden||!audio.current)return;
    onStopPlayback();
    if(audio.current.ended){audio.current.currentTime=0;setCompleted(old=>old.filter(i=>i!==index));}
    const current=audio.current;
    void current.play().catch(()=>{if(audio.current===current)setStatus('ready');});
  }
  function advance(){
    if(index+1>=windows.length||!completed.includes(index))return;
    audio.current?.pause();onStopPlayback();setPosition(0);setStatus('loading');setIndex(index+1);
  }
  const cues=(room.caption_teaching??[]).filter(c=>active.start_ms<=c.start_ms&&c.end_ms<=active.end_ms);
  return <section className="studio-current" aria-label="多原音选段共学">
    <h2>和 Momo 一起听原音</h2>
    <p>这节课只学习选好的 {windows.length} 段原音；播放的是审核时使用的同一音轨，未选时段不会播放。</p>
    <strong>原音选段 {index+1} / {windows.length} · {(active.start_ms/1000).toFixed(3)}–{(active.end_ms/1000).toFixed(3)} 秒</strong>
    <audio key={url} ref={audio} src={url} preload="metadata" aria-label={'课堂原音选段 '+(index+1)}
      onLoadedMetadata={e=>{if(Math.abs(e.currentTarget.duration-(active.end_ms-active.start_ms)/1000)>.05)setStatus('failed');else setStatus('ready');}}
      onPlay={()=>{onStopPlayback();if(document.hidden)audio.current?.pause();else setStatus('playing');}}
      onPause={()=>setStatus(old=>old==='playing'?'ready':old)}
      onTimeUpdate={e=>setPosition(e.currentTarget.currentTime)}
      onEnded={e=>{if(!document.hidden&&e.currentTarget.ended){setCompleted(old=>old.includes(index)?old:[...old,index]);setStatus('complete');}}}
      onError={()=>setStatus('failed')}/>
    <progress aria-label="选段播放进度" value={position} max={(active.end_ms-active.start_ms)/1000}/>
    <div className="actions">
      <button type="button" disabled={busy||status==='loading'||status==='failed'} onClick={()=>status==='playing'?audio.current?.pause():play()}>{status==='playing'?'暂停原音':status==='complete'?'重播本段原音':'播放本段原音'}</button>
      {status==='failed'&&<button type="button" className="secondary" onClick={()=>{setPosition(0);setStatus('loading');setAttempt(n=>n+1);}}>重试原音</button>}
    </div>
    {status==='loading'&&<p role="status">正在载入原音选段…</p>}
    {status==='failed'&&<p role="alert">该段原音暂不可用，不会记录为已听。</p>}
    {completed.includes(index)&&<p role="status">本段原音已播放到结束，不代表已经听懂。</p>}
    <div className="studio-current"><h3>和 Momo 读经过审核的原音文字</h3>
      {cues.map(c=><article className="caption-teaching-card" key={c.index}><small>{(c.start_ms/1000).toFixed(3)}–{(c.end_ms/1000).toFixed(3)} 秒</small>
        <p lang="en">{c.text}</p><button type="button" className="secondary" disabled={busy} onClick={()=>{audio.current?.pause();onReadCaption(c.text);}}>听 Momo 读这一句</button></article>)}
    </div>
    <div className="actions">
      {index+1<windows.length?<button type="button" disabled={busy||!completed.includes(index)||status==='playing'} onClick={advance}>下一原音选段</button>:
        <button disabled={busy||completed.length!==windows.length||status==='playing'} onClick={()=>{audio.current?.pause();onContinue();}}>听完所选原音，继续练习</button>}
      <button type="button" className="secondary" disabled={busy} onClick={()=>{audio.current?.pause();onStopPlayback();onSkip();}}>结束本次课堂（转写未验证）</button>
    </div>
  </section>;
}
