"""Production React bundle, 390px Chromium, synthetic camera/SDK and rooms.

Exercise the permission, startup and answer clocks independently. This
does not test a real phone camera or real MediaPipe inference.
"""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import json
import os
from playwright.sync_api import sync_playwright, expect

root = Path(__file__).resolve().parents[1]
dist = root / "frontend/dist"
assert (dist / "index.html").is_file()
sid = "00000000-0000-4000-8000-000000000001"
course = {"course_id":"my-toys","title":"My Toys","version":1,"step_id":"S04",
          "prompt":"Show me the ball.", "flow":"full","timeout_seconds":5}
vision = {"session_id":sid,"course":course,"phase":"vision","result":None,"evidence":[]}
sdk = """
export const FilesetResolver = {forVisionTasks: async () => ({})};
export const ObjectDetector = {createFromOptions: () => new Promise(resolve => {
  window.cameraTest.finishModel = () => resolve({
    detectForVideo: () => ({detections: window.cameraTest.detections || []}),
    close: () => window.cameraTest.closedModels++
  });
})};
"""
init = """
(() => {
  const state = window.cameraTest = {stream:null, closedModels:0, grant:null, finishModel:null};
  Object.defineProperty(navigator.mediaDevices, 'getUserMedia', {value: constraints => {
    state.constraints=constraints;
    return new Promise(resolve => {
      state.grant=()=>{
        const canvas=document.createElement('canvas');
        canvas.width=32; canvas.height=32;
        canvas.getContext('2d').fillRect(0,0,32,32);
        state.stream=canvas.captureStream(1);
        resolve(state.stream);
      };
    });
  }});
  HTMLVideoElement.prototype.play=()=>state.stallVideo ? new Promise(resolve => {state.finishVideo=resolve;}) : Promise.resolve();
  sessionStorage.setItem('study-for-baby-s04', '""" + sid + """');
})()
"""

class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(dist), **kwargs)
    def log_message(self, *args):
        pass

http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
thread = Thread(target=http.serve_forever, daemon=True)
thread.start()
origin = "http://127.0.0.1:" + str(http.server_port)

try:
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.getenv("SFB_CHROME","/usr/bin/chromium"),
                                     headless=True,args=["--no-sandbox"])
        def scenario(custom=False):
            ctx = browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            ctx.add_init_script(init)
            if custom:
                ctx.add_init_script("""
Object.defineProperty(HTMLVideoElement.prototype,'readyState',{get:()=>2});
Object.defineProperty(HTMLVideoElement.prototype,'currentTime',{get:()=>window.cameraTest?.frameTime??performance.now()/1000});
Object.defineProperty(HTMLVideoElement.prototype,'videoWidth',{get:()=>640});
Object.defineProperty(HTMLVideoElement.prototype,'videoHeight',{get:()=>480});
Object.defineProperty(HTMLVideoElement.prototype,'getVideoPlaybackQuality',{value:()=>({totalVideoFrames:Math.floor((window.cameraTest?.frameTime??performance.now()/1000)*30)})});
""")
            events=[]
            room=({**vision,'course':{**course,'customized':True,'timeout_seconds':12},'phase':'w-camera','activity':{'id':'w-camera','kind':'vision','target':'ball','prompt':'Show me a ball.','options':[]}} if custom else vision)
            def api(route):
                url=route.request.url.split(origin,1)[1]
                if url=="/api/studio/session": value={"pilot":False,"authenticated":False}
                elif url=="/api/courses": value=[]
                elif url==f"/api/classrooms/{sid}": value=room
                elif url==f"/api/classrooms/{sid}/events":
                    kind=route.request.post_data_json["kind"]
                    events.append(route.request.post_data_json if custom else kind)
                    value={**vision,"phase":"picture","result":kind,"evidence":[{"stage":"vision","result":kind}]}
                else: value={"vision":False}
                route.fulfill(status=200,content_type="application/json",body=json.dumps(value))
            page=ctx.new_page()
            page.clock.install()
            page.route("**/api/**",api)
            page.route("**/assets/vision_bundle-*.js",lambda route:route.fulfill(status=200,content_type="text/javascript",body=sdk))
            page.goto(origin)
            page.get_by_role("button",name="打开摄像头").click()
            page.wait_for_function("typeof cameraTest.grant === 'function'")
            assert page.evaluate("cameraTest.constraints.audio") is False
            return ctx,page,events

        def grant(page):
            page.evaluate("cameraTest.grant()")
            page.wait_for_function("typeof cameraTest.finishModel === 'function'")
            assert page.evaluate("cameraTest.stream.getTracks().every(t=>t.readyState==='live')")
            expect(page.get_by_text("正在加载本地识别模型…",exact=True)).to_be_visible()

        def released(page):
            page.wait_for_function("cameraTest.stream.getTracks().every(t=>t.readyState==='ended')")
            assert page.evaluate("document.querySelector('video').srcObject === null")

        # A slow permission prompt must not count as a failed attempt; if
        # canceled before the grant, the eventual stream is immediately stopped.
        ctx,page,events=scenario()
        page.clock.fast_forward(21_000)
        assert events==[]
        expect(page.get_by_text("请允许使用摄像头，也可以直接用图片继续。",exact=True)).to_be_visible()
        page.get_by_role("button",name="停止摄像头").click()
        page.evaluate("cameraTest.grant()")
        released(page)
        assert events==[] and page.evaluate("cameraTest.finishModel===null")
        ctx.close()

        # The startup deadline releases the camera and records an unavailable
        # observation, not a wrong answer. A late detector must close exactly once.
        ctx,page,events=scenario()
        grant(page)
        page.clock.fast_forward(21_000)
        expect(page.get_by_text("摄像头或识别模型暂不可用，我们用图片继续。",exact=True)).to_be_visible()
        released(page)
        assert events==["camera_unavailable"],events
        page.evaluate("cameraTest.finishModel()")
        page.wait_for_function("cameraTest.closedModels===1")
        page.clock.fast_forward(10_000)
        assert events==["camera_unavailable"]
        ctx.close()

        # A stalled video.play after permission is bounded by the same
        # startup deadline, even before the SDK is imported.
        ctx,page,events=scenario()
        page.evaluate("cameraTest.stallVideo=true;cameraTest.grant()")
        page.wait_for_function("typeof cameraTest.finishVideo === 'function'")
        page.clock.fast_forward(21_000)
        expect(page.get_by_text("摄像头或识别模型暂不可用，我们用图片继续。",exact=True)).to_be_visible()
        released(page)
        page.evaluate("cameraTest.finishVideo()")
        assert events==["camera_unavailable"] and page.evaluate("cameraTest.finishModel===null")
        ctx.close()

        # Model completion just before the startup deadline still grants the
        # full five-second child response window; startup timer is cleared.
        ctx,page,events=scenario()
        grant(page)
        page.clock.fast_forward(18_700)
        page.evaluate("cameraTest.finishModel()")
        expect(page.get_by_text("把球举到镜头前。也可以随时切到图片。",exact=True)).to_be_visible()
        page.clock.fast_forward(3_800)
        assert events==[]
        assert page.evaluate("cameraTest.stream.getTracks().every(t=>t.readyState==='live')")
        page.clock.fast_forward(1_600)
        expect(page.get_by_text("本次未识别到球，我们用图片继续。",exact=True)).to_be_visible()
        released(page)
        assert events==["timeout"] and page.evaluate("cameraTest.closedModels===1")
        ctx.close()

        # Explicit picture fallback during startup also fences late work.
        ctx,page,events=scenario()
        grant(page)
        page.get_by_role("button",name="用图片继续",exact=True).click()
        released(page)
        page.evaluate("cameraTest.finishModel()")
        page.wait_for_function("cameraTest.closedModels===1")
        page.clock.fast_forward(30_000)
        assert events==["camera_unavailable"]
        ctx.close()
        # Continuous high-confidence background distractor must not submit a wrong answer.
        # Samples are generated by the controlled SDK and video timing, not a model accuracy test.
        def detections(page, category, box=(200,120,240,240), score=.93):
            x,y,w,h=box
            page.evaluate("(d)=>cameraTest.detections=d", [{"categories":[{"categoryName":category,"score":score}],"boundingBox":{"originX":x,"originY":y,"width":w,"height":h}}])

        ctx,page,events=scenario(custom=True)
        grant(page)
        detections(page,"book")
        page.evaluate("cameraTest.finishModel()")
        page.clock.run_for(1500)
        assert events==[], "A background distractor advanced or graded the activity"
        expect(page.get_by_text("Momo 看到了别的物品。再找找球吧！",exact=True)).to_be_visible()
        # Moving the correct object into the frame then holding it should create one event.
        detections(page,"sports ball",(5,5,30,30))
        page.clock.run_for(1200)
        assert events==[], "A tiny edge detection advanced the activity"
        detections(page,"sports ball")
        page.clock.run_for(1200)
        assert len(events)==1 and events[0]["choice"]=="ball" and events[0]["source"]=="local",events
        released(page)
        ctx.close()

        # A stable other object has an explicit branch, but a stale or lost
        # frame must remove that choice. It must never count on its own.
        ctx,page,events=scenario(custom=True)
        grant(page)
        detections(page,"book")
        page.evaluate("cameraTest.finishModel()")
        page.clock.run_for(1200)
        confirm=page.get_by_role("button",name="确认这是我找到的其他物品",exact=True)
        expect(confirm).to_be_visible()
        assert events==[]
        page.evaluate("cameraTest.frameTime=performance.now()/1000")
        page.clock.run_for(1200)
        expect(confirm).to_have_count(0)
        assert events==[]
        page.evaluate("delete cameraTest.frameTime")
        page.clock.run_for(1200)
        expect(confirm).to_be_visible()
        confirm.click()
        page.wait_for_function("cameraTest.stream.getTracks().every(t=>t.readyState==='ended')")
        assert len(events)==1 and events[0]["choice"]=="other" and events[0]["source"]=="local",events
        ctx.close()

        # Alternating two well-framed different distractors never unlocks an
        # affirmative response. A weak target remains unverified on timeout.
        ctx,page,events=scenario(custom=True)
        grant(page)
        page.evaluate("cameraTest.finishModel()")
        for category in ["book","cup"]*4:
            detections(page,category)
            page.clock.run_for(180)
        expect(page.get_by_role("button",name="确认这是我找到的其他物品")).to_have_count(0)
        assert events==[]
        detections(page,"sports ball",score=.51)
        page.clock.run_for(1200)
        expect(page.get_by_text("Momo 还没看清，稳稳举住试试。",exact=True)).to_be_visible()
        page.clock.fast_forward(15000)
        page.wait_for_function("cameraTest.stream.getTracks().every(t=>t.readyState==='ended')")
        assert len(events)==1 and events[0]["choice"]=="ball" and events[0]["confidence"]<.65,events
        ctx.close()
        browser.close()
    print("PASS camera startup, small/edge/other guidance, fresh explicit alternative, stale/alternating/weak detections, no duplicate events")
finally:
    http.shutdown()
    thread.join(5)
