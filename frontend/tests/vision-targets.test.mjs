import test from 'node:test';
import assert from 'node:assert/strict';
import {classifyVisionFrame, isVisionTarget, visionTargets} from '../src/vision-targets.ts';
const cat=(categoryName, score)=>({categoryName,score});

test('approved label mapping never substitutes category names or invented targets',()=>{
  for(const [target,{category}] of Object.entries(visionTargets)){
    assert.equal(classifyVisionFrame([cat(category,.91)],target,true).choice,target);
    assert.equal(classifyVisionFrame([cat('pencil',.99)],target,true).choice,null);
  }
  assert.equal(isVisionTarget('pencil'),false);
  assert.equal(isVisionTarget('constructor'),false);
});
test('weak target remains unverified rather than other, even with a strong distractor',()=>{
  assert.deepEqual(classifyVisionFrame([cat('book',.5),cat('cup',.99)],'book',true),{
    choice:null,confidence:0,weak:.5
  });
  assert.equal(classifyVisionFrame([cat('cup',.9)],'book',true).choice,'other');
  assert.equal(classifyVisionFrame([cat('cup',.79)],'book',true).choice,null);
  assert.equal(classifyVisionFrame([cat('bottle',.9)],'ball',false).choice,null);
  assert.equal(classifyVisionFrame([cat('sports ball',.7),cat('book',.9)],'ball',true).choice,'ball');
  assert.equal(classifyVisionFrame([cat('book',Infinity),cat('book',1.5),cat('cup',NaN)],'book',true).choice,null);
});
