import {useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {useSourcePreparation,sourcePreparationKey,PreparationRecovery} from './source-preparation';
import {blankReview,reviewPacket,type VisualReview} from './visual-draft';
import {useVisualDraft,VisualDraftActions} from './visual-draft-controller';

type Preview={media_sha:string;mime:string;image_base64:string};
const blank=blankReview;
const fields=[['description','家长审核的英文图片描述'],['question','理解问题'],
  ['correct','正确选项（出现在审核描述中）'],['alternate','干扰选项（不出现在审核描述中）']] as const;

export function ImageLesson({id,mime,onQueued}:{id:string;mime:string;onQueued:(jobId:string)=>Promise<void>}) {
  const [preview,setPreview]=useState<Preview>();
  const [reviews,setReviews]=useState<VisualReview[]>([blank(),blank()]);
  const [reviewed,setReviewed]=useState(false);
  const [imageReady,setImageReady]=useState(false);
  const [working,setBusy]=useState(false);
  const [status,setStatus]=useState('');
  const lock=useRef(false);
  const preparation=useSourcePreparation(sourcePreparationKey('image',id),onQueued,()=>setReviewed(false));
  const enabled=['image/png','image/jpeg','image/webp'].includes(mime);
  const draft=useVisualDraft(id,enabled,{kind:'image',reviews:reviews.map(reviewPacket)},value=>{
    setReviews(value?.kind==='image'?value.reviews.map(reviewPacket):[blank(),blank()]);
    setPreview(undefined);setImageReady(false);setReviewed(false);
  },()=>setReviewed(false));
  const busy=working||preparation.busy||draft.busy;
  if(!enabled)return null;
  const root='family/library/media/'+encodeURIComponent(id);
  function invalidate(){setReviewed(false);}
  async function run(fn:()=>Promise<void>){
    if(busy||lock.current)return;lock.current=true;setBusy(true);setStatus('');
    try{await fn();}catch(e){
      const code=e instanceof Error?e.message:'';
      setStatus(code==='409'?'原图已改变或不可用，请重新核对。':code==='429'?'当前备课额度已满，请稍后重试。':'未能完成，请检查审核内容和原图。');
    }finally{lock.current=false;setBusy(false);}
  }
  const ready=!draft.blocked&&imageReady&&!!preview&&preview.media_sha===draft.sourceSha&&reviews.every(s=>fields.every(([f])=>s[f].trim())&&s.correct.trim().toLowerCase()!==s.alternate.trim().toLowerCase())
    &&new Set(reviews.map(s=>s.question.trim().toLowerCase())).size===reviews.length;
  return <section className="studio-current" aria-label="按原图片编课">
    <details><summary><span>按原图片编课 · Momo 带看带读</span>{draft.revision>0&&<small> · 草稿 V{draft.revision}</small>}</summary>
      <p>核对一张家庭原图，填写 1–3 道理解检查及一道不同的课后练习。AI 老师依据家长的审核描述教学，不自动猜测图中内容，也不上传原图。</p>
      <button type="button" className="secondary" disabled={busy||!draft.sourceSha} onClick={()=>void run(async()=>{
        setImageReady(false);setPreview(undefined);invalidate();
        const original=await familyRequest<Preview>(root+'/image-preview','POST',{confirm:true});
        if(original.media_sha!==draft.sourceSha)throw new Error('409');
        setPreview(original);
      })}>查看并核对原图</button>
      {preview&&<img src={'data:'+preview.mime+';base64,'+preview.image_base64} alt="已选家庭原图"
        style={{width:'100%',maxHeight:300,objectFit:'contain'}}
        onLoad={e=>setImageReady(e.currentTarget.naturalWidth>0)} onError={()=>{setImageReady(false);invalidate();setStatus('原图显示失败，请重新加载。');}}/>}
      {(imageReady||draft.revision>0||draft.dirty)&&<>
        {!imageReady&&<p>草稿文字可以继续编辑；准备课堂前需重新查看并核对同一原图。</p>}
        {reviews.map((review,i)=><fieldset className="sfb-form" disabled={busy} key={i}>
          <legend>{i===reviews.length-1?'课后练习（不同问题）':'图片理解检查 '+(i+1)}</legend>
          {fields.map(([f,label])=><label key={f}>{label}<input maxLength={160} value={review[f]}
            onChange={e=>{setReviews(old=>old.map((s,n)=>n===i?{...s,[f]:e.target.value}:s));invalidate();}}/></label>)}
          {i>0&&i<reviews.length-1&&<button type="button" className="secondary" onClick={()=>{setReviews(old=>old.filter((_,n)=>n!==i));invalidate();}}>移除这道理解题</button>}
        </fieldset>)}
        {reviews.length<4&&<button type="button" className="secondary" disabled={busy} onClick={()=>{setReviews(old=>[...old.slice(0,-1),blank(),old[old.length-1]]);invalidate();}}>添加图片理解检查</button>}
        <label className="sfb-check"><input type="checkbox" disabled={busy||!ready} checked={reviewed} onChange={e=>setReviewed(e.target.checked)}/>我有权使用该家庭图片，并已逐项核对原图、描述和答案，仅在本家庭使用。</label>
        <button type="button" disabled={busy||!ready||!reviewed} onClick={()=>void run(async()=>{
          const values=reviews.map(s=>({description:s.description.trim(),question:s.question.trim(),correct:s.correct.trim(),alternate:s.alternate.trim()}));
          setReviewed(false);
          await preparation.submit(root+'/image-authoring-jobs',{media_sha:preview!.media_sha,
            understanding:values.slice(0,-1),homework:values[values.length-1],confirm_reviewed:true});
        })}>准备图片共学课堂</button>
      </>}
      <VisualDraftActions draft={draft} disabled={working||preparation.busy}/>
      {status&&<p role="status">{status}</p>}
    </details>
    <PreparationRecovery preparation={preparation} disabled={working}/>
  </section>;
}
