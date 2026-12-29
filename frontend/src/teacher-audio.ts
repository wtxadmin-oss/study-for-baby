/**
 * One document, one player. Starting a short public greeting in a genuine
 * click handler lets browsers that grant per-element playback reuse it for
 * private activity clips. This is not a promise that autoplay is permitted
 * or that sound is audible. Only the scored listening caller interprets an
 * actual, uninterrupted media end as evidence of playback.
 */
export type AudioCue = 'idle'|'preparing'|'speaking'|'buffering'|'paused'|'blocked'|'failed'|'finished';
export type AudioOutcome = 'finished'|'interrupted'|'blocked'|'failed';

type Running = {
  settle:(outcome:AudioOutcome)=>void;
  cleanup:()=>void;
};

function policyBlocked(error:unknown) {
  return typeof error==='object'&&error!==null&&'name' in error&&error.name==='NotAllowedError';
}

export class TeacherAudio {
  private player: HTMLAudioElement|null=null;
  private running: Running|null=null;
  private cue:AudioCue='idle';
  private listeners=new Set<()=>void>();
  constructor(private makePlayer=()=>new Audio(),private speech=()=>window.speechSynthesis) {}

  subscribe=(listener:()=>void)=>{this.listeners.add(listener);return()=>{this.listeners.delete(listener);};};
  snapshot=()=>this.cue;
  private update(cue:AudioCue){
    if(this.cue===cue)return;
    this.cue=cue;
    for(const listener of this.listeners)listener();
  }
  private finish(run:Running,outcome:AudioOutcome,cue:AudioCue){
    if(this.running!==run)return;
    this.running=null;
    run.cleanup();
    this.update(cue);
    run.settle(outcome);
  }
  stop(cue:AudioCue='idle'){
    const current=this.running;
    if(current)this.finish(current,'interrupted',cue);
    else this.update(cue);
  }

  play(url:string,timeout=12000):Promise<AudioOutcome>{
    this.stop();
    const audio=this.player??=this.makePlayer();
    this.update('preparing');
    return new Promise(resolve=>{
      let played=false;
      let alarm:ReturnType<typeof setTimeout>|undefined;
      const clearAlarm=()=>{if(alarm!==undefined)clearTimeout(alarm);alarm=undefined;};
      const waitAlarm=()=>{clearAlarm();alarm=setTimeout(()=>fail('failed'),timeout);};
      const current=()=>this.running===run;
      const fail=(result:'blocked'|'failed')=>this.finish(run,result,result);
      const start=()=>{
        if(!current()||audio.paused||audio.ended)return;
        played=true;clearAlarm();this.update('speaking');
      };
      const waiting=()=>{
        if(!current()||audio.paused||audio.ended)return;
        this.update('buffering');waitAlarm();
      };
      const pause=()=>{
        if(current()&&audio.paused&&!audio.ended)this.finish(run,'interrupted','paused');
      };
      const ended=()=>{
        if(!current()||!audio.ended||!played)return;
        this.finish(run,'finished','finished');
      };
      const error=()=>{if(current())fail('failed');};
      const events={playing:start,waiting,pause,ended,error};
      const run:Running={
        settle:resolve,
        cleanup:()=>{
          clearAlarm();
          for(const [name,listener] of Object.entries(events))audio.removeEventListener(name,listener);
          audio.pause();
        },
      };
      this.running=run;
      // Changing the source resets the previous media load. Cleanup above
      // detached the old handlers before this; keep the same HTMLAudioElement.
      audio.src=url;
      audio.preload='auto';
      for(const [name,listener] of Object.entries(events))audio.addEventListener(name,listener);
      waitAlarm();
      try {void audio.play().catch(error=>{if(current())fail(policyBlocked(error)?'blocked':'failed');});}
      catch(error){if(current())fail(policyBlocked(error)?'blocked':'failed');}
    });
  }

  local(text:string,pace:'normal'|'slow'='normal'):Promise<AudioOutcome>{
    this.stop();
    const speech=this.speech();
    const voice=speech?.getVoices().find(v=>v.localService&&v.lang.toLowerCase().startsWith('en'));
    if(!voice||!text||typeof SpeechSynthesisUtterance==='undefined'){
      this.update('failed');return Promise.resolve('failed');
    }
    this.update('preparing');
    return new Promise(resolve=>{
      const line=new SpeechSynthesisUtterance(text);
      line.voice=voice;line.rate=pace==='slow'?.65:.82;
      let alarm:ReturnType<typeof setTimeout>|undefined;
      const clearAlarm=()=>{if(alarm!==undefined)clearTimeout(alarm);alarm=undefined;};
      const run:Running={settle:resolve,cleanup:()=>{
        clearAlarm();line.onstart=line.onend=line.onerror=line.onpause=line.onresume=null;
        // Cancel only the utterance owned by this controller.
        speech.cancel();
      }};
      this.running=run;
      const fail=()=>this.finish(run,'failed','failed');
      line.onstart=()=>{if(this.running===run){clearAlarm();this.update('speaking');}};
      line.onresume=line.onstart;
      line.onpause=()=>{if(this.running===run)this.finish(run,'interrupted','paused');};
      line.onend=()=>this.finish(run,'finished','finished');
      line.onerror=fail;
      alarm=setTimeout(fail,12000);
      try {speech.speak(line);}catch{fail();}
    });
  }
}

export const teacherAudio=new TeacherAudio();
let greeting:Promise<AudioOutcome>|null=null;
// The bundled offline Flite greeting contains no personal or lesson content.
export function beginFamilyGreeting(){
  greeting=teacherAudio.play(import.meta.env.BASE_URL+'audio/momo-greeting-v1.mp3',4000);
}
export function takeFamilyGreeting(){
  const pending=greeting;greeting=null;return pending;
}
export function cancelFamilyGreeting(){
  greeting=null;teacherAudio.stop();
}

export function activeCue(cue:AudioCue){return cue==='preparing'||cue==='speaking'||cue==='buffering';}
export function cueLabel(cue:AudioCue,next:string,scored=false){
  switch(cue){
    case 'preparing':return 'Momo 准备开口';
    case 'buffering':return 'Momo 等一等，音频正在加载';
    case 'speaking':return '听 Momo 说';
    case 'blocked':return '轻点一下，听 Momo 说';
    case 'failed':return scored?'题目音频不可用，可重播或跳过':'声音未准备好，仍可看文字';
    case 'paused':return '声音暂停了，可以重播';
    default:return next;
  }
}
