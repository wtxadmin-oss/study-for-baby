import {captionSignature,validCaptionReceipt,matchesCaptionSource,type CaptionDraft,type CaptionReceipt} from './caption-draft';
export type Window={start_ms:number;end_ms:number};
type Correction={cue_index:number;text:string};
export type TranscriptDraft=CaptionDraft&{corrections:Correction[]};
export type TranscriptReceipt=Omit<CaptionReceipt,'draft'>&{selection:string;draft:TranscriptDraft|null};
export type TranscriptSource=Parameters<typeof matchesCaptionSource>[1]&{receipt?:string|null;selected_window?:Window;selected_windows?:Window[]};
export type DraftLocator={track:number;selection:string;revision:number;updated_at:string};

const record=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
export function selectionKey(windows:Window[]):string{
  return windows.length?[...windows].sort((a,b)=>a.start_ms-b.start_ms).map(w=>w.start_ms+'-'+w.end_ms).join('_'):'full';
}
export function parseSelection(value:string):Window[]|null{
  if(value==='full')return [];
  if(!/^[0-9]{1,7}-[0-9]{1,7}(?:_[0-9]{1,7}-[0-9]{1,7}){0,2}$/.test(value))return null;
  const windows=value.split('_').map(segment=>{const [start_ms,end_ms]=segment.split('-').map(Number);return {start_ms,end_ms};});
  return selectionKey(windows)===value&&windows.every((w,i)=>w.end_ms<=3600000&&w.end_ms-w.start_ms>=100&&
    w.end_ms-w.start_ms<=90000&&(!i||windows[i-1].end_ms<=w.start_ms))&&
    windows.reduce((sum,w)=>sum+w.end_ms-w.start_ms,0)<=180000?windows:null;
}
function indexes(d:CaptionDraft){
  return new Set([d.understanding,d.homework,...d.additional_checks].flatMap(q=>q.cue_index===null?[]:[q.cue_index]).concat(d.additional_teaching_cues));
}
export function transcriptPacket(base:CaptionDraft,corrections:Record<number,string>):TranscriptDraft{
  return {...base,corrections:[...indexes(base)].sort((a,b)=>a-b).filter(i=>corrections[i]!==undefined).map(i=>({cue_index:i,text:corrections[i]}))};
}
export function transcriptSignature(d:TranscriptDraft){
  return JSON.stringify([captionSignature(d),d.corrections.map(c=>({cue_index:c.cue_index,text:c.text})).sort((a,b)=>a.cue_index-b.cue_index)]);
}
function correction(v:unknown):v is Correction{
  return record(v)&&typeof v.cue_index==='number'&&Number.isInteger(v.cue_index)&&v.cue_index>=0&&v.cue_index<200&&
    typeof v.text==='string'&&v.text.length<=600;
}
export function validTranscriptReceipt(v:unknown,id:string,track:number,selection:string):v is TranscriptReceipt{
  if(!record(v)||v.selection!==selection||!validCaptionReceipt(v,id,track))return false;
  if(v.draft===null)return true;
  const d=v.draft;
  if(!('corrections' in d)||!Array.isArray(d.corrections)||d.corrections.length>12||!d.corrections.every(correction))return false;
  const corrections:Correction[]=d.corrections,allowed=indexes(d);
  return new Set(corrections.map(c=>c.cue_index)).size===corrections.length&&corrections.every(c=>allowed.has(c.cue_index));
}
export function matchesTranscriptSource(receipt:TranscriptReceipt,source:TranscriptSource){
  return receipt.selection===selectionKey(source.selected_windows??(source.selected_window?[source.selected_window]:[]))&&
    matchesCaptionSource(receipt,source)&&(!receipt.draft||!!source.receipt);
}
export function parseLocators(value:unknown):DraftLocator[]{
  if(!record(value)||!Array.isArray(value.drafts))throw new Error('invalid list');
  const valid=(v:unknown):v is DraftLocator=>record(v)&&typeof v.track==='number'&&Number.isInteger(v.track)&&v.track>=0&&v.track<=7&&
    typeof v.selection==='string'&&parseSelection(v.selection)!==null&&typeof v.revision==='number'&&Number.isInteger(v.revision)&&
    v.revision>0&&typeof v.updated_at==='string';
  if(value.drafts.length>24||!value.drafts.every(valid))throw new Error('invalid list');
  return value.drafts.map(d=>({track:d.track,selection:d.selection,revision:d.revision,updated_at:d.updated_at}));
}
