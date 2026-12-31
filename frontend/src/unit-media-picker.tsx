import {useState,useRef,useEffect} from 'react';
import {familyRequest} from './family-api';
import {isUnitCaptionCue,type UnitMedia,type UnitScene,type UnitCaptionCue,type UnitCaptionSelection} from './paired-draft';
import {frameTime} from './visual-draft';
import {companionSteps,voiceRefs} from './unit-voice-series';
import {UnitVoicePicker} from './unit-voice-picker';

type File={id:string;name:string;mime:string;size:number};
type Props={first:number;last:number;files:File[];selected:UnitMedia[];disabled:boolean;
  onChange:(items:UnitMedia[])=>void;onResolving:(loading:boolean)=>void};
export function UnitMediaPicker({first,last,files,selected,disabled,onChange,onResolving}:Props){
  const options=files.filter(file=>file.mime.startsWith('image/')||file.mime.startsWith('video/')||file.mime.startsWith('audio/'));
  const steps=companionSteps(selected);
  const pages=Array.from({length:last-first+1},(_,i)=>first+i).filter(n=>!selected.some(item=>item.page===n));
  const [page,setPage]=useState(0),[asset,setAsset]=useState('');
  const [label,setLabel]=useState(''),[loading,setLoading]=useState(false),[message,setMessage]=useState('');
  const [unavailable,setUnavailable]=useState<string[]>([]);
  const [sceneBusy,setSceneBusy]=useState(false);
  const resolving=loading||sceneBusy;
  const sceneResolving=(value:boolean)=>{setSceneBusy(value);onResolving(value);};
  const videos=useRef(new Map<number,HTMLVideoElement>());
  const generation=useRef(0);
  const locked=useRef(false);
  useEffect(()=>()=>{generation.current++;},[]);
  async function add(){
    if(locked.current||sceneBusy||disabled||steps>=4||!pages.includes(page)||!asset||!label.trim())return;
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
  return <details><summary>加入家庭补充图片 / 视频 / 音频（可选 · {steps}/4）</summary>
    <p>每页理解检查之后可插入一个家庭素材；同一审核原音可按顺序播放多段，共最多四个补充课堂步骤。它不代替原书或练习册，也不计入答题成绩。</p>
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
          file?.mime.startsWith('audio/')?<audio src={src} controls preload="metadata" aria-label="已选补充音频" onError={fail} style={{width:'100%'}}/>:
          file?.mime.startsWith('video/')?<video ref={node=>{if(node)videos.current.set(item.page,node);else videos.current.delete(item.page);}} src={src} controls playsInline preload="metadata" aria-label="已选补充视频" onError={fail} style={{width:'100%',maxHeight:'34vh'}}/>:null}
        {file?.mime.startsWith('video/')&&<>
          {!item.captions&&!voiceRefs(item).length&&<UnitScenePicker item={item} disabled={disabled||resolving}
            getPosition={()=>videos.current.get(item.page)?.currentTime} onResolving={sceneResolving} onChange={updated=>onChange(selected.map(old=>old.page===item.page?updated:old))}/>}
          {!item.scenes?.length&&!voiceRefs(item).length&&<UnitCaptionPicker item={item} disabled={disabled||resolving}
            seek={ms=>{const v=videos.current.get(item.page);if(v&&v.readyState>=1){v.pause();v.currentTime=ms/1000;}}}
            onResolving={sceneResolving} onChange={updated=>onChange(selected.map(old=>old.page===item.page?updated:old))}/>}
          {(!!item.scenes?.length||item.captions)&&<small>同一补充视频选择关键画面或原字幕其中一种；清除当前选择即可切换。</small>}
        </>}
        {file?.mime.startsWith('audio/')||file?.mime.startsWith('video/')?(!item.scenes?.length&&!item.captions&&
          <UnitVoicePicker item={item} maxSegments={Math.min(3,4-steps+Math.max(1,voiceRefs(item).length))} disabled={disabled||resolving} onResolving={sceneResolving}
            onChange={updated=>onChange(selected.map(old=>old.page===item.page?updated:old))}/>):null}
        <button type="button" className="secondary" disabled={disabled||resolving} onClick={()=>onChange(selected.filter(a=>a.page!==item.page))}>移除第 {item.page} 页补充素材</button>
      </article>;
    })}
    {steps<4&&pages.length>0&&<fieldset className="sfb-form" disabled={disabled||resolving}>
      <legend>添加一项</legend>
      {!options.length?<small>请先在「我的素材」上传有权使用的图片、视频或音频，再回到这里。</small>:<>
        <label>插入位置<select value={page||''} onChange={e=>setPage(Number(e.target.value))}><option value="">选择原书 PDF 页</option>
          {pages.map(n=><option key={n} value={n}>第 {n} 页之后</option>)}</select></label>
        <label>家庭补充素材<select value={asset} onChange={e=>setAsset(e.target.value)}><option value="">选择图片、视频或音频</option>
          {options.map(f=><option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
        <label>Momo 的英语提示<input maxLength={160} value={label} placeholder="Let's look at this picture." onChange={e=>setLabel(e.target.value)}/></label>
        <button type="button" disabled={!pages.includes(page)||!asset||!label.trim()||loading} onClick={()=>void add()}>{loading?'正在固定素材…':'加入课堂'}</button>
      </>}
    </fieldset>}
    {message&&<p role="status">{message}</p>}
  </details>;
}

type FramePreview={at_ms:number;frame_sha:string;media_sha:string;jpeg_base64:string};
function UnitScenePicker({item,disabled,getPosition,onResolving,onChange}:{
  item:UnitMedia;disabled:boolean;getPosition:()=>number|undefined;onResolving:(busy:boolean)=>void;onChange:(item:UnitMedia)=>void
}){
  const [time,setTime]=useState('0'),[description,setDescription]=useState('');
  const [preview,setPreview]=useState<FramePreview|null>(null);
  const [ready,setReady]=useState(false),[status,setStatus]=useState('');
  const lock=useRef(false),generation=useRef(0);
  useEffect(()=>()=>{generation.current++;},[]);
  const scenes=item.scenes??[],at=frameTime(time);
  const update=(next:UnitScene[])=>{
    const {scenes:old,...rest}=item;
    onChange(next.length?{...rest,scenes:next}:rest);
  };
  async function extract(saved?:UnitScene){
    const timestamp=saved?.at_ms??at;
    if(disabled||lock.current||timestamp===null)return;
    lock.current=true;onResolving(true);setStatus('');setPreview(null);setReady(false);
    if(saved){setTime(String(saved.at_ms/1000));setDescription(saved.description);}
    const run=++generation.current;
    try{
      const frame=await familyRequest<FramePreview>('family/library/media/'+encodeURIComponent(item.media_id)+'/scene-preview','POST',{confirm:true,at_ms:timestamp});
      if(frame.media_sha!==item.sha256||frame.at_ms!==timestamp||!/^[a-f0-9]{64}$/.test(frame.frame_sha)||
         (saved&&saved.frame_sha!==frame.frame_sha))throw new Error('409');
      if(generation.current===run)setPreview(frame);
    }catch{
      if(generation.current===run)setStatus('无法提取同一固定画面，请检查视频位置或原件后重试。');
    }finally{
      if(generation.current===run){lock.current=false;onResolving(false);}
    }
  }
  function changeTime(value:string){
    setTime(value);setPreview(null);setReady(false);setDescription('');
  }
  const existing=preview&&scenes.some(s=>s.at_ms===preview.at_ms||s.frame_sha===preview.frame_sha);
  const canAdd=!disabled&&ready&&preview&&preview.at_ms===at&&!existing&&scenes.length<3&&description.trim()&&!/[<>\u0000-\u001f]|:\/\//.test(description);
  return <details><summary>Momo 关键画面陪学（可选 · {scenes.length}/3）</summary>
    <p>选最多三张不同原视频画面，为每张核对英文描述。Momo 带看画面，再陪孩子观看原视频，不自动识别或计分。</p>
    {scenes.map((scene,i)=><article key={scene.frame_sha} className="caption-teaching-card">
      <small>画面 {i+1} · {(scene.at_ms/1000).toFixed(3)} 秒 · {scene.frame_sha.slice(0,12)}</small>
      <p lang="en">{scene.description}</p>
      <div className="actions"><button type="button" className="secondary" disabled={disabled} onClick={()=>void extract(scene)}>核对画面 {i+1}</button>
        <button type="button" className="secondary" disabled={disabled} onClick={()=>{update(scenes.filter(s=>s.frame_sha!==scene.frame_sha));setPreview(null);setReady(false);setDescription('');}}>移除画面 {i+1}</button></div>
    </article>)}
    {scenes.length<3&&<><label>关键画面位置（秒）<input type="number" min="0" max="3599.999" step=".001"
      value={time} disabled={disabled} onChange={e=>changeTime(e.target.value)}/></label>
      <button type="button" className="secondary" disabled={disabled} onClick={()=>{
        const position=getPosition();
        if(position!==undefined&&Number.isFinite(position)&&position>=0&&position<3600)changeTime(position.toFixed(3));
        else setStatus('请先加载视频并选择画面位置。');
      }}>使用视频当前位置</button></>}
    {scenes.length<3&&<button type="button" className="secondary" disabled={disabled||at===null} onClick={()=>void extract()}>提取关键画面</button>}
    {preview&&<div>
      <img key={preview.frame_sha+':'+preview.at_ms} src={'data:image/jpeg;base64,'+preview.jpeg_base64}
        alt="核对原视频关键画面" style={{width:'100%',maxHeight:220,objectFit:'contain'}}
        onLoad={e=>setReady(e.currentTarget.naturalWidth>0)} onError={()=>{setReady(false);setStatus('画面显示失败，请重新提取。');}}/>
      {existing?<small>已选择的固定画面，重新核对后可保留原描述。修改请先移除此画面。</small>:
        <><label>家长核对的画面英文描述<input maxLength={160} disabled={disabled||!ready} value={description}
          onChange={e=>setDescription(e.target.value)} placeholder="Look, the door is blue."/></label>
        <button type="button" disabled={!canAdd} onClick={()=>{
          if(!canAdd||!preview)return;
          update([...scenes,{at_ms:preview.at_ms,frame_sha:preview.frame_sha,description:description.trim()}].sort((a,b)=>a.at_ms-b.at_ms));
          setPreview(null);setReady(false);setDescription('');setStatus('审核画面已加入。');
        }}>确认加入审核画面</button></>}
    </div>}
    {status&&<p role="status">{status}</p>}
  </details>;
}


type CaptionTrack={index:number;codec:string;language:string;supported:boolean};
type ExtractedUnitCaptions={media_sha:string;track_sha:string;track:CaptionTrack;cues:UnitCaptionCue[]};
const cueSpan=(cue:UnitCaptionCue)=>(cue.start_ms/1000).toFixed(3)+'–'+(cue.end_ms/1000).toFixed(3)+' 秒';
const plainCue=isUnitCaptionCue;

function UnitCaptionPicker({item,disabled,seek,onResolving,onChange}:{
  item:UnitMedia;disabled:boolean;seek:(ms:number)=>void;onResolving:(busy:boolean)=>void;onChange:(item:UnitMedia)=>void
}){
  const [tracks,setTracks]=useState<CaptionTrack[]>([]),[track,setTrack]=useState(item.captions?String(item.captions.track):'');
  const [extracted,setExtracted]=useState<ExtractedUnitCaptions|null>(null);
  const [status,setStatus]=useState(''),[working,setWorking]=useState(false);
  const lock=useRef(false),generation=useRef(0);
  useEffect(()=>()=>{generation.current++;},[]);
  const root='family/library/media/'+encodeURIComponent(item.media_id);
  const selection=item.captions;
  const update=(next:UnitCaptionSelection|null)=>{
    const {captions:old,...rest}=item;
    onChange(next?{...rest,captions:next}:rest);
  };
  async function run(work:(live:()=>boolean)=>Promise<void>){
    if(disabled||lock.current)return;
    lock.current=true;setWorking(true);setStatus('');onResolving(true);
    const id=++generation.current;const live=()=>generation.current===id;
    try{await work(live);}catch{if(live())setStatus('无法核对固定原字幕，请检查原视频或重新提取。');}
    finally{if(live()){lock.current=false;setWorking(false);onResolving(false);}}
  }
  async function analyze(){
    await run(async live=>{
      const data=await familyRequest<{caption_tracks:CaptionTrack[]}>(root+'/analyze','POST',{confirm:true});
      if(!live())return;
      setTracks(data.caption_tracks.filter(t=>t.supported));
      setExtracted(null);
      setTrack(selection?String(selection.track):'');
      if(!data.caption_tracks.some(t=>t.supported))setStatus('此视频没有支持的内嵌文字字幕。可直接观看或选关键画面；不会自动生成字幕。');
    });
  }
  async function extract(index:number){
    await run(async live=>{
      const data=await familyRequest<ExtractedUnitCaptions>(root+'/captions','POST',{confirm:true,track:index});
      if(!live())return;
      if(data.media_sha!==item.sha256||data.track.index!==index||!/^[a-f0-9]{64}$/.test(data.track_sha))throw new Error('revision');
      if(selection&&(selection.track!==index||selection.track_sha!==data.track_sha||
        selection.cues.some(c=>!data.cues.some(x=>x.index===c.index&&x.start_ms===c.start_ms&&x.end_ms===c.end_ms&&x.text===c.text))))
        throw new Error('selection changed');
      setExtracted(data);setTrack(String(index));setStatus(selection?'已核对现有固定字幕，可继续选择。':'请选择原字幕中需要带读的句子。');
    });
  }
  const selected=selection?.cues??[];
  const available=extracted?.cues.filter(c=>plainCue(c)&&!selected.some(s=>s.index===c.index))??[];
  const [choice,setChoice]=useState('');
  const candidate=available.find(c=>String(c.index)===choice);
  return <details><summary>Momo 原字幕陪学（可选 · {selected.length}/3）</summary>
    <p>从同一内嵌文字字幕轨选择最多三句，固定原字幕和时间。它不是自动转写或画面识别，不作答、不计分。</p>
    {selected.map((c,i)=><article key={c.index} className="caption-teaching-card">
      <small>审核字幕 {i+1} · {cueSpan(c)}</small><p lang="en">{c.text}</p>
      <div className="actions"><button type="button" className="secondary" disabled={disabled} onClick={()=>seek(c.start_ms)}>定位字幕 {i+1}</button>
        <button type="button" className="secondary" disabled={disabled} onClick={()=>{const next=selected.filter(n=>n.index!==c.index);update(next.length&&selection?{...selection,cues:next}:null);setChoice('');}}>移除字幕 {i+1}</button></div>
    </article>)}
    {selection?<button type="button" className="secondary" disabled={disabled||working} onClick={()=>void extract(selection.track)}>重新核对固定字幕轨</button>:
      <><button type="button" className="secondary" disabled={disabled||working} onClick={()=>void analyze()}>检查原视频字幕轨</button>
      {!!tracks.length&&<><label>原字幕轨<select disabled={disabled||working} value={track} onChange={e=>{setTrack(e.target.value);setExtracted(null);setChoice('');}}>
        <option value="">选择内嵌文字字幕</option>{tracks.map(t=><option key={t.index} value={t.index}>{t.index} · {t.language} · {t.codec}</option>)}</select></label>
        <button type="button" className="secondary" disabled={disabled||working||!track} onClick={()=>void extract(Number(track))}>提取原字幕</button></>}</>}
    {extracted&&selected.length<3&&available.length>0&&<><label>选择原字幕句子<select disabled={disabled||working} value={choice} onChange={e=>setChoice(e.target.value)}>
      <option value="">选择需要陪读的一句</option>{available.map(c=><option key={c.index} value={c.index}>{cueSpan(c)} · {c.text}</option>)}</select></label>
      {candidate&&<article className="caption-teaching-card"><small>{cueSpan(candidate)}</small><p lang="en">{candidate.text}</p>
        <button type="button" className="secondary" disabled={disabled} onClick={()=>seek(candidate.start_ms)}>定位并核对原字幕</button>
        <button type="button" disabled={disabled||working} onClick={()=>{
          update({track:extracted.track.index,track_sha:extracted.track_sha,cues:[...selected,candidate].sort((a,b)=>a.index-b.index)});setChoice('');
        }}>确认加入审核字幕</button></article>}</>}
    {working&&<p role="status">本机正在检查原视频字幕…</p>}{status&&<p role="status">{status}</p>}
  </details>;
}
