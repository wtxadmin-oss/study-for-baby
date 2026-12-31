import {test} from 'node:test';
import assert from 'node:assert/strict';
import {prepIssues,prepComplete} from '../src/paired-prep.ts';
import {pairedDraftPayload} from '../src/paired-draft.ts';
const pupil={first_page:3,last_page:5},workbook={first_page:7,last_page:9};
const check={key:'c',page:4,question:'Where?',correct:'On the table',alternate:'Under the chair',evidence:'book is on the table'};
const exercise={key:'e',page:7,printed_page:12,label:'2 Draw a chair.',hint:'Take your time.',confirm_reviewed:true};
const issues=(goal='Learn',checks=[check],exercises=[exercise],audio={},media=[])=>prepIssues(
  pairedDraftPayload(goal,checks,exercises,audio,media),exercises,pupil,workbook);
test('default incomplete target, reading and workbook cannot prepare; completing all permits review',()=>{
  assert.equal(prepComplete(issues('',[{...check,question:''}],[{...exercise,confirm_reviewed:false}])),false);
  const incomplete=issues('',[{...check,question:''}],[{...exercise,confirm_reviewed:false}]);
  assert.ok(incomplete.goal.length&&incomplete.reading.length&&incomplete.workbook.length);
  assert.equal(prepComplete(issues()),true);
});
test('invalid hidden stage values, duplicates and audio locators remain incomplete',()=>{
  assert.ok(issues('Learn',[check,{...check,key:'c2',phrase:'',page:3}]).reading.length);
  assert.ok(issues('Learn',[{...check,alternate:' ON THE TABLE '}]).reading.length);
  assert.ok(issues('Learn',[check],[{...exercise,page:10}]).workbook.length);
  assert.ok(issues('Learn',[check],[{...exercise,audio:{track_label:'',media_id:null}}]).workbook.length);
  assert.ok(issues('Learn',[check],[exercise],{4:{track_label:' ',media_id:null}}).reading.length);
  assert.ok(issues('Learn',[check],[exercise],{},[{page:4,media_id:'test',sha256:'0',label:'Look.'}]).reading.length);
});
test('not-provided original audio is legitimate with a reviewed track locator',()=>{
  assert.equal(prepComplete(issues('Learn',[check],[{...exercise,audio:{track_label:'Track 1.01',media_id:null}}],{4:{track_label:'P. 2',media_id:null}})),true);
});

test('reviewed companion frames use ordered distinct real locators; invalid input blocks prepare',()=>{
  const frame={at_ms:200,frame_sha:'1'.repeat(64),description:'Look at the red screen.'};
  const next={at_ms:1200,frame_sha:'2'.repeat(64),description:'Look at the green screen.'};
  const pin={page:4,media_id:'test',sha256:'a'.repeat(64),label:'Watch the colors.'};
  assert.equal(prepComplete(issues('Learn',[check],[exercise],{},[{...pin,scenes:[frame,next]}])),true);
  assert.equal(prepComplete(issues('Learn',[check],[exercise],{},[pin])),true);
  for(const scenes of [[next,frame],[frame,{...next,frame_sha:frame.frame_sha}],[{...frame,description:''}],[{...frame,at_ms:-2}],[{...frame,frame_sha:'bad'}]])
    assert.ok(issues('Learn',[check],[exercise],{},[{...pin,scenes}]).reading.length);
});

test('optional original vocabulary is retained in the draft, bounded and validated for local completeness',()=>{
  const note={page:4,phrase:'green chair',explanation:'A seat that is green.'};
  const packet=notes=>pairedDraftPayload('Learn',[check],[exercise],{},[],notes);
  assert.deepEqual(packet([note]).reader_vocabulary,[note]);
  assert.equal('reader_vocabulary' in packet([]),false);
  assert.equal(prepComplete(prepIssues(packet([note]),[exercise],pupil,workbook)),true);
  for(const notes of [[{...note,page:7}],[{...note,phrase:''}],[{...note,explanation:'<script>'}],[note,{...note,phrase:'GREEN CHAIR'}]])
    assert.equal(prepComplete(prepIssues(packet(notes),[exercise],pupil,workbook)),false);
});

test('unit subtitle cues retain exact track identity and exclude mixed frames or duplicate timings',()=>{
  const cue={index:0,start_ms:20,end_ms:400,text:'A blue kite.'};
  const captions={track:1,track_sha:'a'.repeat(64),cues:[cue,{...cue,index:2,start_ms:500,end_ms:900}]};
  const pin={page:4,media_id:'test',sha256:'b'.repeat(64),label:'Watch.',captions};
  assert.deepEqual(pairedDraftPayload('Learn',[check],[exercise],{},[pin]).unit_media,[pin]);
  assert.equal(prepComplete(issues('Learn',[check],[exercise],{},[pin])),true);
  for(const invalid of [{...pin,captions:{...captions,cues:[cue,cue]}},
    {...pin,captions:{...captions,cues:[{...cue,start_ms:800}]}},
    {...pin,captions:{...captions,track_sha:'bad'}},
    {...pin,captions:{...captions,cues:[{...cue,text:'<a>'}]}},
    {...pin,scenes:[{at_ms:20,frame_sha:'a'.repeat(64),description:'Frame.'}]}])
    assert.equal(prepComplete(issues('Learn',[check],[exercise],{},[invalid])),false);
});

test('reviewed original speech keeps only its fixed reference and excludes mixed teaching modes',()=>{
  const ref={id:'62fa7f62-ae8c-4b22-8f89-ea02c2fe28b3',digest:'4'.repeat(64)};
  const pin={page:4,media_id:'media',sha256:'1'.repeat(64),label:'Listen.',transcript:ref};
  assert.deepEqual(pairedDraftPayload('Learn',[check],[exercise],{},[pin]).unit_media,[pin]);
  assert.equal(prepComplete(issues('Learn',[check],[exercise],{},[pin])),true);
  for(const invalid of [{...pin,transcript:{...ref,digest:'bad'}},{...pin,transcript:{...ref,id:'bad'}},
    {...pin,scenes:[{at_ms:20,frame_sha:'a'.repeat(64),description:'Frame.'}]}])
    assert.equal(prepComplete(issues('Learn',[check],[exercise],{},[invalid])),false);
});

test('optional unit object practice preserves source-page order and rejects unsupported or duplicate target pages',()=>{
  const objects=[{page:3,target:'cup'},{page:4,target:'book'}];
  function packet(values){return pairedDraftPayload('Learn',[check],[exercise],{},[],[],values);}
  assert.deepEqual(packet(objects).unit_objects,objects);
  assert.equal(prepComplete(prepIssues(packet(objects),[exercise],pupil,workbook)),true);
  assert.equal(prepComplete(prepIssues(packet([{page:3,target:'apple'}]),[exercise],pupil,workbook)),true);
  for(const invalid of [[{page:2,target:'cup'}],[{page:3,target:'chair'}],[{page:3,target:'banana'}],[{page:3,target:'orange'}],[{page:3,target:'cup'},{page:3,target:'book'}],
    [...objects,{page:5,target:'ball'}]])
    assert.equal(prepComplete(prepIssues(packet(invalid),[exercise],pupil,workbook)),false);
});

test('printed classroom activities are source-scoped, ordered, reviewed, and independent from homework',()=>{
  const original={key:'p',page:4,printed_page:8,label:'1 Circle the book.',hint:'Find the book.',confirm_reviewed:true};
  function packet(values){return pairedDraftPayload('Learn',[check],[exercise],{},[],[],[],values);}
  assert.deepEqual(packet([original]).pupil_exercises,[{page:4,printed_page:8,label:original.label,hint:original.hint,scan_region:null}]);
  assert.equal(prepComplete(prepIssues(packet([original]),[exercise],pupil,workbook,[original])),true);
  for(const values of [[{...original,page:7}],[{...original,confirm_reviewed:false}],[{...original,label:'2 Listen and point.'}],
    [original,{...original,key:'p2'}],[original,{...original,page:3,label:'2 Draw a chair.'}]])
    assert.equal(prepComplete(prepIssues(packet(values),[exercise],pupil,workbook,values)),false);
});

test('pupil listening requires this literal numbered track, not a different page or activity track',()=>{
 const original={key:'p',page:4,printed_page:8,label:'1 1.07 Listen and point.',hint:'Listen carefully.',confirm_reviewed:true,audio:{track_label:'1.07',media_id:null}};
 const valid=(item)=>prepComplete(prepIssues(pairedDraftPayload('Learn',[check],[exercise],{},[],[],[],[item]),[exercise],pupil,workbook,[item]));
 assert.equal(valid(original),true);
 for(const item of [{...original,audio:undefined},{...original,audio:{track_label:'1',media_id:null}},
   {...original,audio:{track_label:'1.08',media_id:null}},{...original,label:'1 1.07.2 Listen and point.'}])
  assert.equal(valid(item),false);
});
