import test from 'node:test';
import assert from 'node:assert/strict';
import {blankReview,frameTime,visualDraftSignature,validVisualReceipt} from '../src/visual-draft.ts';
const id='00000000-0000-4000-8000-000000000001';
const sha='a'.repeat(64),frame='b'.repeat(64);
const question={description:'Red circle',question:'Which color?',correct:'',alternate:''};
test('private visual draft fingerprints ignore preview/approval metadata and JSONB key order',()=>{
  const image={kind:'image',reviews:[question,blankReview()]};
  const reordered={reviews:[{alternate:'',correct:'',question:'Which color?',description:'Red circle',preview:'private',confirm_reviewed:true},blankReview()],kind:'image'};
  assert.equal(visualDraftSignature(image),visualDraftSignature(reordered));
  const value={kind:'scene',scenes:[{...question,at_ms:200,frame_sha:frame,jpeg_base64:'private',consent:true},
    {...blankReview(),at_ms:null,frame_sha:null}]};
  const signature=visualDraftSignature(value);
  assert.ok(!signature.includes('jpeg_base64')&&!signature.includes('consent'));
  assert.notEqual(signature,visualDraftSignature({...value,scenes:[{...value.scenes[0],at_ms:300},value.scenes[1]]}));
});
test('frame time preserves empty selection, zero and exact bounded milliseconds',()=>{
  for(const value of ['', ' ', '-1', 'nan','Infinity','3600','3599.9999'])assert.equal(frameTime(value),null);
  assert.equal(frameTime('0'),0);
  assert.equal(frameTime('1.234'),1234);
  assert.equal(frameTime('3599.999'),3599999);
});
test('receipt validation requires exact original identity, correct draft type and valid frame bindings',()=>{
  const empty={asset_id:id,kind:'scene',source_sha256:sha,revision:0,draft:null,updated_at:null};
  assert.equal(validVisualReceipt(empty,id,'scene'),true);
  assert.equal(validVisualReceipt(empty,'different','scene'),false);
  assert.equal(validVisualReceipt(empty,id,'image'),false);
  assert.equal(validVisualReceipt({...empty,source_sha256:'bad'},id,'scene'),false);
  const draft={kind:'scene',scenes:[{...question,at_ms:200,frame_sha:frame},{...blankReview(),at_ms:null,frame_sha:null}]};
  const full={...empty,revision:1,draft,updated_at:'2026-12-31T00:00:00Z'};
  assert.equal(validVisualReceipt(full,id,'scene'),true);
  assert.equal(validVisualReceipt({...full,revision:0},id,'scene'),false);
  for(const patch of [{at_ms:null},{frame_sha:null},{frame_sha:'invalid'},{at_ms:3600000}]){
    assert.equal(validVisualReceipt({...full,draft:{...draft,scenes:[{...draft.scenes[0],...patch},draft.scenes[1]]}},id,'scene'),false);
  }
});
