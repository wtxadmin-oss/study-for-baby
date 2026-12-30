const digestMatches=(v:unknown):v is string=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
export type Question={cue_index:number;question:string;correct:string;alternate:string};
type DraftQuestion=Omit<Question,'cue_index'>&{cue_index:number|null};
export type CaptionDraft={understanding:DraftQuestion;homework:DraftQuestion;additional_checks:DraftQuestion[];additional_teaching_cues:number[]};
export type CaptionReceipt={asset_id:string;track:number;source_sha256:string;track_sha:string|null;revision:number;draft:CaptionDraft|null;updated_at:string|null};

const packet=(q:Question):DraftQuestion=>({cue_index:q.cue_index<0?null:q.cue_index,question:q.question,correct:q.correct,alternate:q.alternate});
export const fromDraft=(q:DraftQuestion):Question=>({...q,cue_index:q.cue_index??-1});
export function captionPacket(understanding:Question,homework:Question,additional:Question[],teaching:number[]):CaptionDraft{
  return {understanding:packet(understanding),homework:packet(homework),additional_checks:additional.map(packet),additional_teaching_cues:[...teaching]};
}
export const captionSignature=(draft:CaptionDraft)=>JSON.stringify(captionPacket(fromDraft(draft.understanding),fromDraft(draft.homework),draft.additional_checks.map(fromDraft),draft.additional_teaching_cues));
function record(v:unknown):v is Record<string,unknown>{return !!v&&typeof v==='object'&&!Array.isArray(v);}
function cue(v:unknown):v is number{return typeof v==='number'&&Number.isInteger(v)&&v>=0&&v<200;}
function text(v:unknown):v is string{return typeof v==='string'&&v.length<=160;}
function question(v:unknown):v is DraftQuestion{
  return record(v)&&(v.cue_index===null||cue(v.cue_index))&&text(v.question)&&text(v.correct)&&text(v.alternate);
}
function draft(v:unknown):v is CaptionDraft{
  return record(v)&&question(v.understanding)&&question(v.homework)&&Array.isArray(v.additional_checks)&&
    v.additional_checks.length<=6&&v.additional_checks.every(question)&&Array.isArray(v.additional_teaching_cues)&&
    v.additional_teaching_cues.length<=10&&v.additional_teaching_cues.every(cue);
}
export function validCaptionReceipt(v:unknown,id:string,track:number):v is CaptionReceipt{
  return record(v)&&v.asset_id===id&&v.track===track&&digestMatches(v.source_sha256)&&typeof v.revision==='number'&&
    Number.isInteger(v.revision)&&v.revision>=0&&v.revision<=2147483646&&
    (v.revision===0?v.draft===null&&v.track_sha===null&&v.updated_at===null:
      draft(v.draft)&&digestMatches(v.track_sha)&&typeof v.updated_at==='string');
}
export function matchesCaptionSource(receipt:CaptionReceipt,source:{media_sha:string;track_sha:string;track:{index:number};cues:{index:number}[]}){
  if(receipt.track!==source.track.index||receipt.source_sha256!==source.media_sha||
      receipt.track_sha!==null&&receipt.track_sha!==source.track_sha)return false;
  if(!receipt.draft)return true;
  const indexes=new Set(source.cues.map(c=>c.index)),d=receipt.draft;
  return [d.understanding,d.homework,...d.additional_checks].every(q=>q.cue_index===null||indexes.has(q.cue_index))&&
    d.additional_teaching_cues.every(i=>indexes.has(i));
}
