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
