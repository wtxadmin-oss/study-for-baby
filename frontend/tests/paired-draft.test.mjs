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

test('companion draft binds exact original revision, sorted page placement, no approvals',()=>{
  const items=[{page:2,media_id:'second',sha256:'b'.repeat(64),label:'Watch this.'},
    {page:1,media_id:'first',sha256:'a'.repeat(64),label:'Look.'}];
  const packet=pairedDraftPayload('',[],[],{},items);
  assert.deepEqual(packet.unit_media,[items[1],items[0]]);
  const restored=restorePairedDraft(packet);
  assert.deepEqual(restored.unitMedia,packet.unit_media);
  assert.equal('unit_media' in pairedDraftPayload('',[],[],{}),false);
});

test('original printed classroom activities survive saves separately, but require fresh review',()=>{
  const original={key:'p',page:3,printed_page:7,label:'1 Circle the book.',hint:'Find the book.',confirm_reviewed:true,scan_region:{left:10,top:20,right:300,bottom:400}};
  const packet=pairedDraftPayload('',[],[],{},[],[],[],[original]);
  assert.equal(packet.pupil_exercises[0].confirm_reviewed,undefined);
  assert.equal(packet.pupil_exercises[0].audio,undefined);
  const restored=restorePairedDraft(packet);
  assert.equal(restored.pupilExercises[0].confirm_reviewed,false);
  assert.notEqual(restored.pupilExercises[0].key,original.key);
  assert.deepEqual(pairedDraftPayload('',[],[],{},[],[],[],restored.pupilExercises),packet);
  assert.equal('pupil_exercises' in pairedDraftPayload('',[],[],{}),false);
});

test('pupil activity audio persists independently of reading and workbook and reopens unreviewed',()=>{
 const original={key:'p',page:3,printed_page:7,label:'1 1.07 Listen and point.',hint:'Listen carefully.',audio:{track_label:'1.07',media_id:'activity'},confirm_reviewed:true};
 const packet=pairedDraftPayload('',[],[],{3:{track_label:'1.01',media_id:'reading'}},[],[],[],[original]);
 assert.deepEqual(packet.pupil_exercises[0].audio,original.audio);
 const restored=restorePairedDraft(packet);
 assert.deepEqual(restored.pupilExercises[0].audio,original.audio);
 assert.deepEqual(restored.pupilAudio[3],{track_label:'1.01',media_id:'reading'});
 assert.equal(restored.pupilExercises[0].confirm_reviewed,false);
});
