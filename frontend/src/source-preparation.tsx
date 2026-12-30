import {useEffect,useRef,useState} from 'react';
import {familyRequest} from './family-api';
import {readPrepareLocator,writePrepareLocator,clearPrepareLocator} from './paired-prepare';

type Operation={id:string;signature:string|null;confirmed:boolean};
type Scope={key:string;operation:Operation|null;busy:boolean};
type Receipt={id:string;status:string};
type Lookup='found'|'missing'|'unknown';
const jobs='family/authoring-jobs';
const statuses=['queued','running','succeeded','failed'];
const rejected=new Set(['403','404','409','422','429','503']);

type SourceLane='catalog'|'media-template'|'caption'|'transcript'|'scene'|'image';
const mediaLanes:SourceLane[]=['media-template','caption','transcript','scene','image'];
export function sourcePreparationKey(lane:SourceLane,id:string){return 'sfb-source-prepare:'+lane+':'+id;}

export function hasPendingSource(kind:'book'|'media',id:string){
  const lanes:SourceLane[]=kind==='book'?['catalog']:mediaLanes;
  return lanes.some(lane=>!!readPrepareLocator(sourcePreparationKey(lane,id)));
}

/** The tab keeps only an opaque job locator; source content, signed receipts
 * and review/consent are never persisted here. The server owns job identity. */
export function useSourcePreparation(key:string|null,onQueued:(jobId:string)=>Promise<void>,onConfirmed:()=>void){
  const current=useRef<Scope|null>(null);
  const [view,setView]=useState<{key:string|null;pending:boolean;busy:boolean;notice:string}>({key:null,pending:false,busy:false,notice:''});
  const callbacks=useRef({onQueued,onConfirmed});
  callbacks.current={onQueued,onConfirmed};
  const active=(scope:Scope)=>current.current===scope;
  function show(scope:Scope,notice?:string){
    if(!active(scope))return;
    const snapshot={key:scope.key,pending:!!scope.operation,busy:scope.busy};
    setView(v=>({...snapshot,notice:notice??(v.key===scope.key?v.notice:'')}));
  }
  function release(scope:Scope,op:Operation){
    if(!active(scope)||scope.operation!==op)return;
    clearPrepareLocator(scope.key,op.id);scope.operation=null;show(scope);
  }
  async function confirmed(scope:Scope,op:Operation,job:Receipt){
    if(job.id!==op.id||!statuses.includes(job.status))throw new Error('invalid job receipt');
    op.confirmed=true;
    if(!active(scope)||scope.operation!==op)return;
    callbacks.current.onConfirmed();
    show(scope,job.status==='failed'?'已确认原备课任务。任务失败，请在课程列表重试该任务。':'已确认备课任务，确认课程后才可上课。');
    try{await callbacks.current.onQueued(op.id);release(scope,op);}
    catch{show(scope,'备课任务已确认，列表暂未刷新。请查询上次任务，不要重复创建。');}
  }
  async function reconcile(scope:Scope,op:Operation):Promise<Lookup>{
    try{
      await confirmed(scope,op,await familyRequest<Receipt>(jobs+'/'+op.id));
      return 'found';
    }catch(e){
      const missing=e instanceof Error&&e.message==='404'&&!op.confirmed;
      show(scope,missing?'本次备课尚未确认。请重新核对，需要时使用原编号重试。':
        op.confirmed?'备课任务已确认，但暂时无法查询。请查询上次任务，不要重复创建。':
        '本次备课尚未确认，暂时无法查询。请查询上次任务，不要重复创建。');
      return missing?'missing':'unknown';
    }
  }
  async function check(scope:Scope){
    if(!active(scope)||scope.busy||!scope.operation)return;
    scope.busy=true;show(scope);
    try{await reconcile(scope,scope.operation);}
    finally{scope.busy=false;show(scope);}
  }
  useEffect(()=>{
    if(!key){current.current=null;setView({key:null,pending:false,busy:false,notice:''});return;}
    const saved=readPrepareLocator(key);
    const scope:Scope={key,operation:saved?{id:saved.id,signature:null,confirmed:false}:null,busy:false};
    current.current=scope;show(scope,'');
    if(saved)void check(scope);
    return()=>{if(active(scope))current.current=null;};
  },[key]);

  async function submit(path:string,packet:object){
    const scope=current.current;
    if(!scope||scope.key!==key||scope.busy)return;
    const signature=JSON.stringify(packet);
    scope.busy=true;show(scope,'');
    let op=scope.operation;
    const firstAttempt=!op;
    try{
      if(op){
        if(await reconcile(scope,op)!=='missing'||!active(scope))return;
        if(op.signature!==signature&&!window.confirm(
          '无法确认当前内容与上次完全一致。仅用原编号提交已重新核对的内容；已有任务不会被覆盖。确定继续？'))return;
        op.signature=signature;
      }else{
        op={id:crypto.randomUUID(),signature,confirmed:false};scope.operation=op;
      }
      writePrepareLocator(scope.key,{id:op.id,savedRevision:null});show(scope);
      try{await confirmed(scope,op,await familyRequest<Receipt>(path,'POST',{...packet,request_id:op.id}));}
      catch(e){
        const outcome=await reconcile(scope,op);
        if(firstAttempt&&outcome==='missing'&&active(scope)&&e instanceof Error&&rejected.has(e.message)){
          release(scope,op);show(scope,'');throw e;
        }
      }
    }finally{scope.busy=false;show(scope);}
  }
  return {busy:!!key&&(view.key!==key||view.busy),pending:view.key===key&&view.pending,
    notice:view.key===key?view.notice:'',submit,check:()=>{const scope=current.current;if(scope&&scope.key===key)void check(scope);}};
}

export function PreparationRecovery({preparation,disabled=false}:{preparation:ReturnType<typeof useSourcePreparation>;disabled?:boolean}){
  return <>{preparation.notice&&<p role="status" className="sfb-alert">{preparation.notice}</p>}
    {preparation.pending&&<button type="button" className="secondary" disabled={disabled||preparation.busy}
      onClick={preparation.check}>查询上次备课任务</button>}</>;
}
