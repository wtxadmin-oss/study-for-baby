import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readerDraftPacket,readerDraftSignature,restoreReaderDraft,readerDraftReceiptMatches,inReaderRange} from '../src/reader-draft.ts';

test('unordered JSONB keys and temporary editor keys never alter the reviewed draft identity',()=>{
  const first={page:2,question:'Q',correct:'A',alternate:'',evidence:'source',key:'ui-only',reviewed:true};
  const homework={page:3,question:'Work',correct:'',alternate:'',evidence:''};
  const packet=readerDraftPacket('Unit','', [first],homework);
  assert.deepEqual(packet.checks[0],{page:2,question:'Q',correct:'A',alternate:'',evidence:'source'});
  const fromDb={checks:[{evidence:'source',alternate:'',correct:'A',question:'Q',page:2}],homework,
    objective:'',title:'Unit'};
  assert.equal(readerDraftSignature(packet),readerDraftSignature(fromDb));
  const restored=restoreReaderDraft(fromDb);
  assert.notEqual(restored.checks[0].key,'ui-only');
  assert.equal(readerDraftSignature(readerDraftPacket(restored.title,restored.objective,restored.checks,restored.homework)),readerDraftSignature(packet));
  assert.equal('reviewed' in restored.checks[0],false);
});
test('draft receipt verifies exact reader digest and inclusive page range',()=>{
  const reader={id:'id',sha256:'digest'},range={first:1,last:3};
  const base={reader_id:'id',source_sha256:'digest',first_page:1,last_page:3,revision:0,draft:null,updated_at:null};
  assert.equal(readerDraftReceiptMatches(base,reader,range),true);
  assert.equal(readerDraftReceiptMatches({...base,revision:1},reader,range),false);
  assert.equal(readerDraftReceiptMatches(base,{...reader,sha256:'different'},range),false);
  assert.equal(readerDraftReceiptMatches(base,reader,{first:2,last:3}),false);
  assert.equal(inReaderRange({first:2,last:4},4),true);
  assert.equal(inReaderRange({first:2,last:5},4),false);
  assert.equal(inReaderRange({first:3,last:2},4),false);
});
