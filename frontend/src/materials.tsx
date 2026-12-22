import {useEffect,useState,type FormEvent} from 'react';

type Material={id:string; name:string; kind:string; mime:string; status:string; revision:number; size_bytes:number; transcript:string|null};

export function Materials({editorKey}:{editorKey:string}) {
  const [rows,setRows]=useState<Material[]>([]);
  const [file,setFile]=useState<File|null>(null);
  const [transcript,setTranscript]=useState('');
  const [busy,setBusy]=useState(false);
  const [status,setStatus]=useState('');
  const [preview,setPreview]=useState<{url:string;kind:string}|null>(null);
  const request=async(path='',options:RequestInit={})=>{
    const headers=new Headers(options.headers);
    if(editorKey) headers.set('X-Editor-Key',editorKey);
    const result=await fetch('/api/studio/materials'+path,{...options,headers,cache:'no-store'});
    if(!result.ok) throw new Error('素材操作未成功 ('+result.status+')');
    return result;
  };
  async function refresh(){setRows((await (await request()).json()).materials);}
  async function action(fn:()=>Promise<void>){
    setBusy(true);setStatus('');
    try{await fn();}catch(err){setStatus(err instanceof Error?err.message:'暂时无法连接');}
    finally{setBusy(false);}
  }
  useEffect(()=>{return ()=>{if(preview) URL.revokeObjectURL(preview.url);};},[preview]);
  function upload(event:FormEvent){
    event.preventDefault();
    if(!file) return;
    void action(async()=>{
      const body=new FormData();body.append('file',file);if(transcript.trim())body.append('transcript',transcript.trim());
      await request('',{method:'POST',body});
      await refresh();setStatus('已导入素材，审核后可用于发布。');
    });
  }
  return <section className="card">
    <h2>教研素材中心</h2>
    <form className="studio-form" onSubmit={upload}>
      <label>图片或 WAV 文件<input type="file" accept="image/png,image/jpeg,image/webp,audio/wav"
        onChange={e=>{setFile(e.target.files?.[0]??null);setTranscript('');}} /></label>
            {file&&(/\.wav$/i.test(file.name)||file.type==='audio/wav')&&<label>WAV 台词（须与教学指令完全一致）
        <input value={transcript} required maxLength={160} onChange={e=>setTranscript(e.target.value)}/></label>}
      <button disabled={busy||!file}>上传素材</button>
    </form>
    <button disabled={busy} onClick={()=>void action(refresh)}>刷新素材中心</button>
    <p role="status">{status}</p>
    <ul>{rows.map(item=><li key={item.id}><strong>{item.name}</strong> · V{item.revision} ·
      {({pending:'待审核',approved:'已通过',archived:'已归档'} as Record<string,string>)[item.status]}
      <p><code>{item.id}</code></p>{item.transcript&&<p>不可变台词：{item.transcript}</p>}
      <button disabled={busy} onClick={()=>void action(async()=>{
        const blob=await (await request('/'+item.id+'/content')).blob();
        setPreview({url:URL.createObjectURL(blob),kind:item.kind});
      })}>预览素材</button>
      {item.status!=='approved'&&<button disabled={busy} onClick={()=>void action(async()=>{
        await request('/'+item.id+'/review',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({status:'approved'})});
        await refresh();
      })}>审核通过</button>}
      {item.status==='approved'&&<button disabled={busy} onClick={()=>void action(async()=>{
        if(!window.confirm('归档后不能在新发布中引用这项素材，既有课堂保留。'))return;
        await request('/'+item.id+'/review',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({status:'archived'})});
        await refresh();
      })}>归档素材</button>}
    </li>)}</ul>
    {preview&&(preview.kind==='image'?<img src={preview.url} alt="素材预览" style={{maxWidth:'100%'}}/>:<audio src={preview.url} controls/>)}
  </section>;
}
