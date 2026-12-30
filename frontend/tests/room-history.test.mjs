import test from 'node:test';
import assert from 'node:assert/strict';
import {readClassroomHistory,roomRestoreId,roomHistory} from '../src/room-history.ts';
const A='00000000-0000-4000-8000-000000000001',B='00000000-0000-4000-8000-000000000002';
test('explicit history identity wins over changed tab-wide legacy pointer',()=>{
  const entry=readClassroomHistory(roomHistory(A,'family'));
  assert.deepEqual(entry,{sfb:'room',id:A,source:'family'});
  assert.equal(roomRestoreId(entry,false,B),A);
  assert.equal(roomRestoreId(entry,true,B),A);
  assert.equal(roomRestoreId(readClassroomHistory(roomHistory(B,'direct')),false,A),B);
});
test('neutral, invite, unavailable and unknown traversed entries cannot use latest pointer',()=>{
  for(const state of [{sfb:'lobby'},{sfb:'unavailable'},{sfb:'invitation',id:A},null,{sfb:'room',id:'not-a-room',source:'family'}]){
    const entry=readClassroomHistory(state);
    assert.equal(roomRestoreId(entry,false,B),null);
  }
  assert.equal(roomRestoreId(null,true,A),A);
  assert.equal(roomRestoreId(readClassroomHistory({sfb:'lobby'}),true,A),null);
});
test('history parser retains only the opaque identifier and origin, never extra credentials',()=>{
  assert.deepEqual(readClassroomHistory({sfb:'room',id:A,source:'family',token:'unwanted',learner:'unwanted'}),roomHistory(A,'family'));
  assert.equal(readClassroomHistory({sfb:'room',id:A,source:'external'}),null);
});
