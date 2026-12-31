"""Reproducible local MediaPipe CPU/video comparison, no camera or uploaded pixels.

Build frontend first. Provide official, SHA-256-checked model candidates in
SFB_VISION_CANDIDATE_DIR (optional), SFB_CHROME and SFB_NODE. Set
SFB_VISION_ROI=1 for interleaved original/80%/60% central crop trials. The report is
controlled photo/canvas observations, not a real-phone or accuracy estimate.
"""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import statistics
import subprocess
import threading

from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
FRONT=ROOT/"frontend"
DIST=FRONT/"dist"
FIXTURES=ROOT/"tests/fixtures/vision-eval"
MANIFEST=json.loads((FIXTURES/"manifest.json").read_text(encoding="utf-8"))
PINNED={
    "lite0-float32":("ball-detector.tflite","40338edf5ec70d43e318b0a716a84d4564cd1802759a7a07170c7e43796dbf58"),
    "lite2-int8":("lite2-int8.tflite","b3f50554cb0ea559e90328845f7d9ba4d13c8bff372914d24e06bc8bb72fa896"),
    "lite2-float32":("lite2-float32.tflite","ad2abbf2b4e10585e15176fd7b5ef03c28dda959ae26fc142549fdd1814db91d"),
    "ssd-mobilenet-v2-float32":("ssd-mobilenet-v2-float32.tflite","b8ccb1a25d45455ba52e85f26531948e1cb75efeb94c7c3d456d54fd4d6fbdd2"),
}
LEGACY_TARGETS=("ball","book","cup","bottle","teddy-bear")
UNIT_ONLY_TARGETS=("apple",)
TARGETS=LEGACY_TARGETS+UNIT_ONLY_TARGETS
ROI_SCALES=(1,.8,.6) if os.getenv("SFB_VISION_ROI")=="1" else (1,)

def checked(path,expected):
    raw=path.read_bytes()
    assert hashlib.sha256(raw).hexdigest()==expected,path.name
    return raw

# Compile the authoritative TS frame rules, not a copy/reimplementation.
rules=subprocess.check_output([os.environ.get("SFB_NODE","node"),"-e",
    "const fs=require('fs'),ts=require('typescript');"
    "process.stdout.write(ts.transpileModule(fs.readFileSync('src/vision-targets.ts','utf8'),"
    "{compilerOptions:{module:ts.ModuleKind.ESNext,target:ts.ScriptTarget.ES2022}}).outputText)"],
    cwd=FRONT)
bundle=FRONT/"node_modules/@mediapipe/tasks-vision/vision_bundle.mjs"
assets={"/":(b"<!doctype html><meta charset=utf-8><title>Offline vision evaluation</title>","text/html"),
        "/vision.js":(bundle.read_bytes(),"text/javascript"),"/rules.js":(rules,"text/javascript")}
for path in sorted((DIST/"vendor/wasm").glob("*")):
    if path.is_file():
        assets["/wasm/"+path.name]=(path.read_bytes(),"application/wasm" if path.suffix==".wasm" else "text/javascript")
models={}
for key,(file,digest) in PINNED.items():
    if key=="lite0-float32":path=DIST/"vendor"/file
    elif os.getenv("SFB_VISION_CANDIDATE_DIR"):path=Path(os.environ["SFB_VISION_CANDIDATE_DIR"])/file
    else:continue
    assets["/models/"+key+".tflite"]=(checked(path,digest),"application/octet-stream")
    models[key]=digest
ids=set()
for row in MANIFEST:
    id=row["id"]
    assert id not in ids and row["target"] in TARGETS
    assert row["license"] in {"CC0-1.0","Met Open Access CC0"}
    ids.add(id)
    fp=FIXTURES/row["frame"]
    assert fp.parent==FIXTURES
    assets["/photos/"+id+".jpg"]=(checked(fp,row["frame_sha256"]),"image/jpeg")

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        value=assets.get(self.path)
        if value is None:
            self.send_error(404);return
        raw,mime=value
        self.send_response(200);self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
    def log_message(self,*args):pass

# Explicitly cover presentation, dim light, framing and absent target.
# Whole photographs are letterboxed, not cropped around a model result.
cases=[]
for row in MANIFEST:
    cases.append(dict(id=row["id"],target=row["target"],mode="full",expected="target"))
    cases.append(dict(id=row["id"],target=row["target"],mode="dim",expected="target"))
    cases.append(dict(id=row["id"],target=row["target"],mode="edge",expected="no-target-hold"))
    # Preserve the historic five-class mismatch sequence exactly.
    other=LEGACY_TARGETS[(LEGACY_TARGETS.index(row["target"])+1)%len(LEGACY_TARGETS)] if row["target"] in LEGACY_TARGETS else "ball"
    cases.append(dict(id=row["id"],target=other,mode="full",expected="no-target-hold"))
    if row["target"] in LEGACY_TARGETS:
        for extra in UNIT_ONLY_TARGETS:
            cases.append(dict(id=row["id"],target=extra,mode="full",expected="no-target-hold"))
# Deliberately exercise an image displayed in a simulated screen. This is NOT
# a camera looking at a physical print or a real held 3D object.
for target in TARGETS:
    row=next((row for row in MANIFEST if row["target"]==target),None)
    if row:cases.append(dict(id=row["id"],target=target,mode="display",expected="image-only"))
    cases.append(dict(id=None,target=target,mode="blank",expected="no-target-hold"))

INIT=r"""
async (name)=>{
  const {ObjectDetector,FilesetResolver}=await import('/vision.js');
  const rules=await import('/rules.js'),files=await FilesetResolver.forVisionTasks('/wasm');
  const loadStart=performance.now();
  const model=await ObjectDetector.createFromOptions(files,{baseOptions:{modelAssetPath:'/models/'+name+'.tflite',delegate:'CPU'},runningMode:'VIDEO',maxResults:4,scoreThreshold:.4});
  const loadMs=performance.now()-loadStart;
  const canvas=document.createElement('canvas');canvas.width=640;canvas.height=480;
  const c=canvas.getContext('2d'),video=document.createElement('video');
  video.muted=true;video.playsInline=true;video.srcObject=canvas.captureStream(20);
  const state={photo:null,mode:'blank',frame:0};
  const roi=document.createElement('canvas');roi.width=640;roi.height=480;const rc=roi.getContext('2d');
  const sleep=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const draw=()=>{
    c.fillStyle='#a8aaa5';c.fillRect(0,0,640,480);
    const p=state.photo;
    if(p){
      if(state.mode==='edge')c.drawImage(p,0,0,132,99);
      else if(state.mode==='display'){
        c.fillStyle='#27292b';c.fillRect(64,40,512,400);
        c.drawImage(p,80,56,480,360);
        c.fillStyle='#444';c.fillRect(296,432,48,18);
      }else{
        c.filter=state.mode==='dim'?'brightness(0.55)':'none';
        c.drawImage(p,0,0,640,480);c.filter='none';
      }
    }
    c.fillStyle=state.frame++%2?'#a8aaa5':'#a8aaa6';c.fillRect(0,0,1,1);
  };
  draw();const timer=setInterval(draw,50);await video.play();
  while(video.readyState<2||video.currentTime===0)await sleep(50);
  model.detectForVideo(video,performance.now()); // warm-up distinct from cases
  window.evalVision={
    loadMs,async run(test){
      state.mode=test.mode;state.photo=null;
      if(test.id){const im=new Image();im.src='/photos/'+test.id+'.jpg';await im.decode();state.photo=im}
      await sleep(150);
      const samples=[];let hold=null,stableTarget=false,stableOther=false,lastFrame=-1,lastPresented=-1,lastFreshAt=performance.now();
      const start=performance.now(),deadline=start+2200;
      while(performance.now()<deadline){
        const now=performance.now(),presented=video.getVideoPlaybackQuality?.().totalVideoFrames;
        if(video.readyState>=2&&video.currentTime>lastFrame&&(presented===undefined||presented>lastPresented)){
          lastFrame=video.currentTime;lastPresented=presented??lastPresented;lastFreshAt=now;
          let detections;
          if(test.crop===1){detections=model.detectForVideo(video,now).detections;}
          else{
            const w=video.videoWidth*test.crop,h=video.videoHeight*test.crop;
            const x=(video.videoWidth-w)/2,y=(video.videoHeight-h)/2;
            rc.drawImage(video,x,y,w,h,0,0,roi.width,roi.height);
            const raw=model.detectForVideo(roi,now).detections;
            detections=raw.map(d=>{
              const b=d.boundingBox;
              const whole=b.originX>=.02*roi.width && b.originY>=.02*roi.height &&
                b.originX+b.width<=.98*roi.width && b.originY+b.height<=.98*roi.height;
              return {...d,boundingBox:whole?{originX:x+b.originX*w/roi.width,originY:y+b.originY*h/roi.height,width:b.width*w/roi.width,height:b.height*h/roi.height}:undefined};
            });
          }
          const end=performance.now();
          const actual=rules.observeVisionFrame(detections,test.target,rules.isVisionTarget(test.target),video.videoWidth,video.videoHeight);
          const timing=rules.visionTiming(now,performance.now(),deadline);
          const score=Math.max(0,...detections.flatMap(d=>d.categories).filter(x=>x.categoryName===rules.unitVisionTargets[test.target].category).map(x=>x.score));
          const processed=timing.kind==='fresh';
          if(!processed)hold=null;
          else{
            hold=rules.holdVisionFrame(hold,actual,now);
            if(rules.stableVisionHold(hold)){
              if(hold.candidate.choice===test.target)stableTarget=true;
              else stableOther=true; // actual app requires child's explicit confirmation
            }
          }
          samples.push({duration:end-now,start:now-start,score,processed,frame:actual.kind==='candidate'?actual.choice:actual.reason,
            labels:detections.flatMap(d=>d.categories).map(x=>({category:x.categoryName,score:x.score}))});
        }else if(now-lastFreshAt>rules.visionFreshMs)hold=null;
        const timing=rules.visionTiming(now,performance.now(),deadline);
        if(timing.kind==='deadline')break;
        await sleep(timing.delayMs);
      }
      return {stableTarget,stableOther,samples};
    },
    close(){clearInterval(timer);video.srcObject.getTracks().forEach(t=>t.stop());model.close();}
  };
  return loadMs;
}
"""

def summarize(rows,load):
    # Each case is one observation, repeated frames are not independent samples.
    relevant=[r for r in rows if r["expected"]=="target"]
    neg=[r for r in rows if r["expected"]=="no-target-hold"]
    display=[r for r in rows if r["expected"]=="image-only"]
    durations=sorted(s["duration"] for r in rows for s in r["samples"])
    return dict(load_ms=round(load,1),cases=len(rows),target_holds=sum(r["stableTarget"] for r in relevant),
        target_cases=len(relevant),negative_target_holds=sum(r["stableTarget"] for r in neg),negative_cases=len(neg),
        display_holds=sum(r["stableTarget"] for r in display),display_cases=len(display),
        inference_frames=len(durations),median_ms=round(statistics.median(durations),1),
        p95_ms=round(durations[min(len(durations)-1,int(len(durations)*.95))],1),
        max_ms=round(durations[-1],1),fresh_frames=sum(s["processed"] for r in rows for s in r["samples"]),
        by_mode={mode:{"held":sum(r["stableTarget"] for r in rows if r["mode"]==mode and r["expected"]==expect),
            "cases":sum(r["mode"]==mode and r["expected"]==expect for r in rows)}
            for mode,expect in (("full","target"),("dim","target"),("edge","no-target-hold"),("display","image-only"))})

http=ThreadingHTTPServer(("127.0.0.1",0),Handler)
thread=threading.Thread(target=http.serve_forever,daemon=True);thread.start()
origin=f"http://127.0.0.1:{http.server_port}"
report={"source_count":len(MANIFEST),"sources":{target:sum(r["target"]==target for r in MANIFEST) for target in TARGETS},
        "models":{}}
try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv("SFB_CHROME","/usr/bin/chromium"),headless=True,args=["--disable-background-networking","--no-proxy-server"])
        report["chrome_version"]=browser.version
        for name,digest in models.items():
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            external=[]
            def gate(route):
                if not route.request.url.startswith(origin+"/") or route.request.method!="GET":
                    external.append(route.request.url);route.abort()
                else:route.continue_()
            ctx.route("**/*",gate)
            page=ctx.new_page();page.goto(origin)
            load=page.evaluate(INIT,name)
            rows=[]
            for case in cases:
                for crop in ROI_SCALES:
                    trial={**case,"crop":crop}
                    result=page.evaluate("test=>evalVision.run(test)",trial)
                    rows.append({**trial,**result})
            page.evaluate("evalVision.close()")
            assert not external,external
            summary=(summarize(rows,load) if len(ROI_SCALES)==1 else
                {str(crop):summarize([r for r in rows if r["crop"]==crop],load) for crop in ROI_SCALES})
            report["models"][name]={"sha256":digest,"summary":summary,"cases":rows}
            print(name,json.dumps(summary),flush=True)
            if os.getenv("SFB_VISION_REPORT"):
                Path(os.environ["SFB_VISION_REPORT"]).write_text(json.dumps(report,indent=2),encoding="utf-8")
            ctx.close()
        browser.close()
finally:
    http.shutdown();thread.join(5)
if os.getenv("SFB_VISION_REPORT"):
    Path(os.environ["SFB_VISION_REPORT"]).write_text(json.dumps(report,indent=2),encoding="utf-8")
