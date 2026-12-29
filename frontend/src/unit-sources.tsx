import {useEffect,useState} from 'react';
import {familyRequest} from './family-api';

type Reader={id:string;title:string;page_count:number;sha256:string};
type Component={reader_id:string;series:string;edition:string;level:string;isbn:string;first_page:number;last_page:number;
  printed_first_page:number|null;coverage:'partial'|'guardian_reviewed_full';confirm_reviewed:boolean};
type SavedComponent=Component&{title:string;sha256:string};
type Manifest={id:string;digest:string;manifest:{unit_number:number;unit_title:string;pupil_book:SavedComponent;
  activity_book:SavedComponent|null;coverage:string};availability?:Record<'pupil_book'|'activity_book','available'|'unavailable'|'not_provided'>;paired_available?:boolean};
const root='family/library/unit-sources';
const initial=(isbn:string):Component=>({reader_id:'',series:'Power Up',edition:'second',level:'1',isbn,
  first_page:1,last_page:1,printed_first_page:null,coverage:'partial',confirm_reviewed:false});

function SourceFields({label,value,readers,onChange,busy}:{label:string;value:Component;readers:Reader[];onChange:(v:Component)=>void;busy:boolean}){
  const reader=readers.find(r=>r.id===value.reader_id);
  const change=(partial:Partial<Component>)=>onChange({...value,...partial,confirm_reviewed:false});
  return <fieldset className="sfb-form" disabled={busy}>
    <legend>{label}</legend>
    <label>{label} PDF<select value={value.reader_id} required onChange={e=>{
      const r=readers.find(x=>x.id===e.target.value);change({reader_id:e.target.value,first_page:1,last_page:r?.page_count||1});
    }}><option value="">选择已上传文件</option>{readers.map(r=><option key={r.id} value={r.id}>{r.title} · {r.page_count} 页</option>)}</select></label>
    <label>系列<input required maxLength={100} value={value.series} onChange={e=>change({series:e.target.value})}/></label>
    <label>版次<input required maxLength={100} value={value.edition} onChange={e=>change({edition:e.target.value})}/></label>
    <label>级别<input required maxLength={100} value={value.level} onChange={e=>change({level:e.target.value})}/></label>
    <label>ISBN-13（如有）<input inputMode="numeric" pattern="[0-9]{13}" maxLength={13} value={value.isbn} onChange={e=>change({isbn:e.target.value})}/></label>
    <label>单元首页（PDF 实际页）<input type="number" min={1} max={reader?.page_count||1} required value={value.first_page}
      onChange={e=>change({first_page:Number(e.target.value)})}/></label>
    <label>所选末页（PDF 实际页）<input type="number" min={value.first_page} max={reader?.page_count||1} required value={value.last_page}
      onChange={e=>change({last_page:Number(e.target.value)})}/></label>
    <label>首页印刷页码（如有）<input type="number" min={1} max={9999} value={value.printed_first_page??''}
      onChange={e=>change({printed_first_page:e.target.value?Number(e.target.value):null})}/></label>
    {reader&&<details><summary>查看所选单元首页</summary>
      <img loading="lazy" src={'/api/family/library/readers/'+reader.id+'/page/'+value.first_page} alt={label+'单元首页'} style={{maxWidth:'100%',maxHeight:'48vh',objectFit:'contain'}}/>
    </details>}
    <label>覆盖范围<select value={value.coverage} onChange={e=>change({coverage:e.target.value as Component['coverage']})}>
      <option value="partial">部分样章 / 尚未核实完整</option><option value="guardian_reviewed_full">家长已核对为完整单元</option>
    </select></label>
    <label className="sfb-check"><input required type="checkbox" checked={value.confirm_reviewed} onChange={e=>onChange({...value,confirm_reviewed:e.target.checked})}/>
      我核对了此文件的角色、版次、级别、实际单元首页（不是目录）与页码范围。</label>
  </fieldset>;
}

export function UnitSources({readers}:{readers:Reader[]}){
  const [number,setNumber]=useState(1),[title,setTitle]=useState('Our new school');
  const [reading,setReading]=useState<Component>(()=>initial('9781009810029'));
  const [workbook,setWorkbook]=useState<Component>(()=>initial('9781009810081'));
  const [hasWorkbook,setHasWorkbook]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [saved,setSaved]=useState<Manifest[]>([]),[detail,setDetail]=useState<Manifest|null>(null);
  async function refresh(){const r=await familyRequest<{items:Manifest[]}>(root);setSaved(r.items);}
  useEffect(()=>{void refresh().catch(()=>setError('无法加载已有单元来源。'));},[]);
  async function run(fn:()=>Promise<void>){
    setBusy(true);setError('');try{await fn();}catch(e){
      const code=e instanceof Error?e.message:'';
      setError(code==='422'?'两份文件必须是不同角色且版次、级别一致。实际首页必须含匹配的单元编号和名称；请核对 PDF 页码、ISBN 与文件内容。':
       code==='409'?'原始 PDF 缺失或已变化，需恢复同一版本。':code==='404'?'找不到家庭拥有的文件。':code==='429'?'已达到单元来源数量上限。':'操作未完成，请重试。');
    }finally{setBusy(false);}
  }
  function resetReview(){setReading(x=>({...x,confirm_reviewed:false}));setWorkbook(x=>({...x,confirm_reviewed:false}));}
  const submitSource=(v:Component)=>({...v,isbn:v.isbn||null});
  return <details className="sfb-panel" aria-label="单元原书与练习册配对">
    <summary>配对学生用书与配套练习册（可选）</summary>
    <p>同一 ISBN 系列不代表同一个单元。这里分别核对实际单元首页并保存两个独立版本，也可记录练习册尚未取得。仅建立来源清单，不会自动生成原版习题或发布课堂；下方旧版补充练习不受影响。</p>
    <form className="sfb-form" onSubmit={e=>{e.preventDefault();void run(async()=>{
      const result=await familyRequest<Manifest>(root,'POST',{unit_number:number,unit_title:title,pupil_book:submitSource(reading),
        activity_book:hasWorkbook?submitSource(workbook):null});
      setDetail(result);await refresh();
    });}}>
      <label>原书单元编号<input required type="number" min={1} max={99} value={number} disabled={busy} onChange={e=>{setNumber(Number(e.target.value));resetReview();}}/></label>
      <label>原书单元标题<input required maxLength={100} value={title} disabled={busy} onChange={e=>{setTitle(e.target.value);resetReview();}}/></label>
      <SourceFields label="学生用书" value={reading} readers={readers} onChange={setReading} busy={busy}/>
      <label className="sfb-check"><input type="checkbox" checked={hasWorkbook} disabled={busy} onChange={e=>{setHasWorkbook(e.target.checked);setWorkbook(w=>({...w,confirm_reviewed:false}));}}/>已有同单元配套练习册 PDF</label>
      {hasWorkbook?<SourceFields label="配套练习册" value={workbook} readers={readers.filter(r=>r.id!==reading.reader_id)} onChange={setWorkbook} busy={busy}/>:
        <p>配套练习册未提供，原版课后习题未验证。</p>}
      <button disabled={busy||!reading.reader_id||!reading.confirm_reviewed||(hasWorkbook&&(!workbook.reader_id||!workbook.confirm_reviewed))}>保存单元来源清单</button>
    </form>
    {error&&<p role="alert" className="sfb-alert">{error}</p>}
    {!!saved.length&&<div><h4>已保存的单元来源</h4>{saved.map(s=><article className="sfb-result" key={s.id}>
      <strong>Unit {s.manifest.unit_number} · {s.manifest.unit_title}</strong>
      <p>{s.manifest.pupil_book.title} / {s.manifest.activity_book?.title??'未提供练习册'}</p>
      <button className="secondary" disabled={busy} onClick={()=>void run(async()=>setDetail(await familyRequest<Manifest>(root+'/'+s.id)))}>核验固定版本</button>
    </article>)}</div>}
    {detail&&<section aria-label="已核对的单元来源"><h4>Unit {detail.manifest.unit_number} · {detail.manifest.unit_title}</h4>
      {(['pupil_book','activity_book'] as const).map(role=>{const s=detail.manifest[role],status=detail.availability?.[role];return <article className="sfb-result" key={role}>
        <strong>{role==='pupil_book'?'学生用书':'配套练习册'} · {status==='available'?'固定版本可用':status==='unavailable'?'原文件缺失，未验证':'未提供'}</strong>
        {s&&<><p>{s.title} · PDF 第 {s.first_page}–{s.last_page} 页{s.printed_first_page!==null?' · 首页印刷页 '+s.printed_first_page:''}</p>
          <small>ISBN {s.isbn||'未提供'} · SHA-256 {s.sha256.slice(0,12)} · {s.coverage==='partial'?'部分范围':'完整范围由家长核对'}</small></>}
      </article>;})}
      <p>{detail.paired_available?'两个固定版本均可用，封面信息仍由家长核对。':'部分源文件未提供或不可用，不视作完整配对。'}</p>
      <small>原版习题答案及出版社授权尚未独立验证。</small>
    </section>}
  </details>;
}
