export type PendingInvitation = {token:string;courseId:string;entryId?:string;openingProof?:string};
const proofPattern=/^[0-9a-f]{64}$/;

export function decodeInvitation(token:unknown,courseId:unknown):PendingInvitation|null {
  return typeof token==='string' && /^[a-zA-Z0-9_-]{40,80}$/.test(token) &&
    typeof courseId==='string' && /^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(courseId) && courseId.length<=40
    ? {token,courseId}:null;
}

export function readPendingInvitation(value:string|null,entryId?:string):PendingInvitation|null {
  try {
    const stored=JSON.parse(value??'null');
    if(!stored||stored.entryId!==entryId)return null;
    const decoded=decodeInvitation(stored.token,stored.courseId);
    if(!decoded)return null;
    return {...decoded,...(entryId?{entryId}:{}),
      ...(typeof stored.openingProof==='string'&&proofPattern.test(stored.openingProof)?{openingProof:stored.openingProof}:{})};
  }catch{return null;}
}

export function withOpeningProof(pending:PendingInvitation):PendingInvitation {
  if(pending.openingProof)return pending;
  const bytes=crypto.getRandomValues(new Uint8Array(32));
  return {...pending,openingProof:Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('')};
}
