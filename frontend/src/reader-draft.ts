import type {ReadingCheck} from './reader-checks';
import type {DraftRange} from './paired-prepare';

export type ReaderDraft={title:string;objective:string;checks:ReadingCheck[];homework:ReadingCheck};
export type ReaderDraftReceipt={reader_id:string;source_sha256:string;first_page:number;last_page:number;revision:number;draft:ReaderDraft|null;updated_at:string|null};
export type ReaderDraftSummary={first_page:number;last_page:number;revision:number;title:string;updated_at:string};
export type ReaderDraftList={reader_id:string;source_sha256:string;items:ReaderDraftSummary[]};
export type ReaderDraftSnapshot={range:DraftRange;revision:number;signature:string};
function checkPacket({page,question,correct,alternate,evidence}:ReadingCheck):ReadingCheck{
  return {page,question,correct,alternate,evidence};
}
export function readerDraftPacket(title:string,objective:string,checks:readonly ReadingCheck[],homework:ReadingCheck):ReaderDraft{
  return {title,objective,checks:checks.map(checkPacket),homework:checkPacket(homework)};
}
export function readerDraftSignature(draft:ReaderDraft){
  return JSON.stringify(readerDraftPacket(draft.title,draft.objective,draft.checks,draft.homework));
}
export function readerDraftReceiptMatches(receipt:ReaderDraftReceipt,reader:{id:string;sha256:string},range:DraftRange){
  return receipt.reader_id===reader.id&&receipt.source_sha256===reader.sha256&&receipt.first_page===range.first&&
    receipt.last_page===range.last&&Number.isSafeInteger(receipt.revision)&&receipt.revision>=0&&
    ((receipt.revision===0)===(receipt.draft===null));
}
export function restoreReaderDraft(draft:ReaderDraft){
  return {title:draft.title,objective:draft.objective,checks:draft.checks.map(check=>({...checkPacket(check),key:crypto.randomUUID()})),homework:checkPacket(draft.homework)};
}
export function readerRangeKey(range:DraftRange){return range.first+':'+range.last;}
export function inReaderRange(range:DraftRange,pageCount:number){
  return Number.isSafeInteger(range.first)&&Number.isSafeInteger(range.last)&&range.first>=1&&range.first<=range.last&&range.last<=pageCount;
}
