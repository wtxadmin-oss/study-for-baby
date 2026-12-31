import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {unitObjectWords,type UnitObject} from './paired-draft';
import type {VisionTarget} from './api';

type Props={readerId:string;first:number;last:number;selected:UnitObject[];disabled:boolean;onChange:(items:UnitObject[])=>void};
const targets=Object.keys(unitObjectWords).filter((target):target is VisionTarget=>Object.hasOwn(unitObjectWords,target));

function matchingWords(text:string){
  const normalized=text.replace(/\s+/g,' ').toLowerCase();
  return targets.filter(target=>new RegExp('(?<![a-z0-9_])'+unitObjectWords[target]+'(?![a-z0-9_])','i').test(normalized));
}

export function UnitObjectPicker({readerId,first,last,selected,disabled,onChange}:Props){
  const available=Array.from({length:last-first+1},(_,i)=>first+i).filter(page=>!selected.some(o=>o.page===page));
  const [page,setPage]=useState(0),[loaded,setLoaded]=useState<{page:number;text:string;targets:VisionTarget[]}|null>(null);
  const [target,setTarget]=useState<VisionTarget|null>(null),[waiting,setWaiting]=useState(false),[status,setStatus]=useState('');
  const generation=useRef(0);
  useEffect(()=>()=>{generation.current++;},[]);
  const reset=()=>{generation.current++;setLoaded(null);setTarget(null);setWaiting(false);setStatus('');};
  async function scan(){
    if(waiting||disabled||!available.includes(page))return;
    const id=++generation.current;
    setWaiting(true);setLoaded(null);setTarget(null);setStatus('');
    try{
      const result=await familyRequest<{text:string;origin:string}>('family/library/readers/'+encodeURIComponent(readerId)+'/text/'+page);
      if(generation.current!==id)return;
      if(typeof result.text!=='string')throw new Error('invalid page');
      const found=matchingWords(result.text);
      setLoaded({page,text:result.text,targets:found});
      setStatus(found.length?'请选择原页中的实物词。':'此页没有当前本地模型支持的实物词；保留正常原书共读。');
    }catch{if(generation.current===id)setStatus('原页暂时不可用，请重新读取。');}
    finally{if(generation.current===id)setWaiting(false);}
  }
  return <details><summary>原书实物找一找（可选 · {selected.length}/2）</summary>
    <p>在原页和理解检查之后，让 Momo 邀请孩子找一个原页出现的物品。只在设备上识别，不上传画面；不是原书题目，不计分，可随时跳过。</p>
    {selected.map(item=><article key={item.page} className="sfb-result">
      <strong>PDF 第 {item.page} 页 · <span lang="en">{unitObjectWords[item.target]}</span></strong>
      <p lang="en">Show me the {unitObjectWords[item.target]}.</p>
      <button type="button" className="secondary" disabled={disabled||waiting} onClick={()=>onChange(selected.filter(o=>o.page!==item.page))}>移除第 {item.page} 页实物活动</button>
    </article>)}
    {selected.length<2&&available.length>0&&<fieldset className="sfb-form" disabled={disabled}>
      <legend>添加原页实物活动</legend>
      <label>实物活动 PDF 页码<select value={page||''} onChange={e=>{reset();setPage(Number(e.target.value));}}>
        <option value="">选择原书 PDF 页</option>{available.map(n=><option key={n} value={n}>第 {n} 页</option>)}</select></label>
      <button type="button" className="secondary" disabled={waiting||!available.includes(page)} onClick={()=>void scan()}>查找本页支持的实物词</button>
      {loaded?.page===page&&<><details><summary>核对原页文字</summary><p lang="en">{loaded.text||'原页文字尚未核对'}</p></details>
        {!!loaded.targets.length&&<><label>原页实物词<select value={target??''} onChange={e=>setTarget(loaded.targets.find(t=>t===e.target.value)??null)}>
          <option value="">选择原书词汇</option>{loaded.targets.map(t=><option key={t} value={t}>{unitObjectWords[t]}</option>)}</select></label>
          <button type="button" disabled={!target||!available.includes(page)} onClick={()=>{
            if(!target||!loaded.targets.includes(target))return;
            onChange([...selected,{page,target}].sort((a,b)=>a.page-b.page));reset();setPage(0);setStatus('已加入原书实物活动。');
          }}>加入实物互动</button></>}
      </>}
    </fieldset>}
    {waiting&&<p role="status">正在核对原书文字…</p>}{status&&<p role="status">{status}</p>}
  </details>;
}
