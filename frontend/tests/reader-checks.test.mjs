import test from 'node:test';
import assert from 'node:assert/strict';
import {newReadingCheck,readingCheckPayload,readingChecksInOrder,MAX_READING_CHECKS} from '../src/reader-checks.ts';

test('preserve the single-check API and strip editor-only keys without mutating drafts',()=>{
  const a={...newReadingCheck(2),question:'Where?'}, b={...newReadingCheck(3),question:'What?'};
  const {key:ka,...qa}=a,{key:kb,...qb}=b;
  assert.notEqual(ka,kb);
  assert.deepEqual(readingCheckPayload([a]),{understanding:qa});
  assert.deepEqual(readingCheckPayload([a,b]),{understanding_checks:[qa,qb]});
  assert.equal(a.key,ka);assert.equal(b.key,kb);
});
test('only nondecreasing original pages within the selected unit can be submitted',()=>{
  const a=newReadingCheck(2),b=newReadingCheck(3),same=newReadingCheck(3);
  assert.equal(readingChecksInOrder([a,b,same],2,3),true);
  for(const checks of [[],[b,a],[newReadingCheck(1)],[newReadingCheck(4)],[newReadingCheck(2.5)],Array(MAX_READING_CHECKS+1).fill(a)]){
    assert.equal(readingChecksInOrder(checks,2,3),false);
  }
});
