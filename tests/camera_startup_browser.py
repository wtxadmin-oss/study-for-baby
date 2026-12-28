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
    detectForVideo: () => ({detections: []}),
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
        def scenario():
            ctx = browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            ctx.add_init_script(init)
            events=[]
            def api(route):
                url=route.request.url.split(origin,1)[1]
                if url=="/api/studio/session": value={"pilot":False,"authenticated":False}
                elif url=="/api/courses": value=[]
                elif url==f"/api/classrooms/{sid}": value=vision
                elif url==f"/api/classrooms/{sid}/events":
                    kind=route.request.post_data_json["kind"]
                    events.append(kind)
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
        browser.close()
    print("PASS permission cancellation/late grant, startup expiration/late detector, stalled video, full answer window, explicit fallback, no duplicate events")
finally:
    http.shutdown()
    thread.join(5)
