import {readerOcrTarget,ocrConsent,ocrRequest,ocrResponseMatches,type ReaderOcrTarget} from './reader-ocr-target';
import {companionSteps,voiceRefs} from './unit-voice-series';
import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {UnitMediaPicker} from './unit-media-picker';
import {UnitObjectPicker} from './unit-object-picker';
import {WorkbookCandidatePicker} from './workbook-candidate-picker';
import {ReadingCandidatePicker} from './reading-candidate-picker';
import {unitReadingGoal} from './reading-candidates';
import {UnitPrepPreview} from './unit-prep-preview';
import {prepSteps,prepLabels,prepIssues,prepComplete,type PrepStep} from './paired-prep';
import type {WorkbookRegion} from './api';
import {prepareLocatorKey,readPrepareLocator,writePrepareLocator,clearPrepareLocator,sameReviewedBrief,type PrepareOperation} from './paired-prepare';
import {newExercise,pairedDraftPayload,restorePairedDraft,type AudioRequirement,type Exercise,type DraftReceipt,type UnitMedia,type VocabularyNote,type UnitObject,unitObjectWords} from './paired-draft';
import {newReadingCheck,readingCheckPayload,readingChecksInOrder,MAX_READING_CHECKS,type ReadingCheck,type ReadingCheckDraft} from './reader-checks';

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

export function UnitSources({readers,onQueued,manifestSelection}:{readers:Reader[];onQueued:()=>Promise<void>;manifestSelection?:{id:string;nonce:string}|null}){
  const [number,setNumber]=useState(1),[title,setTitle]=useState('Our new school');
  const [reading,setReading]=useState<Component>(()=>initial('9781009810029'));
  const [workbook,setWorkbook]=useState<Component>(()=>initial('9781009810081'));
  const [hasWorkbook,setHasWorkbook]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [saved,setSaved]=useState<Manifest[]>([]),[detail,setDetail]=useState<Manifest|null>(null);
  const [newSource,setNewSource]=useState(false);
  const detailsRef=useRef<HTMLDetailsElement|null>(null);
  const selectedRef=useRef<HTMLElement|null>(null);
  const selectionLoad=useRef(0);
  async function refresh(){const r=await familyRequest<{items:Manifest[]}>(root);setSaved(r.items);}
  useEffect(()=>{let live=true;void familyRequest<{items:Manifest[]}>(root).then(r=>{if(live){setSaved(r.items);if(!r.items.length)setNewSource(true);}}).catch(()=>{if(live)setError('无法加载已有单元来源。');});return()=>{live=false;};},[]);
  useEffect(()=>{
    if(!manifestSelection)return;
    let live=true;const current=++selectionLoad.current;
    if(detailsRef.current){detailsRef.current.open=true;detailsRef.current.scrollIntoView({block:'start'});}
    setDetail(null);setError('');setNewSource(false);
    void familyRequest<Manifest>(root+'/'+manifestSelection.id)
      .then(result=>{if(live&&current===selectionLoad.current)setDetail(result);}).catch(()=>{if(live&&current===selectionLoad.current)setError('固定原书来源暂不可用，请重新核验。');});
    return()=>{live=false;};
  },[manifestSelection?.nonce]);
  useEffect(()=>{if(detail)selectedRef.current?.scrollIntoView({block:'start'});},[detail]);
  async function run(fn:()=>Promise<void>){
    selectionLoad.current++;setBusy(true);setError('');try{await fn();}catch(e){
      const code=e instanceof Error?e.message:'';
      setError(code==='422'?'两份文件必须是不同角色且版次、级别一致。实际首页必须含匹配的单元编号和名称；请核对 PDF 页码、ISBN 与文件内容。':
       code==='409'?'原始 PDF 缺失或已变化，需恢复同一版本。':code==='404'?'找不到家庭拥有的文件。':code==='429'?'已达到单元来源数量上限。':'操作未完成，请重试。');
    }finally{setBusy(false);}
  }
  function resetReview(){setReading(x=>({...x,confirm_reviewed:false}));setWorkbook(x=>({...x,confirm_reviewed:false}));}
  const submitSource=(v:Component)=>({...v,isbn:v.isbn||null});
  return <details ref={detailsRef} className="sfb-panel" aria-label="单元原书与练习册配对">
    <summary>配对学生用书与配套练习册（可选）</summary>
    <p>同一 ISBN 系列不代表同一个单元。这里分别核对实际单元首页并保存两个独立版本，也可记录练习册尚未取得。保存来源后可按顺序选原练习册活动，和学生用书带读一起准备课堂；不会自动生成原版答案或发布课堂。</p>
    <button type="button" className="secondary" aria-expanded={newSource} disabled={busy} onClick={()=>setNewSource(v=>!v)}>{newSource?'收起新增配对':'新增单元配对'}</button>
    <form hidden={!newSource} className="sfb-form sfb-pair-hidden" onSubmit={e=>{e.preventDefault();void run(async()=>{
      const result=await familyRequest<Manifest>(root,'POST',{unit_number:number,unit_title:title,pupil_book:submitSource(reading),
        activity_book:hasWorkbook?submitSource(workbook):null});
      setDetail(result);setNewSource(false);await refresh();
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
      <button className="secondary" disabled={busy} onClick={()=>void run(async()=>{setDetail(await familyRequest<Manifest>(root+'/'+s.id));setNewSource(false);})}>核验固定版本</button>
    </article>)}</div>}
    {detail&&<section ref={selectedRef} aria-label="已核对的单元来源"><h4>Unit {detail.manifest.unit_number} · {detail.manifest.unit_title}</h4>
      {(['pupil_book','activity_book'] as const).map(role=>{const s=detail.manifest[role],status=detail.availability?.[role];return <article className="sfb-result" key={role}>
        <strong>{role==='pupil_book'?'学生用书':'配套练习册'} · {status==='available'?'固定版本可用':status==='unavailable'?'原文件缺失，未验证':'未提供'}</strong>
        {s&&<><p>{s.title} · PDF 第 {s.first_page}–{s.last_page} 页{s.printed_first_page!==null?' · 首页印刷页 '+s.printed_first_page:''}</p>
          <small>ISBN {s.isbn||'未提供'} · SHA-256 {s.sha256.slice(0,12)} · {s.coverage==='partial'?'部分范围':'完整范围由家长核对'}</small></>}
      </article>;})}
      <p>{detail.paired_available?'两个固定版本均可用，封面信息仍由家长核对。':'部分源文件未提供或不可用，不视作完整配对。'}</p>
      <small>原版习题答案及出版社授权尚未独立验证。</small>
      {detail.paired_available&&detail.manifest.activity_book&&<PairedClassroom key={detail.id+detail.digest} detail={detail} onQueued={onQueued}/>}
    </section>}
  </details>;
}

type FamilyAudio={id:string;name:string;mime:string;size:number};

function WorkbookPagePreview({readerId,readerSha,page,onSelect,region,onRegion,sourceLabel="练习册"}:{sourceLabel?:string;readerId:string;readerSha:string;page:number;onSelect:(label:string)=>void;region?:WorkbookRegion;onRegion:(region:WorkbookRegion|undefined)=>void}){
  const [opened,setOpened]=useState(false),[text,setText]=useState(''),[failed,setFailed]=useState(false),[selected,setSelected]=useState('');
  const [origin,setOrigin]=useState<'pdf_text'|'scan_unreviewed'|'guardian_reviewed_scan'|null>(null);
  const [draft,setDraft]=useState(''),[confirmed,setConfirmed]=useState(false),[ocr,setOcr]=useState<ReaderOcrTarget|null>(null),[loading,setLoading]=useState(false);
  const [corner,setCorner]=useState<{x:number;y:number}|null>(null),[imageReady,setImageReady]=useState(false),[notice,setNotice]=useState('');
  const body=useRef<HTMLParagraphElement|null>(null);
  const prefix='family/library/readers/'+readerId;
  const scanned=origin==='scan_unreviewed'||origin==='guardian_reviewed_scan';
  const savedScan=origin==='guardian_reviewed_scan'&&draft===text;
  useEffect(()=>{
    setText('');setOrigin(null);setDraft('');setConfirmed(false);setFailed(false);setSelected('');setCorner(null);setImageReady(false);setNotice('');
    if(!opened)return;
    let live=true;
    void familyRequest<{text:string;origin?:'pdf_text'|'scan_unreviewed'|'guardian_reviewed_scan'}>(prefix+'/text/'+page)
      .then(r=>{if(live){setText(r.text);setOrigin(r.origin||'pdf_text');setDraft(r.text);}}).catch(()=>{if(live)setFailed(true);});
    setOcr(null);
    void familyRequest<{available:boolean;target?:unknown}>('family/library/readers/ocr-capability').then(r=>{if(live)setOcr(readerOcrTarget(r));}).catch(()=>{if(live)setOcr(null);});
    return()=>{live=false;};
  },[opened,readerId,page]);
  useEffect(()=>{
    if(!opened||!text)return;
    function capture(){
      const selection=window.getSelection();
      if(!body.current||!selection?.anchorNode||!selection.focusNode
         ||!body.current.contains(selection.anchorNode)||!body.current.contains(selection.focusNode))return;
      const value=selection.toString().trim().replace(/\s+/g,' ');
      setSelected(value.length>=3&&value.length<=160&&text.includes(value)?value:'');
    }
    document.addEventListener('selectionchange',capture);
    return()=>document.removeEventListener('selectionchange',capture);
  },[opened,text]);
  // Local OCR/edit may outlive a page change; discard any late result.
  const identity=useRef(prefix+':'+page);identity.current=prefix+':'+page;
  async function scanAction(save:boolean){
    if(loading||(!save&&(!ocr||!ocrConsent(ocr,page))))return;
    const current=identity.current;setLoading(true);setNotice('');
    try{
      const data=await familyRequest<{text:string;page:number;source_sha256:string;requires_review?:boolean;target?:unknown}>(
        prefix+(save?'/scan-text/':'/ocr/')+page,save?'PUT':'POST',save?{text:draft,confirm:true}:ocrRequest(ocr!));
      if(!save&&(!data.requires_review||!ocrResponseMatches(ocr!,data)))throw new Error('409');
      if(identity.current!==current||data.page!==page||data.source_sha256!==readerSha)return;
      setDraft(data.text);setConfirmed(false);onRegion(undefined);setCorner(null);
      if(save){setText(data.text);setOrigin('guardian_reviewed_scan');setSelected('');onRegion(undefined);setCorner(null);setNotice('校对文字已保存。请选择原题短语，并在原图标记题目区域。');}
    }catch{if(identity.current===current)setNotice('此页处理未完成。请核对原页，或直接录入文字后保存。');}
    finally{setLoading(false);}
  }
  function mark(e:React.MouseEvent<HTMLImageElement>){
    if(!savedScan||!imageReady||loading)return;
    const bounds=e.currentTarget.getBoundingClientRect();
    const point={x:Math.max(0,Math.min(1000,Math.round((e.clientX-bounds.left)/bounds.width*1000))),
      y:Math.max(0,Math.min(1000,Math.round((e.clientY-bounds.top)/bounds.height*1000)))};
    if(!corner){onRegion(undefined);setCorner(point);return;}
    const next={left:Math.min(corner.x,point.x),top:Math.min(corner.y,point.y),right:Math.max(corner.x,point.x),bottom:Math.max(corner.y,point.y)};
    if(next.right-next.left<10||next.bottom-next.top<10){setNotice('请圈选可见的题目区域，再点另一个角。');return;}
    onRegion(next);setCorner(null);setNotice('题目位置已选定。请再次核对原题及提示。');
  }
  return <details onToggle={e=>setOpened(e.currentTarget.open)}><summary>查看原{sourceLabel}活动页</summary>
    {opened&&<><div style={{position:'relative',display:'inline-block',maxWidth:'100%',lineHeight:0}}>
      <img key={prefix+page} loading="lazy" src={'/api/'+prefix+'/page/'+page} alt={"原"+sourceLabel+"活动页"}
        onLoad={e=>setImageReady(e.currentTarget.naturalWidth>0)} onError={()=>setImageReady(false)} onClick={mark}
        style={{display:'block',maxWidth:'100%',maxHeight:'48vh',width:'auto',height:'auto',cursor:savedScan?'crosshair':'default'}}/>
      {scanned&&imageReady&&region&&<span aria-label="已框选原题区域" style={{position:'absolute',pointerEvents:'none',boxSizing:'border-box',border:'3px solid #e89b15',background:'#f5b83b22',
        left:region.left/10+'%',top:region.top/10+'%',width:(region.right-region.left)/10+'%',height:(region.bottom-region.top)/10+'%'}}/>}
      {scanned&&imageReady&&corner&&<span style={{position:'absolute',pointerEvents:'none',width:8,height:8,borderRadius:8,background:'#e89b15',left:corner.x/10+'%',top:corner.y/10+'%'}}/>}
    </div>
      {scanned&&<div className="sfb-form">
        <p>扫描页：每页仅选一道原题。对照原图校对文字，然后在图片上点两个对角标记原题范围（不按 OCR 文字次序推断布局）。</p>
        {ocr==='private_server'&&<p>私有试点服务器离线识别 · 非手机本地 · 不发送外部模型。</p>}
      {ocr&&<button type="button" className="secondary" disabled={loading} onClick={()=>void scanAction(false)}>{ocr==='private_server'?'私有试点服务器识别':'本机识别'}{sourceLabel}英文</button>}
        <label>扫描{sourceLabel}校对文字<textarea maxLength={1800} disabled={loading} value={draft} onChange={e=>{setDraft(e.target.value);setConfirmed(false);onRegion(undefined);setCorner(null);}}/></label>
        <label className="sfb-check"><input type="checkbox" checked={confirmed} disabled={loading} onChange={e=>setConfirmed(e.target.checked)}/>我已对照{sourceLabel}原页校对文字。</label>
        <button type="button" disabled={loading||!confirmed||!draft.trim()} onClick={()=>void scanAction(true)}>保存{sourceLabel}校对文字</button>
        <p>{!savedScan?'请先保存校对文字。':corner?'请点题目区域的另一个角。':region?'已标记一道原题。':'请在原图上点出题目区域。'}</p>
        <button type="button" className="secondary" onClick={()=>{onRegion(undefined);setCorner(null);}}>清除题目区域</button>
        {notice&&<p role="status">{notice}</p>}
      </div>}
      {failed?<p>当前页无法提取文字，请核对原件。</p>:text?<><p>选中该页原题编号与短语，直接填入下方。</p>
        <p ref={body} lang="en" style={{whiteSpace:'pre-wrap',userSelect:'text'}}>{text}</p>
        <button type="button" className="secondary" disabled={!selected} onMouseDown={e=>e.preventDefault()} onClick={()=>onSelect(selected)}>使用选中的原题短语</button>
      </>:!scanned&&<p role="status">正在读取本地原页文字…</p>}
    </>}
  </details>;
}

function PairedClassroom({detail,onQueued}:{detail:Manifest;onQueued:()=>Promise<void>}){
  const pupil=detail.manifest.pupil_book,workbook=detail.manifest.activity_book!;
  const [objective,setObjective]=useState('');
  const [checks,setChecks]=useState<ReadingCheckDraft[]>(()=>[newReadingCheck(pupil.first_page)]);
  const [exercises,setExercises]=useState<Exercise[]>(()=>[newExercise(workbook.first_page)]);
  const [pupilExercises,setPupilExercises]=useState<Exercise[]>([]);
  const [busy,setBusy]=useState(true),[error,setError]=useState(''),[notice,setNotice]=useState('');
  const [suggestionScope,setSuggestionScope]=useState<'local'|'hosted'|null>(null),[suggestionCount,setSuggestionCount]=useState(1),[sharing,setSharing]=useState(false);
  const [dailySuggestions,setDailySuggestions]=useState(3);
  const [pupilAudio,setPupilAudio]=useState<Record<number,AudioRequirement>>({});
  const [unitMedia,setUnitMedia]=useState<UnitMedia[]>([]);
  const [vocabulary,setVocabulary]=useState<VocabularyNote[]>([]);
  const [unitObjects,setUnitObjects]=useState<UnitObject[]>([]);
  const [mediaResolving,setMediaResolving]=useState(false);
  const [mediaFiles,setMediaFiles]=useState<FamilyAudio[]>([]);
  const audioFiles=mediaFiles.filter(file=>file.mime==='audio/wav'||file.mime==='audio/mpeg');
  useEffect(()=>{let live=true;void familyRequest<{items:FamilyAudio[]}>('family/library/media')
    .then(response=>{if(live)setMediaFiles(response.items);})
    .catch(()=>{});return()=>{live=false;};},[]);
  useEffect(()=>{let live=true;void familyRequest<{available:boolean;scope:'local'|'hosted'|null;daily_limit:number}>('family/library/readers/suggestion-capability')
    .then(response=>{if(live){setSuggestionScope(response.available?response.scope:null);setDailySuggestions(response.daily_limit);}}).catch(()=>{});
    return()=>{live=false;};},[]);
  const [reviewed,setReviewed]=useState(false);
  const [draftRevision,setDraftRevision]=useState<number|null>(null);
  const [savedSignature,setSavedSignature]=useState<string|null>(null);
  const [draftNotice,setDraftNotice]=useState('');
  const [draftConflict,setDraftConflict]=useState(false);
  const draftUrl=root+'/'+detail.id+'/draft';
  const packet=pairedDraftPayload(objective,checks,exercises,pupilAudio,unitMedia,vocabulary,unitObjects,pupilExercises);
  const signature=JSON.stringify(packet);
  const dirty=signature!==savedSignature;
  const prepareKey=prepareLocatorKey(detail.id,detail.digest);
  const [initialPrepare]=useState(()=>readPrepareLocator(prepareKey));
  const operation=useRef<PrepareOperation|null>(initialPrepare?{...initialPrepare,signature:null}:null);
  const [pendingPrepareId,setPendingPrepareId]=useState<string|null>(initialPrepare?.id??null);
  const [prepareNotice,setPrepareNotice]=useState('');
  const preparing=useRef(false);
  const [step,setStep]=useState<PrepStep>('goal');
  const [showAll,setShowAll]=useState(false);
  const formRef=useRef<HTMLFormElement|null>(null);
  const headingRef=useRef<HTMLHeadingElement|null>(null);
  const focusStep=useRef(false);
  const issues=prepIssues(packet,exercises,pupil,workbook,pupilExercises);
  const complete=prepComplete(issues);
  const editingBlocked=busy||mediaResolving;
  function navigate(next:PrepStep){
    if(editingBlocked)return;
    formRef.current?.querySelectorAll<HTMLMediaElement>('audio,video').forEach(media=>media.pause());
    setSharing(false);
    if(next===step&&!showAll){headingRef.current?.focus({preventScroll:true});headingRef.current?.scrollIntoView({block:'start'});return;}
    focusStep.current=true;setShowAll(false);setStep(next);
  }
  useEffect(()=>{
    if(!focusStep.current)return;
    focusStep.current=false;headingRef.current?.focus({preventScroll:true});headingRef.current?.scrollIntoView({block:'start'});
  },[step,showAll]);
  const visible=(part:PrepStep)=>showAll||step===part;
  const stepIndex=prepSteps.indexOf(step);

  function clearOperation(op:PrepareOperation){
    if(operation.current!==op)return;
    clearPrepareLocator(prepareKey,op.id);operation.current=null;setPendingPrepareId(null);
  }
  async function confirmed(op:PrepareOperation,result:{id:string;status:string},live=()=>true){
    if(result.id!==op.id||!['queued','running','succeeded','failed'].includes(result.status))throw new Error('invalid job receipt');
    if(!live()||operation.current!==op)return;
    setReviewed(false);setSharing(false);setError('');
    setPrepareNotice(result.status==='failed'?'已找到原准备任务。任务失败，可在课程列表重试该任务。':'已确认准备任务，确认课程后才可上课。');
    // Refresh is a separate read. Failed refresh MUST NOT imply the POST failed.
    try{
      await onQueued();
      if(live())clearOperation(op);
    }catch{
      if(live())setPrepareNotice('准备任务已确认，列表暂未刷新。请查询上次准备任务，不要重复创建。');
    }
  }
  async function reconcile(op:PrepareOperation,live=()=>true):Promise<'found'|'missing'|'unknown'>{
    try{
      const job=await familyRequest<{id:string;status:string}>('family/authoring-jobs/'+op.id);
      await confirmed(op,job,live);
      return 'found';
    }catch(e){
      const missing=e instanceof Error&&e.message==='404';
      if(live())setPrepareNotice(missing?'本次准备尚未确认。请重新核对，需要时重试本次准备（使用原编号）。':
        '本次准备尚未确认，暂时无法查询。请查询上次准备任务，不要重复创建。');
      return missing?'missing':'unknown';
    }
  }
  async function checkPreparation(){
    const op=operation.current;
    if(busy||preparing.current||!op)return;
    preparing.current=true;setBusy(true);setPrepareNotice('');
    try{await reconcile(op);}finally{preparing.current=false;setBusy(false);}
  }

  function validateReceipt(receipt:DraftReceipt){
    if(receipt.manifest_id!==detail.id||receipt.manifest_digest!==detail.digest||
      !Number.isSafeInteger(receipt.revision)||receipt.revision<0||(receipt.revision===0)!==(receipt.draft===null))throw new Error('409');
  }
  function applySaved(receipt:DraftReceipt){
    validateReceipt(receipt);
    const restored=receipt.draft?restorePairedDraft(receipt.draft):{
      objective:'',checks:[newReadingCheck(pupil.first_page)],exercises:[newExercise(workbook.first_page)],pupilAudio:{},unitMedia:[],vocabulary:[],unitObjects:[],pupilExercises:[]};
    setObjective(restored.objective);setChecks(restored.checks);setExercises(restored.exercises);setPupilExercises(restored.pupilExercises);setPupilAudio(restored.pupilAudio);setUnitMedia(restored.unitMedia);setVocabulary(restored.vocabulary);setUnitObjects(restored.unitObjects);
    setReviewed(false);setSharing(false);setDraftConflict(false);setDraftRevision(receipt.revision);
    setSavedSignature(JSON.stringify(pairedDraftPayload(restored.objective,restored.checks,restored.exercises,restored.pupilAudio,restored.unitMedia,restored.vocabulary,restored.unitObjects,restored.pupilExercises)));
    setDraftNotice(receipt.draft?'已读取保存的备课草稿。请重新核对原题与课程内容，尚未准备或发布课程。':'此配对还没有保存的备课草稿。');
  }
  useEffect(()=>{
    let live=true;
    void (async()=>{
      try{const result=await familyRequest<DraftReceipt>(draftUrl);if(live)applySaved(result);}
      catch{if(live)setDraftNotice('草稿读取未完成，可继续手动备课，重试读取后才能保存。');}
      if(live&&operation.current)await reconcile(operation.current,()=>live);
      if(live)setBusy(false);
    })();
    return()=>{live=false;};
  },[draftUrl]);
  async function saveDraft(){
    if(busy||mediaResolving||draftRevision===null||!dirty||draftConflict)return;
    setBusy(true);setDraftNotice('');
    try{
      const receipt=await familyRequest<DraftReceipt>(draftUrl,'PUT',{manifest_digest:detail.digest,expected_revision:draftRevision,draft:packet});
      validateReceipt(receipt);
      if(!receipt.draft||receipt.revision<draftRevision)throw new Error('409');
      setDraftConflict(false);setDraftRevision(receipt.revision);setSavedSignature(JSON.stringify(packet));
      setDraftNotice('备课草稿已保存，可在另一设备继续编辑。没有准备或发布课程。');
    }catch(e){
      const code=e instanceof Error?e.message:'';
      if(code==='409')setDraftConflict(true);
      setDraftNotice(code==='409'?'保存冲突：另一设备已有新草稿。当前修改保留，请核对后再读取服务器版本。':
        code==='404'?'草稿中选用的原音或补充素材已不可用，请重新选择；当前修改保留。':
        code==='422'?'草稿页码超出固定单元范围或格式不正确；当前修改保留。':'暂未确认保存，当前修改保留，可以重试。');
    }finally{setBusy(false);}
  }
  async function reloadDraft(){
    if(busy||mediaResolving||(dirty&&!window.confirm('读取服务器草稿会替换当前未保存的输入。确定继续？')))return;
    setBusy(true);setDraftNotice('');
    try{applySaved(await familyRequest<DraftReceipt>(draftUrl));setError('');setNotice('');}
    catch{setDraftNotice('读取草稿失败，保留当前输入。');}
    finally{setBusy(false);}
  }
  async function suggestChecks(){
    if(busy||!sharing||!suggestionScope)return;
    setBusy(true);setSharing(false);setReviewed(false);setError('');setNotice('');
    try{
      const response=await familyRequest<{suggestion:{objective:string;understanding?:ReadingCheck;understanding_checks?:ReadingCheck[]};
        manifest_id:string;manifest_digest:string;source_sha256:string;first_page:number;last_page:number;requires_review:boolean}>(
          root+'/'+detail.id+'/suggestions','POST',{manifest_digest:detail.digest,consent:true,scope:suggestionScope,check_count:suggestionCount});
      if(response.manifest_id!==detail.id||response.manifest_digest!==detail.digest||response.source_sha256!==pupil.sha256
          ||response.first_page!==pupil.first_page||response.last_page!==pupil.last_page||!response.requires_review)throw new Error('409');
      const result=response.suggestion;
      const values=suggestionCount===1&&result.understanding&&!result.understanding_checks?[result.understanding]:
        suggestionCount>1&&!result.understanding&&Array.isArray(result.understanding_checks)?result.understanding_checks:[];
      const proposed=values.map(check=>({...newReadingCheck(check.page),...check}));
      if(proposed.length!==suggestionCount||!readingChecksInOrder(proposed,pupil.first_page,pupil.last_page))throw new Error('502');
      setObjective(result.objective);setChecks(proposed);
      setNotice(`已填入 ${suggestionCount} 道学生用书理解题，原练习册及原音保持不变。请逐条核对原页和答案；尚未准备或发布课程。`);
    }catch(e){
      const code=e instanceof Error?e.message:'';
      setError(code==='502'?'AI 理解题未通过原页证据核验，保留原草稿。':code==='429'?'今日家庭 AI 建议额度已满或有请求正在处理。':
        code==='409'?'固定单元来源已变化或缺失，请重新核验。':code==='422'?'所选正文超出建议范围或包含扫描页，请手动备课。':
        code==='503'?'当前建议服务不可用，请手动备课。':'未能生成理解题，原草稿保留。');
    }finally{setBusy(false);}
  }
  const checksOrdered=readingChecksInOrder(checks,pupil.first_page,pupil.last_page);
  function changeCheck(key:string,change:Partial<ReadingCheck>){setChecks(v=>v.map(x=>x.key===key?{...x,...change}:x));setReviewed(false);}
  function addCheck(){setChecks(v=>v.length<MAX_READING_CHECKS?[...v,newReadingCheck(Math.min(pupil.last_page,Math.max(pupil.first_page,v[v.length-1].page)))]:v);setReviewed(false);}
  function removeCheck(key:string){setChecks(v=>v.length>1?v.filter(x=>x.key!==key):v);setReviewed(false);}
  function changeExercise(key:string,change:Partial<Exercise>){setExercises(v=>v.map(x=>x.key===key?{...x,...change,confirm_reviewed:false}:x));setReviewed(false);}
  function confirmExercise(key:string,value:boolean){setExercises(v=>v.map(x=>x.key===key?{...x,confirm_reviewed:value}:x));setReviewed(false);}
  function addExercise(){setExercises(v=>v.length<12?[...v,newExercise(v[v.length-1].page)]:v);setReviewed(false);}
  function removeExercise(key:string){setExercises(v=>v.length>1?v.filter(x=>x.key!==key):v);setReviewed(false);}
  function changePupilExercise(key:string,change:Partial<Exercise>){
    setPupilExercises(old=>old.map(exercise=>exercise.key===key?{...exercise,...change,confirm_reviewed:false}:exercise));
    setReviewed(false);
  }
  const stripKey=({key,...value}:Exercise)=>value;
  async function prepare(){
    if(busy||mediaResolving||preparing.current||!complete||draftConflict||!reviewed||!visible('review'))return;
    preparing.current=true;setBusy(true);setError('');setNotice('');setPrepareNotice('');
    let op=operation.current;
    const first=op===null;
    try{
      if(op){
        // Reconcile by its exact ID before any explicit retry. An unreachable
        // lookup is not permission to create a fresh operation.
        const state=await reconcile(op);
        if(state!=='missing')return;
        if(!sameReviewedBrief(op,signature,draftRevision,dirty)&&!window.confirm(
          '当前内容与上次准备无法确认一致。只会使用原编号提交当前已核对内容；若上次已创建任务，将恢复该任务而不会覆盖。确定继续？'
        ))return;
        op.signature=signature;
        op.savedRevision=dirty?null:draftRevision;
      }else{
        op={id:crypto.randomUUID(),savedRevision:dirty?null:draftRevision,signature};
        operation.current=op;setPendingPrepareId(op.id);
      }
      if(op.savedRevision===0)op.savedRevision=null;
      writePrepareLocator(prepareKey,op);
      try{
        const job=await familyRequest<{id:string;status:string}>('family/paired-reader-authoring-jobs','POST',
          {request_id:op.id,manifest_id:detail.id,objective,...readingCheckPayload(checks),
            ...(Object.keys(pupilAudio).length?{pupil_audio:Object.entries(pupilAudio).map(([page,a])=>({page:Number(page),...a}))}:{}),
            ...(pupilExercises.length?{pupil_exercises:pupilExercises.map(stripKey)}:{}),
            ...(packet.unit_media?{unit_media:packet.unit_media}:{}),
            ...(packet.reader_vocabulary?{reader_vocabulary:packet.reader_vocabulary}:{}),
            ...(packet.unit_objects?{unit_objects:packet.unit_objects}:{}),
            ...(exercises.length===1?{workbook:stripKey(exercises[0])}:{workbook_exercises:exercises.map(stripKey)}),confirm_reviewed:reviewed});
        await confirmed(op,job);
      }catch(e){
        const code=e instanceof Error?e.message:'';
        const state=await reconcile(op);
        // A definite initial rejection with no corresponding job can release
        // the locator for correction. An ambiguous attempt keeps its identity.
        if(first&&state==='missing'&&['422','409','404','403','429'].includes(code)){
          clearOperation(op);setPrepareNotice('');
          setError(code==='422'?'请核对理解题页码、各自的原页证据和不同问题。学生用书课堂原题及原练习册多道题必须按各自原页出现顺序，各题短语在同一页唯一且不重复；扫描页须保存校对文字并框选原题，每页仅一道。听音题还需与原页音轨标识一致。':
            code==='409'?'原页版本缺失或变化，请核验固定版本。':
            code==='429'?'当前准备队列或每日额度已满，请稍后再试。':'当前来源或权限不可用，请重新核对。');
        }
      }
    }finally{preparing.current=false;setBusy(false);}
  }
  return <form ref={formRef} noValidate className="sfb-form sfb-pair-prep" aria-label="原书与原练习册课堂"
    onSubmit={e=>{e.preventDefault();if(visible('review'))void prepare();}}>
    <header className="sfb-prep-header">
      <small>整单元备课 · Unit {detail.manifest.unit_number}</small><h3>跟 Momo 一起学</h3>
      <p>{detail.manifest.unit_title} · 原书、理解检查、配套练习</p>
    </header>
    <nav aria-label="备课步骤" className="sfb-prep-nav">{prepSteps.map((part,index)=>{
      const ready=part==='review'?complete&&reviewed:issues[part].length===0;
      return <button key={part} type="button" className="secondary" aria-current={!showAll&&step===part?'step':undefined}
        disabled={editingBlocked} onClick={()=>navigate(part)}><span className="sfb-step-number">{index+1}</span><span>{prepLabels[part]}<small>{ready?'已填写':'待完成'}</small></span></button>;
    })}</nav>
    <button type="button" className="secondary sfb-prep-expand" aria-pressed={showAll} disabled={editingBlocked} onClick={()=>{
      formRef.current?.querySelectorAll<HTMLMediaElement>('audio,video').forEach(media=>media.pause());setSharing(false);setShowAll(v=>!v);
    }}>{showAll?'返回分步备课':'展开全部（高级）'}</button>
    <section className="sfb-prep-draft" aria-label="家庭备课草稿">
      <strong>备课草稿 {draftRevision!==null&&draftRevision>0?('V'+draftRevision):''}</strong>
      <p>{draftRevision===null?'正在读取或尚未取得草稿版本。':dirty?'本次输入尚未保存。':draftRevision>0?'当前输入与已保存草稿一致。':'尚未保存，可填写后保存。'}</p>
      <div className="actions"><button type="button" disabled={busy||mediaResolving||draftRevision===null||!dirty||draftConflict} onClick={()=>void saveDraft()}>保存备课草稿</button>
        <button type="button" className="secondary" disabled={busy||mediaResolving} onClick={()=>void reloadDraft()}>读取服务器草稿</button></div>
      {draftNotice&&<p role="status">{draftNotice}</p>}
    </section>
    <h4 ref={headingRef} tabIndex={-1} className="sfb-prep-heading">{showAll?'全部备课内容':(stepIndex+1)+' / 4 · '+prepLabels[step]}</h4>
    <section hidden={!visible('goal')} className="sfb-prep-part" aria-label="学习目标">
    <div className="sfb-prep-sources">
      <div><strong>学生用书 · {pupil.last_page-pupil.first_page+1} 页</strong><small>{pupil.title} · PDF {pupil.first_page}–{pupil.last_page}</small></div>
      <div><strong>配套练习册 · {workbook.last_page-workbook.first_page+1} 页</strong><small>{workbook.title} · PDF {workbook.first_page}–{workbook.last_page}</small></div>
    </div>
    <small>{pupil.coverage==='partial'?'当前是部分原页，不代表完整单元覆盖。':'按家长核对的全部正文页带读。'} 原题不自动评分。</small>
    <UnitPrepPreview key={detail.id+detail.digest} manifestId={detail.id} digest={detail.digest} pupil={pupil} workbook={workbook}
      unit={detail.manifest.unit_number} title={detail.manifest.unit_title} draftIdentity={String(draftRevision)+':'+signature}
      objective={objective} checks={checks} exercises={exercises} pupilExercises={pupilExercises} disabled={editingBlocked||draftConflict||draftRevision===null}
      onApply={next=>{setObjective(next.objective);setChecks(next.checks);setExercises(next.exercises);setPupilExercises(next.pupilExercises);setReviewed(false);setSharing(false);}}/>
    <label>本次原页学习目标<textarea required maxLength={160} value={objective} disabled={busy} onChange={e=>{setObjective(e.target.value);setReviewed(false);}}/></label>
    <button type="button" className="secondary" disabled={editingBlocked||!!objective.trim()} onClick={()=>{setObjective(unitReadingGoal(detail.manifest.unit_number,detail.manifest.unit_title));setReviewed(false);}}>填写通用带读目标（草稿，非出版社目标）</button>
    <details open={showAll||undefined}><summary>学生用书 AI 辅助备课（可选）</summary>
    <fieldset className="sfb-form" disabled={busy}><legend>学生用书 AI 辅助备课（可选）</legend>
      <p>只建议学生用书学习目标和 1–8 道理解题。不发送原练习册、原音或扫描校对文字，不生成原练习册答案。每次限 16 页、6000 字符，每家庭每 24 小时最多 {dailySuggestions} 次（与其他原书建议共用）。</p>
      {suggestionScope?<><p>{suggestionScope==='hosted'?'受邀 HTTPS 试点的第三方应用模型可能产生普通按量费用。':'本机个人模型服务。'} 只发送当前固定学生用书范围内的教育文字。</p>
      <label>配对 AI 理解题数量<select value={suggestionCount} onChange={e=>{setSuggestionCount(Number(e.target.value));setSharing(false);}}>{Array.from({length:MAX_READING_CHECKS},(_,i)=><option key={i+1} value={i+1}>{i+1} 道</option>)}</select></label>
      <p>成功后替换当前 {checks.length} 道学生用书理解题和学习目标；原练习册、提示、原音和选择不变。</p>
      <label className="sfb-check"><input type="checkbox" checked={sharing} onChange={e=>setSharing(e.target.checked)}/>我有权发送当前固定学生用书的教育文字，所选页不含儿童姓名、档案或其他隐私。</label>
      <button type="button" className="secondary" disabled={!sharing||pupil.last_page-pupil.first_page+1>16} onClick={()=>void suggestChecks()}>生成并替换学生用书理解题</button>
      </>:<small>当前未开启适用的原书建议服务，可完整手动备课。</small>}
    </fieldset></details>
    </section>
    <section hidden={!visible('reading')} className="sfb-prep-part" aria-label="原书共读">
    <p>在学生用书不同原页安排 1–8 道理解检查。问题按原页顺序，答题后继续读完整单元，再进入原练习册。</p>
    <ReadingCandidatePicker manifestId={detail.id} digest={detail.digest} sha={pupil.sha256} readerId={pupil.reader_id}
      first={pupil.first_page} last={pupil.last_page} checks={checks} disabled={editingBlocked} goalEmpty={!objective.trim()}
      onChange={items=>{setChecks(items);if(!objective.trim())setObjective(unitReadingGoal(detail.manifest.unit_number,detail.manifest.unit_title));setReviewed(false);setSharing(false);}}/>
    {checks.map((check,index)=><fieldset key={check.key} className="sfb-form" disabled={busy}><legend>{checks.length===1?'学生用书理解检查（家长核对，可计分）':('学生用书理解检查 '+(index+1)+'（家长核对，可计分）')}</legend>
      <label>理解题 PDF 页码<input type="number" min={pupil.first_page} max={pupil.last_page} required value={check.page} onChange={e=>changeCheck(check.key,{page:Number(e.target.value)})}/></label>
      <details><summary>核对学生用书题目依据</summary><img loading="lazy" src={'/api/family/library/readers/'+pupil.reader_id+'/page/'+check.page} alt="理解题原书页" style={{maxWidth:'100%',maxHeight:'48vh',objectFit:'contain'}}/></details>
      <label>理解题英语问题<input required maxLength={160} value={check.question} onChange={e=>changeCheck(check.key,{question:e.target.value})}/></label>
      <label>理解题正确选项<input required maxLength={160} value={check.correct} onChange={e=>changeCheck(check.key,{correct:e.target.value})}/></label>
      <label>理解题其他选项<input required maxLength={160} value={check.alternate} onChange={e=>changeCheck(check.key,{alternate:e.target.value})}/></label>
      <label>理解题原页证据<textarea required maxLength={160} value={check.evidence} onChange={e=>changeCheck(check.key,{evidence:e.target.value})}/></label>
      {checks.length>1&&<button type="button" className="secondary" onClick={()=>removeCheck(check.key)}>移除理解题 {index+1}</button>}
    </fieldset>)}
    <button type="button" className="secondary" disabled={busy||checks.length>=MAX_READING_CHECKS} onClick={addCheck}>添加理解检查</button>
    <small>已选择 {checks.length} / {MAX_READING_CHECKS} 道理解题。{!checksOrdered&&' 请将题目页码调整为所选范围内的原页顺序。'}</small>
    <details><summary>学生用书课堂原题（可选，{pupilExercises.length} 道）</summary>
      <p>选择学生用书中真实的活动。带读对应原页后、理解检查前由 Momo 陪做，不作为课后练习册，不自动评分。听音题独立选择编号和原音文件，不自动使用课文原音。</p>
      {pupilExercises.map((exercise,index)=><fieldset key={exercise.key} className="sfb-form" disabled={busy}>
        <legend>学生用书课堂原题 {index+1}</legend>
        <label>课堂原题 PDF 页码<input type="number" min={pupil.first_page} max={pupil.last_page} value={exercise.page} onChange={e=>changePupilExercise(exercise.key,{page:Number(e.target.value),scan_region:undefined})}/></label>
        <label>课堂原题印刷页码（如有）<input type="number" min={1} max={9999} value={exercise.printed_page??''} onChange={e=>changePupilExercise(exercise.key,{printed_page:e.target.value?Number(e.target.value):null})}/></label>
        <WorkbookPagePreview sourceLabel="学生用书" readerId={pupil.reader_id} readerSha={pupil.sha256} page={exercise.page} onSelect={label=>changePupilExercise(exercise.key,{label})} region={exercise.scan_region} onRegion={scan_region=>changePupilExercise(exercise.key,{scan_region})}/>
        <label>课堂原题编号与短语<input maxLength={160} value={exercise.label} onChange={e=>changePupilExercise(exercise.key,{label:e.target.value})}/></label>
        <label>课堂原题 Momo 英语提示<textarea maxLength={160} value={exercise.hint} onChange={e=>changePupilExercise(exercise.key,{hint:e.target.value})}/></label>
        <label className="sfb-check"><input type="checkbox" checked={!!exercise.audio} onChange={e=>changePupilExercise(exercise.key,{audio:e.target.checked?{track_label:'',media_id:null}:undefined})}/>这道课堂原题需要原版音频</label>
        {exercise.audio&&<div className="sfb-form">
          <label>课堂原题印刷音轨标识<input maxLength={80} value={exercise.audio.track_label} onChange={e=>changePupilExercise(exercise.key,{audio:{...exercise.audio!,track_label:e.target.value}})}/></label>
          <label>课堂原题对应原音<select value={exercise.audio.media_id??''} onChange={e=>changePupilExercise(exercise.key,{audio:{...exercise.audio!,media_id:e.target.value||null}})}><option value="">未提供原音（此题未验证）</option>{exercise.audio.media_id&&!audioFiles.some(file=>file.id===exercise.audio!.media_id)&&<option value={exercise.audio.media_id}>已保存原音暂不可用，请重选</option>}{audioFiles.map(file=><option key={file.id} value={file.id}>{file.name} · {Math.ceil(file.size/1024)} KB · {file.id.slice(0,8)}</option>)}</select></label>
          {exercise.audio.media_id&&<audio key={exercise.audio.media_id} src={'/api/family/library/media/'+encodeURIComponent(exercise.audio.media_id)+'/content'} controls preload="metadata" style={{width:'100%'}} aria-label="试听课堂原题原音"/>}
          <small>原题编号与短语须包含该题印刷音轨（如 1.05 或 Track 3）。请核对实际录音，未获得时只跳过本题；不能用 Momo 配音代替。</small>
        </div>}
        <label className="sfb-check"><input type="checkbox" checked={exercise.confirm_reviewed} onChange={e=>{setPupilExercises(old=>old.map(item=>item.key===exercise.key?{...item,confirm_reviewed:e.target.checked}:item));setReviewed(false);}}/>我已核对这道课堂原题、提示及原音要求（含尚未提供的情况）。</label>
        <button type="button" className="secondary" onClick={()=>{setPupilExercises(old=>old.filter(item=>item.key!==exercise.key));setReviewed(false);}}>移除课堂原题 {index+1}</button>
      </fieldset>)}
      <button type="button" className="secondary" disabled={busy||pupilExercises.length>=12} onClick={()=>{setPupilExercises(old=>[...old,newExercise(old.at(-1)?.page??pupil.first_page)]);setReviewed(false);}}>添加学生用书课堂原题</button>
    </details>
    <details><summary>原书词汇讲解（可选，{vocabulary.length} 条）</summary>
      <p>选择学生用书实际出现的词或短语，填写家长核对的简短英语解释。孩子只在这张原页请 Momo 讲解，不改变原书、题目或成绩。</p>
      {vocabulary.map((note,index)=><fieldset key={index} className="sfb-form" disabled={busy}><legend>词汇 {index+1}</legend>
        <label>词汇原书 PDF 页码<select value={note.page} onChange={e=>{setVocabulary(old=>old.map((n,i)=>i===index?{...n,page:Number(e.target.value)}:n));setReviewed(false);}}>
          {Array.from({length:pupil.last_page-pupil.first_page+1},(_,i)=>pupil.first_page+i).map(page=><option key={page} value={page}>{page}</option>)}</select></label>
        <details><summary>查看词汇所在原页</summary><img loading="lazy" src={'/api/family/library/readers/'+pupil.reader_id+'/page/'+note.page} alt="词汇原书页" style={{maxWidth:'100%',maxHeight:'48vh',objectFit:'contain'}}/></details>
        <label>原书词或短语<input value={note.phrase} maxLength={64} onChange={e=>{setVocabulary(old=>old.map((n,i)=>i===index?{...n,phrase:e.target.value}:n));setReviewed(false);}}/></label>
        <label>Momo 英语解释<textarea value={note.explanation} maxLength={160} onChange={e=>{setVocabulary(old=>old.map((n,i)=>i===index?{...n,explanation:e.target.value}:n));setReviewed(false);}}/></label>
        <button type="button" className="secondary" onClick={()=>{setVocabulary(old=>old.filter((_,i)=>i!==index));setReviewed(false);}}>移除词汇 {index+1}</button>
      </fieldset>)}
      <button type="button" className="secondary" disabled={busy||vocabulary.length>=20||vocabulary.length>=4*(pupil.last_page-pupil.first_page+1)} onClick={()=>{
        const page=Array.from({length:pupil.last_page-pupil.first_page+1},(_,i)=>pupil.first_page+i).find(p=>vocabulary.filter(n=>n.page===p).length<4);
        if(page!==undefined){setVocabulary(old=>[...old,{page,phrase:'',explanation:''}]);setReviewed(false);}
      }}>添加原书词汇</button>
    </details>
    <details><summary>学生用书原音（按原页选择，可选）</summary>
      <p>只记录对应书页的真实音轨；未取得的原音标记为未验证，不影响原书带读。音轨需先在「我的素材」上传。</p>
      {Array.from({length:pupil.last_page-pupil.first_page+1},(_,i)=>pupil.first_page+i).map(page=>{
        const audio=pupilAudio[page];
        function change(value:AudioRequirement|undefined){setPupilAudio(old=>{const next={...old};if(value)next[page]=value;else delete next[page];return next;});setReviewed(false);}
        return <fieldset key={page} className="sfb-form" disabled={busy}><legend>学生用书 PDF 第 {page} 页</legend>
          <label className="sfb-check"><input type="checkbox" checked={!!audio} onChange={e=>change(e.target.checked?{track_label:'',media_id:null}:undefined)}/>本页需要原版音频</label>
          {audio&&<><details><summary>核对本页原音标识</summary><img loading="lazy" src={'/api/family/library/readers/'+pupil.reader_id+'/page/'+page} alt="学生用书原页" style={{maxWidth:'100%',maxHeight:'48vh',objectFit:'contain'}}/></details>
            <label>学生用书印刷音轨标识<input required maxLength={80} value={audio.track_label} onChange={e=>change({...audio,track_label:e.target.value})}/></label>
            <label>学生用书对应原音<select value={audio.media_id??''} onChange={e=>change({...audio,media_id:e.target.value||null})}><option value="">未提供原音（保留阅读）</option>{audio.media_id&&!audioFiles.some(file=>file.id===audio.media_id)&&<option value={audio.media_id}>已保存原音暂不可用，请重选</option>}{audioFiles.map(file=><option key={file.id} value={file.id}>{file.name} · {Math.ceil(file.size/1024)} KB · {file.id.slice(0,8)}</option>)}</select></label>
            {audio.media_id&&<audio key={audio.media_id} src={'/api/family/library/media/'+encodeURIComponent(audio.media_id)+'/content'} controls preload="metadata" style={{width:'100%'}} aria-label="试听学生用书原音"/>}
          </>}
        </fieldset>;
      })}
    </details>
    <UnitObjectPicker key={'objects-'+detail.id} readerId={pupil.reader_id} first={pupil.first_page} last={pupil.last_page}
      selected={unitObjects} disabled={busy||mediaResolving} onChange={items=>{setUnitObjects(items);setReviewed(false);}}/>
    <UnitMediaPicker key={detail.id} first={pupil.first_page} last={pupil.last_page}
      files={mediaFiles} selected={unitMedia} disabled={busy} onResolving={setMediaResolving} onChange={items=>{setUnitMedia(items);setReviewed(false);}}/>
    </section>
    <section hidden={!visible('workbook')} className="sfb-prep-part" aria-label="原练习册">
    <h4>原练习册活动（按出现顺序，未评分）</h4>
    <p>Momo 陪孩子做实际原题，绘画、手写和操作题保持原样。只记录尝试，不自动评分。</p>
    <WorkbookCandidatePicker manifestId={detail.id} digest={detail.digest} sha={workbook.sha256} readerId={workbook.reader_id}
      first={workbook.first_page} last={workbook.last_page} exercises={exercises} disabled={editingBlocked}
      onChange={items=>{setExercises(items);setReviewed(false);}}/>
    {exercises.map((exercise,index)=><fieldset key={exercise.key} className="sfb-form" disabled={busy}>
      <legend>原练习册第 {index+1} 题</legend>
      <label>练习册 PDF 页码<input type="number" min={workbook.first_page} max={workbook.last_page} required value={exercise.page} onChange={e=>changeExercise(exercise.key,{page:Number(e.target.value),scan_region:undefined})}/></label>
      <label>该题印刷页码（如有）<input type="number" min={1} max={9999} value={exercise.printed_page??''} onChange={e=>changeExercise(exercise.key,{printed_page:e.target.value?Number(e.target.value):null})}/></label>
      <WorkbookPagePreview readerId={workbook.reader_id} readerSha={workbook.sha256} page={exercise.page} onSelect={label=>changeExercise(exercise.key,{label})} region={exercise.scan_region} onRegion={scan_region=>changeExercise(exercise.key,{scan_region})}/>
      <label>原题编号与短语（从该页复制）<input required maxLength={160} value={exercise.label} onChange={e=>changeExercise(exercise.key,{label:e.target.value})}/></label>
      <label>Momo 的一条英语提示（家长核对）<textarea required maxLength={160} value={exercise.hint} onChange={e=>changeExercise(exercise.key,{hint:e.target.value})}/></label>
      <label className="sfb-check"><input type="checkbox" checked={!!exercise.audio}
        onChange={e=>changeExercise(exercise.key,{audio:e.target.checked?{track_label:'',media_id:null}:undefined})}/>这道原题需要原版音频</label>
      {exercise.audio&&<div className="sfb-form">
        <label>原页印刷音轨标识<input required maxLength={80} value={exercise.audio.track_label}
          onChange={e=>changeExercise(exercise.key,{audio:{...exercise.audio!,track_label:e.target.value}})}/></label>
        <label>已拥有的对应原音<select value={exercise.audio.media_id??''}
          onChange={e=>changeExercise(exercise.key,{audio:{...exercise.audio!,media_id:e.target.value||null}})}>
          <option value="">未提供原音（此题保持未验证）</option>
          {exercise.audio.media_id&&!audioFiles.some(file=>file.id===exercise.audio!.media_id)&&<option value={exercise.audio.media_id}>已保存原音暂不可用，请重选</option>}
          {audioFiles.map(file=><option key={file.id} value={file.id}>{file.name} · {Math.ceil(file.size/1024)} KB · {file.id.slice(0,8)}</option>)}
        </select></label>
        {exercise.audio.media_id&&<audio key={exercise.audio.media_id} src={'/api/family/library/media/'+encodeURIComponent(exercise.audio.media_id)+'/content'} controls preload="metadata" style={{width:'100%'}} aria-label="试听已选原音"/>}
        <small>请核对印刷音轨及对应文件（从「我的素材」上传 WAV/MP3）。不使用 Momo 配音、转写或其他音频代替；缺失时只跳过此题。</small>
      </div>}
      <label className="sfb-check"><input type="checkbox" required checked={exercise.confirm_reviewed} onChange={e=>confirmExercise(exercise.key,e.target.checked)}/>我核对了练习册实际题号、原文与提示。</label>
      {exercise.audio&&<small>勾选上面的核对项即确认这道题所需原音及其绑定（或原音尚未提供）。</small>}
      {exercises.length>1&&<button type="button" className="secondary" onClick={()=>removeExercise(exercise.key)}>移除第 {index+1} 题</button>}
    </fieldset>)}
    <button type="button" className="secondary" disabled={busy||exercises.length>=12} onClick={addExercise}>添加下一道原题</button>
    <small>已选择 {exercises.length} / 12 道原题，不代表已覆盖整本练习册。</small>
    </section>
    <section hidden={!visible('review')} className="sfb-prep-part" aria-label="核对并准备">
      <div className="sfb-prep-overview">
        <h4>本次课堂编排</h4>
        <strong>{objective.trim()||'学习目标尚未填写'}</strong>
        <ol>
          <li><strong>原书共读 · {pupil.last_page-pupil.first_page+1} 页</strong><small>按固定 PDF 页码顺序；{pupil.coverage==='partial'?'部分范围':'家长核对的范围'}。学生用书原音 {Object.keys(pupilAudio).length} 项（未提供原音可跳过）。</small></li>
          {vocabulary.length>0&&<li><strong>原书词汇讲解 · {vocabulary.length} 条</strong><small>在对应原页按需讲解，不计分。</small></li>}
          {!!pupilExercises.length&&<li><strong>学生用书课堂原题 · {pupilExercises.length} 道</strong><small>每页带读之后、理解检查之前；原题尝试不计分。独立听力 {pupilExercises.filter(e=>e.audio).length} 道。</small></li>}
          <li><strong>阅读理解 · {checks.length} 道</strong><small>在对应原页带读之后穿插独立选择题，依据仍需核对。</small></li>
          {!!unitObjects.length&&<li><strong>原书实物互动 · {unitObjects.length} 项</strong><small>本地设备看见目标的独立观察，不计分，不上传画面。</small></li>}
          <li><strong>家庭补充素材 · {companionSteps(unitMedia)} 步</strong><small>在指定原页及其理解题之后查看/播放，不是出版社原题、不计分。</small></li>
          <li><strong>原练习册 · {exercises.length} 道</strong><small>读完全书选定范围再做原题；纸面尝试不评分。</small></li>
        </ol>
        <details><summary>查看原页顺序与所有题目</summary>
          {Array.from({length:pupil.last_page-pupil.first_page+1},(_,i)=>pupil.first_page+i).map(page=><article key={page}>
            <strong>PDF {page} · 原书共读</strong>
            {pupilAudio[page]&&<small>学生用书原音：{pupilAudio[page].track_label||'待填写'}{pupilAudio[page].media_id?'':'（未提供）'}</small>}
            {vocabulary.filter(n=>n.page===page).map((n,i)=><div key={'vocab-'+i} className="sfb-prep-timeline-item"><strong>原页词汇：{n.phrase||'尚未填写'}</strong><p lang="en">{n.explanation||'尚未填写解释'}</p></div>)}
            {pupilExercises.filter(exercise=>exercise.page===page).map(exercise=><div key={exercise.key} className="sfb-prep-timeline-item"><strong>学生用书课堂原题（未评分）</strong><p lang="en">{exercise.label||"尚未填写原题"}</p><small>提示：{exercise.hint||"未填"} · {exercise.confirm_reviewed?"本次已核对":"尚未核对"}{exercise.audio?" · 原音 "+(exercise.audio.track_label||"待填写")+(exercise.audio.media_id?"":"（未提供）"):""}</small></div>)}
            {checks.map((check,index)=>check.page===page&&<div className="sfb-prep-timeline-item" key={check.key}>
              <strong>理解题 {index+1}</strong><p lang="en">{check.question||'尚未填写问题'}</p>
              <small>正确：{check.correct||'未填'} · 其他：{check.alternate||'未填'} · 原页证据：{check.evidence||'未填'}</small>
            </div>)}
            {unitObjects.filter(item=>item.page===page).map(item=><div key={'object-'+item.page} className="sfb-prep-timeline-item"><strong>原页实物互动（不计分）</strong><p lang="en">Show me the {unitObjectWords[item.target]}.</p></div>)}
            {unitMedia.filter(item=>item.page===page).map(item=><div className="sfb-prep-timeline-item" key={item.page}><strong>家庭补充素材</strong><p lang="en">{item.label}</p><small>固定版本 {item.sha256.slice(0,12)} · 不计分</small>
              {item.scenes?.map(scene=><p key={scene.frame_sha} lang="en">{(scene.at_ms/1000).toFixed(3)}s · {scene.description}</p>)}
              {voiceRefs(item).map((ref,i)=><p key={ref.id}>固定原音审核版本 {ref.digest.slice(0,12)} · 第 {i+1} 段 · 只播放所选音轨片段，不计分</p>)}
              {item.captions?.cues.map(c=><p key={c.index} lang="en">原字幕 {(c.start_ms/1000).toFixed(3)}–{(c.end_ms/1000).toFixed(3)}s · {c.text}</p>)}</div>)}
          </article>)}
          <h4>读完原书后 · 配套练习</h4>
          {exercises.map((exercise,index)=><article key={exercise.key}><strong>原题 {index+1} · PDF {exercise.page}</strong><p lang="en">{exercise.label||'尚未填写原题'}</p><small>提示：{exercise.hint||'未填'} · {exercise.confirm_reviewed?'本次已核对':'尚未核对'}{exercise.audio?' · 原音 '+(exercise.audio.track_label||'待填写')+(exercise.audio.media_id?'':'（未提供）'):''}</small></article>)}
        </details>
        {!complete&&<div role="status" className="sfb-prep-issues"><strong>还需完成以下内容</strong>{prepSteps.slice(0,3).map(part=>{
          if(part==='review'||issues[part].length===0)return null;
          return <div key={part}><button type="button" className="secondary" disabled={editingBlocked} onClick={()=>navigate(part)}>返回{prepLabels[part]}</button><ul>{issues[part].map(message=><li key={message}>{message}</li>)}</ul></div>;
        })}</div>}
      </div>
      <label className="sfb-check"><input type="checkbox" required checked={reviewed} disabled={busy} onChange={e=>setReviewed(e.target.checked)}/>我核对了原书理解题、选定原页和原练习册活动。</label>
    {!!pupilExercises.length&&<small>同时确认学生用书课堂原题无需原音；仅记录纸面尝试，不作为理解题或课后原练习册成绩。</small>}
    {vocabulary.length>0&&<small>同时确认这些词汇确实位于所选原页；英语解释是家长审核的补充内容，不是出版社原文或标准答案。</small>}
    {unitObjects.length>0&&<small>同时确认原页实物词；孩子可选择本地摄像头，不上传画面、随时跳过。</small>}
    {unitMedia.length>0&&<small>同时确认有权使用所选家庭补充素材，并核对插入原页及 Momo 提示；不将其作为出版社原件或计分题。</small>}
    {Object.keys(pupilAudio).length>0&&<small>以上确认亦包括每个学生用书原音与原页的对应关系，或原音未提供。</small>}
      <p><small>准备仅生成待确认任务，不会立即发布课堂；重新打开草稿需再次核对。</small></p>
      <button type="submit" disabled={editingBlocked||draftConflict||!reviewed||!complete}>{pendingPrepareId?'重试本次准备':'准备原书与练习册课堂'}</button>
    </section>
    {!showAll&&step!=='review'&&issues[step].length>0&&<div className="sfb-prep-issues"><small>{issues[step][0]}</small></div>}
    <div className="sfb-prep-bottom">
      {!showAll&&stepIndex>0&&<button type="button" className="secondary" disabled={editingBlocked} onClick={()=>navigate(prepSteps[stepIndex-1])}>上一步</button>}
      {!showAll&&stepIndex<prepSteps.length-1&&<button type="button" disabled={editingBlocked} onClick={()=>navigate(prepSteps[stepIndex+1])}>下一步：{prepLabels[prepSteps[stepIndex+1]]}</button>}
      <button type="button" className="secondary" disabled={editingBlocked||draftRevision===null||!dirty||draftConflict} onClick={()=>void saveDraft()}>保存当前草稿</button>
      {pendingPrepareId&&<button type="button" className="secondary" disabled={editingBlocked} onClick={()=>void checkPreparation()}>查询上次准备任务</button>}
    </div>
    <small>{draftConflict?'请先读取服务器草稿。':dirty?'尚有未保存内容。':draftRevision&&draftRevision>0?'当前内容已保存。':'可先保存未完成的草稿。'}</small>
    {error&&<p role="alert" className="sfb-alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
    {prepareNotice&&<p role="status">{prepareNotice}</p>}
  </form>;
}
