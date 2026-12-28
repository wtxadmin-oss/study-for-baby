// Only these object classes are enabled in the pinned local detector.
// No semantic synonyms or invented classes are inferred from its output.
import type {VisionTarget} from './api';

export const visionTargets: Record<VisionTarget, {category:string; label:string; prompt:string}> = {
  ball: {category:'sports ball', label:'球', prompt:'Show me the ball.'},
  book: {category:'book', label:'书', prompt:'Show me a book.'},
  cup: {category:'cup', label:'杯子', prompt:'Show me a cup.'},
  bottle: {category:'bottle', label:'瓶子', prompt:'Show me a bottle.'},
  'teddy-bear': {category:'teddy bear', label:'泰迪熊玩偶', prompt:'Show me a teddy bear.'},
};
type Category = {categoryName:string;score:number};
export function isVisionTarget(value:unknown): value is VisionTarget {
  return typeof value==='string' && Object.prototype.hasOwnProperty.call(visionTargets,value);
}

export function classifyVisionFrame(categories: readonly Category[], target:VisionTarget, allowOther:boolean) {
  const approved = visionTargets[target].category;
  const valid = categories.filter(c=>Number.isFinite(c.score) && c.score>=0 && c.score<=1);
  const targetScore=Math.max(0,...valid.filter(c=>c.categoryName===approved).map(c=>c.score));
  const distractors = new Set(Object.values(visionTargets).map(c=>c.category).filter(c=>c!==approved));
  const otherScore=allowOther ? Math.max(0,...valid.filter(c=>distractors.has(c.categoryName)).map(c=>c.score)) : 0;
  // A weak detection of the target is ambiguous, not a confident different object.
  const choice=targetScore>=.65 ? target : targetScore===0 && otherScore>=.8 ? 'other' : null;
  return {choice,confidence:choice===target ? targetScore : choice==='other' ? otherScore : 0,
    weak:targetScore>0 && targetScore<.65 ? targetScore : 0};
}
