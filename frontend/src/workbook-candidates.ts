import type {Exercise} from './paired-draft';

export type PromptCandidate={label:string;position:number;audio_may_be_required:boolean;track_locator_suggestion?:string};
export type CandidatePage={page:number;printed_page:number|null;status:'candidates'|'partial_candidates'|'manual_review'|'scan_region_required'|'scan_unreviewed'|'text_limit'|'extraction_failed';candidates:PromptCandidate[]};
export type WorkbookCandidateReceipt={manifest_id:string;manifest_digest:string;source_sha256:string;first_page:number;last_page:number;requires_review:boolean;pages:CandidatePage[]};
export type Candidate=PromptCandidate&{page:number;printed_page:number|null};
const normalized=(text:string)=>text.trim().replace(/\s+/g,' ').toLowerCase();
export function workbookReceiptMatches(value:WorkbookCandidateReceipt,manifestId:string,digest:string,sha:string,first:number,last:number):boolean{
  return !!value&&value.manifest_id===manifestId&&value.manifest_digest===digest&&value.source_sha256===sha&&value.first_page===first&&value.last_page===last&&value.requires_review===true&&
    Array.isArray(value.pages)&&value.pages.length===last-first+1&&value.pages.every((p,i)=>!!p&&p.page===first+i&&Array.isArray(p.candidates)&&
      p.candidates.every((c,j)=>!!c&&typeof c.label==='string'&&!!c.label.trim()&&c.label.length<=160&&Number.isInteger(c.position)&&c.position>=0&&
        (j===0||p.candidates[j-1].position<c.position)&&typeof c.audio_may_be_required==='boolean'&&
        (c.track_locator_suggestion===undefined||c.audio_may_be_required&&typeof c.track_locator_suggestion==='string'&&/^[0-9]{1,2}\.[0-9]{1,2}$/.test(c.track_locator_suggestion)&&c.label.includes(c.track_locator_suggestion))));
}
export const candidateKey=(c:{page:number;label:string})=>c.page+':'+normalized(c.label);
const untouched=(exercise:Exercise,first:number)=>exercise.page===first&&exercise.printed_page===null&&exercise.label===''&&exercise.hint===''&&!exercise.audio&&!exercise.scan_region&&!exercise.confirm_reviewed;
export const existingExercises=(exercises:Exercise[],first:number)=>exercises.length===1&&untouched(exercises[0],first)?[]:exercises;
export const flattenCandidates=(pages:CandidatePage[]):Candidate[]=>pages.flatMap(page=>page.candidates.map(c=>({...c,page:page.page,printed_page:page.printed_page})));
export function eligibleCandidates(exercises:Exercise[],receipt:WorkbookCandidateReceipt):Candidate[]{
  const existing=existingExercises(exercises,receipt.first_page),all=flattenCandidates(receipt.pages);
  if(existing.some((e,i)=>i>0&&e.page<existing[i-1].page))return [];
  const byPage=new Map<number,Exercise[]>();
  for(const e of existing)byPage.set(e.page,[...(byPage.get(e.page)??[]),e]);
  return all.filter(c=>{
    const same=byPage.get(c.page)??[];
    // Do not guess the placement around a custom/partial original label.
    const positions=same.map(e=>all.find(a=>candidateKey(a)===candidateKey(e))?.position);
    if(positions.some((p,i)=>p===undefined||(i>0&&p<=(positions[i-1]??Infinity))))return false;
    return !same.some(e=>normalized(e.label)===normalized(c.label));
  });
}
export function addCandidates(exercises:Exercise[],receipt:WorkbookCandidateReceipt,selected:Set<string>):Exercise[]{
  const existing=existingExercises(exercises,receipt.first_page);
  const allowed=eligibleCandidates(exercises,receipt).filter(c=>selected.has(candidateKey(c)));
  if(!allowed.length||existing.length+allowed.length>12)return exercises;
  const additions:Exercise[]=allowed.map(c=>({key:crypto.randomUUID(),page:c.page,confirm_reviewed:false,printed_page:c.printed_page,label:c.label,
    hint:'Look at the original activity. Take your time.',...(c.audio_may_be_required?{audio:{track_label:c.track_locator_suggestion??'',media_id:null}}:{})}));
  const all=flattenCandidates(receipt.pages),position=(e:Exercise)=>all.find(c=>candidateKey(c)===candidateKey(e))?.position??0;
  const changedPages=new Set(additions.map(e=>e.page));
  return [...existing,...additions].sort((a,b)=>a.page-b.page||(changedPages.has(a.page)?position(a)-position(b):0));
}


// Audio candidates require a concrete printed locator before import; assets
// and approval are never inferred from the page or workbook.
export function eligiblePupilCandidates(exercises:Exercise[],receipt:WorkbookCandidateReceipt):Candidate[]{
  return eligibleCandidates(exercises,receipt).filter(c=>!c.audio_may_be_required||!!c.track_locator_suggestion);
}
export function addPupilCandidates(exercises:Exercise[],receipt:WorkbookCandidateReceipt,selected:Set<string>):Exercise[]{
  const allowed=eligiblePupilCandidates(exercises,receipt).filter(c=>selected.has(candidateKey(c)));
  if(allowed.length!==selected.size)return exercises;
  return addCandidates(exercises,receipt,new Set(allowed.map(candidateKey)));
}
