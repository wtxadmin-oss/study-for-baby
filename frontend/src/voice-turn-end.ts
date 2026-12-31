// Energy-only endpoint for a single, explicitly started conversation recording.
// It is not a speech recognizer; quiet never implies an incorrect answer.
const MIN_VOICED_MS=250;
const TRAILING_QUIET_MS=1200;
const MAX_SAMPLE_GAP_MS=250;
const VOICE_RMS=0.012;
const QUIET_RMS=0.006;

export function createVoiceTurnEndpoint(){
  let previous:number|null=null,voiced=0,heard=false,quietSince:number|null=null,ended=false;
  return (now:number,rms:number):boolean=>{
    if(ended)return false;
    if(!Number.isFinite(now)||!Number.isFinite(rms)||rms<0){
      previous=null;voiced=0;quietSince=null;return false;
    }
    const elapsed=previous===null?0:now-previous;
    previous=now;
    if(elapsed<=0||elapsed>MAX_SAMPLE_GAP_MS){
      voiced=0;quietSince=null;return false;
    }
    if(rms>=VOICE_RMS){
      voiced+=elapsed;quietSince=null;
      if(voiced>=MIN_VOICED_MS)heard=true;
    }else{
      if(!heard&&rms<=QUIET_RMS)voiced=0;
      if(rms>QUIET_RMS)quietSince=null;
      else if(heard){
        quietSince??=now;
        if(now-quietSince>=TRAILING_QUIET_MS){ended=true;return true;}
      }
    }
    return false;
  };
}

// Observe the existing microphone stream without connecting it to the speakers.
// If the meter cannot run, leave the caller's original fixed cap/manual stop intact.
export function monitorVoiceTurn(stream:MediaStream,onEnd:()=>void):()=>void{
  let ctx:AudioContext|undefined,source:MediaStreamAudioSourceNode|undefined;
  let analyser:AnalyserNode|undefined,timer:number|undefined,closed=false;
  const dispose=()=>{
    if(closed)return;closed=true;
    if(timer!==undefined)window.clearInterval(timer);
    try{source?.disconnect();}catch{}
    try{analyser?.disconnect();}catch{}
    try{if(ctx&&ctx.state!=='closed')void ctx.close().catch(()=>{});}catch{}
  };
  try{
    const Audio=window.AudioContext??(window as typeof window & {webkitAudioContext?:typeof AudioContext}).webkitAudioContext;
    if(!Audio)return dispose;
    ctx=new Audio();
    source=ctx.createMediaStreamSource(stream);
    analyser=ctx.createAnalyser();analyser.fftSize=2048;
    source.connect(analyser);
    const sample=new Float32Array(analyser.fftSize);
    const endpoint=createVoiceTurnEndpoint();
    timer=window.setInterval(()=>{
      if(closed)return;
      if(ctx?.state!=='running'){endpoint(NaN,NaN);return;}
      try{
        analyser!.getFloatTimeDomainData(sample);
        let sum=0;for(const value of sample)sum+=value*value;
        if(endpoint(performance.now(),Math.sqrt(sum/sample.length))){dispose();onEnd();}
      }catch{dispose();}
    },60);
    if(ctx.state==='suspended')void ctx.resume().catch(dispose);
  }catch{dispose();}
  return dispose;
}
