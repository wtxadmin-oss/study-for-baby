"""Real pinned model and mobile-width Chromium; synthetic canvas, no physical camera.

Intercept only the built detector in this bench to impose a deterministic
1200ms inference stall (2500ms in the deadline case). CDP input is dispatched independently of page JS.
The old bundle can be measured with SFB_VISION_BASELINE=1; no production
delay, fake predictions, or external image transmission.
"""
import asyncio
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from threading import Thread
import time

from playwright.async_api import async_playwright, expect

root = Path(__file__).resolve().parents[1]
dist = root / "frontend/dist"
baseline = os.getenv("SFB_VISION_BASELINE") == "1"
sid = "00000000-0000-4000-8000-000000000001"
course = {"course_id":"my-toys","title":"My Toys","version":1,"step_id":"S04",
          "prompt":"Show me the ball.","flow":"full","timeout_seconds":12}
vision = {"session_id":sid,"course":course,"phase":"vision","result":None,"evidence":[]}
init = """
(() => {
  const state = window.cameraBench = {stream:null,workers:[]};
  const RealWorker=window.Worker;
  window.Worker=class extends RealWorker {
    constructor(...args){
      super(...args);this.stats={pending:0,maxPending:0,terminated:0};state.workers.push(this.stats);
      this.addEventListener('message',e=>{if(e.data?.kind==='result')this.stats.pending--;});
    }
    postMessage(data,...rest){
      if(data.kind==='frame'){this.stats.pending++;this.stats.maxPending=Math.max(this.stats.maxPending,this.stats.pending);}
      super.postMessage(data,...rest);
    }
    terminate(){this.stats.terminated++;super.terminate();}
  };
  Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:async constraints=>{
    if(constraints.audio!==false)throw Error('Unexpected audio');
    const canvas=document.createElement('canvas');canvas.width=640;canvas.height=480;
    const c=canvas.getContext('2d');let n=0;
    function draw(){c.fillStyle=n++%2?'#42654e':'#42654f';c.fillRect(0,0,640,480);}
    draw();const stream=canvas.captureStream(30);state.stream=stream;
    const timer=setInterval(()=>{if(stream.getTracks().every(t=>t.readyState==='ended'))clearInterval(timer);else draw();},33);
    return stream;
  }});
  sessionStorage.setItem('study-for-baby-s04',__SID__);
})();
""".replace("__SID__",json.dumps(sid))
stall = """console.log('SFB_BENCH_INFERENCE_START');const end=performance.now()+1200;while(performance.now()<end){}"""
class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(dist),**kwargs)
    def log_message(self,*args): pass

http=ThreadingHTTPServer(("127.0.0.1",0),Handler)
thread=Thread(target=http.serve_forever,daemon=True);thread.start()
origin="http://127.0.0.1:"+str(http.server_port)

async def main():
    async with async_playwright() as pw:
        browser=await pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=["--no-sandbox"])
        for action in (["skip"] if baseline else ["skip","stop","back","history-back","hide","restart","deadline"]):
            ctx=await browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            await ctx.add_init_script(init)
            events=[];external=[];started=asyncio.Event()
            async def gate(route):
                req=route.request
                if not req.url.startswith(origin+"/"):
                    external.append(req.url);await route.abort();return
                url=req.url[len(origin):]
                if url.startswith("/api/"):
                    if url=="/api/studio/session": value={"pilot":False,"authenticated":False}
                    elif url=="/api/courses": value=[]
                    elif url=="/api/classrooms/"+sid:
                        value=vision if action!="deadline" else {**vision,"course":{**course,"timeout_seconds":1}}
                    elif url=="/api/classrooms/"+sid+"/events":
                        event=req.post_data_json;events.append(event)
                        value={**vision,"phase":"done","result":event["kind"],"evidence":[{"stage":"vision","result":event["kind"]}]}
                    else: value={"vision":False}
                    await route.fulfill(status=200,content_type="application/json",body=json.dumps(value));return
                # Worker preamble executes in the classic worker before the actual
                # pinned detector handler. No predictions are substituted.
                if not baseline and url=="/vendor/vision-worker.js":
                    path=dist/url.lstrip("/")
                    delay=stall.replace("+1200","+2500") if action=="deadline" else stall
                    source="self.addEventListener('message',e=>{if(e.data?.kind==='frame'){"+delay+"}});\n"+path.read_text()
                    await route.fulfill(status=200,content_type="text/javascript",body=source);return
                await route.continue_()
            await ctx.route("**/*",gate)
            page=await ctx.new_page()
            page.on("console",lambda m:started.set() if m.text=="SFB_BENCH_INFERENCE_START" else None)
            await page.goto(origin)
            await expect(page.get_by_role("button",name="打开摄像头")).to_be_visible()
            if baseline:
                module="/assets/"+next((dist/"assets").glob("vision_bundle-*.js")).name
                await page.evaluate("""async path=>{const {ObjectDetector}=await import(path);
                  const old=ObjectDetector.prototype.detectForVideo;ObjectDetector.prototype.detectForVideo=function(...a){"""
                  +stall+"""return old.apply(this,a);};}""", module)
            if action=="history-back":
                await page.evaluate("""sid=>{history.replaceState(null,'','/?mode=family');history.pushState({sfb:'room',id:sid,source:'direct'},'','/');}""",sid)
            # Place and record coordinates before the blocked inference begins.
            await page.get_by_role("button",name="打开摄像头").click()
            target=page.get_by_role("button",name="用图片继续",exact=True) if action in ("skip","deadline") else (
                page.get_by_role("link",name="家长端",exact=True) if action=="back" else page.get_by_role("button",name="停止摄像头",exact=True))
            # Buttons below the camera can move when the status changes. A
            # fixed-position test-only CSS rule keeps the actual handlers at
            # known viewport coordinates, without waiting on JS during stall.
            await target.evaluate("""el=>Object.assign(el.style,{position:'fixed',top:'72px',left:'12px',zIndex:'99999',width:'180px',height:'44px'})""")
            box=await target.bounding_box()
            assert box
            cdp=await ctx.new_cdp_session(page)
            await asyncio.wait_for(started.wait(),25)
            issued=time.perf_counter()
            if action=="deadline":
                await expect(page.get_by_role("button",name="打开摄像头")).to_have_count(0,timeout=5000)
            elif action=="history-back":
                await page.go_back(wait_until="commit")
            elif action=="hide":
                await page.evaluate("""()=>{Object.defineProperty(document,'hidden',{configurable:true,value:true});document.dispatchEvent(new Event('visibilitychange'));}""")
            else:
                x=box["x"]+box["width"]/2;y=box["y"]+box["height"]/2
                # Dispatch independently while the detector is busy. No locator
                # click/actionability checks run in the page during inference.
                await cdp.send("Input.dispatchMouseEvent",{"type":"mousePressed","x":x,"y":y,"button":"left","clickCount":1})
                await cdp.send("Input.dispatchMouseEvent",{"type":"mouseReleased","x":x,"y":y,"button":"left","clickCount":1})
            await page.wait_for_function("cameraBench.stream.getTracks().every(t=>t.readyState==='ended')",timeout=5000)
            if action=="skip":
                await expect(page.get_by_text("我们做完啦",exact=True)).to_be_visible()
            elapsed=round((time.perf_counter()-issued)*1000,1)
            print(("baseline" if baseline else "worker"),action,"input-to-release/progress ms:",elapsed,flush=True)
            if not baseline and action!="deadline": assert elapsed<650,(action,elapsed)
            if action=="deadline": assert elapsed<1800,elapsed
            await page.wait_for_timeout(1500)
            if action in ("skip","deadline"):
                assert [x["kind"] for x in events]==["timeout" if action=="deadline" else "camera_unavailable"],events
            else: assert not events,events
            if not baseline:
                assert await page.evaluate("cameraBench.workers.length===1 && cameraBench.workers[0].maxPending===1 && cameraBench.workers[0].terminated===1")
            if action=="restart":
                started.clear()
                await page.get_by_role("button",name="打开摄像头").click()
                await asyncio.wait_for(started.wait(),25)
                await page.get_by_role("button",name="停止摄像头").click(force=True)
                await page.wait_for_function("cameraBench.stream.getTracks().every(t=>t.readyState==='ended')")
                assert not events
                assert await page.evaluate("cameraBench.workers.length===2 && cameraBench.workers.every(w=>w.maxPending===1&&w.terminated===1)")
            assert not external,external
            await ctx.close()
        await browser.close()
try:
    asyncio.run(main())
finally:
    http.shutdown();thread.join(5)
