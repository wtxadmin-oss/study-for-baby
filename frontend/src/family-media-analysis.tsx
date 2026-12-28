import {useEffect,useRef,useState} from 'react';

type Analysis={
  duration_seconds:number;has_video:boolean;has_audio:boolean;
  preview_timestamps_seconds:number[];transcript_status:'not_generated';processing:'local_only';
};
type Preview={url:string;kind:'frame'|'audio';at:number};
const timestamp=(seconds:number)=>seconds.toFixed(seconds<1?2:1)+' 秒';
const errorLabel=(code:number)=>({
  401:'请重新登录家长端。',404:'资料已移除或文件不可用。',
  422:'暂不能处理这段媒体，请检查格式、时长或所选位置。',
  429:'本地分析正在忙，请稍后再试。',503:'本机未配置可用的 FFmpeg / FFprobe。',
} as Record<number,string>)[code]??'本地处理未完成，请稍后重试。';

export function LocalMediaAnalysis({id}:{id:string}) {
  const [analysis,setAnalysis]=useState<Analysis|null>(null);
  const [preview,setPreview]=useState<Preview|null>(null);
  const [at,setAt]=useState(0);
  const [busy,setBusy]=useState(false);
  const [status,setStatus]=useState('');
  const pending=useRef<AbortController|null>(null);
  const ownedUrl=useRef('');
  const root='/api/family/library/media/'+encodeURIComponent(id);
  function releasePreview(){
    if(ownedUrl.current){URL.revokeObjectURL(ownedUrl.current);ownedUrl.current='';}
    setPreview(null);
  }
  useEffect(()=>()=>{pending.current?.abort();if(ownedUrl.current)URL.revokeObjectURL(ownedUrl.current);},[]);
  async function invoke(kind:'analyze'|'frame'|'audio'){
    if(pending.current)return;
    const controller=new AbortController();
    pending.current=controller;setBusy(true);setStatus('');
    releasePreview();
    try {
      const body=kind==='analyze'?{confirm:true}:{confirm:true,kind,start_seconds:at};
      const response=await fetch(root+(kind==='analyze'?'/analyze':'/preview'),{
        method:'POST',cache:'no-store',signal:controller.signal,
        headers:{'Content-Type':'application/json'},body:JSON.stringify(body),
      });
      if(!response.ok){if(!controller.signal.aborted)setStatus(errorLabel(response.status));return;}
      if(kind==='analyze'){
        const result=await response.json() as Analysis;
        if(!controller.signal.aborted){setAnalysis(result);setAt(0);}
      } else {
        const blob=await response.blob();
        if(!controller.signal.aborted){
          const url=URL.createObjectURL(blob);ownedUrl.current=url;setPreview({url,kind,at});
        }
      }
    }catch{if(!controller.signal.aborted)setStatus('无法完成本地处理，请重试。');}
    finally{if(pending.current===controller){pending.current=null;if(!controller.signal.aborted)setBusy(false);}}
  }
  return <section className="sfb-local-media-analysis" aria-label="本地素材分析">
    <h4>本地素材分析</h4>
    <p>仅在本机处理媒体时长和片段，不发送给 AI；不会自动生成文字稿。提取的预览不保存到资料库。</p>
    {!analysis?<button className="secondary" disabled={busy} onClick={()=>void invoke('analyze')}>{busy?'分析中…':'本地分析媒体'}</button>:<>
      <p>媒体时长：{timestamp(analysis.duration_seconds)} · {analysis.has_video?'画面':''}{analysis.has_video&&analysis.has_audio?' + ':''}{analysis.has_audio?'音频':''}</p>
      <p>选择预览位置（均匀取样，不代表课程重点）：</p>
      <div className="sfb-media-actions">
        {analysis.preview_timestamps_seconds.map(value=><button className="secondary" aria-pressed={at===value}
          disabled={busy} key={value} onClick={()=>{setAt(value);releasePreview();}}>{timestamp(value)}</button>)}
      </div>
      <div className="sfb-media-actions">
        {analysis.has_video&&<button className="secondary" disabled={busy} onClick={()=>void invoke('frame')}>提取画面</button>}
        {analysis.has_audio&&<button className="secondary" disabled={busy} onClick={()=>void invoke('audio')}>截取最多 10 秒音频</button>}
      </div>
      {busy&&<small role="status">正在处理中…</small>}
      {preview&&<div><p>从 {timestamp(preview.at)} 开始的本地预览</p>
        {preview.kind==='frame'?<img src={preview.url} alt={timestamp(preview.at)+'附近的媒体画面'}/>:<audio src={preview.url} controls aria-label="本地音频片段"/>}
      </div>}
    </>}
    {status&&<p role="status" className="sfb-alert">{status}</p>}
  </section>;
}
