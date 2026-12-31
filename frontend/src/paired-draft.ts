import type {ReaderVocabulary,WorkbookRegion,VisionTarget} from './api';
import type {ReadingCheck,ReadingCheckDraft} from './reader-checks';

export type AudioRequirement={track_label:string;media_id:string|null};
export type Exercise={key:string;page:number;printed_page:number|null;label:string;hint:string;confirm_reviewed:boolean;scan_region?:WorkbookRegion;audio?:AudioRequirement};
export const newExercise=(page:number):Exercise=>({key:crypto.randomUUID(),page,printed_page:null,label:'',hint:'',confirm_reviewed:false});

type SavedExercise={page:number;printed_page:number|null;label:string;hint:string;scan_region:WorkbookRegion|null;audio:AudioRequirement|null};
export type UnitScene={at_ms:number;frame_sha:string;description:string};
export type UnitCaptionCue={index:number;start_ms:number;end_ms:number;text:string};
export function isUnitCaptionCue(value:unknown):value is UnitCaptionCue{
  return typeof value==='object'&&value!==null&&'index' in value&&'start_ms' in value&&'end_ms' in value&&'text' in value&&
    typeof value.index==='number'&&Number.isInteger(value.index)&&value.index>=0&&value.index<200&&
    typeof value.start_ms==='number'&&Number.isInteger(value.start_ms)&&
    typeof value.end_ms==='number'&&Number.isInteger(value.end_ms)&&value.start_ms>=0&&value.end_ms<=3600000&&value.end_ms>value.start_ms&&
    typeof value.text==='string'&&!!value.text.trim()&&value.text.length<=600&&!/[<>\u0000-\u001f]|:\/\//.test(value.text);
}
export type UnitCaptionSelection={track:number;track_sha:string;cues:UnitCaptionCue[]};
export type UnitVoiceRef={id:string;digest:string};
export type UnitVoiceRevision=UnitVoiceRef&{source_sha256:string;start_ms:number;end_ms:number;track:number;cues:UnitCaptionCue[]};
export type UnitMedia={page:number;media_id:string;sha256:string;label:string;scenes?:UnitScene[];captions?:UnitCaptionSelection;transcript?:UnitVoiceRef};
export type VocabularyNote=ReaderVocabulary&{page:number};
export type UnitObject={page:number;target:VisionTarget};
export const unitObjectWords:Record<VisionTarget,string>={ball:'ball',book:'book',cup:'cup',bottle:'bottle','teddy-bear':'teddy bear'};
export type PairedDraft={objective:string;checks:ReadingCheck[];exercises:SavedExercise[];pupil_exercises?:(Omit<SavedExercise,"audio">&{audio?:AudioRequirement|null})[];pupil_audio:(AudioRequirement&{page:number})[];unit_media?:UnitMedia[];reader_vocabulary?:VocabularyNote[];unit_objects?:UnitObject[]};
export type DraftReceipt={manifest_id:string;manifest_digest:string;revision:number;draft:PairedDraft|null;updated_at:string|null};

/** Save unfinished form content only. Keys, review approvals and per-request
 * model consent are session-local and never part of the durable draft. */
export function pairedDraftPayload(objective:string,checks:ReadingCheckDraft[],exercises:Exercise[],pupilAudio:Record<number,AudioRequirement>,unitMedia:UnitMedia[]=[],vocabulary:VocabularyNote[]=[],unitObjects:UnitObject[]=[],pupilExercises:Exercise[]=[]):PairedDraft{
  return {objective,checks:checks.map(({page,question,correct,alternate,evidence})=>({page,question,correct,alternate,evidence})),
    exercises:exercises.map(({page,printed_page,label,hint,scan_region,audio})=>({page,printed_page,label,hint,
      scan_region:scan_region?{left:scan_region.left,top:scan_region.top,right:scan_region.right,bottom:scan_region.bottom}:null,
      audio:audio?{track_label:audio.track_label,media_id:audio.media_id}:null})),
    ...(pupilExercises.length?{pupil_exercises:pupilExercises.map(({page,printed_page,label,hint,scan_region,audio})=>({page,printed_page,label,hint,scan_region:scan_region??null,...(audio?{audio:{...audio}}:{})}))}:{}),
    pupil_audio:Object.entries(pupilAudio).map(([page,a])=>({page:Number(page),track_label:a.track_label,media_id:a.media_id}))
      .sort((a,b)=>a.page-b.page),...(unitMedia.length?{unit_media:[...unitMedia].sort((a,b)=>a.page-b.page)}:{}),
    ...(vocabulary.length?{reader_vocabulary:vocabulary.map(({page,phrase,explanation})=>({page,phrase,explanation})).sort((a,b)=>a.page-b.page)}:{}),
    ...(unitObjects.length?{unit_objects:unitObjects.map(({page,target})=>({page,target})).sort((a,b)=>a.page-b.page)}:{})};
}

export function restorePairedDraft(draft:PairedDraft){
  return {objective:draft.objective,checks:draft.checks.map(({page,question,correct,alternate,evidence})=>({key:crypto.randomUUID(),page,question,correct,alternate,evidence})),
    exercises:draft.exercises.map(({page,printed_page,label,hint,scan_region,audio})=>({key:crypto.randomUUID(),page,printed_page,label,hint,
      confirm_reviewed:false,...(scan_region?{scan_region:{...scan_region}}:{}),...(audio?{audio:{...audio}}:{})})),
    pupilExercises:(draft.pupil_exercises??[]).map(({page,printed_page,label,hint,scan_region,audio})=>({key:crypto.randomUUID(),page,printed_page,label,hint,confirm_reviewed:false,...(scan_region?{scan_region:{...scan_region}}:{}),...(audio?{audio:{...audio}}:{})})),
    unitMedia:draft.unit_media??[],vocabulary:draft.reader_vocabulary??[],unitObjects:draft.unit_objects??[],
    pupilAudio:Object.fromEntries(draft.pupil_audio.map(({page,track_label,media_id})=>[page,{track_label,media_id}])) as Record<number,AudioRequirement>};
}
