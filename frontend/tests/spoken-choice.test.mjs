import test from 'node:test';
import assert from 'node:assert/strict';
import {spokenChoice} from '../src/spoken-choice.ts';

const options=[{id:'a',label:'The book is on the table.'},{id:'b',label:'The ball is on the chair.'}];
test('a whole visible label can be confirmed, not a fragment or a semantic guess',()=>{
  assert.equal(spokenChoice('  THE BOOK IS ON THE TABLE  ',options)?.id,'a');
  assert.equal(spokenChoice('I choose The ball is on the chair!',options)?.id,'b');
  for(const text of ['book','not the book is on the table','The book is on the table and the ball is on the chair','the book is on a desk','']) {
    assert.equal(spokenChoice(text,options),null);
  }
});
test('normalized duplicates and prefix collisions require tap selection',()=>{
  assert.equal(spokenChoice('blue', [{id:'a',label:'Blue'},{id:'b',label:'ＢＬＵＥ!'}]),null);
  assert.equal(spokenChoice('I choose blue', [{id:'a',label:'Blue'},{id:'b',label:'I choose blue'}]),null);
});
