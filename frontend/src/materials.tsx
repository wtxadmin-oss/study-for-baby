import {useEffect,useId,useRef,useState,type DragEvent,type FormEvent} from 'react';
import './desk-panels.css';

const base='/api/studio/materials';
const sizeLimit=5*1024*1024;
const accepted=/\.(?:png|jpe?g|webp|wav)$/i;
const acceptedTypes=new Set(['image/png','image/jpeg','image/webp','audio/wav','audio/x-wav','audio/wave']);
type Material={id:string;name:string;kind:'image'|'audio';mime:string;status:'pending'|'approved'|'archived';
  revision:number;size_bytes:number;transcript:string|null};
type Review='approved'|'archived';
const states={pending:'待审核',approved:'已通过',archived:'已归档'};
const isWav=(file:File)=>/\.wav$/i.test(file.name)||['audio/wav','audio/wave','audio/x-wav'].includes(file.type);
function fileSize(size:number){
  return size>=1024*1024?(size/(1024*1024)).toFixed(1)+' MB':size>=1024?Math.ceil(size/1024)+' KB':size+' B';
}
async function request(key:string,path='',options:RequestInit={}){
  const headers=new Headers(options.headers);
  if(key) headers.set('X-Editor-Key',key);
  const result=await fetch(base+path,{...options,headers,cache:'no-store'});
  if(!result.ok) throw new Error(String(result.status));
  return result;
}
function explain(err:unknown) {
  const code=err instanceof Error?err.message:'';
  return ({
    '401':'教研会话已失效，请重新登录。','404':'素材不存在，请刷新列表。','409':'素材状态或固定台词有冲突，请刷新核对。',
    '413':'素材过大，请选择不超过 5 MB 的文件。','422':'格式或 WAV 台词未通过校验。',
    '503':'素材存储不可用，请检查服务配置。',
  } as Record<string,string>)[code]??'素材操作未完成，请稍后重试。';
}

function MaterialTile({item,busy,onPreview,onReview,onCopy}:{
  item:Material;busy:boolean;onPreview:()=>void;onReview:(review:Review)=>void;onCopy:()=>void;
}) {
  const kind=item.kind==='audio'?'WAV 音频':'图片';
  return <article className="desk-surface desk-material">
    <div className="desk-material-icon" aria-hidden="true">
      {item.kind==='audio'?<svg viewBox="0 0 24 24"><path d="M4 9v6m4-9v12m4-15v18m4-15v12m4-9v6"/></svg>:
        <svg viewBox="0 0 24 24"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="m3 16 5-5 4 4 3-3 6 6"/><circle cx="16" cy="9" r="1"/></svg>}
    </div>
    <div className="desk-material-summary">
      <div className="desk-card-heading"><h3>{item.name}</h3><span className="desk-badge" data-status={item.status}>{states[item.status]}</span></div>
      <p className="desk-muted">{kind} · V{item.revision} · {fileSize(item.size_bytes)}</p>
      {item.transcript&&<p className="desk-transcript"><strong>固定台词</strong> <span lang="en">{item.transcript}</span></p>}
      <details className="desk-tech"><summary>素材标识</summary>
        <code>{item.id}</code> <button className="secondary" type="button" onClick={onCopy}>复制标识</button>
      </details>
      <div className="actions">
        <button className="secondary" disabled={busy} onClick={onPreview}>预览素材</button>
        {item.status!=='approved'&&<button disabled={busy} onClick={()=>onReview('approved')}>
          {item.status==='archived'?'恢复使用':'审核通过'}
        </button>}
        {item.status==='approved'&&<button className="secondary" disabled={busy} onClick={()=>onReview('archived')}>归档素材</button>}
      </div>
    </div>
  </article>;
}

export function Materials({editorKey}:{editorKey:string}) {
  const uploadId=useId();
  const nativeInput=useRef<HTMLInputElement>(null);
  const [rows,setRows]=useState<Material[]|null>(null),[file,setFile]=useState<File|null>(null);
  const [transcript,setTranscript]=useState(''),[busy,setBusy]=useState(false),[status,setStatus]=useState('');
  const [dragging,setDragging]=useState(false),[query,setQuery]=useState('');
  const [filter,setFilter]=useState('all'),[kind,setKind]=useState('all');
  const [preview,setPreview]=useState<{url:string;item:Material}|null>(null);
  useEffect(()=>{
    let active=true;
    setRows(null);
    void request(editorKey).then(r=>r.json() as Promise<{materials:Material[]}>).then(result=>{
      if(active)setRows(result.materials);
    }).catch(err=>{if(active)setStatus(explain(err));});
    return()=>{active=false;};
  },[editorKey]);
  useEffect(()=>()=>{if(preview) URL.revokeObjectURL(preview.url);},[preview]);
  async function refresh(){setRows((await (await request(editorKey)).json()).materials);}
  async function action(fn:()=>Promise<void>){
    if(busy)return;
    setBusy(true);setStatus('');
    try{await fn();}catch(err){setStatus(explain(err));}
    finally{setBusy(false);}
  }
  function select(candidate:File|null){
    setStatus('');setTranscript('');setFile(null);
    if(!candidate)return;
    if(!accepted.test(candidate.name)&&!acceptedTypes.has(candidate.type)){
      setStatus('请选择 PNG、JPEG、WebP 图片或 WAV 音频。');return;
    }
    if(!candidate.size||candidate.size>sizeLimit){
      setStatus('请选择 1 字节至 5 MB 的文件。');return;
    }
    setFile(candidate);
  }
  function drop(event:DragEvent<HTMLDivElement>){
    event.preventDefault();setDragging(false);
    if(!busy)select(event.dataTransfer.files[0]??null);
  }
  function upload(event:FormEvent<HTMLFormElement>){
    event.preventDefault();
    if(!file||isWav(file)&&!transcript.trim())return;
    void action(async()=>{
      const body=new FormData();
      body.append('file',file);
      if(isWav(file))body.append('transcript',transcript.trim());
      await request(editorKey,'',{method:'POST',body});
      setFile(null);setTranscript('');
      if(nativeInput.current)nativeInput.current.value='';
      await refresh();setStatus('已导入素材，审核后可用于发布。');
    });
  }
  function previewItem(item:Material){
    void action(async()=>{
      const blob=await (await request(editorKey,'/'+encodeURIComponent(item.id)+'/content')).blob();
      setPreview({url:URL.createObjectURL(blob),item});
    });
  }
  function reviewItem(item:Material,status:Review){
    if(status==='archived'&&!window.confirm('归档后不能在新发布中引用这项素材，既有课堂保留。'))return;
    void action(async()=>{
      await request(editorKey,'/'+encodeURIComponent(item.id)+'/review',{
        method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({status}),
      });
      await refresh();
      setStatus(status==='approved'?'素材已通过审核，可用于新发布。':'素材已归档，既有课堂不受影响。');
    });
  }
  async function copyId(id:string){
    try{await navigator.clipboard.writeText(id);setStatus('素材标识已复制。');}
    catch{setStatus('自动复制不可用，请选中素材标识后手动复制。');}
  }
  const list=rows?.filter(item=>(filter==='all'||item.status===filter)&&(kind==='all'||item.kind===kind)&&
    (!query.trim()||(item.name+' '+item.id).toLowerCase().includes(query.trim().toLowerCase())));
  return <section className="desk-panel" aria-label="教研素材中心">
    <div className="desk-page-heading"><div><p className="desk-eyebrow">教研资源</p><h1>教研素材中心</h1>
      <p className="desk-muted">管理课堂可引用的图片与示例音频。素材通过审核后才能用于新发布。</p></div>
      <button className="secondary" disabled={busy} onClick={()=>void action(refresh)}>刷新素材中心</button>
    </div>
    <form className="desk-surface desk-upload" onSubmit={upload}>
      <div className="desk-dropzone" data-dragging={dragging} onDragOver={event=>{event.preventDefault();setDragging(true);}}
        onDragLeave={()=>setDragging(false)} onDrop={drop}>
        <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 16V3m-5 5 5-5 5 5M4 14v5a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-5"/></svg>
        <div><strong>拖入一张图片或一段 WAV 音频</strong><p className="desk-muted">PNG、JPEG、WebP、WAV · 单个文件最多 5 MB</p></div>
        <label className="desk-file-select" htmlFor={uploadId}>图片或 WAV 文件
          <input ref={nativeInput} id={uploadId} type="file" accept=".png,.jpg,.jpeg,.webp,.wav,image/png,image/jpeg,image/webp,audio/wav"
            disabled={busy} onChange={e=>select(e.target.files?.[0]??null)}/>
        </label>
      </div>
      {file&&<div className="desk-file-info"><strong>{file.name}</strong> <small>{fileSize(file.size)}</small></div>}
      {file&&isWav(file)&&<label className="desk-transcript-field">WAV 台词（须与教学指令完全一致）
        <input value={transcript} required maxLength={160} onChange={e=>setTranscript(e.target.value)}
          disabled={busy} lang="en" placeholder="例如 Show me the ball."/>
        <small>台词随音频一起保存，不可事后更改。</small>
      </label>}
      <button disabled={busy||!file||Boolean(file&&isWav(file)&&!transcript.trim())}>上传素材</button>
    </form>
    {status&&<p className="desk-notice" role="status">{status}</p>}
    {preview&&<section className="desk-surface desk-asset-preview" aria-label={'素材预览：'+preview.item.name}>
      <div className="desk-card-heading"><h2>{preview.item.name}</h2>
        <button className="secondary" onClick={()=>setPreview(null)}>关闭预览</button></div>
      {preview.item.kind==='image'?<img src={preview.url} alt={'素材预览：'+preview.item.name}/>:<audio src={preview.url} controls aria-label={preview.item.name}/>}
    </section>}
    <div className="desk-toolbar desk-material-filter">
      <label>搜索素材<input type="search" placeholder="输入名称或素材标识" value={query} onChange={e=>setQuery(e.target.value)}/></label>
      <label>素材状态<select value={filter} onChange={e=>setFilter(e.target.value)}>
        <option value="all">全部状态</option>{Object.entries(states).map(([value,text])=><option key={value} value={value}>{text}</option>)}
      </select></label>
      <label>素材类型<select value={kind} onChange={e=>setKind(e.target.value)}>
        <option value="all">全部类型</option><option value="image">图片</option><option value="audio">WAV 音频</option>
      </select></label>
    </div>
    {!rows&&!status&&<p className="desk-empty" role="status">正在读取素材…</p>}
    {list?.length===0&&<p className="desk-empty">{rows?.length?'没有符合当前筛选的素材。':'还没有素材。可以从上方选择第一张图片或一段 WAV 音频。'}</p>}
    <div className="desk-material-list">{list?.map(item=><MaterialTile key={item.id} item={item} busy={busy}
      onPreview={()=>previewItem(item)} onReview={value=>reviewItem(item,value)} onCopy={()=>void copyId(item.id)}/>)}</div>
  </section>;
}
