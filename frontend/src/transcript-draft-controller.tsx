import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {captionPacket} from './caption-draft';
import {matchesTranscriptSource,transcriptPacket,transcriptSignature,validTranscriptReceipt,type TranscriptDraft,type TranscriptReceipt,type TranscriptSource} from './transcript-draft';

const empty={cue_index:-1,question:'',correct:'',alternate:''};
const emptySig=transcriptSignature(transcriptPacket(captionPacket(empty,empty,[],[]),{}));
type State={key:string|null;receipt:TranscriptReceipt|null;baseline:string;busy:boolean;conflict:boolean;uncertain:boolean;notice:string};
type Scope={key:string;busy:boolean};
const fresh=(key:string|null):State=>({key,receipt:null,baseline:emptySig,busy:false,conflict:false,uncertain:false,notice:''});

export function useTranscriptDraft(id:string,track:string,selection:string|null,source:TranscriptSource|null,value:TranscriptDraft,clear:()=>void,invalidate:()=>void){
  const key=selection!==null&&track!==''?id+':'+track+':'+selection:null;
  const path='family/library/media/'+encodeURIComponent(id)+'/transcript-drafts/'+track+'/'+selection;
  const signature=transcriptSignature(value);
  const scope=useRef<Scope|null>(null),latest=useRef({clear,invalidate});
  latest.current={clear,invalidate};
  const [state,setState]=useState(()=>fresh(key));
  const view=state.key===key?state:fresh(key);
  const dirty=!!source&&signature!==view.baseline;
  const active=(s:Scope)=>scope.current===s;
  function update(s:Scope,patch:Partial<State>){if(active(s))setState(old=>old.key===s.key?{...old,...patch}:old);}
  useEffect(()=>{
    if(!key){scope.current=null;setState(fresh(null));return;}
    const s={key,busy:false};scope.current=s;setState(fresh(key));return()=>{if(active(s))scope.current=null;};
  },[key]);
  async function load(reset:boolean):Promise<TranscriptReceipt|null>{
    const s=scope.current;if(!s||s.key!==key||s.busy||selection===null)return null;
    s.busy=true;latest.current.invalidate();update(s,{busy:true,notice:''});
    try{
      const receipt=await familyRequest<unknown>(path);
      if(!validTranscriptReceipt(receipt,id,Number(track),selection))throw new Error('invalid receipt');
      if(view.receipt&&receipt.source_sha256!==view.receipt.source_sha256)throw new Error('409');
      if(!active(s))return null;
      if(!reset&&source&&view.receipt&&(receipt.revision!==view.receipt.revision||receipt.track_sha!==view.receipt.track_sha)){
        update(s,{conflict:true,notice:'其他设备已修改草稿，当前输入仍保留。请明确读取最新草稿。'});return null;
      }
      if(reset)latest.current.clear();
      update(s,{receipt,baseline:receipt.draft?transcriptSignature(receipt.draft):emptySig,conflict:false,uncertain:false,
        notice:receipt.draft?'已找到私有转写草稿。请重新转写相同原音后继续。':''});
      return receipt;
    }catch(e){
      const mismatch=e instanceof Error&&e.message==='409';
      update(s,{conflict:view.conflict||mismatch,uncertain:true,
        notice:mismatch?'原音版本不可用，草稿仍保留。':'暂时无法读取草稿，当前输入仍保留。'});return null;
    }finally{s.busy=false;update(s,{busy:false});}
  }
  function accept(receipt:TranscriptReceipt,result:TranscriptSource){
    const s=scope.current;if(!s||s.key!==key)return false;
    if(!matchesTranscriptSource(receipt,result)||source&&(source.track_sha!==result.track_sha||source.media_sha!==result.media_sha)){
      update(s,{conflict:true,notice:'原音、转写版本或段落已变化。草稿仍保留，不会套用旧校对和答案。'});return false;
    }
    update(s,{notice:receipt.draft?'原音和转写版本一致，已恢复草稿；请重新听音审核。':''});
    return true;
  }
  async function save(){
    const s=scope.current,prior=view.receipt;
    if(!s||s.key!==key||s.busy||!source?.receipt||!prior||!dirty||view.conflict||selection===null||!matchesTranscriptSource(prior,source))return;
    s.busy=true;latest.current.invalidate();update(s,{busy:true,notice:''});
    try{
      const receipt=await familyRequest<unknown>(path,'PUT',{source_sha256:prior.source_sha256,track_sha:source.track_sha,
        proof:source.receipt,expected_revision:prior.revision,draft:value});
      if(!validTranscriptReceipt(receipt,id,Number(track),selection)||!matchesTranscriptSource(receipt,source)||!receipt.draft||
        transcriptSignature(receipt.draft)!==signature||![prior.revision,prior.revision+1].includes(receipt.revision))throw new Error('invalid receipt');
      update(s,{receipt,baseline:signature,conflict:false,uncertain:false,notice:'私有转写草稿已保存，版本 '+receipt.revision+'。尚未生成课堂。'});
    }catch(e){
      const conflict=e instanceof Error&&e.message==='409';
      const rejected=e instanceof Error&&['403','404','422','429','503'].includes(e.message);
      update(s,{conflict,uncertain:!conflict&&!rejected,notice:conflict?'草稿或原音凭证已变化，保留当前输入。重新转写核对，或明确读取最新草稿。':
        rejected?'未能保存，请核对原音后重试。':'保存结果暂未确认，请保持输入再次保存，或读取最新草稿。'});
    }finally{s.busy=false;update(s,{busy:false});}
  }
  function reload(){
    if(dirty&&!window.confirm('读取最新草稿将替换当前未保存的输入。确定继续？'))return;
    void load(true);
  }
  return {busy:view.busy,dirty,blocked:!!key&&(!view.receipt||view.conflict||view.uncertain),revision:view.receipt?.revision??0,updatedAt:view.receipt?.updated_at??null,notice:view.notice,
    canSave:!!source?.receipt&&!!view.receipt&&dirty&&!view.conflict&&matchesTranscriptSource(view.receipt,source),save,reload,read:()=>load(false),accept};
}

export function TranscriptDraftActions({draft,disabled}:{draft:ReturnType<typeof useTranscriptDraft>;disabled:boolean}){
  return <div className="sfb-form" aria-label="私有转写备课草稿">
    <small>每条原音轨及所选时间段独立保存，仅保存编辑输入。重新转写和听音审核后才可编课。</small>
    {draft.revision>0&&<small>已保存转写草稿版本 {draft.revision}</small>}
    <div className="sfb-media-actions">
      <button type="button" className="secondary" disabled={disabled||draft.busy||!draft.canSave} onClick={()=>void draft.save()}>保存转写备课草稿</button>
      <button type="button" className="secondary" disabled={disabled||draft.busy} onClick={draft.reload}>读取最新转写草稿</button>
    </div>
    {draft.notice&&<p role="status">{draft.notice}</p>}
  </div>;
}
