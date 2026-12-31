import {test} from 'node:test';
import assert from 'node:assert/strict';
import {newReadingCheck} from '../src/reader-checks.ts';
import {addReadingCandidates,eligibleReadingCandidates,readingQuestionKey,readingCandidates,unitReadingGoal} from '../src/reading-candidates.ts';
const c1={page:1,question:'What color is the door?',correct:'Blue',alternate:'Red',evidence:'The door is blue.'};
const c2={page:2,question:'Where is the book?',correct:'On the table',alternate:'Under the table',evidence:'The book is on the table.'};
const c3={page:3,question:'Where is the cup?',correct:'Under the chair',alternate:'On the chair',evidence:'The cup is under the chair.'};
const receipt={first_page:1,last_page:3,pages:[{page:1,candidates:[c1]},{page:2,candidates:[c2]},{page:3,candidates:[c3,{...c2,page:3}]}]};
const all=new Set(readingCandidates(receipt).map(readingQuestionKey));
test('one import replaces only the untouched placeholder, deduplicates and orders known candidates',()=>{
 const next=addReadingCandidates([newReadingCheck(1)],receipt,all);
 assert.deepEqual(next.map(c=>c.question),[c1.question,c2.question,c3.question]);assert.equal(new Set(next.map(x=>x.key)).size,3);
 assert.equal(addReadingCandidates(next,receipt,all),next);
});
test('preserves edited questions, answers, evidence and keys; never replaces another page blank',()=>{
 const manual={...c2,key:'old',alternate:'On the floor'};
 const next=addReadingCandidates([manual],receipt,all);
 assert.equal(next[1],manual);
 assert.deepEqual(next.map(c=>c.page),[1,2,3]);
 const partial={...newReadingCheck(2),question:'My unsaved question'};
 assert.equal(addReadingCandidates([partial],receipt,all)[1],partial);
 assert.equal(eligibleReadingCandidates([{...c3,key:'x'},{...c1,key:'y'}],receipt).length,0);
 const full=Array.from({length:8},(_,i)=>({...c1,key:'k'+i,question:'manual '+i}));
 assert.equal(addReadingCandidates(full,receipt,all),full);
});
test('generic objective is explicitly unit-based rather than a publisher claim',()=>{
 assert.equal(unitReadingGoal(1,'Our new school'),'Read Unit 1: Our new school. Check understanding; try original activities.');
 assert.ok(unitReadingGoal(99,'x'.repeat(200)).length<=160);
});
