/** A recovery locator, not proof of source review or an authorized POST.
 * Keep only the opaque operation ID and matching saved draft revision in this
 * tab. Reviewed textbook text, answers and consent remain in the form/server. */
export type PrepareLocator={id:string;savedRevision:number|null};
export type PrepareOperation=PrepareLocator&{signature:string|null};
type TabStorage=Pick<Storage,'getItem'|'setItem'|'removeItem'>;
const uuid=/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i;

export function prepareLocatorKey(manifestId:string,digest:string){
  return 'sfb-paired-prepare:'+manifestId+':'+digest;
}

export function readPrepareLocator(key:string,storage?:TabStorage):PrepareLocator|null{
  try{
    const raw=(storage??sessionStorage).getItem(key);
    if(!raw)return null;
    const value=JSON.parse(raw) as PrepareLocator;
    if(!value||typeof value.id!=='string'||!uuid.test(value.id)||
      !(value.savedRevision===null||Number.isSafeInteger(value.savedRevision)&&value.savedRevision>0))return null;
    return {id:value.id,savedRevision:value.savedRevision};
  }catch{return null;}
}

export function writePrepareLocator(key:string,operation:PrepareLocator,storage?:TabStorage){
  try{(storage??sessionStorage).setItem(key,JSON.stringify({id:operation.id,savedRevision:operation.savedRevision}));}catch{/* In-memory recovery remains possible. */}
}

export function clearPrepareLocator(key:string,id:string,storage?:TabStorage){
  try{if(readPrepareLocator(key,storage)?.id===id)(storage??sessionStorage).removeItem(key);}catch{/* The owner-scoped GET can still reconcile. */}
}

/** An exact same-session signature, or the exact persisted draft revision
 * restored unchanged, is eligible for ordinary retry after re-review. */
export function sameReviewedBrief(operation:PrepareOperation,signature:string,draftRevision:number|null,dirty:boolean){
  return operation.signature!==null?operation.signature===signature:
    operation.savedRevision!==null&&operation.savedRevision===draftRevision&&!dirty;
}
