import test from 'node:test';
import assert from 'node:assert/strict';
import {voiceRefs,companionSteps,validVoiceSeries,withVoiceRefs} from '../src/unit-voice-series.ts';

const sha='a'.repeat(64), item={page:1,media_id:'owned',sha256:sha,label:'Listen.'};
const row=(i,start_ms,end_ms,track=2)=>({id:String(i),digest:String(i).repeat(64),source_sha256:sha,start_ms,end_ms,track,cues:[]});
test('preserve singular wire shape, append exact independent refs and shrink back',()=>{
  const a=row(1,0,5000),b=row(2,95000,100000);
  const first=withVoiceRefs(item,[a]);assert.deepEqual(first.transcript,{id:a.id,digest:a.digest});
  const second=withVoiceRefs(first,[a,b]);assert.equal(second.transcript,undefined);
  assert.deepEqual(voiceRefs(second),[first.transcript,{id:b.id,digest:b.digest}]);
  assert.deepEqual(withVoiceRefs(second,[a]),first);assert.deepEqual(withVoiceRefs(second,[]),item);
  assert.equal(companionSteps([second,item]),3);
});
test('series enforces same track and original, non-overlapping distinct ordered windows, and budget',()=>{
  const a=row(1,0,90000),b=row(2,95000,185000);
  assert.equal(validVoiceSeries([a,b],sha,2),true);
  for(const values of [[b,a],[a,a],[a,row(3,89999,90099)],[a,row(3,90000,95000,1)],[a,b,row(3,190000,190100)],[a,{...b,source_sha256:'other'}]])assert.equal(validVoiceSeries(values,sha,3),false);
  assert.equal(validVoiceSeries([a,b],sha,1),false);
  assert.equal(validVoiceSeries([row(1,0,10000),row(2,20000,30000),row(3,40000,50000)],sha,3),true);
});
