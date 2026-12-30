import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {captionPacket,captionSignature,matchesCaptionSource,validCaptionReceipt,type CaptionDraft,type CaptionReceipt} from './caption-draft';

type Source=Parameters<typeof matchesCaptionSource>[1];
type State={key:string|null;receipt:CaptionReceipt|null;baseline:string;busy:boolean;conflict:boolean;uncertain:boolean;notice:string};
type Scope={key:string;busy:boolean};
const empty={cue_index:-1,question:'',correct:'',alternate:''};
const emptySignature=captionSignature(captionPacket(empty,empty,[],[]));
const fresh=(key:string|null,baseline:string):State=>({key,receipt:null,baseline,busy:!!key,conflict:false,uncertain:false,notice:''});

export function useCaptionDraft(id:string,track:string,enabled:boolean,source:Source|null,value:CaptionDraft,clear:()=>void,invalidate:()=>void){
  const key=enabled&&track!==''?id+':'+track:null;
  const path='family/library/media/'+encodeURIComponent(id)+'/caption-drafts/'+track;
  const signature=captionSignature(value);
  const scope=useRef<Scope|null>(null),latest=useRef({clear,invalidate,signature});
  latest.current={clear,invalidate,signature};
  const [state,setState]=useState(()=>fresh(key,signature));
  const view=state.key===key?state:fresh(key,signature);
  const dirty=!!source&&signature!==view.baseline;
  const active=(s:Scope)=>scope.current===s;
  function update(s:Scope,patch:Partial<State>){if(active(s))setState(old=>old.key===s.key?{...old,...patch}:old);}
  async function load(s:Scope,reset:boolean){
    if(s.busy||!active(s))return;
    s.busy=true;latest.current.invalidate();update(s,{busy:true,notice:''});
    try{
      const receipt=await familyRequest<unknown>(path);
      if(!validCaptionReceipt(receipt,id,Number(track)))throw new Error('invalid receipt');
      if(view.receipt&&receipt.source_sha256!==view.receipt.source_sha256)throw new Error('409');
      if(!active(s))return;
      if(reset)latest.current.clear();
      update(s,{receipt,baseline:receipt.draft?captionSignature(receipt.draft):emptySignature,
        conflict:false,uncertain:false,notice:receipt.draft?'已找到私有草稿。请重新提取原字幕，核对后再继续。':''});
    }catch(e){
      const mismatch=e instanceof Error&&e.message==='409';
      update(s,{conflict:view.conflict||mismatch,uncertain:true,notice:mismatch?'原件版本不可用，草稿仍保留。':'暂时无法读取草稿，当前输入仍保留。'});
    }finally{s.busy=false;update(s,{busy:false});}
  }
  useEffect(()=>{
    if(!key){scope.current=null;setState(fresh(null,latest.current.signature));return;}
    const s={key,busy:false};scope.current=s;setState(fresh(key,latest.current.signature));void load(s,false);
    return()=>{if(active(s))scope.current=null;};
  },[key]);
  function accept(extracted:Source):CaptionReceipt|null{
    const s=scope.current,receipt=view.receipt;
    if(!s||s.key!==key||!receipt||view.conflict||view.uncertain)return null;
    if(!matchesCaptionSource(receipt,extracted)||source&&(source.track_sha!==extracted.track_sha||source.media_sha!==extracted.media_sha)){
      update(s,{conflict:true,notice:'原字幕版本或段落已变化，保留原草稿，不会套用旧答案。'});return null;
    }
    update(s,{notice:receipt.draft?'已核对原字幕版本，可以继续编辑。请重新审核题目。':''});
    return receipt;
  }
  async function save(){
    const s=scope.current,prior=view.receipt;
    if(!s||s.key!==key||s.busy||!source||!prior||!dirty||view.conflict||!matchesCaptionSource(prior,source))return;
    s.busy=true;latest.current.invalidate();update(s,{busy:true,notice:''});
    try{
      const receipt=await familyRequest<unknown>(path,'PUT',{source_sha256:prior.source_sha256,track_sha:source.track_sha,expected_revision:prior.revision,draft:value});
      if(!validCaptionReceipt(receipt,id,Number(track))||!matchesCaptionSource(receipt,source)||!receipt.draft||
        captionSignature(receipt.draft)!==signature||![prior.revision,prior.revision+1].includes(receipt.revision))throw new Error('invalid receipt');
      update(s,{receipt,baseline:signature,conflict:false,uncertain:false,notice:'私有字幕草稿已保存，版本 '+receipt.revision+'。尚未生成课堂。'});
    }catch(e){
      const conflict=e instanceof Error&&e.message==='409';
      const rejected=e instanceof Error&&['403','404','422','429','503'].includes(e.message);
      update(s,{conflict,uncertain:!conflict&&!rejected,notice:conflict?'草稿或原字幕已变化，当前输入仍保留。请读取最新草稿。':
        rejected?'未能保存，请核对原字幕后重试。':'保存结果暂未确认，请保持输入再次保存，或读取最新草稿。'});
    }finally{s.busy=false;update(s,{busy:false});}
  }
  function reload(){
    const s=scope.current;if(!s||s.key!==key||s.busy)return;
    if(dirty&&!window.confirm('读取最新草稿将替换当前未保存的输入。确定继续？'))return;
    void load(s,true);
  }
  const blocked=!!key&&(!view.receipt||view.conflict||view.uncertain);
  return {busy:view.busy,dirty,blocked,conflict:view.conflict,revision:view.receipt?.revision??0,notice:view.notice,
    canSave:!!source&&!!view.receipt&&dirty&&!view.conflict&&matchesCaptionSource(view.receipt,source),save,reload,accept};
}

export function CaptionDraftActions({draft,disabled}:{draft:ReturnType<typeof useCaptionDraft>;disabled:boolean}){
  return <div className="sfb-form" aria-label="私有字幕备课草稿">
    <small>每条原字幕轨独立保存。保存不代表审核或生成课堂。</small>
    {draft.revision>0&&<small>已保存草稿版本 {draft.revision}</small>}
    <div className="sfb-media-actions">
      <button type="button" className="secondary" disabled={disabled||draft.busy||!draft.canSave} onClick={()=>void draft.save()}>保存字幕备课草稿</button>
      <button type="button" className="secondary" disabled={disabled||draft.busy} onClick={draft.reload}>读取最新字幕草稿</button>
    </div>
    {draft.notice&&<p role="status">{draft.notice}</p>}
  </div>;
}
