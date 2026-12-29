import {test,after} from 'node:test';
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
import {mkdtempSync,writeFileSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,dirname} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';

// Compile just the controller with the project's pinned TypeScript compiler;
// tests require no browser, provider account, or browser-specific Node flags.
const frontend=dirname(dirname(fileURLToPath(import.meta.url)));
const tmp=mkdtempSync(join(tmpdir(),'momo-audio-'));
execFileSync(process.execPath,[join(frontend,'node_modules/typescript/bin/tsc'),
  'src/teacher-audio.ts','--target','ES2022','--module','ESNext','--lib','ES2022,DOM',
  '--types','vite/client','--strict','--skipLibCheck','--outDir',tmp],{cwd:frontend});
writeFileSync(join(tmp,'package.json'),'{"type":"module"}');
const {TeacherAudio,cueLabel}=await import(pathToFileURL(join(tmp,'teacher-audio.js')).href);
after(()=>rmSync(tmp,{recursive:true,force:true}));

class Media extends EventTarget{
  paused=true;ended=false;src='';playResult=()=>Promise.resolve();
  play(){this.paused=false;this.ended=false;return this.playResult();}
  pause(){this.paused=true;}
  fire(name){
    if(name==='pause')this.paused=true;
    if(name==='ended'){this.paused=true;this.ended=true;}
    this.dispatchEvent(new Event(name));
  }
}

test('one element across clips, play is not speaking and waiting is not speaking',async()=>{
  const media=new Media();let created=0;
  const player=new TeacherAudio(()=>{created++;return media;});
  const states=[];const off=player.subscribe(()=>states.push(player.snapshot()));
  const first=player.play('greeting.mp3');
  assert.equal(player.snapshot(),'preparing');
  media.fire('play');assert.equal(player.snapshot(),'preparing');
  media.fire('playing');assert.equal(player.snapshot(),'speaking');
  media.fire('waiting');assert.equal(player.snapshot(),'buffering');
  assert.match(cueLabel(player.snapshot(),'轮到你啦'),/加载/);
  media.fire('playing');media.fire('ended');
  assert.equal(await first,'finished');
  const second=player.play('/api/current');
  assert.equal(created,1);assert.equal(media.src,'/api/current');
  media.fire('playing');media.fire('ended');
  assert.equal(await second,'finished');
  off();assert.ok(states.includes('buffering'));
});

test('autoplay denial is distinct from a missing asset; neither is a completed clip',async()=>{
  const media=new Media();const player=new TeacherAudio(()=>media);
  media.playResult=()=>Promise.reject(new DOMException('No gesture','NotAllowedError'));
  assert.equal(await player.play('private.mp3'),'blocked');
  assert.equal(player.snapshot(),'blocked');
  media.playResult=()=>Promise.reject(new DOMException('Missing clip','NotSupportedError'));
  assert.equal(await player.play('missing.mp3'),'failed');
  assert.equal(player.snapshot(),'failed');
});

test('a superseded promise and old end cannot finish the new clip',async()=>{
  const media=new Media();const player=new TeacherAudio(()=>media);
  let reject;
  media.playResult=()=>new Promise((_r,no)=>{reject=no;});
  const old=player.play('old.mp3');
  media.playResult=()=>Promise.resolve();
  const next=player.play('new.mp3');
  assert.equal(await old,'interrupted');
  reject(new DOMException('Old media failed','NotSupportedError'));
  await Promise.resolve();
  media.dispatchEvent(new Event('ended')); // queued old event; new media has not ended
  assert.equal(player.snapshot(),'preparing');
  media.fire('playing');media.fire('ended');
  assert.equal(await next,'finished');
});

test('pause, hidden-page stop and buffering timeout never complete an item',async()=>{
  const media=new Media();const player=new TeacherAudio(()=>media);
  let result=player.play('a.mp3');
  media.fire('playing');media.fire('pause');
  assert.equal(await result,'interrupted');
  assert.equal(player.snapshot(),'paused');
  result=player.play('b.mp3');
  media.fire('playing');player.stop('paused');
  media.fire('ended');
  assert.equal(await result,'interrupted');
  result=player.play('c.mp3',10);
  media.fire('playing');media.fire('waiting');
  assert.equal(await result,'failed');
});

test('local-device speech controls the same cue and stale utterance callback is ignored',async()=>{
  let utterance;const original=globalThis.SpeechSynthesisUtterance;
  globalThis.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
  const speech={getVoices:()=>[{localService:false,lang:'en'},{localService:true,lang:'en-US'}],
    speak:line=>{utterance=line;},cancel:()=>{}};
  const player=new TeacherAudio(()=>new Media(),()=>speech);
  try{
    const first=player.local('One');const oldEnd=utterance.onend;
    utterance.onstart();assert.equal(player.snapshot(),'speaking');
    const second=player.local('Two','slow');assert.equal(await first,'interrupted');assert.equal(utterance.rate,.65);
    oldEnd();assert.equal(player.snapshot(),'preparing');
    utterance.onstart();utterance.onend();assert.equal(await second,'finished');
  }finally{globalThis.SpeechSynthesisUtterance=original;}
});
