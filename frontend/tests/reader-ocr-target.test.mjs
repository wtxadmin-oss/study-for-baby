import test from 'node:test';
import assert from 'node:assert/strict';
import {readerOcrTarget,ocrConsent,ocrRequest,ocrResponseMatches} from '../src/reader-ocr-target.ts';

test('private OCR target is explicit and response cannot silently change destinations',()=>{
  assert.equal(readerOcrTarget({available:false,target:'private_server'}),null);
  assert.equal(readerOcrTarget({available:true}), 'own_computer');
  assert.equal(readerOcrTarget({available:true,target:'private_server'}), 'private_server');
  assert.equal(readerOcrTarget({available:true,target:'unexpected'}),null);
  assert.deepEqual(ocrRequest('own_computer'),{confirm:true});
  assert.deepEqual(ocrRequest('private_server'),{confirm:true,target:'private_server'});
  assert.equal(ocrResponseMatches('private_server',{}),false);
  assert.equal(ocrResponseMatches('own_computer',{target:'private_server'}),false);
});
test('guardian privately confirms the specific page and target before a hosted request',()=>{
  let prompts=[];
  globalThis.window={confirm:text=>{prompts.push(text);return false;}};
  assert.equal(ocrConsent('own_computer',4),true);
  assert.deepEqual(prompts,[]);
  assert.equal(ocrConsent('private_server',4),false);
  assert.match(prompts[0],/私有试点服务器.*第 4 页.*不发送到外部模型/);
  delete globalThis.window;
});
