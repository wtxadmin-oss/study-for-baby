import test from 'node:test';
import assert from 'node:assert/strict';
import {captionPacket,captionSignature,validCaptionReceipt,matchesCaptionSource,fromDraft} from '../src/caption-draft.ts';
const id='00000000-0000-4000-8000-000000000001',media='a'.repeat(64),track='b'.repeat(64);
const empty={cue_index:-1,question:'',correct:'',alternate:''};
const partial={cue_index:0,question:'What color?',correct:'blue',alternate:''};
const draft=captionPacket(partial,empty,[empty],[1]);
const saved={asset_id:id,track:1,source_sha256:media,track_sha:track,revision:1,draft,updated_at:'time'};
const source={media_sha:media,track_sha:track,track:{index:1},cues:[{index:0},{index:1}]};
test('caption draft preserves incomplete cue selection and canonical fields only',()=>{
  assert.equal(draft.homework.cue_index,null);
  assert.deepEqual(fromDraft(draft.homework),empty);
  const extra={...partial,receipt:'private',confirm_reviewed:true};
  assert.equal(captionSignature(captionPacket(extra,empty,[empty],[1])),captionSignature(draft));
  assert.notEqual(captionSignature(captionPacket(partial,empty,[empty],[0])),captionSignature(draft));
});
test('receipt and extracted cue list must match their original track, bytes and exact selected indices',()=>{
  assert.equal(validCaptionReceipt(saved,id,1),true);
  assert.equal(validCaptionReceipt(saved,id,2),false);
  assert.equal(validCaptionReceipt({...saved,track_sha:null},id,1),false);
  assert.equal(validCaptionReceipt({...saved,revision:0},id,1),false);
  assert.equal(matchesCaptionSource(saved,source),true);
  assert.equal(matchesCaptionSource(saved,{...source,track_sha:'c'.repeat(64)}),false);
  assert.equal(matchesCaptionSource(saved,{...source,media_sha:'c'.repeat(64)}),false);
  assert.equal(matchesCaptionSource(saved,{...source,track:{index:2}}),false);
  assert.equal(matchesCaptionSource(saved,{...source,cues:[{index:0}]}),false);
});
