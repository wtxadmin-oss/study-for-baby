import test from 'node:test';
import assert from 'node:assert/strict';
import {classifyVisionFrame, holdVisionFrame, observeVisionFrame, stableVisionHold, visionTiming, isVisionTarget, visionTargets, isUnitObjectTarget, unitVisionTargets, matchingUnitObjectWords} from '../src/vision-targets.ts';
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


const detection=(category,score=.93,box={originX:200,originY:120,width:240,height:240})=>({categories:[cat(category,score)],boundingBox:box});
const observe=(detections,target='ball')=>observeVisionFrame(detections,target,true,640,480);

test('Only a single complete central approved object is eligible for holding',()=>{
  for(const [target,{category}] of Object.entries(visionTargets)){
    const valid=observe([detection(category)],target);
    assert.equal(valid.kind,'candidate');
    assert.equal(valid.choice,target);
  }
  assert.equal(observe([detection('sports ball',.99,{originX:4,originY:3,width:200,height:200})]).reason,'move');
  assert.equal(observe([detection('sports ball',.99,{originX:280,originY:210,width:50,height:50})]).reason,'move');
  assert.equal(observe([detection('sports ball'),detection('book')]).reason,'one');
  assert.equal(observe([detection('sports ball',.51),detection('book')]).reason,'clear');
  assert.equal(observe([{categories:[cat('sports ball',.99)]}]).reason,'move');
  assert.equal(observe([detection('sports ball',.99,{originX:NaN,originY:100,width:200,height:200})]).reason,'move');
  assert.equal(observe([detection('pencil',.99)]).reason,'search');
});

test('Recognition requires sufficiently long consecutive fresh frames of one object',()=>{
  let hold=null;
  const ball=observe([detection('sports ball')]);
  for(const t of [0,180,360])hold=holdVisionFrame(hold,ball,t);
  assert.equal(stableVisionHold(hold),false);
  hold=holdVisionFrame(hold,ball,540);
  assert.equal(stableVisionHold(hold),true);
  assert.equal(stableVisionHold(holdVisionFrame(hold,ball,1500)),false);
  assert.equal(stableVisionHold(holdVisionFrame(hold,ball,540)),false);
  assert.equal(holdVisionFrame(hold,observe([]),720),null);
  const left=observe([detection('sports ball',.96,{originX:85,originY:120,width:150,height:240})]);
  const right=observe([detection('sports ball',.96,{originX:405,originY:120,width:150,height:240})]);
  hold=holdVisionFrame(holdVisionFrame(hold,left,720),right,900);
  assert.equal(stableVisionHold(hold),false);
  const book=observe([detection('book')]), cup=observe([detection('cup')]);
  hold=holdVisionFrame(holdVisionFrame(null,book,0),cup,180);
  hold=holdVisionFrame(hold,book,360);
  hold=holdVisionFrame(hold,cup,540);
  assert.equal(stableVisionHold(hold),false,'different object labels must not accumulate as one other hold');
});


test('Schedule by start-to-start budget; stale/deadline results never qualify',()=>{
  assert.deepEqual(visionTiming(0,100,12000),{kind:'fresh',delayMs:80});
  assert.deepEqual(visionTiming(0,400,12000),{kind:'fresh',delayMs:40});
  assert.deepEqual(visionTiming(0,550,12000),{kind:'stale',delayMs:40});
  assert.deepEqual(visionTiming(0,700,12000),{kind:'stale',delayMs:40});
  assert.deepEqual(visionTiming(11900,12000,12000),{kind:'deadline'});
  assert.deepEqual(visionTiming(11900,12050,12000),{kind:'deadline'});
});

test('apple is only a reviewed original-unit target, never a legacy alternative',()=>{
  assert.equal(isVisionTarget('apple'),false);
  assert.equal(isUnitObjectTarget('apple'),true);
  for(const target of ['banana','orange','bowl','constructor','pineapple'])assert.equal(isUnitObjectTarget(target),false);
  assert.deepEqual(Object.keys(visionTargets),['ball','book','cup','bottle','teddy-bear']);
  assert.equal(unitVisionTargets.apple.category,'apple');
  assert.equal(classifyVisionFrame([cat('apple',.94)],'ball',true).choice,null);
  assert.equal(classifyVisionFrame([cat('apple',.94),cat('book',.93)],'ball',true).choice,'other');
  assert.equal(observe([detection('apple'),detection('book')],'ball').choice,'other');
  assert.equal(classifyVisionFrame([cat('book',.96)],'apple',true).choice,null);
  assert.equal(classifyVisionFrame([cat('apple',.64)],'apple',false).weak,.64);
  assert.equal(observeVisionFrame([detection('apple')],'apple',false,640,480).choice,'apple');
  assert.equal(observeVisionFrame([detection('apple'),detection('apple')],'apple',false,640,480).reason,'one');
  assert.equal(observeVisionFrame([detection('apple',.99,{originX:4,originY:3,width:100,height:100})],'apple',false,640,480).reason,'move');
});
test('the source picker requires exact whole supported original words',()=>{
  assert.deepEqual(matchingUnitObjectWords('A CUP and an APPLE. A teddy  bear.'),['cup','teddy-bear','apple']);
  assert.deepEqual(matchingUnitObjectWords('Pineapple, apples, apple_juice, 苹果apple, apple汁, banana, bowl, orange'),[]);
  assert.deepEqual(matchingUnitObjectWords('an apple, a football'),['apple']);
});
