import type {UnitMedia,UnitVoiceRef,UnitVoiceRevision} from './paired-draft';
export const voiceRefs=(item:UnitMedia):UnitVoiceRef[]=>item.transcripts??(item.transcript?[item.transcript]:[]);
export const companionSteps=(items:readonly UnitMedia[])=>items.reduce((sum,item)=>sum+Math.max(1,voiceRefs(item).length),0);
export const sameRef=(a:UnitVoiceRef,b:UnitVoiceRef)=>a.id===b.id&&a.digest===b.digest;
export function validVoiceSeries(rows:readonly UnitVoiceRevision[],sha:string,max:number){
  return rows.length>=1&&rows.length<=Math.min(max,3)&&
    new Set(rows.map(r=>r.id)).size===rows.length&&new Set(rows.map(r=>r.digest)).size===rows.length&&
    rows.every((r,i)=>r.source_sha256===sha&&Number.isInteger(r.track)&&r.track===rows[0].track&&
      Number.isInteger(r.start_ms)&&Number.isInteger(r.end_ms)&&r.start_ms>=0&&r.end_ms<=3600000&&
      r.end_ms-r.start_ms>=100&&r.end_ms-r.start_ms<=90000&&(!i||rows[i-1].end_ms<=r.start_ms))&&
    rows.reduce((sum,r)=>sum+r.end_ms-r.start_ms,0)<=180000;
}
export function withVoiceRefs(item:UnitMedia,refs:readonly UnitVoiceRef[]):UnitMedia{
  const {transcript,transcripts,...rest}=item;
  const selected=refs.map(({id,digest})=>({id,digest}));
  return selected.length===1?{...rest,transcript:selected[0]}:selected.length>1?{...rest,transcripts:selected}:rest;
}
