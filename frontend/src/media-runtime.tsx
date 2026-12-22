import {useEffect,useRef,useState,type RefObject} from 'react';

export function SpeechPanel({sessionId,activityId,onTranscript}:{sessionId:string;activityId:string;onTranscript?:(value:string)=>void}) {
  const [enabled,setEnabled]=useState(false);
  const [recording,setRecording]=useState(false);
  const [dialogue,setDialogue]=useState(false);
  const [feedback,setFeedback]=useState('');
  const [waiting,setWaiting]=useState(false);
  const [text,setText]=useState('');
  const [notice,setNotice]=useState('');
  const run=useRef(0);
  const cleanup=useRef<()=>void>(()=>{});
  const stop=useRef<()=>void>(()=>{});
  const base='/api/classrooms/'+encodeURIComponent(sessionId)+'/media';
  useEffect(()=>{
    let active=true;
    setEnabled(false);
    fetch(base).then(r=>r.ok?r.json():{}).then((x:{speech?:boolean})=>{if(active)setEnabled(x.speech===true);}).catch(()=>{});
    return ()=>{active=false;run.current++;cleanup.current();};
  },[base]);
  useEffect(()=>{
    setRecording(false);setNotice('');setText('');setFeedback('');setWaiting(false);
    return ()=>{run.current++;cleanup.current();};
  },[activityId]);
  async function begin() {
    if(!window.confirm('允许本次将最多 5 秒的麦克风录音发送给已配置的个人语音服务？不录制则可直接输入文字。'))return;
    cleanup.current();
    const current=++run.current;
    window.speechSynthesis?.cancel();
    try {
      const stream=await navigator.mediaDevices.getUserMedia({audio:true,video:false});
      if(run.current!==current){stream.getTracks().forEach(t=>t.stop());return;}
      cleanup.current=()=>stream.getTracks().forEach(t=>t.stop());
      const recorder=new MediaRecorder(stream);
      const chunks:Blob[]=[];
      recorder.ondataavailable=e=>chunks.push(e.data);
      const release=()=>{
        if(recorder.state!=='inactive')recorder.stop();
        stream.getTracks().forEach(t=>t.stop());
      };
      stop.current=release;
      const timer=window.setTimeout(release,5000);
      cleanup.current=()=>{clearTimeout(timer);release();};
      recorder.onstop=async()=>{
        clearTimeout(timer);
        if(run.current!==current)return;
        setRecording(false);
        const mime=recorder.mimeType.split(';')[0];
        const bytes=new Uint8Array(await new Blob(chunks).arrayBuffer());
        if(run.current!==current)return;
        if(!bytes.length||bytes.length>400000){setNotice('录音不可用，可输入文字。');return;}
        const ws=new WebSocket(location.origin.replace(/^http/,'ws')+base+'/live');
        cleanup.current=()=>ws.close();
        ws.onopen=()=>{if(run.current===current)ws.send(JSON.stringify({kind:'speech',consent:true,mime,payload:btoa(Array.from(bytes,b=>String.fromCharCode(b)).join(''))}));else ws.close();};
        ws.onmessage=e=>{
          if(run.current!==current)return;
          const result=JSON.parse(e.data);
          if(result.status==='observed'&&typeof result.observation?.text==='string'){
            setText(result.observation.text);setNotice('这是转写建议，可以修改。');
          } else setNotice('没有听清，不算答错。');
        };
        ws.onerror=()=>{if(run.current===current)setNotice('语音服务不可用，可输入文字。');};
      };
      recorder.start();setRecording(true);
    }catch{if(run.current===current){cleanup.current();setNotice('无法录音，可输入文字。');}}
  }
  const dialogueUrl=base.replace(/\/media$/,'/dialogue');
  useEffect(()=>{
    let active=true;
    setDialogue(false);
    fetch(dialogueUrl).then(r=>r.ok?r.json():{}).then((x:{enabled?:boolean})=>{
      if(active)setDialogue(x.enabled===true);
    }).catch(()=>{});
    return ()=>{active=false;};
  },[dialogueUrl]);
  async function askTeacher(){
    if(!text.trim()||waiting||!window.confirm('将已确认的练习文字交给本次老师反馈功能？已配置个人模型时文字可能发给模型。请不要输入姓名或其他私人信息。'))return;
    const current=run.current;
    setWaiting(true);setFeedback('');
    try{
      const r=await fetch(dialogueUrl,{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({text:text.trim(),activity_id:activityId,consent:true})});
      if(!r.ok)throw Error();
      const result=await r.json();
      if(current===run.current&&typeof result.feedback==='string')setFeedback(result.feedback);
    }catch{if(current===run.current)setNotice('老师反馈暂不可用，可以继续练习。');}
    finally{if(current===run.current)setWaiting(false);}
  }
  function readText(value=text){
    const engine=window.speechSynthesis;
    const voice=engine?.getVoices().find(v=>v.localService&&v.lang.startsWith('en'));
    if(!engine||!voice){setNotice('没有可用的本地英语语音。');return;}
    engine.cancel();
    const utterance=new SpeechSynthesisUtterance(value.trim());
    utterance.voice=voice;engine.speak(utterance);
  }
  return <details><summary>语音与文字练习</summary>
    {enabled&&<button type="button" onClick={()=>recording?stop.current():void begin()}>{recording?'停止录音':'开始录音'}</button>}
    {!enabled&&<small>语音服务未启用，可进行文字练习。</small>}
    <label>练习文字<input maxLength={300} value={text} onChange={e=>setText(e.target.value)}/></label>
    <button type="button" onClick={()=>readText()} disabled={!text.trim()}>本地朗读</button>
    <button type="button" onClick={()=>window.speechSynthesis?.cancel()}>停止朗读</button>
    {dialogue&&<button type="button" disabled={waiting||!text.trim()} onClick={()=>void askTeacher()}>请求老师反馈</button>}
    {feedback&&<p aria-live="polite" lang="en">{feedback} <button type="button" onClick={()=>readText(feedback)}>朗读反馈</button></p>}
    {onTranscript&&<button type="button" disabled={!text.trim()} onClick={()=>onTranscript(text.trim())}>确认文字</button>}
    {notice&&<p role="status">{notice}</p>}
  </details>;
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
