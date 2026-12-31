import type {ReadingCandidateReceipt} from './reading-candidates';
import type {WorkbookCandidateReceipt} from './workbook-candidates';

export type UnitPreviewReceipt={manifest_id:string;manifest_digest:string;requires_review:boolean;
  reading:ReadingCandidateReceipt;workbook:WorkbookCandidateReceipt;pupil_activities?:WorkbookCandidateReceipt};
export type UnitPreviewSelection={reading:Set<string>;workbook:Set<string>;pupil?:Set<string>;goal:boolean};
export type AvailablePreview={reading:string[];workbook:string[];readingCapacity:number;workbookCapacity:number;pupil?:string[];pupilDefault?:string[];pupilCapacity?:number;goalEmpty:boolean};
export const defaultPreviewSelection=(available:AvailablePreview):UnitPreviewSelection=>({
  reading:new Set(available.reading.slice(0,Math.max(0,available.readingCapacity))),
  workbook:new Set(available.workbook.slice(0,Math.max(0,available.workbookCapacity))),
  ...(available.pupil?{pupil:new Set((available.pupilDefault??available.pupil).slice(0,Math.max(0,available.pupilCapacity??0)))}:{}),
  goal:available.goalEmpty,
});
export function validPreviewSelection(selection:UnitPreviewSelection,available:AvailablePreview):boolean{
  return (selection.reading.size+selection.workbook.size+(selection.pupil?.size??0)>0||selection.goal)&&
    selection.reading.size<=available.readingCapacity&&selection.workbook.size<=available.workbookCapacity&&
    [...selection.reading].every(key=>available.reading.includes(key))&&[...selection.workbook].every(key=>available.workbook.includes(key))&&
    (selection.pupil?.size??0)<=(available.pupilCapacity??0)&&[...(selection.pupil??[])].every(key=>available.pupil?.includes(key))&&
    (!selection.goal||available.goalEmpty);
}
export function togglePreviewCandidate(selection:UnitPreviewSelection,part:'reading'|'workbook'|'pupil',key:string,checked:boolean):UnitPreviewSelection{
  const next=new Set(selection[part]);if(checked)next.add(key);else next.delete(key);return {...selection,[part]:next};
}
export const previewStillCurrent=(previewIdentity:string,currentIdentity:string)=>previewIdentity===currentIdentity;
