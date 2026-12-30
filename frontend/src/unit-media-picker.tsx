import {useState,useRef,useEffect} from 'react';
import {familyRequest} from './family-api';
import type {UnitMedia} from './paired-draft';

type File={id:string;name:string;mime:string;size:number};
type Props={first:number;last:number;files:File[];selected:UnitMedia[];disabled:boolean;
  onChange:(items:UnitMedia[])=>void;onResolving:(loading:boolean)=>void};
export function UnitMediaPicker({first,last,files,selected,disabled,onChange,onResolving}:Props){
  const options=files.filter(file=>file.mime.startsWith('image/')||file.mime.startsWith('video/'));
  const pages=Array.from({length:last-first+1},(_,i)=>first+i).filter(n=>!selected.some(item=>item.page===n));
  const [page,setPage]=useState(0),[asset,setAsset]=useState('');
  const [label,setLabel]=useState(''),[loading,setLoading]=useState(false),[message,setMessage]=useState('');
  const [unavailable,setUnavailable]=useState<string[]>([]);
  const generation=useRef(0);
  const locked=useRef(false);
  useEffect(()=>()=>{generation.current++;},[]);
  async function add(){
    if(locked.current||disabled||selected.length>=4||!pages.includes(page)||!asset||!label.trim())return;
    const file=options.find(item=>item.id===asset);
    if(!file)return;
    const run=++generation.current;locked.current=true;setLoading(true);onResolving(true);setMessage('');
    try{
      const revision=await familyRequest<{id:string;sha256:string;mime:string}>('family/library/media/'+encodeURIComponent(asset)+'/revision');
      if(revision.id!==asset||revision.mime!==file.mime||!/^[a-f0-9]{64}$/.test(revision.sha256))throw new Error('invalid revision');
      if(generation.current!==run)return;
      setUnavailable(old=>old.filter(key=>key!==asset+':'+revision.sha256));
      onChange([...selected,{page,media_id:asset,sha256:revision.sha256,label:label.trim()}].sort((a,b)=>a.page-b.page));
      setPage(0);setAsset('');setLabel('');setMessage('已加入课堂。请预览固定素材并重新核对。');
    }catch{if(generation.current===run)setMessage('暂时无法读取素材原件，请重试。');}
    finally{if(generation.current===run){locked.current=false;setLoading(false);onResolving(false);}}
  }
  return <details><summary>加入家庭补充图片 / 视频（可选 · {selected.length}/4）</summary>
    <p>每页理解检查之后可插入一个家庭素材。它不代替原书或练习册，也不计入答题成绩。</p>
    {selected.map(item=>{
      const file=options.find(f=>f.id===item.media_id);
      const src='/api/family/library/media/'+encodeURIComponent(item.media_id)+'/content?sha256='+item.sha256;
      const identity=item.media_id+':'+item.sha256;
      const failed=unavailable.includes(identity);
      const fail=()=>setUnavailable(old=>old.includes(identity)?old:[...old,identity]);
      return <article key={item.page+':'+identity} className="sfb-result">
        <strong>PDF 第 {item.page} 页之后 · {item.label}</strong>
        <small>{file?.name??'原素材暂不可用'} · 固定版本 {item.sha256.slice(0,12)}</small>
        {failed?<p role="alert">固定素材预览失败，可能已缺失或变化。请移除后重新核对并选择。</p>:
          file?.mime.startsWith('image/')?<img src={src} loading="lazy" alt="已选补充图片" onError={fail} style={{width:'100%',maxHeight:'34vh',objectFit:'contain'}}/>:
          file?.mime.startsWith('video/')?<video src={src} controls playsInline preload="metadata" aria-label="已选补充视频" onError={fail} style={{width:'100%',maxHeight:'34vh'}}/>:null}
        <button type="button" className="secondary" disabled={disabled||loading} onClick={()=>onChange(selected.filter(a=>a.page!==item.page))}>移除第 {item.page} 页补充素材</button>
      </article>;
    })}
    {selected.length<4&&pages.length>0&&<fieldset className="sfb-form" disabled={disabled||loading}>
      <legend>添加一项</legend>
      {!options.length?<small>请先在「我的素材」上传有权使用的图片或视频，再回到这里。</small>:<>
        <label>插入位置<select value={page||''} onChange={e=>setPage(Number(e.target.value))}><option value="">选择原书 PDF 页</option>
          {pages.map(n=><option key={n} value={n}>第 {n} 页之后</option>)}</select></label>
        <label>家庭补充素材<select value={asset} onChange={e=>setAsset(e.target.value)}><option value="">选择图片或视频</option>
          {options.map(f=><option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
        <label>Momo 的英语提示<input maxLength={160} value={label} placeholder="Let's look at this picture." onChange={e=>setLabel(e.target.value)}/></label>
        <button type="button" disabled={!pages.includes(page)||!asset||!label.trim()||loading} onClick={()=>void add()}>{loading?'正在固定素材…':'加入课堂'}</button>
      </>}
    </fieldset>}
    {message&&<p role="status">{message}</p>}
  </details>;
}
