import type {Detection} from './vision-targets';

export type VisionWorkerRequest=
  |{kind:'init';modelURL:string;wasmURL:string}
  |{kind:'frame';sequence:number;at:number;bitmap:ImageBitmap};
export type VisionWorkerResponse=
  |{kind:'ready'}
  |{kind:'failed'}
  |{kind:'result';sequence:number;at:number;detections:Detection[];duration:number};
type Result=Extract<VisionWorkerResponse,{kind:'result'}>;

export class LocalVisionWorker {
  private worker:Worker;
  private stopped=false;
  private initialized=false;
  private sequence=0;
  private pending:{kind:'init';resolve:()=>void;reject:(reason:Error)=>void}|
    {kind:'frame';sequence:number;at:number;resolve:(result:Result)=>void;reject:(reason:Error)=>void}|null=null;

  constructor(workerURL:string){
    this.worker=new Worker(workerURL);
    this.worker.onmessage=({data}:MessageEvent<VisionWorkerResponse>)=>{
      if(this.stopped)return;
      const pending=this.pending;
      if(!pending)return;
      if(data.kind==='failed'){this.stop();return;}
      if(data.kind==='ready'&&pending.kind==='init'){
        this.pending=null;this.initialized=true;pending.resolve();return;
      }
      if(data.kind==='result'&&pending.kind==='frame'&&data.sequence===pending.sequence&&data.at===pending.at){
        this.pending=null;pending.resolve(data);return;
      }
      // A mismatched reply is not evidence. End the failed local session.
      this.stop();
    };
    this.worker.onerror=()=>this.stop();
    this.worker.onmessageerror=()=>this.stop();
  }

  start(modelURL:string,wasmURL:string):Promise<void>{
    if(this.stopped||this.pending||this.initialized)return Promise.reject(new Error('Local detector unavailable'));
    return new Promise((resolve,reject)=>{
      this.pending={kind:'init',resolve,reject};
      try{this.worker.postMessage({kind:'init',modelURL,wasmURL} satisfies VisionWorkerRequest);}
      catch{this.stop();}
    });
  }

  // The worker owns a successfully transferred bitmap; the caller never
  // reuses it. Failed transfers and rejected calls release it here.
  detect(bitmap:ImageBitmap,at:number):Promise<Result>{
    if(this.stopped||!this.initialized||this.pending){
      bitmap.close();return Promise.reject(new Error('Local detector unavailable'));
    }
    const sequence=++this.sequence;
    return new Promise((resolve,reject)=>{
      this.pending={kind:'frame',sequence,at,resolve,reject};
      try{this.worker.postMessage({kind:'frame',sequence,at,bitmap} satisfies VisionWorkerRequest,[bitmap]);}
      catch{bitmap.close();this.stop();}
    });
  }

  stop(){
    if(this.stopped)return;
    this.stopped=true;
    const pending=this.pending;this.pending=null;
    this.worker.onmessage=null;this.worker.onerror=null;this.worker.onmessageerror=null;
    this.worker.terminate();
    pending?.reject(new Error('Local detector stopped'));
  }
}
