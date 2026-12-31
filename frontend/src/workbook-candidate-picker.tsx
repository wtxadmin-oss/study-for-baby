import {useState} from 'react';
import {familyRequest} from './family-api';
import type {Exercise} from './paired-draft';
import {type WorkbookCandidateReceipt,addCandidates,candidateKey,eligibleCandidates,existingExercises,flattenCandidates} from './workbook-candidates';

const reasons={manual_review:'未发现可可靠定位的独立编号指令，请看原页。',scan_region_required:'已校对扫描文字；仍需在原图圈选题目，不推断布局。',
  scan_unreviewed:'扫描页须先校对原文并圈选题目。',text_limit:'原页文字超过可核验范围。',extraction_failed:'文字提取失败，请查看原页。',
  partial_candidates:'存在跨行、不明确的编号/音轨或超出上限的指令，请手动核对原页。',candidates:'仍需对照原页核对，未证明覆盖全部练习。'} as const;

export function WorkbookCandidatePicker({manifestId,digest,sha,readerId,first,last,exercises,disabled,onChange}:{
  manifestId:string;digest:string;sha:string;readerId:string;first:number;last:number;exercises:Exercise[];disabled:boolean;onChange:(exercises:Exercise[])=>void}){
  const [result,setResult]=useState<WorkbookCandidateReceipt|null>(null),[selected,setSelected]=useState<Set<string>>(new Set());
  const [loading,setLoading]=useState(false),[notice,setNotice]=useState('');
  async function load(){
    if(loading)return;setLoading(true);setNotice('');setResult(null);setSelected(new Set());
    try{
      const value=await familyRequest<WorkbookCandidateReceipt>('family/library/unit-sources/'+manifestId+'/workbook-candidates?manifest_digest='+digest);
      if(value.manifest_id!==manifestId||value.manifest_digest!==digest||value.source_sha256!==sha||
        value.first_page!==first||value.last_page!==last||value.requires_review!==true||
        !Array.isArray(value.pages)||value.pages.length!==last-first+1||value.pages.some((p,i)=>p.page!==first+i||!Array.isArray(p.candidates)))throw new Error('409');
      setResult(value);
      setNotice('已检查固定练习册范围。请选择需要加入的原题候选。');
    }catch{setNotice('未能读取固定原题候选，当前草稿未修改。');}
    finally{setLoading(false);}
  }
  const eligible=result?eligibleCandidates(exercises,result):[],capacity=12-existingExercises(exercises,first).length;
  const allowed=eligible.filter(c=>selected.has(candidateKey(c))),keys=new Set(eligible.map(candidateKey));
  function add(){
    if(!result||!allowed.length||allowed.length>capacity)return;
    const next=addCandidates(exercises,result,new Set(allowed.map(candidateKey)));if(next===exercises)return;
    onChange(next);setSelected(new Set());setNotice('已加入 '+allowed.length+' 道原题候选。提示为通用补充语，未生成原版答案；请逐题核对原页、印刷页码及音频。');
  }
  return <section className="sfb-result" aria-label="整单元原题候选">
    <h4>从固定练习册提取原题</h4>
    <p>本地检查所选全部 PDF 页，只提取明确编号的英语指令，不联网、不生成答案。扫描页或复杂版式仍需手动核对。</p>
    <button type="button" className="secondary" disabled={disabled||loading} onClick={()=>void load()}>{loading?'正在检查原页…':'查找整单元原题'}</button>
    {notice&&<p role="status">{notice}</p>}
    {result&&<>
      <p>共 {result.pages.length} 页 · {flattenCandidates(result.pages).length} 条候选 · 最多还可加入 {capacity} 道。未证明原题覆盖完整。</p>
      <div className="actions">
        <button type="button" className="secondary" disabled={disabled||!capacity||!eligible.length} onClick={()=>setSelected(new Set(eligible.slice(0,capacity).map(candidateKey)))}>选择可加入的前 {Math.min(capacity,eligible.length)} 道</button>
        <button type="button" disabled={disabled||!allowed.length||allowed.length>capacity} onClick={add}>加入已选原题（{allowed.length}）</button>
      </div>
      {result.pages.map(p=><details key={p.page} open={p.candidates.length>0||undefined}>
        <summary>PDF 第 {p.page} 页{p.printed_page!==null?' · 推算印刷页 '+p.printed_page:''} · {p.candidates.length} 条</summary>
        <small>{reasons[p.status]}</small>
        <a href={'/api/family/library/readers/'+readerId+'/page/'+p.page} target="_blank" rel="noreferrer">查看原页</a>
        {p.candidates.map(c=>{const key=candidateKey({...c,page:p.page}),canAdd=keys.has(key);return <label className="sfb-check" key={key}>
          <input type="checkbox" disabled={disabled||!canAdd||(!selected.has(key)&&allowed.length>=capacity)} checked={canAdd&&selected.has(key)}
            onChange={e=>setSelected(old=>{const next=new Set(old);if(e.target.checked)next.add(key);else next.delete(key);return next;})}/>
          <span lang="en">{c.label}{c.audio_may_be_required&&<small> · 可能需要原音{c.track_locator_suggestion?' · 疑似印刷音轨 '+c.track_locator_suggestion+'，待核对':'，待核对'}</small>}{!canAdd&&<small> · 已在草稿中或本页需手动排序</small>}</span>
        </label>;})}
      </details>)}
    </>}
  </section>;
}
