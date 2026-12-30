// These qualified capture choices must match the server's strict container/codec probe.
const formats=[
  {option:'audio/webm;codecs=opus',mime:'audio/webm',codec:'opus'},
  {option:'audio/ogg;codecs=opus',mime:'audio/ogg',codec:'opus'},
  {option:'audio/mp4;codecs=mp4a.40.2',mime:'audio/mp4',codec:'mp4a.40.2'},
] as const;
export type NativeCaptureFormat=typeof formats[number];

export function supportedNativeFormats(isSupported:(mime:string)=>boolean):NativeCaptureFormat[]{
  return formats.filter(({option})=>{try{return isSupported(option);}catch{return false;}});
}

export function nativeRecordingMime(format:NativeCaptureFormat,reported:readonly string[]):NativeCaptureFormat['mime']|null{
  // Browser metadata is only an early compatibility check. The backend still
  // probes the actual bytes; empty or container-only metadata is not proof.
  for(const raw of reported){
    if(!raw.trim())continue;
    const [mime,...params]=raw.toLowerCase().split(';').map(x=>x.trim());
    if(mime!==format.mime)return null;
    for(const param of params){
      const match=/^codecs\s*=\s*(.*)$/.exec(param);
      if(match&&match[1].trim().replace(/^"(.*)"$/,'$1')!==format.codec)return null;
    }
  }
  return format.mime;
}

export function createNativeRecorder(stream:MediaStream,candidates:readonly NativeCaptureFormat[]){
  for(const format of candidates){
    try{return {format,recorder:new MediaRecorder(stream,{mimeType:format.option})};}
    catch{/* Some browsers advertise a format that cannot be constructed. */}
  }
  return null;
}
