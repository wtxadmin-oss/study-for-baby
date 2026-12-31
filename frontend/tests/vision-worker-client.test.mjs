import {test} from 'node:test';
import assert from 'node:assert/strict';
import {LocalVisionWorker} from '../src/vision-worker-client.ts';

class FakeWorker {
  static last;
  messages=[];
  terminated=0;
  constructor(url){this.url=url;FakeWorker.last=this;}
  postMessage(data,transfer=[]){
    if(this.failTransfer&&data.kind==='frame')throw new Error('transfer failed');
    this.messages.push({data,transfer});
  }
  terminate(){this.terminated++;}
  reply(data){this.onmessage?.({data});}
}
globalThis.Worker=FakeWorker;
const bitmap=()=>({closed:0,close(){this.closed++;}});
const open=async()=>{
  const session=new LocalVisionWorker('http://localhost/vendor/vision-worker.js'),worker=FakeWorker.last;
  const start=session.start('http://localhost/model','http://localhost/wasm');
  assert.deepEqual(worker.messages[0].data,{kind:'init',modelURL:'http://localhost/model',wasmURL:'http://localhost/wasm'});
  worker.reply({kind:'ready'});await start;
  return {session,worker};
};

test('one transferable frame in flight, response matches sequence and time',async()=>{
  const {session,worker}=await open();
  const image=bitmap();const result=session.detect(image,100);
  assert.equal(worker.messages[1].data.bitmap,image);
  assert.deepEqual(worker.messages[1].transfer,[image]);
  const extra=bitmap();
  await assert.rejects(session.detect(extra,110),/unavailable/);
  assert.equal(extra.closed,1);assert.equal(worker.messages.length,2);
  const data={kind:'result',sequence:1,at:100,detections:[],duration:40};
  worker.reply(data);assert.deepEqual(await result,data);
  // Ownership of the first frame was transferred, not closed on the sender.
  assert.equal(image.closed,0);
  const next=session.detect(bitmap(),300);
  worker.reply({...data,sequence:2,at:300});await next;
  session.stop();session.stop();assert.equal(worker.terminated,1);
});

test('cancel while starting and stale callbacks cannot settle a fresh generation',async()=>{
  const session=new LocalVisionWorker('/vendor/vision-worker.js'),worker=FakeWorker.last;
  const start=session.start('/model','/wasm');
  const old=worker.onmessage;
  session.stop();
  await assert.rejects(start,/stopped/);
  assert.equal(worker.terminated,1);
  const next=await open();
  const p=next.session.detect(bitmap(),20);
  old({data:{kind:'ready'}});
  old({data:{kind:'result',sequence:1,at:20,detections:[{categories:[]}] }});
  const data={kind:'result',sequence:1,at:20,detections:[],duration:1};
  next.worker.reply(data);assert.deepEqual(await p,data);
  next.session.stop();
});

test('cancel while inference pending and reject a mismatched response',async()=>{
  const {session,worker}=await open();
  const p=session.detect(bitmap(),10);const callback=worker.onmessage;
  session.stop();await assert.rejects(p,/stopped/);
  callback({data:{kind:'result',sequence:1,at:10,detections:[]}});
  assert.equal(worker.terminated,1);
  const next=await open();const q=next.session.detect(bitmap(),22);
  next.worker.reply({kind:'result',sequence:2,at:22,detections:[]});
  await assert.rejects(q,/stopped/);
  assert.equal(next.worker.terminated,1);
});

test('transfer failure closes untransferred image and stops detector',async()=>{
  const {session,worker}=await open();worker.failTransfer=true;
  const img=bitmap();await assert.rejects(session.detect(img,25),/stopped/);
  assert.equal(img.closed,1);assert.equal(worker.terminated,1);
  const later=bitmap();await assert.rejects(session.detect(later,40),/unavailable/);
  assert.equal(later.closed,1);
});

test('worker error or message decoding failure rejects pending request',async()=>{
  for(const event of ['onerror','onmessageerror']){
    const {session,worker}=await open();const p=session.detect(bitmap(),100);
    worker[event]();
    await assert.rejects(p,/stopped/);assert.equal(worker.terminated,1);
  }
});
