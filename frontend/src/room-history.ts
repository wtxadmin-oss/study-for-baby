// History carries an opaque room identifier only; the server's HttpOnly
// classroom cookie remains the sole browser access grant.
export type RoomHistory={sfb:'room';id:string;source:'family'|'direct'};
export type ClassroomHistory=RoomHistory|{sfb:'lobby'}|{sfb:'unavailable'}|{sfb:'invitation';id:string};
export const unavailableRoomNotice='原课堂已过期或当前浏览器无法访问，请在最近课堂中选择继续学习。';
export function readClassroomHistory(state:unknown):ClassroomHistory|null{
  if(!state||typeof state!=='object')return null;
  const value=state as Record<string,unknown>;
  if(value.sfb==='lobby')return {sfb:'lobby'};
  if(value.sfb==='unavailable')return {sfb:'unavailable'};
  const validId=typeof value.id==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(value.id);
  if(value.sfb==='invitation'&&validId)return {sfb:'invitation',id:value.id as string};
  if(value.sfb==='room'&&validId
      &&(value.source==='family'||value.source==='direct'))return {sfb:'room',id:value.id as string,source:value.source};
  return null;
}
export function roomRestoreId(entry:ClassroomHistory|null,allowLegacy:boolean,legacy:string|null){
  return entry?.sfb==='room'?entry.id:entry===null&&allowLegacy?legacy:null;
}
export function roomHistory(id:string,source:RoomHistory['source']):RoomHistory{
  return {sfb:'room',id,source};
}
