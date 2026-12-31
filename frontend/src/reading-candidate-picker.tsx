import {useState} from 'react';
import {familyRequest} from './family-api';
import type {ReadingCheckDraft} from './reader-checks';
import {type ReadingCandidateReceipt,addReadingCandidates,eligibleReadingCandidates,existingReadingChecks,readingCandidates,readingQuestionKey} from './reading-candidates';

const reasons={candidates:'仅为明确原文事实的 Momo 补充理解题，不代表覆盖整页。',
  partial_candidates:'存在重复、冲突或超出上限的内容，仍需手动核对。',manual_review:'未发现足够明确的支持事实，请按原页手动备课。',
  scan_unreviewed:'扫描页须先复核文字，不能从未核对的 OCR 生成题目。',text_limit:'原文本超出可核验范围。',extraction_failed:'无法提取本页文字。'} as const;

export function ReadingCandidatePicker({manifestId,digest,sha,readerId,first,last,checks,disabled,goalEmpty,onChange}:{
  manifestId:string;digest:string;sha:string;readerId:string;first:number;last:number;checks:ReadingCheckDraft[];disabled:boolean;
  goalEmpty:boolean;onChange:(items:ReadingCheckDraft[])=>void}){
  const [result,setResult]=useState<ReadingCandidateReceipt|null>(null),[selected,setSelected]=useState<Set<string>>(new Set());
  const [loading,setLoading]=useState(false),[notice,setNotice]=useState('');
  async function load(){
    if(loading)return;
    setLoading(true);setResult(null);setSelected(new Set());setNotice('');
    try{
      const value=await familyRequest<ReadingCandidateReceipt>('family/library/unit-sources/'+manifestId+'/understanding-candidates?manifest_digest='+digest);
      if(value.manifest_id!==manifestId||value.manifest_digest!==digest||value.source_sha256!==sha||value.first_page!==first||
        value.last_page!==last||value.requires_review!==true||!Array.isArray(value.pages)||value.pages.length!==last-first+1||
        value.pages.some((p,i)=>p.page!==first+i||!Array.isArray(p.candidates)||p.candidates.some(c=>c.page!==p.page)))throw new Error('409');
      setResult(value);setNotice('已检查固定学生用书范围。选项和答案均须对照原页核对。');
    }catch{setNotice('未能读取固定原书候选，现有草稿没有修改。');}
    finally{setLoading(false);}
  }
  const eligible=result?eligibleReadingCandidates(checks,result):[],capacity=8-existingReadingChecks(checks,first).length;
  const allowed=eligible.filter(c=>selected.has(readingQuestionKey(c))),keys=new Set(eligible.map(readingQuestionKey));
  function add(){
    if(!result||!allowed.length||allowed.length>capacity)return;
    const next=addReadingCandidates(checks,result,new Set(allowed.map(readingQuestionKey)));
    if(next===checks)return;
    onChange(next);setSelected(new Set());
    setNotice('已加入 '+allowed.length+' 道 Momo 补充理解题'+(goalEmpty?'，并填写通用带读目标草稿':'')+'。没有替换现有内容，请核对原页证据和两个选项。');
  }
  return <section className="sfb-result" aria-label="本地原页理解题候选">
    <h4>从原书事实准备理解题</h4>
    <p>本地提取完整、明确的颜色或位置句子，生成 Momo 补充选择题（不是出版社原题或答案）。不联网，不发送资料；不确定的内容保留手动核对。</p>
    <button type="button" className="secondary" disabled={disabled||loading} onClick={()=>void load()}>{loading?'正在检查原页…':'查找本地理解题'}</button>
    {notice&&<p role="status">{notice}</p>}
    {result&&<>
      <p>共 {result.pages.length} 页 · {readingCandidates(result).length} 条候选 · 最多还可加入 {capacity} 道。{goalEmpty?'若目标为空，同时填入通用带读目标草稿。':''}</p>
      <div className="actions">
        <button type="button" className="secondary" disabled={disabled||!capacity||!eligible.length} onClick={()=>setSelected(new Set(eligible.slice(0,capacity).map(readingQuestionKey)))}>选择可加入的前 {Math.min(capacity,eligible.length)} 道理解题</button>
        <button type="button" disabled={disabled||!allowed.length||allowed.length>capacity} onClick={add}>加入已选理解题（{allowed.length}）</button>
      </div>
      {result.pages.map(p=><details key={p.page} open={p.candidates.length>0||undefined}>
        <summary>PDF 第 {p.page} 页{p.printed_page!==null?' · 推算印刷页 '+p.printed_page:''} · {p.candidates.length} 条理解题</summary>
        <small>{reasons[p.status]}{p.origin==='guardian_reviewed_scan'?' 基于家长校对的扫描文字，仍需核对原图。':''}</small>
        <a href={'/api/family/library/readers/'+readerId+'/page/'+p.page} target="_blank" rel="noreferrer">查看学生用书原页</a>
        {p.candidates.map(c=>{const key=readingQuestionKey(c),canAdd=keys.has(key);return <label key={key} className="sfb-check">
          <input type="checkbox" disabled={disabled||!canAdd||(!selected.has(key)&&allowed.length>=capacity)} checked={canAdd&&selected.has(key)}
            onChange={e=>setSelected(old=>{const next=new Set(old);if(e.target.checked)next.add(key);else next.delete(key);return next;})}/>
          <span><strong lang="en">{c.question}</strong><small style={{display:'block'}}>原页依据：<span lang="en">{c.evidence}</span></small><small style={{display:'block'}}>建议答案：{c.correct} · 其他选项：{c.alternate}{!canAdd?' · 已有同题或草稿需先排序':''}</small></span>
        </label>;})}
      </details>)}
    </>}
  </section>;
}
