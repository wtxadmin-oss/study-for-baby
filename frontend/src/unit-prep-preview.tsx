import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import type {ReadingCheckDraft} from './reader-checks';
import type {Exercise} from './paired-draft';
import {addReadingCandidates,eligibleReadingCandidates,existingReadingChecks,readingQuestionKey,readingReceiptMatches,unitReadingGoal} from './reading-candidates';
import {addCandidates,candidateKey,eligibleCandidates,existingExercises,workbookReceiptMatches} from './workbook-candidates';
import {defaultPreviewSelection,previewStillCurrent,togglePreviewCandidate,validPreviewSelection,type AvailablePreview,type UnitPreviewReceipt,type UnitPreviewSelection} from './unit-preview-state';

type Source={sha256:string;reader_id:string;first_page:number;last_page:number};
type Props={manifestId:string;digest:string;pupil:Source;workbook:Source;unit:number;title:string;draftIdentity:string;
  objective:string;checks:ReadingCheckDraft[];exercises:Exercise[];disabled:boolean;
  onApply:(result:{objective:string;checks:ReadingCheckDraft[];exercises:Exercise[]})=>void};
type Preview={receipt:UnitPreviewReceipt;draftIdentity:string};
const reason:Record<string,string>={candidates:'候选仍需原页核对，不代表覆盖全部内容。',
  partial_candidates:'有不明确、跨行或重复的内容，其他内容需手动核对。',
  manual_review:'没有足够明确的候选，按原页手动准备。',
  scan_unreviewed:'扫描页需先校对原文。',scan_region_required:'扫描练习册需在原图圈选题目。',
  text_limit:'文字超出可核验范围。',extraction_failed:'原页文字提取失败。'};
const pageLink=(reader:string,page:number)=>'/api/family/library/readers/'+reader+'/page/'+page;
const pageTitle=(p:{page:number;printed_page:number|null})=>'PDF 第 '+p.page+' 页'+(p.printed_page!==null?' · 推算印刷页 '+p.printed_page:'');
const emptySelection:UnitPreviewSelection={reading:new Set(),workbook:new Set(),goal:false};
function availableFor(props:Props,receipt:UnitPreviewReceipt):AvailablePreview{
  return {reading:eligibleReadingCandidates(props.checks,receipt.reading).map(readingQuestionKey),
    workbook:eligibleCandidates(props.exercises,receipt.workbook).map(candidateKey),
    readingCapacity:8-existingReadingChecks(props.checks,receipt.reading.first_page).length,
    workbookCapacity:12-existingExercises(props.exercises,receipt.workbook.first_page).length,goalEmpty:!props.objective.trim()};
}
export function UnitPrepPreview(props:Props){
  const {manifestId,digest,pupil,workbook,unit,title,draftIdentity,disabled,objective,checks,exercises,onApply}=props;
  const [preview,setPreview]=useState<Preview|null>(null),[selection,setSelection]=useState<UnitPreviewSelection>(emptySelection);
  const [working,setWorking]=useState(false),[notice,setNotice]=useState('');
  const seq=useRef(0),current=useRef(draftIdentity);current.current=draftIdentity;
  useEffect(()=>()=>{seq.current++;},[]);
  async function load(){
    if(disabled||working)return;
    const run=++seq.current,identity=draftIdentity;setWorking(true);setPreview(null);setSelection(emptySelection);setNotice('');
    try{
      const receipt=await familyRequest<UnitPreviewReceipt>('family/library/unit-sources/'+manifestId+'/local-prep-preview?manifest_digest='+digest);
      if(seq.current!==run)return;
      if(!previewStillCurrent(identity,current.current)){setNotice('草稿已变化，请重新预览。没有加入候选。');return;}
      if(receipt.manifest_id!==manifestId||receipt.manifest_digest!==digest||receipt.requires_review!==true||
        !readingReceiptMatches(receipt.reading,manifestId,digest,pupil.sha256,pupil.first_page,pupil.last_page)||
        !workbookReceiptMatches(receipt.workbook,manifestId,digest,workbook.sha256,workbook.first_page,workbook.last_page))throw new Error('409');
      setPreview({receipt,draftIdentity:identity});setSelection(defaultPreviewSelection(availableFor(props,receipt)));
      setNotice('已预选可加入的候选。展开可检查和调整，不会自动保存或发布。');
    }catch{if(seq.current===run)setNotice('整单元预览未完成，现有草稿没有修改。请核验固定来源后重试。');}
    finally{if(seq.current===run)setWorking(false);}
  }
  const receipt=preview?.receipt;
  const stale=!!preview&&!previewStillCurrent(preview.draftIdentity,draftIdentity);
  const available=receipt?availableFor(props,receipt):null;
  const locked=disabled||working||stale;
  const canApply=!!available&&validPreviewSelection(selection,available)&&!locked;
  function apply(){
    if(!receipt||!available||!canApply||!previewStillCurrent(preview!.draftIdentity,current.current))return;
    const nextChecks=addReadingCandidates(checks,receipt.reading,selection.reading);
    const nextExercises=addCandidates(exercises,receipt.workbook,selection.workbook);
    if(selection.reading.size&&nextChecks===checks||selection.workbook.size&&nextExercises===exercises){
      setNotice('当前草稿与预览不一致，请重新预览。没有加入候选。');return;
    }
    const nextObjective=selection.goal&&!objective.trim()?unitReadingGoal(unit,title):objective;
    const added=selection.reading.size+' 道理解题、'+selection.workbook.size+' 道原题'+(selection.goal?'及通用目标':'');
    onApply({objective:nextObjective,checks:nextChecks,exercises:nextExercises});
    setNotice('已加入 '+added+'。保留旧编辑与原音绑定。请依次核对理解题和原练习册，再保存、准备课堂。');
    setPreview(null);setSelection(emptySelection);
  }
  return <section className="sfb-result" aria-label="本地整单元备课预览">
    <h4>一次预览整单元</h4>
    <p>从已核验的学生用书与配套练习册本地找题，提议通用带读目标。不会调用模型、生成出版社答案、绑定原音或发布课程。</p>
    <button type="button" className={receipt?"secondary":undefined} disabled={disabled||working} onClick={()=>void load()}>{working?'正在检查两份原书…':'预览整单元本地备课'}</button>
    {notice&&<p role="status">{notice}</p>}
    {receipt&&available&&<>
      {stale&&<p role="alert">当前草稿已变化，重新预览后才可加入。现有内容保留。</p>}
      <p>可选 {available.reading.length} 道补充理解题、{available.workbook.length} 道原练习册题；当前草稿最多还可加入 {available.readingCapacity} 道理解题、{available.workbookCapacity} 道原题。保留已有草稿。</p>
      <p>需进一步手动核对：学生用书 {receipt.reading.pages.filter(p=>p.status!=='candidates').length} 页、练习册 {receipt.workbook.pages.filter(p=>p.status!=='candidates').length} 页。候选不等于完整覆盖，所有题目仍需核对。</p>
      {available.goalEmpty?<label className="sfb-check"><input type="checkbox" checked={selection.goal} disabled={locked}
        onChange={e=>setSelection(old=>({...old,goal:e.target.checked}))}/>加入通用带读目标（非出版社目标）：{unitReadingGoal(unit,title)}</label>:<small>学习目标已填写，不会替换。</small>}
      <details><summary>补充理解题 · 已选 {selection.reading.size} / 可选 {available.reading.length}</summary>
        {receipt.reading.pages.map(p=><section key={p.page} className="sfb-result"><strong style={{display:"block"}}>{pageTitle(p)} · {p.candidates.length} 条</strong>
          <small style={{display:'block'}}>{reason[p.status]}{p.origin==='guardian_reviewed_scan'?' 基于家长核对的扫描文字，仍需核对原图。':''}</small>
          <a href={pageLink(pupil.reader_id,p.page)} target="_blank" rel="noreferrer">查看学生用书原页</a>
          {p.candidates.map(c=>{const key=readingQuestionKey(c),eligible=available.reading.includes(key);return <label key={key} className="sfb-check">
            <input type="checkbox" disabled={locked||!eligible||!selection.reading.has(key)&&selection.reading.size>=available.readingCapacity}
              checked={eligible&&selection.reading.has(key)} onChange={e=>setSelection(old=>togglePreviewCandidate(old,'reading',key,e.target.checked))}/>
            <span><strong lang="en">{c.question}</strong><small style={{display:'block'}}>原页依据：{c.evidence}</small>
              <small style={{display:'block'}}>建议答案：{c.correct} · 其他选项：{c.alternate}{!eligible?' · 已有同题或草稿需排序':''}</small></span>
          </label>;})}</section>)}</details>
      <details><summary>原练习册 · 已选 {selection.workbook.size} / 可选 {available.workbook.length}</summary>
        {receipt.workbook.pages.map(p=><section key={p.page} className="sfb-result"><strong style={{display:"block"}}>{pageTitle(p)} · {p.candidates.length} 条</strong>
          <small style={{display:'block'}}>{reason[p.status]}</small><a href={pageLink(workbook.reader_id,p.page)} target="_blank" rel="noreferrer">查看练习册原页</a>
          {p.candidates.map(c=>{const key=candidateKey({...c,page:p.page}),eligible=available.workbook.includes(key);return <label key={key} className="sfb-check">
            <input type="checkbox" disabled={locked||!eligible||!selection.workbook.has(key)&&selection.workbook.size>=available.workbookCapacity}
              checked={eligible&&selection.workbook.has(key)} onChange={e=>setSelection(old=>togglePreviewCandidate(old,'workbook',key,e.target.checked))}/>
            <span><strong lang="en">{c.label}</strong>{c.audio_may_be_required&&<small style={{display:'block'}}>可能需要原音{c.track_locator_suggestion?' · 疑似印刷音轨 '+c.track_locator_suggestion:''}，需手动核对和选择，不会自动绑定。</small>}{!eligible&&<small> · 已在草稿中或本页需排序</small>}</span>
          </label>;})}</section>)}</details>
      <button type="button" disabled={!canApply} onClick={apply}>加入整单元已选草稿（{selection.reading.size} 理解题 · {selection.workbook.size} 原题{selection.goal?' · 目标':''}）</button>
    </>}
  </section>;
}
