import type {ReadingCheck,ReadingCheckDraft} from './reader-checks';

export type ReadingCandidatePage={page:number;printed_page:number|null;origin:'pdf_text'|'guardian_reviewed_scan'|null;
  status:'candidates'|'partial_candidates'|'manual_review'|'scan_unreviewed'|'text_limit'|'extraction_failed';candidates:ReadingCheck[]};
export type ReadingCandidateReceipt={manifest_id:string;manifest_digest:string;source_sha256:string;first_page:number;last_page:number;requires_review:boolean;pages:ReadingCandidatePage[]};
const normalized=(s:string)=>s.trim().replace(/\s+/g,' ').toLowerCase();
const short=(value:unknown):value is string=>typeof value==='string'&&!!value.trim()&&value.length<=160;
export function readingReceiptMatches(value:ReadingCandidateReceipt,manifestId:string,digest:string,sha:string,first:number,last:number):boolean{
  return !!value&&value.manifest_id===manifestId&&value.manifest_digest===digest&&value.source_sha256===sha&&value.first_page===first&&value.last_page===last&&value.requires_review===true&&
    Array.isArray(value.pages)&&value.pages.length===last-first+1&&value.pages.every((p,i)=>!!p&&p.page===first+i&&Array.isArray(p.candidates)&&
      p.candidates.every(c=>!!c&&c.page===p.page&&[c.question,c.correct,c.alternate,c.evidence].every(short)&&normalized(c.correct)!==normalized(c.alternate)));
}
export const readingQuestionKey=(c:{question:string})=>normalized(c.question);
const pristine=(c:ReadingCheckDraft,first:number)=>c.page===first&&c.question===''&&c.correct===''&&c.alternate===''&&c.evidence==='';
export const existingReadingChecks=(checks:ReadingCheckDraft[],first:number)=>checks.length===1&&pristine(checks[0],first)?[]:checks;
export const readingCandidates=(receipt:ReadingCandidateReceipt)=>receipt.pages.flatMap(p=>p.candidates);
export function eligibleReadingCandidates(checks:ReadingCheckDraft[],receipt:ReadingCandidateReceipt):ReadingCheck[]{
  const existing=existingReadingChecks(checks,receipt.first_page);
  if(existing.some((c,i)=>i>0&&c.page<existing[i-1].page))return [];
  const seen=new Set(existing.map(readingQuestionKey));
  return readingCandidates(receipt).filter(c=>{
    const key=readingQuestionKey(c);
    if(!key||seen.has(key))return false;
    seen.add(key);return true;
  });
}
export function addReadingCandidates(checks:ReadingCheckDraft[],receipt:ReadingCandidateReceipt,selected:Set<string>):ReadingCheckDraft[]{
  const existing=existingReadingChecks(checks,receipt.first_page);
  const additions=eligibleReadingCandidates(checks,receipt).filter(c=>selected.has(readingQuestionKey(c)));
  if(!additions.length||existing.length+additions.length>8)return checks;
  // Stable sort keeps prior same-page checks and their keys in place.
  return [...existing,...additions.map(c=>({...c,key:crypto.randomUUID()}))].sort((a,b)=>a.page-b.page);
}
export function unitReadingGoal(unit:number,title:string):string{
  const goal='Read Unit '+unit+': '+title.trim()+'. Check understanding; try original activities.';
  return goal.length<=160?goal:'Read Unit '+unit+'; check understanding and try the original activities.';
}
