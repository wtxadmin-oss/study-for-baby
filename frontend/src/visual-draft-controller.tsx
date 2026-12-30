import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {validVisualReceipt,visualDraftSignature,type VisualDraft,type VisualReceipt} from './visual-draft';

type Snapshot={receipt:VisualReceipt;signature:string};
type Scope={key:string;busy:boolean;initial:string};
type State={key:string|null;snapshot:Snapshot|null;busy:boolean;conflict:boolean;uncertain:boolean;notice:string};
const fresh=(key:string|null):State=>({key,snapshot:null,busy:!!key,conflict:false,uncertain:false,notice:''});

export function useVisualDraft(assetId:string,enabled:boolean,value:VisualDraft,apply:(draft:VisualDraft|null)=>void,onInvalidate:()=>void){
  const key=enabled?assetId+':'+value.kind:null;
  const path='family/library/media/'+encodeURIComponent(assetId)+'/visual-draft';
  const scope=useRef<Scope|null>(null),latest=useRef({value,apply,onInvalidate});
  latest.current={value,apply,onInvalidate};
  const [state,setState]=useState<State>(()=>fresh(key));
  const view=state.key===key?state:fresh(key);
  const signature=visualDraftSignature(value);
  const dirty=signature!==(view.snapshot?.signature??scope.current?.initial??signature);
  const active=(s:Scope)=>scope.current===s;
  function update(s:Scope,patch:Partial<State>){
    if(active(s))setState(old=>old.key===s.key?{...old,...patch}:old);
  }
  async function load(s:Scope){
    if(!active(s)||s.busy)return;
    const priorSource=view.snapshot?.receipt.source_sha256;
    s.busy=true;latest.current.onInvalidate();update(s,{busy:true,notice:''});
    try{
      const receipt=await familyRequest<unknown>(path);
      if(!validVisualReceipt(receipt,assetId,value.kind))throw new Error('invalid draft receipt');
      if(priorSource&&receipt.source_sha256!==priorSource)throw new Error('409');
      if(!active(s))return;
      latest.current.apply(receipt.draft);
      latest.current.onInvalidate();
      update(s,{snapshot:{receipt,signature:receipt.draft?visualDraftSignature(receipt.draft):s.initial},
        conflict:false,uncertain:false,notice:receipt.draft?'已恢复私有备课草稿，请重新查看原件并审核。尚未生成课堂。':''});
    }catch(e){
      const mismatch=e instanceof Error&&e.message==='409';
      update(s,{conflict:view.conflict||mismatch,uncertain:true,
        notice:mismatch?'原素材版本不可用，当前输入和已保存草稿仍保留。请恢复原件后读取。':
          '暂时无法读取草稿，请重试。'});
    }
    finally{s.busy=false;update(s,{busy:false});}
  }
  useEffect(()=>{
    if(!key){scope.current=null;setState(fresh(null));return;}
    const s:Scope={key,busy:false,initial:visualDraftSignature(latest.current.value)};
    scope.current=s;setState(fresh(key));void load(s);
    return()=>{if(active(s))scope.current=null;};
  },[key]);
  async function save(){
    const s=scope.current,prior=view.snapshot;
    if(!s||s.key!==key||s.busy||!prior||!dirty||view.conflict)return;
    const packet=value,packetSignature=signature;
    s.busy=true;latest.current.onInvalidate();update(s,{busy:true,notice:''});
    try{
      const receipt=await familyRequest<unknown>(path,'PUT',{source_sha256:prior.receipt.source_sha256,
        expected_revision:prior.receipt.revision,draft:packet});
      if(!validVisualReceipt(receipt,assetId,value.kind)||receipt.source_sha256!==prior.receipt.source_sha256||
        !receipt.draft||visualDraftSignature(receipt.draft)!==packetSignature||
        ![prior.receipt.revision,prior.receipt.revision+1].includes(receipt.revision))throw new Error('invalid draft receipt');
      update(s,{snapshot:{receipt,signature:packetSignature},conflict:false,uncertain:false,
        notice:'私有备课草稿已保存，版本 '+receipt.revision+'。尚未生成课堂。'});
    }catch(e){
      const conflict=e instanceof Error&&e.message==='409';
      const rejected=e instanceof Error&&['403','404','422','429','503'].includes(e.message);
      update(s,{conflict,uncertain:!conflict&&!rejected,
        notice:conflict?'草稿或原素材版本已变化，当前输入仍保留。请读取最新草稿后再继续。':
          rejected?'未能保存，请检查原件或画面位置后重试。':'保存结果暂未确认。请保持内容再次保存，或读取最新草稿。'});
    }finally{s.busy=false;update(s,{busy:false});}
  }
  function reload(){
    const s=scope.current;
    if(!s||s.key!==key||s.busy)return;
    if(dirty&&!window.confirm('读取最新草稿将替换当前未保存的输入。确定继续？'))return;
    void load(s);
  }
  return {busy:view.busy,dirty,conflict:view.conflict,uncertain:view.uncertain,
    sourceSha:view.snapshot?.receipt.source_sha256??null,revision:view.snapshot?.receipt.revision??0,
    blocked:!view.snapshot||view.conflict||view.uncertain,notice:view.notice,save,reload};
}

export function VisualDraftActions({draft,disabled=false,canSave=true}:{draft:ReturnType<typeof useVisualDraft>;disabled?:boolean;canSave?:boolean}){
  return <div className="sfb-form" aria-label="私有媒体备课草稿">
    <small>每份原素材保留一份可继续编辑的草稿。保存不代表审核、生成课程或模型授权。</small>
    {draft.revision>0&&<small>已保存草稿版本 {draft.revision}</small>}
    <div className="sfb-media-actions">
      <button type="button" className="secondary" disabled={disabled||draft.busy||!draft.sourceSha||!draft.dirty||draft.conflict||!canSave}
        onClick={()=>void draft.save()}>保存备课草稿</button>
      <button type="button" className="secondary" disabled={disabled||draft.busy} onClick={draft.reload}>读取最新草稿</button>
    </div>
    {draft.notice&&<p role="status">{draft.notice}</p>}
  </div>;
}
