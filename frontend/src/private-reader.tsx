import {readerOcrTarget,ocrConsent,ocrRequest,ocrResponseMatches,type ReaderOcrTarget} from './reader-ocr-target';
import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {UnitSources} from './unit-sources';
import {readPrepareLocator,writePrepareLocator,clearPrepareLocator,sameReviewedBrief,sameDraftRange,type DraftRange,type PrepareOperation} from './paired-prepare';
import {readerDraftPacket,readerDraftSignature,readerDraftReceiptMatches,restoreReaderDraft,readerRangeKey,inReaderRange,type ReaderDraftReceipt,type ReaderDraftList,type ReaderDraftSummary,type ReaderDraftSnapshot} from './reader-draft';
import {newReadingCheck,readingCheckPayload,readingChecksInOrder,MAX_READING_CHECKS,type ReadingCheck as Question,type ReadingCheckDraft} from './reader-checks';

type Reader={id:string;title:string;page_count:number;sha256:string};
type PreparationScope={key:string;operation:PrepareOperation|null;inFlight:boolean};
type PreparationReceipt={id:string;status:string};
const emptyQuestion=(page:number):Question=>({page,question:'',correct:'',alternate:'',evidence:''});
const root='family/library/readers';

function ReviewQuestion({label,value,change,min=1,max,disabled}:{label:string;value:Question;change:(value:Question)=>void;min?:number;max:number;disabled:boolean}){
  return <fieldset className="sfb-form" disabled={disabled}><legend>{label}（家长审核的补充题）</legend>
    <label>依据原书页<input type="number" min={min} max={max} value={value.page} required onChange={e=>change({...value,page:Number(e.target.value)})}/></label>
    <label>英语问题<input maxLength={160} required value={value.question} onChange={e=>change({...value,question:e.target.value})}/></label>
    <label>正确选项<input maxLength={160} required value={value.correct} onChange={e=>change({...value,correct:e.target.value})}/></label>
    <label>其他选项<input maxLength={160} required value={value.alternate} onChange={e=>change({...value,alternate:e.target.value})}/></label>
    <label>原书证据（复制该页的短语，最多 160 字符）<textarea maxLength={160} required value={value.evidence} onChange={e=>change({...value,evidence:e.target.value})}/></label>
  </fieldset>;
}
export function PrivateReader({onQueued,manifestSelection}:{onQueued:()=>Promise<void>;manifestSelection?:{id:string;nonce:string}|null}) {
  const [readers,setReaders]=useState<Reader[]>([]),[selected,setSelected]=useState('');
  const [file,setFile]=useState<File|null>(null),[title,setTitle]=useState(''),[rights,setRights]=useState(false);
  const [unit,setUnit]=useState(''),[objective,setObjective]=useState(''),[first,setFirst]=useState(1),[last,setLast]=useState(1);
  const [checks,setChecks]=useState<ReadingCheckDraft[]>(()=>[newReadingCheck(1)]),[homework,setHomework]=useState<Question>(emptyQuestion(1));
  const [reviewed,setReviewed]=useState(false),[working,setBusy]=useState(false),[error,setError]=useState('');
  const [suggestionScope,setSuggestionScope]=useState<'local'|'hosted'|null>(null),[sharing,setSharing]=useState(false);
  const [dailySuggestions,setDailySuggestions]=useState(3),[suggestionCount,setSuggestionCount]=useState(1);
  const [suggestionNotice,setSuggestionNotice]=useState('');
  const [preview,setPreview]=useState(1),[excerpt,setExcerpt]=useState('');
  const [textOrigin,setTextOrigin]=useState<'pdf_text'|'scan_unreviewed'|'guardian_reviewed_scan'|null>(null);
  const [scanDraft,setScanDraft]=useState(''),[scanReviewed,setScanReviewed]=useState(false);
  const [ocrTarget,setOcrTarget]=useState<ReaderOcrTarget|null>(null);
  const reader=readers.find(x=>x.id===selected);
  const checksOrdered=readingChecksInOrder(checks,first,last);
  const prepareKey=reader?'sfb-reader-prepare:'+reader.id+':'+reader.sha256:null;
  const preparation=useRef<PreparationScope|null>(null);
  const [pendingPrepareId,setPendingPrepareId]=useState<string|null>(null);
  const [prepareNotice,setPrepareNotice]=useState('');
  const [preparing,setPreparing]=useState(false);
  const [draftBusy,setDraftBusy]=useState(false);
  const [draftList,setDraftList]=useState<ReaderDraftSummary[]>([]);
  const [draftSnapshot,setDraftSnapshot]=useState<ReaderDraftSnapshot|null>(null);
  const [draftNotice,setDraftNotice]=useState('');
  const [conflictRange,setConflictRange]=useState<string|null>(null);
  const range={first,last};
  const rangeKey=readerRangeKey(range);
  const draftPacket=readerDraftPacket(unit,objective,checks,homework);
  const draftSignature=JSON.stringify(draftPacket);
  const draftMatches=sameDraftRange(draftSnapshot?.range,range);
  const draftDirty=!draftMatches||draftSnapshot?.signature!==draftSignature;
  const draftRevision=draftMatches?draftSnapshot?.revision??0:0;
  const draftConflict=conflictRange===rangeKey;
  const draftKnownElsewhere=!draftMatches&&draftList.some(item=>item.first_page===first&&item.last_page===last);
  const draftRangeValid=!!reader&&inReaderRange(range,reader.page_count);
  const draftPagesValid=draftRangeValid&&[...checks,homework].every(q=>inReaderRange({first:q.page,last:q.page},last)&&q.page>=first);
  const busy=working||preparing||draftBusy;
  const active=(scope:PreparationScope)=>preparation.current===scope;
  function clearOperation(scope:PreparationScope,op:PrepareOperation){
    if(!active(scope)||scope.operation!==op)return;
    clearPrepareLocator(scope.key,op.id);scope.operation=null;setPendingPrepareId(null);
  }
  async function confirmed(scope:PreparationScope,op:PrepareOperation,receipt:PreparationReceipt){
    if(receipt.id!==op.id||!['queued','running','succeeded','failed'].includes(receipt.status))throw new Error('invalid job receipt');
    if(!active(scope)||scope.operation!==op)return;
    setReviewed(false);setSharing(false);setError('');
    setPrepareNotice(receipt.status==='failed'?'已确认原书准备任务。任务失败，可在课程列表重试该任务。':'已确认原书准备任务，确认课程后才可上课。');
    try{await onQueued();clearOperation(scope,op);}
    catch{if(active(scope))setPrepareNotice('原书准备任务已确认，列表暂未刷新。请查询上次任务，不要重复创建。');}
  }
  async function reconcile(scope:PreparationScope,op:PrepareOperation):Promise<'found'|'missing'|'unknown'>{
    try{
      const job=await familyRequest<PreparationReceipt>('family/authoring-jobs/'+op.id);
      await confirmed(scope,op,job);return 'found';
    }catch(e){
      const missing=e instanceof Error&&e.message==='404';
      if(active(scope))setPrepareNotice(missing?'本次原书准备尚未确认。请重新核对，需要时使用原编号重试。':
        '本次原书准备尚未确认，暂时无法查询。请查询上次任务，不要重复创建。');
      return missing?'missing':'unknown';
    }
  }
  async function checkPreparation(scope:PreparationScope){
    if(!active(scope)||scope.inFlight||!scope.operation)return;
    const op=scope.operation;scope.inFlight=true;setPreparing(true);
    try{await reconcile(scope,op);}
    finally{scope.inFlight=false;if(active(scope))setPreparing(false);}
  }
  useEffect(()=>{
    if(!prepareKey){preparation.current=null;setPendingPrepareId(null);setPrepareNotice('');setPreparing(false);return;}
    const saved=readPrepareLocator(prepareKey);
    const scope:PreparationScope={key:prepareKey,operation:saved?{...saved,signature:null}:null,inFlight:false};
    preparation.current=scope;setPendingPrepareId(saved?.id??null);setPrepareNotice('');setPreparing(false);
    if(saved)void checkPreparation(scope);
    return()=>{if(active(scope))preparation.current=null;};
  },[prepareKey]);

  async function prepareReader(){
    const scope=preparation.current;
    if(busy||!reader||!scope||scope.key!==prepareKey||scope.inFlight||!reviewed||!checksOrdered||draftConflict)return;
    const packet={reader_id:reader.id,title:unit,objective,first_page:first,last_page:last,
      ...readingCheckPayload(checks),homework,confirm_reviewed:true};
    const signature=JSON.stringify(packet);
    scope.inFlight=true;setPreparing(true);setError('');setPrepareNotice('');setReviewed(false);
    let op=scope.operation;
    const firstAttempt=op===null;
    try{
      if(op){
        const state=await reconcile(scope,op);
        if(state!=='missing'||!active(scope))return;
        if(!sameReviewedBrief(op,signature,sameDraftRange(op.draftRange,range)?draftRevision:null,draftDirty)&&!window.confirm(
          '无法确认当前内容与上次完全一致。仅用原编号提交已重新核对的内容；已有任务不会被覆盖。确定继续？'
        ))return;
        op.signature=signature;
      }else{
        op={id:crypto.randomUUID(),savedRevision:null,signature};scope.operation=op;setPendingPrepareId(op.id);
      }
      op.savedRevision=!draftDirty&&draftRevision>0?draftRevision:null;
      op.draftRange=op.savedRevision!==null?{...range}:undefined;
      writePrepareLocator(scope.key,op);
      try{
        const job=await familyRequest<PreparationReceipt>('family/reader-authoring-jobs','POST',{request_id:op.id,...packet});
        await confirmed(scope,op,job);
      }catch(e){
        const code=e instanceof Error?e.message:'';
        const state=await reconcile(scope,op);
        if(firstAttempt&&state==='missing'&&active(scope)&&['422','409','404','403','429'].includes(code)){
          clearOperation(scope,op);setPrepareNotice('');
          setError(code==='422'?'请核对完整单元范围、原页证据和不同题目；扫描页须逐页校对。':
            code==='409'?'原书版本缺失或损坏，请恢复相同原件。':
            code==='429'?'家庭课程准备数量已达上限，请稍后重试。':'当前来源或权限不可用，请重新核对。');
        }
      }
    }finally{scope.inFlight=false;if(active(scope))setPreparing(false);}
  }

  async function load(){const value=await familyRequest<{items:Reader[]}>(root);setReaders(value.items);setSelected(old=>value.items.some(x=>x.id===old)?old:value.items[0]?.id||'');}
  useEffect(()=>{void load().catch(()=>setError('暂时无法读取原书列表。'));
    void familyRequest<{available:boolean;scope:'local'|'hosted'|null;daily_limit:number}>(root+'/suggestion-capability')
      .then(r=>{setSuggestionScope(r.available?r.scope:null);setDailySuggestions(r.daily_limit);}).catch(()=>setSuggestionScope(null));
    void familyRequest<{available:boolean;target?:unknown}>(root+'/ocr-capability').then(r=>setOcrTarget(readerOcrTarget(r))).catch(()=>setOcrTarget(null));
  },[]);
  function applySavedDraft(source:Reader,selectedRange:DraftRange,receipt:ReaderDraftReceipt){
    if(!readerDraftReceiptMatches(receipt,source,selectedRange))throw new Error('409');
    if(!receipt.draft){
      setDraftNotice('此范围尚无已保存草稿，当前输入保留。');
      setDraftSnapshot({range:selectedRange,revision:0,signature:''});setConflictRange(null);setReviewed(false);setSharing(false);return;
    }
    const restored=restoreReaderDraft(receipt.draft);
    setFirst(selectedRange.first);setLast(selectedRange.last);setPreview(selectedRange.first);
    setUnit(restored.title);setObjective(restored.objective);setChecks(restored.checks);setHomework(restored.homework);
    setReviewed(false);setSharing(false);setConflictRange(null);
    setDraftSnapshot({range:selectedRange,revision:receipt.revision,signature:readerDraftSignature(receipt.draft)});
    const summary={first_page:selectedRange.first,last_page:selectedRange.last,revision:receipt.revision,
      title:restored.title,updated_at:receipt.updated_at??''};
    setDraftList(old=>old.some(item=>item.first_page===selectedRange.first&&item.last_page===selectedRange.last)
      ?old.map(item=>item.first_page===selectedRange.first&&item.last_page===selectedRange.last?summary:item):[summary,...old]);
    setDraftNotice('已读取备课草稿，请重新核对原页与题目；尚未准备或发布课程。');
  }
  function draftPath(source:Reader,selectedRange:DraftRange){
    return root+'/'+source.id+'/drafts/'+selectedRange.first+'/'+selectedRange.last;
  }
  useEffect(()=>{
    setDraftList([]);setDraftSnapshot(null);setConflictRange(null);setDraftNotice('');setDraftBusy(false);
    if(!reader)return;
    const initialChecks=[newReadingCheck(1)],initialHomework=emptyQuestion(reader.page_count);
    setFirst(1);setLast(reader.page_count);setPreview(1);setUnit(reader.title);setReviewed(false);
    setChecks(initialChecks);setHomework(initialHomework);setObjective('');setSharing(false);setSuggestionCount(1);setSuggestionNotice('');
    setDraftSnapshot({range:{first:1,last:reader.page_count},revision:0,
      signature:JSON.stringify(readerDraftPacket(reader.title,'',initialChecks,initialHomework))});
    if(!prepareKey)return;
    const pending=readPrepareLocator(prepareKey);
    let live=true;setDraftBusy(true);
    void (async()=>{
      try{
        const list=await familyRequest<ReaderDraftList>(root+'/'+reader.id+'/drafts');
        if(list.reader_id!==reader.id||list.source_sha256!==reader.sha256||!Array.isArray(list.items)||
          list.items.some(x=>!inReaderRange({first:x.first_page,last:x.last_page},reader.page_count)||!Number.isSafeInteger(x.revision)||x.revision<1))
          throw new Error('409');
        if(!live)return;
        setDraftList(list.items);
        const saved=list.items.find(x=>sameDraftRange(pending?.draftRange,{first:x.first_page,last:x.last_page}))??list.items[0];
        if(saved){
          const selectedRange={first:saved.first_page,last:saved.last_page};
          const receipt=await familyRequest<ReaderDraftReceipt>(draftPath(reader,selectedRange));
          if(live)applySavedDraft(reader,selectedRange,receipt);
        }
      }catch{if(live)setDraftNotice('暂时无法读取原书草稿，可继续手动填写后重试；不会覆盖已有草稿。');}
      finally{if(live)setDraftBusy(false);}
    })();
    return()=>{live=false;};
  },[prepareKey]);
  async function saveReaderDraft(){
    const scope=preparation.current;
    if(busy||!reader||!scope||scope.key!==prepareKey||!draftDirty||!draftPagesValid||draftConflict||draftKnownElsewhere)return;
    setDraftBusy(true);setDraftNotice('');
    try{
      const receipt=await familyRequest<ReaderDraftReceipt>(draftPath(reader,range),'PUT',{
        source_sha256:reader.sha256,expected_revision:draftRevision,draft:draftPacket});
      if(!readerDraftReceiptMatches(receipt,reader,range)||!receipt.draft||receipt.revision<Math.max(1,draftRevision)||receipt.revision>draftRevision+1||readerDraftSignature(receipt.draft)!==draftSignature)throw new Error('409');
      if(!active(scope))return;
      setDraftSnapshot({range:{...range},revision:receipt.revision,signature:readerDraftSignature(receipt.draft)});
      setDraftList(old=>[{first_page:first,last_page:last,revision:receipt.revision,title:receipt.draft?.title??unit,updated_at:receipt.updated_at??''},
        ...old.filter(item=>item.first_page!==first||item.last_page!==last)]);
      setConflictRange(null);setDraftNotice('备课草稿已保存，可在另一设备继续；没有准备或发布课程。');
    }catch(e){
      if(!active(scope))return;
      const code=e instanceof Error?e.message:'';
      if(code==='409')setConflictRange(rangeKey);
      setDraftNotice(code==='409'?'保存冲突：另一设备已有新草稿。保留本次输入，请核对后读取服务器版本。':
        code==='422'?'草稿题目页码必须在当前单元范围内。':'暂未确认保存，当前输入保留，可重试。');
    }finally{if(active(scope))setDraftBusy(false);}
  }
  async function readReaderDraft(selectedRange:DraftRange){
    const scope=preparation.current;
    if(busy||!reader||!scope||scope.key!==prepareKey||!inReaderRange(selectedRange,reader.page_count)||
      (draftDirty&&!window.confirm('读取服务器草稿会替换当前未保存的输入。确定继续？')))return;
    setDraftBusy(true);setDraftNotice('');
    try{
      const receipt=await familyRequest<ReaderDraftReceipt>(draftPath(reader,selectedRange));
      if(active(scope))applySavedDraft(reader,selectedRange,receipt);
    }catch{if(active(scope))setDraftNotice('读取草稿失败，保留当前输入。');}
    finally{if(active(scope))setDraftBusy(false);}
  }
  useEffect(()=>{setSharing(false);setReviewed(false);setSuggestionNotice('');},[first,last]);
  useEffect(()=>{setExcerpt('');setTextOrigin(null);setScanDraft('');setScanReviewed(false);if(!reader)return;let live=true;
    void familyRequest<{text:string;origin?:'pdf_text'|'scan_unreviewed'|'guardian_reviewed_scan'}>(root+'/'+reader.id+'/text/'+preview).then(r=>{if(live){
      setExcerpt(r.text);setTextOrigin(r.origin||'pdf_text');setScanDraft(r.text);
    }})
      .catch(()=>{if(live)setExcerpt('当前页文字不可用或内容过长，暂不能为该页准备共读。');});
    return()=>{live=false};
  },[reader?.id,preview]);
  async function run(fn:()=>Promise<void>){if(busy)return;setBusy(true);setError('');
    try{await fn();}catch(e){const code=e instanceof Error?e.message:'';
      setError(code==='422'?'请核对 PDF、完整单元范围、原页证据和不同的题目（理解题按原页顺序）。扫描页须逐页校对，超长页面暂不支持共读。':
               code==='413'?'PDF 最大 8 MB。':code==='429'?'家庭资料、课程或每日解析/建议数量已达上限，或有请求正在处理。':
               code==='409'?'原书版本文件缺失或损坏，请恢复相同原件。':
               code==='503'?'当前环境的 AI 建议或本地 OCR 未启用，可继续手动准备。':
               code==='502'?'AI 的题目未通过原页证据验证。请手动核对并填写。':'操作未完成，请重试。');
    }finally{setBusy(false);}
  }
  return <section className="sfb-private-reader" aria-label="私有原书完整单元">
    <span className="sfb-kicker">01 · 原书</span><h3>使用自己有权使用的原书 PDF</h3><p>上传后选择完整单元的真实页码。默认原页与文字只在本家庭使用。只有主动授权下方的 AI 建议，才发送选定单元的有限文字；私有原书与孩子档案不上传。理解题与课后练习需家长核对，并非出版社原配习题。</p>
    <form className="sfb-form" onSubmit={e=>{e.preventDefault();if(!file)return;void run(async()=>{
      const body=new FormData();body.append('file',file);body.append('title',title);body.append('rights',String(rights));
      const r=await fetch('/api/'+root,{method:'POST',body,cache:'no-store'});
      if(!r.ok)throw new Error(String(r.status));
      const uploaded:Reader=await r.json();await load();setSelected(uploaded.id);setFile(null);setTitle('');setRights(false);
    })}}>
      <label>教材名<input value={title} required maxLength={100} onChange={e=>setTitle(e.target.value)}/></label>
      <label>原书 PDF（最多 8 MB / 40 页）<input type="file" accept="application/pdf,.pdf" required onChange={e=>setFile(e.target.files?.[0]||null)}/></label>
      <label className="sfb-check"><input type="checkbox" checked={rights} required onChange={e=>setRights(e.target.checked)}/>我有权为本家庭使用此文件。</label>
      <button disabled={busy||!file||!rights}>上传授权原书</button>
    </form>
    {!!readers.length&&<label>选择已上传原书<select disabled={busy} value={selected} onChange={e=>{
      if(!draftDirty||window.confirm('切换原书会离开当前未保存的备课内容。确定继续？'))setSelected(e.target.value);
    }}>{readers.map(x=><option key={x.id} value={x.id}>{x.title} · {x.page_count} 页</option>)}</select></label>}
    {!!readers.length&&<UnitSources readers={readers} onQueued={onQueued} manifestSelection={manifestSelection}/>}
    {reader&&<>
      <details><summary>核对原页与提取文字</summary>
        <label>预览页码<input type="number" min={1} max={reader.page_count} value={preview} disabled={busy} onChange={e=>setPreview(Math.max(1,Math.min(reader.page_count,Number(e.target.value)||1)))}/></label>
        <img src={'/api/'+root+'/'+reader.id+'/page/'+preview} alt={'原书第 '+preview+' 页'} style={{maxWidth:'100%',maxHeight:'60vh',objectFit:'contain'}}/>
        <p>{excerpt}</p>
        {(textOrigin==='scan_unreviewed'||textOrigin==='guardian_reviewed_scan')&&<section className="sfb-form" aria-label="扫描页文字校对">
          <p>{textOrigin==='guardian_reviewed_scan'?'此页已保存家长校对的文字。修改仅用于此后新建的课程。':'此页没有 PDF 文字层。先对照原页校对文字，再用于完整单元共读。'}</p>
          <p>OCR 草稿可能有误；不支持图画理解。原页和校对文字不会通过此功能发送到外部模型。</p>
          {ocrTarget==='private_server'&&<p>私有试点服务器离线识别 · 非手机本地 · 仅当前家庭上传原页。</p>}
          {ocrTarget&&<button type="button" className="secondary" disabled={busy} onClick={()=>{
            if(!ocrConsent(ocrTarget,preview))return;void run(async()=>{
            const draft=await familyRequest<{text:string;page:number;source_sha256:string;requires_review:boolean;target?:unknown}>(
              root+'/'+reader.id+'/ocr/'+preview,'POST',ocrRequest(ocrTarget));
            if(draft.page!==preview||draft.source_sha256!==reader.sha256||!draft.requires_review||!ocrResponseMatches(ocrTarget,draft))throw new Error('409');
            setScanDraft(draft.text);setScanReviewed(false);setReviewed(false);
          });}}>{ocrTarget==='private_server'?'私有试点服务器识别英文':'本机识别英文'}</button>}
          <label>扫描页校对文字<textarea maxLength={1800} disabled={busy} value={scanDraft} onChange={e=>{setScanDraft(e.target.value);setScanReviewed(false);setReviewed(false);}}/></label>
          <label className="sfb-check"><input type="checkbox" disabled={busy} checked={scanReviewed} onChange={e=>setScanReviewed(e.target.checked)}/>我已逐字对照原页并确认此文字。</label>
          <button type="button" disabled={busy||!scanReviewed||!scanDraft.trim()} onClick={()=>void run(async()=>{
            const stored=await familyRequest<{text:string;origin:'guardian_reviewed_scan';page:number;source_sha256:string}>(
              root+'/'+reader.id+'/scan-text/'+preview,'PUT',{confirm:true,text:scanDraft});
            if(stored.source_sha256!==reader.sha256||stored.page!==preview)throw new Error('409');
            setExcerpt(stored.text);setScanDraft(stored.text);setTextOrigin(stored.origin);setScanReviewed(false);setReviewed(false);
          })}>保存校对文字</button>
        </section>}
      </details>
      <form className="sfb-form" onSubmit={e=>{e.preventDefault();void prepareReader();}}>
        <span className="sfb-kicker">02 · 定义单元</span>
        <section className="sfb-result" aria-label="普通原书备课草稿">
          <strong>原书草稿 {draftRevision>0?'V'+draftRevision:''}</strong>
          <p>{draftBusy?'正在读取或保存草稿。':draftConflict?'当前范围的草稿有版本冲突。':draftKnownElsewhere?'该范围已有另一份草稿，请先读取。':
            draftDirty?'本次输入尚未保存。':draftRevision>0?'当前输入与已保存草稿一致。':'尚未保存，可填写后保存。'}</p>
          <small>按原书 PDF 实际首页、末页独立保存；可以暂存未完成的题目。再次打开时必须重新核对，不保留审核或模型发送许可。</small>
          <div className="actions">
            <button type="button" disabled={busy||!draftDirty||!draftPagesValid||draftConflict||draftKnownElsewhere} onClick={()=>void saveReaderDraft()}>保存原书草稿</button>
            <button type="button" className="secondary" disabled={busy||!draftRangeValid} onClick={()=>void readReaderDraft(range)}>读取当前范围草稿</button>
          </div>
          {!!draftList.length&&<label>打开其他原书草稿<select aria-label="打开其他原书草稿" value="" disabled={busy} onChange={e=>{
            const item=draftList.find(x=>readerRangeKey({first:x.first_page,last:x.last_page})===e.target.value);
            if(item)void readReaderDraft({first:item.first_page,last:item.last_page});
          }}><option value="">选择已保存单元</option>{draftList.map(item=><option key={item.first_page+':'+item.last_page} value={item.first_page+':'+item.last_page}>
            {item.title||'未命名单元'} · 第 {item.first_page}–{item.last_page} 页 · V{item.revision}
          </option>)}</select></label>}
          {draftNotice&&<p role="status">{draftNotice}</p>}
        </section>
        <label>完整单元名称<input required maxLength={100} value={unit} disabled={busy} onChange={e=>{setUnit(e.target.value);setReviewed(false);}}/></label>
        <label>本单元学习目标<textarea required maxLength={160} value={objective} disabled={busy} onChange={e=>{setObjective(e.target.value);setReviewed(false);}}/></label>
        <label>完整单元首页（PDF 实际页码）<input type="number" required min={1} max={reader.page_count} value={first} disabled={busy} onChange={e=>setFirst(Number(e.target.value))}/></label>
        <label>完整单元末页（包括所有正文）<input type="number" required min={first} max={reader.page_count} value={last} disabled={busy} onChange={e=>setLast(Number(e.target.value))}/></label>
        <fieldset className="sfb-form"><legend>AI 建议（可选）</legend>
          <p>为当前完整单元建议学习目标、理解检查和独立补充练习。只使用带 PDF 文字层的页面，扫描页校对文字暂不用于外部 AI 建议。每次最多 16 页及 6000 字符，每家庭每 24 小时最多 {dailySuggestions} 次尝试；超出范围请手动填写，不截断完整单元。</p>
          {suggestionScope?<>
            <p>{suggestionScope==='hosted'?'此受邀 HTTPS 试点已由运营者明确开启应用 API，可能产生普通按量费用。仅发送选定原页的教育文字给配置的第三方模型，不发送 PDF 本身或儿童档案。':'仅向本机已配置的个人模型服务发送选定教育文字；本机课程和档案不公开。'}</p>
            <label>AI 理解题数量<select aria-label="AI 理解题数量" value={suggestionCount} disabled={busy} onChange={e=>{setSuggestionCount(Number(e.target.value));setSharing(false);}}>{Array.from({length:MAX_READING_CHECKS},(_,i)=><option key={i+1} value={i+1}>{i+1} 道</option>)}</select></label>
            <p>{suggestionCount===1?'单题建议保留其他手工理解题。':`多题建议成功后将替换当前全部 ${checks.length} 道理解题；失败不会替换。`} 学习目标与补充练习也将更新，仍须逐条审核。</p>
            <label className="sfb-check"><input type="checkbox" checked={sharing} disabled={busy} onChange={e=>setSharing(e.target.checked)}/>我有权发送这次所选原页的教育文字给{suggestionScope==='hosted'?'试点运营者配置的第三方应用模型':'本机已配置的模型服务'}，确认所选页面不含孩子姓名、档案或其他隐私。</label>
            <button type="button" className="secondary" disabled={busy||!sharing||first>last||last-first+1>16} onClick={()=>void run(async()=>{
              setSharing(false);setReviewed(false);setSuggestionNotice('');
              const data=await familyRequest<{suggestion:{objective:string;understanding?:Question;understanding_checks?:Question[];homework:Question};source_sha256:string;first_page:number;last_page:number;requires_review:boolean}>(
                root+'/'+reader.id+'/suggestions','POST',{first_page:first,last_page:last,consent:true,scope:suggestionScope,check_count:suggestionCount});
              if(data.source_sha256!==reader.sha256||data.first_page!==first||data.last_page!==last||!data.requires_review)throw new Error('409');
              const suggestion=data.suggestion;
              if(suggestionCount===1){
                if(!suggestion.understanding||suggestion.understanding_checks)throw new Error('502');
                const single=suggestion.understanding;
                setChecks(old=>old.map((check,i)=>i===0?{key:check.key,...single}:check));
              }else{
                if(suggestion.understanding||!Array.isArray(suggestion.understanding_checks)||suggestion.understanding_checks.length!==suggestionCount)throw new Error('502');
                const proposed=suggestion.understanding_checks.map(check=>({...newReadingCheck(check.page),...check}));
                if(!readingChecksInOrder(proposed,first,last))throw new Error('502');
                setChecks(proposed);
              }
              setObjective(suggestion.objective);setHomework(suggestion.homework);
              setSuggestionNotice(suggestionCount===1?'建议已填入第一道理解题和课后练习，保留其他手工理解题；还未创建课程。请逐条核对原页与答案后再提交。':`已填入 ${suggestionCount} 道理解题及独立补充练习，尚未创建课程；请逐条核对原页与答案后再提交。`);
            })}>{suggestionCount===1?'AI 建议，核对后提交':'生成并替换全部理解题'}</button>
          </>:<small>当前环境未开启适用的私有原书 AI 建议；以下学习目标与题目可完整手工准备。</small>}
          {suggestionNotice&&<p role="status">{suggestionNotice}</p>}
        </fieldset>
        <span className="sfb-kicker">03 · 核对理解与练习</span>
        <p>可在完整单元的不同原页安排 1–8 道理解检查。同一页可有不同问题，按填写顺序依次进行；所有原页带读完毕后再做补充练习。</p>
        {checks.map((check,index)=><div key={check.key} className="sfb-form">
          <ReviewQuestion label={checks.length===1?'共读中的理解检查':'共读中的理解检查 '+(index+1)} value={check}
            change={value=>{setChecks(old=>old.map(item=>item.key===check.key?{...item,...value}:item));setReviewed(false);}} min={first} max={last} disabled={busy}/>
          {checks.length>1&&<button type="button" className="secondary" disabled={busy} onClick={()=>{setChecks(old=>old.filter(item=>item.key!==check.key));setReviewed(false);}}>移除理解题 {index+1}</button>}
        </div>)}
        <button type="button" className="secondary" disabled={busy||checks.length>=MAX_READING_CHECKS} onClick={()=>{setChecks(old=>[...old,newReadingCheck(Math.min(last,Math.max(first,old[old.length-1].page)))]);setReviewed(false);}}>添加理解检查</button>
        <small>已选择 {checks.length} / {MAX_READING_CHECKS} 道理解题。{!checksOrdered&&' 请将题目页码调整为所选范围内的原页顺序。'}</small>
        <ReviewQuestion label="整单元读完后的练习" value={homework} change={value=>{setHomework(value);setReviewed(false);}} min={first} max={last} disabled={busy}/>
        <label className="sfb-check"><input type="checkbox" required disabled={busy} checked={reviewed} onChange={e=>setReviewed(e.target.checked)}/>我已核对完整单元、页码及题目答案。</label>
        <button disabled={busy||!reviewed||!checksOrdered||draftConflict}>{pendingPrepareId?'重试本次原书准备':'准备完整原书课堂'}</button>
        {pendingPrepareId&&<button type="button" className="secondary" disabled={busy} onClick={()=>{const scope=preparation.current;if(scope&&scope.key===prepareKey)void checkPreparation(scope);}}>查询上次原书准备任务</button>}
        {prepareNotice&&<p role="status">{prepareNotice}</p>}
      </form>
    </>}
    {error&&<p className="sfb-alert" role="status">{error}</p>}
  </section>;
}
