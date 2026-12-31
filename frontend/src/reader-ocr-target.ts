export type ReaderOcrTarget='own_computer'|'private_server';
export function readerOcrTarget(value:{available:boolean;target?:unknown}):ReaderOcrTarget|null{
  if(value.available!==true)return null;
  return value.target==='private_server'?'private_server':value.target===undefined?'own_computer':null;
}
export function ocrConsent(target:ReaderOcrTarget,page:number):boolean{
  return target==='own_computer'||window.confirm(
    '确认在私有试点服务器离线识别已上传的授权教材第 '+page+' 页？不是手机本地识别，不发送到外部模型，仅生成待核对文字。');
}
export function ocrRequest(target:ReaderOcrTarget){
  return target==='private_server'?{confirm:true,target}:{confirm:true};
}
export function ocrResponseMatches(target:ReaderOcrTarget,response:{target?:unknown}){
  return target==='private_server'?response.target==='private_server':response.target===undefined;
}
