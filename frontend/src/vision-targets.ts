// Only these object classes are enabled in the pinned local detector.
// No semantic synonyms or invented classes are inferred from its output.
import type {VisionTarget,UnitObjectTarget} from './api';

export const visionTargets: Record<VisionTarget, {category:string; label:string; prompt:string}> = {
  ball: {category:'sports ball', label:'球', prompt:'Show me the ball.'},
  book: {category:'book', label:'书', prompt:'Show me a book.'},
  cup: {category:'cup', label:'杯子', prompt:'Show me a cup.'},
  bottle: {category:'bottle', label:'瓶子', prompt:'Show me a bottle.'},
  'teddy-bear': {category:'teddy bear', label:'泰迪熊玩偶', prompt:'Show me a teddy bear.'},
};
// Only the original-unit lane can opt into these additional tested classes.
export const unitVisionTargets:Record<UnitObjectTarget,{category:string;label:string;prompt:string}>={
  ...visionTargets,apple:{category:'apple',label:'苹果',prompt:'Show me the apple.'},
};
export const unitObjectWords=Object.fromEntries(Object.keys(unitVisionTargets).map(target=>[target,target.replaceAll('-',' ')])) as Record<UnitObjectTarget,string>;
export function isUnitObjectTarget(value:unknown):value is UnitObjectTarget{
  return typeof value==='string'&&Object.hasOwn(unitVisionTargets,value);
}
export function matchingUnitObjectWords(text:string):UnitObjectTarget[]{
  const normalized=text.trim().replace(/\s+/g,' ').toLowerCase();
  return Object.keys(unitObjectWords).filter(isUnitObjectTarget).filter(target=>
    new RegExp('(?<![\\p{L}\\p{N}_])'+unitObjectWords[target]+'(?![\\p{L}\\p{N}_])','iu').test(normalized));
}

type Category = {categoryName:string;score:number};
export function isVisionTarget(value:unknown): value is VisionTarget {
  return typeof value==='string' && Object.prototype.hasOwnProperty.call(visionTargets,value);
}

export function classifyVisionFrame(categories: readonly Category[], target:UnitObjectTarget, allowOther:boolean) {
  const approved = unitVisionTargets[target].category;
  const valid = categories.filter(c=>Number.isFinite(c.score) && c.score>=0 && c.score<=1);
  const targetScore=Math.max(0,...valid.filter(c=>c.categoryName===approved).map(c=>c.score));
  const distractors = new Set(Object.values(visionTargets).map(c=>c.category).filter(c=>c!==approved));
  const otherScore=allowOther && isVisionTarget(target) ? Math.max(0,...valid.filter(c=>distractors.has(c.categoryName)).map(c=>c.score)) : 0;
  // A weak detection of the target is ambiguous, not a confident different object.
  const choice=targetScore>=.65 ? target : targetScore===0 && otherScore>=.8 ? 'other' : null;
  return {choice,confidence:choice===target ? targetScore : choice==='other' ? otherScore : 0,
    weak:targetScore>0 && targetScore<.65 ? targetScore : 0};
}


// The media dimensions and bounding boxes are detector coordinates, not CSS
// pixels. Only one complete, sufficiently large central object is a candidate.
type Box={originX:number;originY:number;width:number;height:number};
export type Detection={categories:readonly Category[];boundingBox?:Box};
type Rect={left:number;top:number;right:number;bottom:number};
type Candidate={kind:'candidate';choice:UnitObjectTarget|'other';category:string;confidence:number;box:Rect};
export type VisionFrame=Candidate|{kind:'guide';reason:'search'|'move'|'one'|'clear';weak:number};
export type VisionHold={candidate:Candidate;firstAt:number;lastAt:number;frames:number;confidence:number};

function framedBox(box:Box|undefined,width:number,height:number):Rect|null{
  if(!box||!Number.isFinite(width)||!Number.isFinite(height)||width<=0||height<=0)return null;
  const left=box.originX/width,top=box.originY/height,right=(box.originX+box.width)/width,bottom=(box.originY+box.height)/height;
  if(![left,top,right,bottom].every(Number.isFinite)||right<=left||bottom<=top)return null;
  const cx=(left+right)/2,cy=(top+bottom)/2;
  if(left<.02||top<.02||right>.98||bottom>.98||cx<.2||cx>.8||cy<.2||cy>.8||(right-left)*(bottom-top)<.045)return null;
  return {left,top,right,bottom};
}

export function observeVisionFrame(detections:readonly Detection[],target:UnitObjectTarget,allowOther:boolean,width:number,height:number):VisionFrame{
  const approved=unitVisionTargets[target].category;
  const summary=classifyVisionFrame(detections.flatMap(d=>d.categories),target,allowOther);
  if(summary.weak>0)return {kind:'guide',reason:'clear',weak:summary.weak};
  if(!summary.choice)return {kind:'guide',reason:'search',weak:0};
  const alternatives=allowOther&&isVisionTarget(target);
  const known=new Set([approved,...(alternatives?Object.values(visionTargets).map(x=>x.category):[])]);
  const candidates:Candidate[]=[];
  for(const detection of detections){
    const box=framedBox(detection.boundingBox,width,height);
    if(!box)continue;
    const labels=detection.categories.filter(c=>known.has(c.categoryName)&&Number.isFinite(c.score)&&c.score<=1&&
      (c.categoryName===approved?c.score>=.65:alternatives&&c.score>=.8));
    if(labels.length>1)return {kind:'guide',reason:'one',weak:0};
    const label=labels[0];
    if(label)candidates.push({kind:'candidate',choice:label.categoryName===approved?target:'other',category:label.categoryName,confidence:label.score,box});
  }
  if(candidates.length>1)return {kind:'guide',reason:'one',weak:0};
  const candidate=candidates[0];
  return candidate&&candidate.choice===summary.choice?candidate:{kind:'guide',reason:'move',weak:0};
}

function overlap(a:Rect,b:Rect){
  const shared=Math.max(0,Math.min(a.right,b.right)-Math.max(a.left,b.left))*Math.max(0,Math.min(a.bottom,b.bottom)-Math.max(a.top,b.top));
  const area=(r:Rect)=>(r.right-r.left)*(r.bottom-r.top);
  return shared/(area(a)+area(b)-shared);
}

export const visionFreshMs=550;
const targetSampleMs=180;
const minimumYieldMs=40;
export type VisionTiming={kind:'fresh'|'stale';delayMs:number}|{kind:'deadline'};

// The freshness budget applies to a captured frame, not just the time before
// the local model ran. Avoid adding a full 180ms to every inference.
export function visionTiming(started:number,finished:number,deadline:number):VisionTiming{
  if(finished>=deadline)return {kind:'deadline'};
  const duration=finished-started;
  const delayMs=Math.max(minimumYieldMs,targetSampleMs-duration);
  return {kind:duration>=0&&duration<visionFreshMs?'fresh':'stale',delayMs};
}
export function holdVisionFrame(previous:VisionHold|null,frame:VisionFrame,now:number):VisionHold|null{
  if(frame.kind!=='candidate'||!Number.isFinite(now))return null;
  if(previous&&now>previous.lastAt&&now-previous.lastAt<=visionFreshMs&&
      frame.category===previous.candidate.category&&overlap(frame.box,previous.candidate.box)>=.45){
    return {candidate:frame,firstAt:previous.firstAt,lastAt:now,frames:previous.frames+1,confidence:Math.min(previous.confidence,frame.confidence)};
  }
  return {candidate:frame,firstAt:now,lastAt:now,frames:1,confidence:frame.confidence};
}
export function stableVisionHold(hold:VisionHold|null):hold is VisionHold{
  return hold!==null&&hold.frames>=3&&hold.lastAt-hold.firstAt>=500;
}
