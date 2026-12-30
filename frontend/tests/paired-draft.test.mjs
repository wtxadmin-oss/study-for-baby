import {test} from 'node:test';
import assert from 'node:assert/strict';
import {pairedDraftPayload,restorePairedDraft} from '../src/paired-draft.ts';

test('paired draft round trip retains incomplete fields and bindings but strips approvals and session keys',()=>{
  const region={left:100,top:100,right:500,bottom:500};
  const audio={track_label:'Track 2',media_id:'00000000-0000-4000-8000-000000000001'};
  const checks=[{key:'old-check',page:2,question:'Where is it?',correct:'',alternate:'',evidence:'book'}];
  const exercises=[{key:'old-exercise',page:3,printed_page:6,label:'2 Draw a chair.',hint:'',confirm_reviewed:true,scan_region:region,audio}];
  const packet=pairedDraftPayload('',checks,exercises,{2:audio});
  assert.equal(packet.objective,'');
  assert.equal(packet.checks[0].correct,'');
  assert.equal(packet.exercises[0].hint,'');
  assert.equal('key' in packet.checks[0],false);
  assert.equal('key' in packet.exercises[0],false);
  assert.equal('confirm_reviewed' in packet.exercises[0],false);
  const restored=restorePairedDraft(packet);
  assert.equal(restored.exercises[0].confirm_reviewed,false);
  assert.notEqual(restored.exercises[0].key,'old-exercise');
  assert.notEqual(restored.checks[0].key,'old-check');
  assert.deepEqual(pairedDraftPayload(restored.objective,restored.checks,restored.exercises,restored.pupilAudio),packet);
  restored.exercises[0].scan_region.left=200;
  assert.equal(packet.exercises[0].scan_region.left,100);
});
