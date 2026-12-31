import test from 'node:test';
import assert from 'node:assert/strict';
import {createVoiceTurnEndpoint} from '../src/voice-turn-end.ts';

function run(endpoint,start,count,rms,spacing=60){
  let stops=0;
  for(let i=0;i<count;i++)if(endpoint(start+i*spacing,rms))stops++;
  return stops;
}
test('sustained speech then trailing silence ends exactly once',()=>{
  const end=createVoiceTurnEndpoint();
  assert.equal(run(end,0,8,0.04),0);
  assert.equal(run(end,480,20,0.001),0);
  assert.equal(run(end,1680,1,0.001),1);
  assert.equal(run(end,1740,30,0.001),0);
});
test('quiet, spikes and ambiguous noise never end a turn by themselves',()=>{
  const end=createVoiceTurnEndpoint();
  assert.equal(run(end,0,15,0.001),0);
  assert.equal(run(end,900,1,0.12),0);
  assert.equal(run(end,960,40,0.001),0);
  assert.equal(run(end,3360,40,0.009),0);
});
test('within-sentence pause and intermediate energy interrupt trailing quiet',()=>{
  const end=createVoiceTurnEndpoint();
  assert.equal(run(end,0,8,0.04),0);
  assert.equal(run(end,480,12,0.001),0);
  assert.equal(run(end,1200,6,0.03),0);
  assert.equal(run(end,1560,15,0.001),0);
  assert.equal(run(end,2460,1,0.009),0);
  assert.equal(run(end,2520,21,0.001),1);
});
test('unobserved time, suspended context and clock reversal cannot count as quiet',()=>{
  const end=createVoiceTurnEndpoint();
  run(end,0,9,0.04);run(end,540,6,0.001);
  assert.equal(end(3000,0.001),false);
  assert.equal(end(2940,0.001),false);
  assert.equal(end(NaN,NaN),false);
  assert.equal(run(end,3060,21,0.001),0);
  assert.equal(end(4320,0.001),true);
});
