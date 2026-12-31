import {companionSteps,voiceRefs} from './unit-voice-series.ts';
import {isUnitObjectTarget} from './vision-targets.ts';
import type {PairedDraft,Exercise,UnitCaptionSelection} from './paired-draft';

export const prepSteps = ['goal','reading','workbook','review'] as const;
export type PrepStep = typeof prepSteps[number];
type Range = {first_page:number;last_page:number};
export type PrepIssues = Record<Exclude<PrepStep,'review'>,string[]>;
export const prepLabels:Record<PrepStep,string>={goal:'学习目标',reading:'原书共读',workbook:'原练习册',review:'核对并准备'};

const text=(s:string,max=160)=>s.trim().length>0&&s.trim().length<=max;
const inRange=(page:number,range:Range)=>Number.isInteger(page)&&page>=range.first_page&&page<=range.last_page;
const normalized=(s:string)=>s.trim().replace(/\s+/g,' ').toLowerCase();
const ordered=(items:{page:number}[])=>items.every((item,i)=>i===0||items[i-1].page<=item.page);

/** Local completeness only. Exact original text, authorization, audio locator,
 * media bytes and source order are still independently verified by the server. */
export function prepIssues(packet:PairedDraft,exercises:Exercise[],pupil:Range,workbook:Range,pupilExercises:Exercise[]=[]):PrepIssues{
  const issues:PrepIssues={goal:[],reading:[],workbook:[]};
  if(!text(packet.objective))issues.goal.push('填写本单元学习目标。');
  const checks=packet.checks;
  if(checks.length<1||checks.length>8||!ordered(checks)||checks.some(c=>!inRange(c.page,pupil)))
    issues.reading.push('理解题必须在固定学生用书范围内，按原页顺序排列。');
  if(checks.some(c=>![c.question,c.correct,c.alternate,c.evidence].every(s=>text(s))||normalized(c.correct)===normalized(c.alternate)))
    issues.reading.push('补齐问题、两个不同选项及原页证据。');
  if(new Set(checks.map(c=>normalized(c.question))).size!==checks.length)
    issues.reading.push('理解题问题不能重复。');
  if(packet.pupil_audio.some(a=>!inRange(a.page,pupil)||!text(a.track_label,80)))
    issues.reading.push('填写已选择的学生用书印刷音轨标识。');
  if(pupilExercises.length>12||!ordered(pupilExercises)||pupilExercises.some(e=>!inRange(e.page,pupil)||
    !text(e.label)||e.label.trim().split(/\s+/).length<2||!text(e.hint)||!e.confirm_reviewed||/\b(?:listen|chant|sing|recording|audio|track)\b/i.test(e.label)&&!e.audio||
    !!e.audio&&(!text(e.audio.track_label,80)||!validPupilLocator(e.label,e.audio.track_label))||
    e.printed_page!==null&&(!Number.isInteger(e.printed_page)||e.printed_page<1||e.printed_page>9999))||
    new Set(pupilExercises.map(e=>e.page+':'+normalized(e.label))).size!==pupilExercises.length)
    issues.reading.push('逐道核对学生用书原题、原页顺序及提示；听音题需在原题短语中包含对应印刷音轨标识。');
  const vocabulary=packet.reader_vocabulary??[];
  if(vocabulary.length>20||!ordered(vocabulary)||new Set(vocabulary.map(n=>n.page+':'+normalized(n.phrase))).size!==vocabulary.length||
    vocabulary.some(n=>!inRange(n.page,pupil)||!text(n.phrase,64)||!text(n.explanation)||!/^[A-Za-z]+(?:[ '\-][A-Za-z]+)*$/.test(normalized(n.phrase))||
      /[<>\u0000-\u001f]|:\/\//.test(n.explanation)||vocabulary.filter(other=>other.page===n.page).length>4))
    issues.reading.push('核对学生用书词汇页码和短语，每页最多 4 条，解释须为简短纯文本。');
  const objects=packet.unit_objects??[];
  if(objects.length>2||!ordered(objects)||new Set(objects.map(o=>o.page)).size!==objects.length||objects.some(o=>!inRange(o.page,pupil)||!isUnitObjectTarget(o.target)))
    issues.reading.push('实物互动须选择原页支持词汇，每页一个，最多两项。');
  const media=packet.unit_media??[];
  if(companionSteps(media)>4||!ordered(media)||new Set(media.map(m=>m.page)).size!==media.length||
    media.some(m=>!inRange(m.page,pupil)||!text(m.label)||!/^[a-f0-9]{64}$/.test(m.sha256)||
      (m.scenes??[]).length>3||(m.scenes??[]).some((s,i,all)=>!Number.isInteger(s.at_ms)||s.at_ms<0||s.at_ms>=3600000||
        !text(s.description)||/[<>\u0000-\u001f]|:\/\//.test(s.description)||!/^[a-f0-9]{64}$/.test(s.frame_sha)||i>0&&all[i-1].at_ms>=s.at_ms)||
      new Set((m.scenes??[]).map(s=>s.frame_sha)).size!==(m.scenes??[]).length||
      !!m.captions&&(!validCaptions(m.captions)||!!m.scenes?.length||voiceRefs(m).length>0)||
      !!m.transcripts&&(!!m.transcript||m.transcripts.length<2||m.transcripts.length>3)||
      voiceRefs(m).length>0&&(!!m.scenes?.length||voiceRefs(m).some(r=>!/^[a-f0-9-]{36}$/.test(r.id)||!/^[a-f0-9]{64}$/.test(r.digest))||
        new Set(voiceRefs(m).map(r=>r.id)).size!==voiceRefs(m).length||new Set(voiceRefs(m).map(r=>r.digest)).size!==voiceRefs(m).length)))
    issues.reading.push('重新核对补充素材的位置、提示和固定版本。');
  if(exercises.length<1||exercises.length>12||!ordered(exercises)||exercises.some(e=>!inRange(e.page,workbook)||
    e.printed_page!==null&&(!Number.isInteger(e.printed_page)||e.printed_page<1||e.printed_page>9999)))
    issues.workbook.push('原练习册活动必须在固定页码范围内，按原页顺序排列。');
  if(exercises.some(e=>!text(e.label)||e.label.trim().split(/\s+/).length<2||!text(e.hint)))
    issues.workbook.push('填写每道原题编号与短语、Momo 英语提示。');
  if(exercises.some(e=>e.audio&&!text(e.audio.track_label,80)))
    issues.workbook.push('填写已选择的练习册印刷音轨标识。');
  if(new Set(exercises.map(e=>e.page+':'+normalized(e.label))).size!==exercises.length)
    issues.workbook.push('同一原页的原题短语不能重复。');
  if(exercises.some(e=>!e.confirm_reviewed))
    issues.workbook.push('逐道核对原题和提示，完成本次勾选。');
  return issues;
}
function validPupilLocator(label:string,track:string){
  const locator=normalized(track);
  return /^(?:[0-9]{1,2}\.[0-9]{1,3}|(?:track|audio|cd(?: [0-9]+)?) [0-9]{1,3}(?:\.[0-9]{1,3})?)$/i.test(locator)&&
    new RegExp('(^|[^a-z0-9_.])'+locator.replace(/\./g,'\\.')+'(?![a-z0-9_]|\\.[0-9])','i').test(normalized(label));
}
function validCaptions(selection:UnitCaptionSelection){
  return Number.isInteger(selection.track)&&selection.track>=0&&selection.track<=7&&/^[a-f0-9]{64}$/.test(selection.track_sha)&&
    selection.cues.length>=1&&selection.cues.length<=3&&selection.cues.every((c,i,all)=>
      Number.isInteger(c.index)&&c.index>=0&&c.index<200&&Number.isInteger(c.start_ms)&&Number.isInteger(c.end_ms)&&
      c.start_ms>=0&&c.end_ms<=3600000&&c.end_ms>c.start_ms&&text(c.text,600)&&!/[<>\u0000-\u001f]|:\/\//.test(c.text)&&
      (i===0||all[i-1].index<c.index&&all[i-1].start_ms<=c.start_ms));
}
export function prepComplete(issues:PrepIssues){return Object.values(issues).every(items=>items.length===0);}
