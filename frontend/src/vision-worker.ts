// Compiled as a classic, same-origin worker by prepare-vision.mjs. The
// pinned MediaPipe WASM loader uses importScripts in workers.
import {FilesetResolver,ObjectDetector} from '@mediapipe/tasks-vision';
import type {VisionWorkerRequest,VisionWorkerResponse} from './vision-worker-client';

const worker=self as unknown as {
  onmessage:((event:MessageEvent<VisionWorkerRequest>)=>void)|null;
  postMessage:(message:VisionWorkerResponse)=>void;
};
let model:ObjectDetector|null=null;
let initializing=false;
worker.onmessage=async ({data})=>{
  if(data.kind==='init'){
    if(initializing)return;
    initializing=true;
    try{
      const files=await FilesetResolver.forVisionTasks(data.wasmURL);
      model=await ObjectDetector.createFromOptions(files,{
        baseOptions:{modelAssetPath:data.modelURL,delegate:'CPU'},runningMode:'VIDEO',
        maxResults:4,scoreThreshold:.4,
      });
      worker.postMessage({kind:'ready'});
    }catch{worker.postMessage({kind:'failed'});}
    return;
  }
  const {bitmap,sequence,at}=data;
  try{
    if(!model)throw new Error('Detector unavailable');
    const started=performance.now();
    const detections=model.detectForVideo(bitmap,at).detections;
    const duration=performance.now()-started;
    worker.postMessage({kind:'result',sequence,at,detections,duration});
  }catch{worker.postMessage({kind:'failed'});}
  finally{bitmap.close();}
};
