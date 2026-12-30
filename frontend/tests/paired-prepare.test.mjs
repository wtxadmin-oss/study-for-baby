import {test} from 'node:test';
import assert from 'node:assert/strict';
import {prepareLocatorKey,readPrepareLocator,writePrepareLocator,clearPrepareLocator,sameReviewedBrief,sameDraftRange} from '../src/paired-prepare.ts';
const id='11111111-1111-4111-8111-111111111111';
const second='22222222-2222-4222-8222-222222222222';

test('tab recovery stores only request UUID and saved revision and cannot clear a newer locator',()=>{
  const values=new Map();
  const storage={getItem:key=>values.get(key),setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)};
  const key=prepareLocatorKey('manifest','digest');
  writePrepareLocator(key,{id,savedRevision:3,signature:'PRIVATE TEXT',reviewed:true},storage);
  assert.deepEqual(JSON.parse(values.get(key)),{id,savedRevision:3});
  assert.deepEqual(readPrepareLocator(key,storage),{id,savedRevision:3});
  assert.equal(readPrepareLocator(prepareLocatorKey('other','digest'),storage),null);
  writePrepareLocator(key,{id:second,savedRevision:null},storage);
  clearPrepareLocator(key,id,storage);
  assert.equal(readPrepareLocator(key,storage).id,second);
  clearPrepareLocator(key,second,storage);
  assert.equal(readPrepareLocator(key,storage),null);
});

test('only exact in-memory content or an unchanged restored saved revision is an ordinary retry',()=>{
  assert.equal(sameReviewedBrief({id,savedRevision:3,signature:'a'},'a',4,true),true);
  assert.equal(sameReviewedBrief({id,savedRevision:3,signature:'a'},'changed',3,false),false);
  assert.equal(sameReviewedBrief({id,savedRevision:3,signature:null},'restored',3,false),true);
  assert.equal(sameReviewedBrief({id,savedRevision:3,signature:null},'edited',3,true),false);
  assert.equal(sameReviewedBrief({id,savedRevision:3,signature:null},'other revision',4,false),false);
  assert.equal(sameReviewedBrief({id,savedRevision:null,signature:null},'unknown',null,false),false);
});

test('unpaired recovery ties saved revision to exact page range and stores no education content',()=>{
  const values=new Map();
  const storage={getItem:key=>values.get(key),setItem:(k,v)=>values.set(k,v),removeItem:k=>values.delete(k)};
  const key='sfb-reader-prepare:reader:digest';
  writePrepareLocator(key,{id,savedRevision:2,draftRange:{first:2,last:4,title:'private'},signature:'PRIVATE',reviewed:true},storage);
  const op=readPrepareLocator(key,storage);
  assert.deepEqual(op,{id,savedRevision:2,draftRange:{first:2,last:4}});
  assert.equal(sameDraftRange(op.draftRange,{first:2,last:4}),true);
  assert.equal(sameDraftRange(op.draftRange,{first:1,last:4}),false);
  assert.equal(sameReviewedBrief({...op,signature:null},'same',sameDraftRange(op.draftRange,{first:1,last:4})?2:null,false),false);
  assert.equal(sameReviewedBrief({...op,signature:null},'same',sameDraftRange(op.draftRange,{first:2,last:4})?2:null,false),true);
  values.set(key,JSON.stringify({id,savedRevision:2,draftRange:{first:4,last:2}}));
  assert.equal(readPrepareLocator(key,storage),null);
});
