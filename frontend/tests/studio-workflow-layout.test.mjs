import test from 'node:test';
import assert from 'node:assert/strict';
import {planWorkflowLayout} from '../src/studio-workflow-layout.ts';

const step=(id,kind='picture',fields={})=>({id:'w-'+id,kind,prompt:id,options:[],...fields});

test('valid order change preserves stable activity and explicit target IDs',()=>{
  const original=[step('a','picture',{on_correct:'w-c',on_other:'done'}),step('b','demo'),step('c')];
  const plan=planWorkflowLayout(original,'w-b','up');
  assert.equal(plan.kind,'ready');
  assert.deepEqual(plan.proposal.workflow.map(s=>s.id),['w-b','w-a','w-c']);
  assert.equal(plan.proposal.workflow[1].on_correct,'w-c');
  assert.equal(plan.proposal.workflow[1].on_other,'done');
  assert.equal(plan.proposal.selectedId,'w-b');
  assert.equal(original[0].id,'w-a');
});

test('invalid target requires explicit repair proposal; original never changes',()=>{
  const original=[step('a','picture',{on_correct:'w-b',on_other:'w-c'}),step('b','speaking'),step('c')];
  const move=planWorkflowLayout(original,'w-b','up');
  assert.equal(move.kind,'repair');
  assert.deepEqual(move.proposal.repairs,[{source:'w-a',field:'on_correct',oldTarget:'w-b',nextTarget:'w-c',reason:'backward'}]);
  assert.equal(move.proposal.workflow[1].on_correct,null);
  assert.equal(move.proposal.workflow[1].on_other,'w-c');
  assert.equal(original[0].on_correct,'w-b');
  const remove=planWorkflowLayout(original,'w-c','remove');
  assert.equal(remove.kind,'repair');
  assert.deepEqual(remove.proposal.repairs,[{source:'w-a',field:'on_other',oldTarget:'w-c',nextTarget:'w-b',reason:'removed'}]);
  assert.equal(remove.proposal.selectedId,'w-b');
  assert.equal(original.length,3);
  const down=planWorkflowLayout(original,'w-a','down');
  assert.equal(down.kind,'repair');
  assert.deepEqual(down.proposal.repairs,move.proposal.repairs);
});

test('fixed source and last scored activity cannot be removed or reordered',()=>{
  const bound=[step('page','reading',{reader_id:'family-pdf'}),step('check','comprehension',{review_source_step:'w-page'})];
  assert.deepEqual(planWorkflowLayout(bound,'w-check','up'),{kind:'blocked',reason:'source_bound'});
  assert.deepEqual(planWorkflowLayout(bound,'w-page','remove'),{kind:'blocked',reason:'source_bound'});
  assert.deepEqual(planWorkflowLayout([step('a'),step('b','speaking')],'w-a','remove'),{kind:'blocked',reason:'last_scored'});
  assert.deepEqual(planWorkflowLayout([step('a')],'w-a','remove'),{kind:'blocked',reason:'last_activity'});
  assert.deepEqual(planWorkflowLayout([step('a')],'w-a','up'),{kind:'noop'});
});
