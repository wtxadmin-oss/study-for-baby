export type VisualReview={description:string;question:string;correct:string;alternate:string};
export type SceneDraftItem=VisualReview&{at_ms:number|null;frame_sha:string|null};
export type ImageDraft={kind:'image';reviews:VisualReview[]};
export type SceneDraft={kind:'scene';scenes:SceneDraftItem[]};
export type VisualDraft=ImageDraft|SceneDraft;
export type VisualReceipt={asset_id:string;kind:VisualDraft['kind'];source_sha256:string;revision:number;draft:VisualDraft|null;updated_at:string|null};

export const blankReview=():VisualReview=>({description:'',question:'',correct:'',alternate:''});
export function reviewPacket({description,question,correct,alternate}:VisualReview):VisualReview{return {description,question,correct,alternate};}
export function scenePacket(item:SceneDraftItem):SceneDraftItem{return {...reviewPacket(item),at_ms:item.at_ms,frame_sha:item.frame_sha};}
export function visualDraftSignature(draft:VisualDraft){
  return JSON.stringify(draft.kind==='image'?{kind:'image',reviews:draft.reviews.map(reviewPacket)}:{kind:'scene',scenes:draft.scenes.map(scenePacket)});
}
export const digestMatches=(value:unknown):value is string=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
export function frameTime(value:string):number|null{
  if(!value.trim())return null;
  const n=Number(value),at=Math.round(n*1000);
  return Number.isFinite(n)&&n>=0&&n<3600&&at<3600000?at:null;
}
function record(value:unknown):value is Record<string,unknown>{return !!value&&typeof value==='object'&&!Array.isArray(value);}
function review(value:unknown):value is VisualReview{
  return record(value)&&['description','question','correct','alternate'].every(k=>typeof value[k]==='string'&&(value[k] as string).length<=160);
}
function scene(value:unknown):value is SceneDraftItem{
  if(!record(value))return false;
  const at=value.at_ms,sha=value.frame_sha;
  if(!review(value))return false;
  return (at===null||typeof at==='number'&&Number.isSafeInteger(at)&&at>=0&&at<3600000)&&
    (sha===null||digestMatches(sha)&&at!==null)&&
    (sha!==null||![value.description,value.question,value.correct,value.alternate].some(Boolean));
}
function draftMatches(value:unknown,kind:VisualDraft['kind']):value is VisualDraft{
  if(!record(value)||value.kind!==kind)return false;
  const items=kind==='image'?value.reviews:value.scenes;
  return Array.isArray(items)&&items.length>=2&&items.length<=4&&items.every(kind==='image'?review:scene);
}
export function validVisualReceipt(value:unknown,assetId:string,kind:VisualDraft['kind']):value is VisualReceipt{
  return record(value)&&value.asset_id===assetId&&value.kind===kind&&digestMatches(value.source_sha256)&&
    typeof value.revision==='number'&&Number.isSafeInteger(value.revision)&&value.revision>=0&&
    (value.revision===0?value.draft===null&&value.updated_at===null:draftMatches(value.draft,kind)&&typeof value.updated_at==='string');
}
