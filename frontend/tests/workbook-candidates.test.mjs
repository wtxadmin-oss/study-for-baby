import {test} from 'node:test';
import assert from 'node:assert/strict';
import {newExercise} from '../src/paired-draft.ts';
import {addCandidates,eligibleCandidates,candidateKey,flattenCandidates} from '../src/workbook-candidates.ts';
const c=(label,position,audio=false)=>({label,position,audio_may_be_required:audio});
const pages=[{page:1,printed_page:6,status:'candidates',candidates:[c('1 Draw a desk.',20),c('2 Circle a book.',40)]},
  {page:2,printed_page:7,status:'candidates',candidates:[c('3 Listen and point.',0,true),c('4 Write a word.',30)]}];
const receipt={first_page:1,last_page:2,pages};
const pick=new Set(flattenCandidates(pages).map(candidateKey));
test('batch adds literal prompts in source order; audio remains unbound and approvals false',()=>{
 const next=addCandidates([newExercise(1)],receipt,pick);
 assert.deepEqual(next.map(e=>e.label),['1 Draw a desk.','2 Circle a book.','3 Listen and point.','4 Write a word.']);
 assert.equal(next[2].printed_page,7);assert.deepEqual(next[2].audio,{track_label:'',media_id:null});
 assert.ok(next.every(e=>!e.confirm_reviewed));assert.equal(addCandidates(next,receipt,pick),next);
});
test('existing reviewed work, hints and exact audio bindings survive; unknown same-page ordering is not guessed',()=>{
 const e={...newExercise(1),label:'2 Circle a book.',hint:'My exact hint',confirm_reviewed:true,audio:{track_label:'Track 1',media_id:'known'}};
 const next=addCandidates([e],receipt,pick);assert.equal(next[1],e);
 const unknown={...newExercise(1),label:'Custom exercise',hint:'Original hint'};
 const retained=addCandidates([e,unknown],receipt,pick);
 assert.equal(retained[0],e);assert.equal(retained[1],unknown);assert.equal(retained.length,4);
 assert.ok(eligibleCandidates([unknown],receipt).every(c=>c.page===2));
 assert.equal(addCandidates([newExercise(2),e],receipt,pick).length,2);
});
test('edited blank draft is retained and capacity is respected',()=>{
 const partial={...newExercise(1),hint:'Keep this'};
 const next=addCandidates([partial],receipt,pick);
 assert.equal(next[0],partial);assert.equal(next.length,3);
 const maximum=Array.from({length:12},(_,i)=>({...newExercise(3),label:'Custom '+i}));
 assert.equal(addCandidates(maximum,receipt,pick),maximum);
});

test('printed marker suggestions prefill only the locator, never an asset or review',()=>{
 const marked={...receipt,pages:[...pages.slice(0,1),{...pages[1],candidates:[
   {...c('3 1.05 Listen and point.',0,true),track_locator_suggestion:'1.05'},
   {...c('1.06 4 Listen and match.',30,true),track_locator_suggestion:'1.06'}]}]};
 const keys=new Set(flattenCandidates(marked.pages).map(candidateKey));
 const next=addCandidates([newExercise(1)],marked,keys);
 assert.deepEqual(next.slice(2).map(e=>e.audio),[{track_label:'1.05',media_id:null},{track_label:'1.06',media_id:null}]);
 assert.ok(next.every(e=>!e.confirm_reviewed));
 const revised={...next[2],audio:{track_label:'Reviewed 1.05',media_id:'guardian-selected'},confirm_reviewed:true};
 const retained=addCandidates([revised],marked,keys);
 assert.equal(retained[2],revised);
});

test('pupil printed lane excludes audio candidates and never silently imports them',async()=>{
 const {eligiblePupilCandidates,addPupilCandidates}=await import('../src/workbook-candidates.ts');
 const data={...receipt,pages:[{page:1,printed_page:6,status:'candidates',candidates:[
  {label:'1 Draw a chair.',position:0,audio_may_be_required:false},
  {label:'2 Listen and point.',position:25,audio_may_be_required:true}
 ]}]};
 const eligible=eligiblePupilCandidates([],data);
 assert.equal(eligible.length,1);
 assert.deepEqual(addPupilCandidates([],data,new Set(['1:2 listen and point.'])),[]);
 const added=addPupilCandidates([],data,new Set(eligible.map(candidateKey)));
 assert.equal(added.length,1);assert.equal(added[0].audio,undefined);assert.equal(added[0].confirm_reviewed,false);
});

test('pupil listening candidate requires a printed locator and explicit selection, never binds a recording',async()=>{
 const {eligiblePupilCandidates,addPupilCandidates}=await import('../src/workbook-candidates.ts');
 const data={...receipt,pages:[{page:2,printed_page:7,status:'candidates',candidates:[
  {label:'1 1.07 Listen and point.',position:0,audio_may_be_required:true,track_locator_suggestion:'1.07'},
  {label:'2 Listen and draw.',position:25,audio_may_be_required:true}
 ]}]};
 const eligible=eligiblePupilCandidates([],data);
 assert.equal(eligible.length,1);
 const added=addPupilCandidates([],data,new Set(eligible.map(candidateKey)));
 assert.deepEqual(added[0].audio,{track_label:'1.07',media_id:null});assert.equal(added[0].confirm_reviewed,false);
});
