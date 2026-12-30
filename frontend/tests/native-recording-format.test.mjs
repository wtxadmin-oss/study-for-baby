import test from 'node:test';
import assert from 'node:assert/strict';
import {supportedNativeFormats,nativeRecordingMime,createNativeRecorder} from '../src/native-recording-format.ts';

test('select only explicit server-compatible formats, never ambiguous mp4 or mp4/Opus or ALAC',()=>{
  const accepted=supportedNativeFormats(x=>x.includes('mp4a.40.2'));
  assert.deepEqual(accepted.map(x=>x.option),['audio/mp4;codecs=mp4a.40.2']);
  assert.deepEqual(supportedNativeFormats(x=>['audio/mp4','audio/mp4;codecs=opus','audio/mp4;codecs=alac'].includes(x)),[]);
  assert.deepEqual(supportedNativeFormats(()=>{throw new Error('unavailable')}),[]);
});
test('metadata must agree with requested container and known codec; native bytes remain authoritative',()=>{
  const [webm,ogg,mp4]=supportedNativeFormats(()=>true);
  assert.equal(nativeRecordingMime(webm,['audio/webm;codecs=opus','audio/webm','']), 'audio/webm');
  assert.equal(nativeRecordingMime(ogg,['audio/ogg;codecs="opus"']), 'audio/ogg');
  assert.equal(nativeRecordingMime(mp4,['audio/mp4; codecs="mp4a.40.2"','audio/mp4']), 'audio/mp4');
  assert.equal(nativeRecordingMime(mp4,['audio/mp4;codecs=alac']),null);
  assert.equal(nativeRecordingMime(mp4,['audio/mp4','audio/mp4;codecs=opus']),null);
  assert.equal(nativeRecordingMime(webm,['audio/mp4']),null);
  assert.equal(nativeRecordingMime(webm,['audio/webm;codecs=vorbis']),null);
});
test('constructor rejects advertised format, tries next explicit supported choice rather than browser default',()=>{
  const calls=[];
  globalThis.MediaRecorder=class{
    constructor(_stream,options){calls.push(options.mimeType);if(options.mimeType.includes('webm'))throw new Error('unsupported');}
  };
  try{
    const candidates=supportedNativeFormats(()=>true);
    assert.equal(createNativeRecorder({},candidates)?.format.mime,'audio/ogg');
    assert.deepEqual(calls,['audio/webm;codecs=opus','audio/ogg;codecs=opus']);
    assert.equal(createNativeRecorder({},candidates.slice(0,1)),null);
  }finally{delete globalThis.MediaRecorder;}
});
