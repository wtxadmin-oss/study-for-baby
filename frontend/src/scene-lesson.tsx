import {useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {useSourcePreparation,sourcePreparationKey,PreparationRecovery} from './source-preparation';
import {blankReview,frameTime,reviewPacket,type VisualReview} from './visual-draft';
import {useVisualDraft,VisualDraftActions} from './visual-draft-controller';

type Frame={at_ms:number;frame_sha:string;media_sha:string;jpeg_base64:string};
type Scene=VisualReview&{time:string;frame?:Frame;boundSha?:string;imageReady?:boolean};
const blank=():Scene=>({time:'0',...blankReview()});
const fields=[['description','家长审核的英文画面描述'],['question','理解问题'],['correct','正确选项（出现在审核描述中）'],['alternate','干扰选项（不出现在审核描述中）']] as const;

export function SceneLesson({id,mime,onQueued}:{id:string;mime:string;onQueued:(jobId:string)=>Promise<void>}) {
  const [scenes,setScenes]=useState<Scene[]>([blank(),{...blank(),time:'1'}]);
  const [reviewed,setReviewed]=useState(false);
  const [working,setBusy]=useState(false);
  const [status,setStatus]=useState('');
  const preparation=useSourcePreparation(sourcePreparationKey('scene',id),onQueued,()=>setReviewed(false));
  const enabled=mime.startsWith('video/');
  const draft=useVisualDraft(id,enabled,{kind:'scene',scenes:scenes.map(s=>({
    ...reviewPacket(s),at_ms:frameTime(s.time),frame_sha:s.boundSha??null,
  }))},value=>{
    setScenes(value?.kind==='scene'?value.scenes.map(s=>({...reviewPacket(s),time:s.at_ms===null?'':String(s.at_ms/1000),
      boundSha:s.frame_sha??undefined})): [blank(),{...blank(),time:'1'}]);
    setReviewed(false);
  },()=>setReviewed(false));
  const busy=working||preparation.busy||draft.busy;
  const locked=useRef(false);
  const root='family/library/media/'+encodeURIComponent(id);
  if(!enabled)return null;
  const edit=(i:number,patch:Partial<Scene>)=>{
    setScenes(old=>old.map((s,n)=>n===i?{...s,...patch}:s));setReviewed(false);
  };
  async function run(fn:()=>Promise<void>){
    if(busy||locked.current)return;locked.current=true;setBusy(true);setStatus('');
    try{await fn();}catch(e){const code=e instanceof Error?e.message:'';
      setStatus(code==='409'?'视频或预览画面已变化，请重新提取核对。':code==='429'?'本地处理繁忙或已达今日备课上限，请稍后再试。':code==='503'?'本机暂未配置媒体处理工具。':'操作未完成，请检查视频位置、不同画面和审核答案。');
    }finally{locked.current=false;setBusy(false);}
  }
  const ready=!draft.blocked&&scenes.every(s=>s.imageReady&&s.frame?.media_sha===draft.sourceSha&&s.frame?.frame_sha===s.boundSha&&fields.every(([f])=>s[f].trim())&&s.correct.trim().toLowerCase()!==s.alternate.trim().toLowerCase())
    && new Set(scenes.map(s=>s.frame?.frame_sha)).size===scenes.length
    && new Set(scenes.map(s=>s.frame?.media_sha)).size===1
    && new Set(scenes.map(s=>s.frame?.at_ms)).size===scenes.length;
  const validTimes=scenes.every(s=>!s.time.trim()||frameTime(s.time)!==null);
  return <section className="studio-current" aria-label="按原视频画面编课">
    <details><summary><span>按原视频画面编课（无字幕也可以）</span>{draft.revision>0&&<small> · 草稿 V{draft.revision}</small>}</summary>
    <p>没有字幕也可以共学。选 2–4 个不同画面，核对实际截图后输入英文描述与问题。Momo 用审核内容教学；不自动识别画面、不向外部服务发送视频、不调用付费模型。</p>
    {scenes.map((scene,i)=><fieldset key={i} disabled={busy} className="sfb-form">
      <legend>{i===scenes.length-1?'课后练习（不同画面）':'画面理解检查 '+(i+1)}</legend>
      <label>视频位置（秒）<input type="number" min="0" max="3599.999" step=".001" value={scene.time}
        onChange={e=>edit(i,{time:e.target.value,frame:undefined,boundSha:undefined,imageReady:false,...blankReview()})}/></label>
      <button type="button" className="secondary" disabled={!draft.sourceSha||frameTime(scene.time)===null}
        onClick={()=>void run(async()=>{
          const at=frameTime(scene.time);
          if(at===null)return;
          edit(i,{frame:undefined,imageReady:false});
          const frame=await familyRequest<Frame>(root+'/scene-preview','POST',{confirm:true,at_ms:at});
          if(frame.media_sha!==draft.sourceSha||frame.at_ms!==at||(scene.boundSha&&scene.boundSha!==frame.frame_sha))throw new Error('409');
          edit(i,{frame,boundSha:frame.frame_sha,imageReady:false});
        })}>提取并核对画面</button>
      {scene.frame&&<><img style={{width:'100%',maxHeight:230,objectFit:'contain'}} src={'data:image/jpeg;base64,'+scene.frame.jpeg_base64} alt="提取的原视频画面"
        key={scene.frame.frame_sha+':'+scene.frame.at_ms}
        onLoad={e=>{const ready=e.currentTarget.naturalWidth>0;
          setScenes(old=>old.map((s,n)=>n===i&&s.frame===scene.frame?{...s,imageReady:ready}:s));}}
        onError={()=>{setScenes(old=>old.map((s,n)=>n===i&&s.frame===scene.frame?{...s,imageReady:false}:s));
          setReviewed(false);setStatus('画面显示失败，请重新提取。');}}/>
        <small>原视频 {(scene.frame.at_ms/1000).toFixed(3)} 秒附近的实际解码画面。</small></>}
      {scene.boundSha&&<>
        {!scene.frame&&<><small>已恢复固定画面的草稿，请重新提取同一画面后审核。</small>
          <button type="button" className="secondary" onClick={()=>edit(i,{boundSha:undefined,frame:undefined,imageReady:false,...blankReview()})}>重新选择此画面并清空该题</button></>}
        {fields.map(([f,label])=><label key={f}>{label}<input maxLength={160} value={scene[f]} onChange={e=>edit(i,{[f]:e.target.value})}/></label>)}
      </>}
      {i>0&&i<scenes.length-1&&<button type="button" className="secondary" onClick={()=>{
        setScenes(old=>old.filter((_,n)=>n!==i));setReviewed(false);
      }}>移除此理解检查</button>}
    </fieldset>)}
    {scenes.length<4&&<button type="button" className="secondary" disabled={busy} onClick={()=>{
      setScenes(old=>[...old.slice(0,-1),blank(),old[old.length-1]]);setReviewed(false);
    }}>添加画面理解检查</button>}
    <label className="sfb-check"><input type="checkbox" disabled={busy||!ready} checked={reviewed} onChange={e=>setReviewed(e.target.checked)}/>我有权使用该家庭视频，已逐张核对原画面、描述和答案。仅在本家庭使用。</label>
    <button type="button" disabled={busy||!ready||!reviewed} onClick={()=>void run(async()=>{
      const values=scenes.map(s=>({at_ms:s.frame!.at_ms,frame_sha:s.frame!.frame_sha,description:s.description.trim(),
        question:s.question.trim(),correct:s.correct.trim(),alternate:s.alternate.trim()}));
      setReviewed(false);
      await preparation.submit(root+'/scene-authoring-jobs',{media_sha:scenes[0].frame!.media_sha,
        understanding:values.slice(0,-1),homework:values[values.length-1],confirm_reviewed:true});
    })}>准备画面共学课堂</button>
    <VisualDraftActions draft={draft} disabled={working||preparation.busy} canSave={validTimes}/>
    {status&&<p role="status">{status}</p>}
  </details><PreparationRecovery preparation={preparation} disabled={working}/></section>;
}
