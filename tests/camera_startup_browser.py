"""Production React bundle, 390px Chromium, synthetic camera/worker transport and rooms.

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
  // Virtual-clock controller tests use a deterministic worker transport.
  // Real ImageBitmap transfer and actual inference are covered by the
  // separate local_vision/unit_object/responsiveness browser tests.
  window.createImageBitmap=async video=>{
    const bitmap={width:video.videoWidth,height:video.videoHeight,close(){state.closedBitmaps=(state.closedBitmaps||0)+1;}};
    if(state.stallCapture)return new Promise(resolve=>{state.finishCapture=()=>resolve(bitmap);});
    return bitmap;
  };
  window.Worker=class {
    postMessage(data){
      if(data.kind==='init'){
        state.finishModel=()=>this.onmessage?.({data:{kind:'ready'}});
        return;
      }
      state.postedFrames=(state.postedFrames||0)+1;
      const at=data.at;
      if(state.timing){
        state.startTimes.push(at);state.inferenceOffset+=state.inferenceCost;
        state.finishTimes.push(performance.now());
      }
      data.bitmap.close();
      const result={kind:'result',sequence:data.sequence,at,detections:state.detections||[],duration:state.inferenceCost||0};
      queueMicrotask(()=>this.onmessage?.({data:result}));
    }
    terminate(){state.closedModels++;}
  };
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
        def scenario(custom=False,timeout=12):
            ctx = browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            ctx.add_init_script(init)
            if custom:
                ctx.add_init_script("""
Object.defineProperty(HTMLVideoElement.prototype,'readyState',{get:()=>2});
Object.defineProperty(HTMLVideoElement.prototype,'currentTime',{get:()=>window.cameraTest?.frameTime??performance.now()/1000});
Object.defineProperty(HTMLVideoElement.prototype,'videoWidth',{get:()=>640});
Object.defineProperty(HTMLVideoElement.prototype,'videoHeight',{get:()=>480});
Object.defineProperty(HTMLVideoElement.prototype,'getVideoPlaybackQuality',{value:()=>({totalVideoFrames:window.cameraTest?.frozenFrames??Math.floor((window.cameraTest?.frameTime??performance.now()/1000)*30)})});
""")
            events=[]
            room=({**vision,'course':{**course,'customized':True,'timeout_seconds':timeout},'phase':'w-camera','activity':{'id':'w-camera','kind':'vision','target':'ball','prompt':'Show me a ball.','options':[]}} if custom else vision)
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

        def advance_to_event(page,ms):
            # The virtual clock drains JS timers, not the asynchronous browser
            # network route. Observe the real intercepted POST response before
            # checking its single exact payload.
            with page.expect_response(lambda r:r.url.endswith(f"/api/classrooms/{sid}/events") and r.request.method=="POST") as receipt:
                page.clock.run_for(ms)
            assert receipt.value.status==200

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
        # observation, not a wrong answer. The stalled worker must terminate exactly once; late replies are ignored.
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
        # startup deadline, even before the worker is created.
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
        # A pending bitmap conversion cannot outlive the camera generation.
        # Even if the promise eventually returns, close before transferring.
        ctx,page,events=scenario(custom=True)
        grant(page)
        page.evaluate("cameraTest.stallCapture=true;cameraTest.finishModel()")
        page.wait_for_function("typeof cameraTest.finishCapture==='function'")
        page.get_by_role("button",name="停止摄像头",exact=True).click()
        released(page)
        page.evaluate("cameraTest.finishCapture()")
        page.wait_for_function("cameraTest.closedBitmaps===1")
        assert not events and page.evaluate("!cameraTest.postedFrames && cameraTest.closedModels===1")
        ctx.close()
        # A hung capture must also obey the independent response deadline,
        # without waiting for the snapshot's Promise to resolve.
        ctx,page,events=scenario(custom=True,timeout=1)
        grant(page)
        page.evaluate("cameraTest.stallCapture=true;cameraTest.finishModel()")
        page.wait_for_function("typeof cameraTest.finishCapture==='function'")
        advance_to_event(page,1500)
        released(page)
        page.evaluate("cameraTest.finishCapture()")
        page.wait_for_function("cameraTest.closedBitmaps===1")
        assert len(events)==1 and events[0]["kind"]=="timeout" and page.evaluate("!cameraTest.postedFrames")
        ctx.close()
        # Continuous high-confidence background distractor must not submit a wrong answer.
        # Samples are generated by the controlled worker transport and video timing, not a model accuracy test.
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
        advance_to_event(page,1200)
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
        # Media time can advance despite a stuck decoder. Do not reuse the
        # previous object's confirmation when presented frames are frozen.
        page.evaluate("cameraTest.frozenFrames=document.querySelector('video').getVideoPlaybackQuality().totalVideoFrames")
        page.clock.run_for(1200)
        expect(confirm).to_have_count(0)
        expect(page.get_by_text("镜头画面暂时没有更新，请重新举起物品。",exact=True)).to_be_visible()
        assert events==[]
        page.evaluate("delete cameraTest.frozenFrames")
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
        # The fake detector advances a separate monotonic inference clock.
        # Browser timers still use Playwright's controlled wall clock.
        def add_inference_cost(page,cost):
            page.evaluate('''(cost)=>{
                const state=cameraTest,native=performance.now.bind(performance);
                state.timing=true;state.inferenceOffset=0;state.inferenceCost=cost;
                state.startTimes=[];state.finishTimes=[];
                Object.defineProperty(performance,'now',{value:()=>native()+state.inferenceOffset,configurable:true});
            }''',cost)

        ctx,page,events=scenario(custom=True)
        grant(page)
        detections(page,"sports ball",score=.99)
        add_inference_cost(page,400)
        page.evaluate("cameraTest.finishModel()")
        advance_to_event(page,1800)
        assert len(events)==1 and events[0]["kind"]=="vision" and events[0]["choice"]=="ball", (
            "Continuous valid frames at simulated 400ms inference should be accepted once",
            events,page.evaluate("cameraTest.startTimes"))
        starts=page.evaluate("cameraTest.startTimes")
        assert len(starts)==3 and all(400<=b-a<550 for a,b in zip(starts,starts[1:])),starts
        released(page)
        page.clock.run_for(2000)
        assert len(events)==1
        ctx.close()

        # A 600ms result is already stale when the detector returns. Even a
        # perfect detection cannot accumulate a hold or answer.
        ctx,page,events=scenario(custom=True,timeout=3)
        grant(page);detections(page,"sports ball",score=.99)
        add_inference_cost(page,600)
        page.evaluate("cameraTest.finishModel()")
        page.clock.run_for(80)
        expect(page.get_by_text("设备识别较慢，Momo 暂时没看清。也可以跳过识别。",exact=True)).to_be_visible()
        assert events==[]
        advance_to_event(page,1000)
        assert len(events)==1 and events[0]["kind"]=="timeout",events
        released(page);ctx.close()

        # The third good capture starts inside the answer window, but its
        # processing runs past the deadline. It must not create a score.
        ctx,page,events=scenario(custom=True,timeout=1)
        grant(page);detections(page,"sports ball",score=.99)
        add_inference_cost(page,400)
        page.evaluate("cameraTest.finishModel()")
        advance_to_event(page,1000)
        starts,finishes=page.evaluate("[cameraTest.startTimes,cameraTest.finishTimes]")
        assert len(starts)==3 and starts[2]-starts[0]<1000<=finishes[2]-starts[0],(starts,finishes)
        assert len(events)==1 and events[0]["kind"]=="timeout",events
        released(page);ctx.close()

        # An explicitly selected alternative is also bound to the activity
        # clock, even when its last capture is still within 550ms.
        ctx,page,events=scenario(custom=True,timeout=1)
        grant(page);detections(page,"book",score=.99)
        add_inference_cost(page,100)
        page.evaluate("cameraTest.finishModel()")
        page.clock.run_for(330)
        confirm=page.get_by_role("button",name="确认这是我找到的其他物品",exact=True)
        expect(confirm).to_be_visible()
        timing=confirm.evaluate('''button=>{
            const state=cameraTest,deadline=state.startTimes[0]+1000;
            state.inferenceOffset+=Math.max(0,deadline-performance.now()+2);
            const age=performance.now()-state.startTimes.at(-1);
            button.click();return {age,remaining:deadline-performance.now()};
        }''')
        assert 0<=timing["age"]<550 and timing["remaining"]<=0,timing
        # The independent deadline may already have submitted timeout as
        # soon as the virtual monotonic clock crossed it. Do not require
        # that incidental scheduling order, only that it never confirms
        # the expired alternative or creates a second event.
        assert all(e["kind"]=="timeout" for e in events) and len(events)<=1,events
        if not events:advance_to_event(page,1000)
        assert len(events)==1 and events[0]["kind"]=="timeout",events
        page.clock.run_for(1000)
        assert len(events)==1,events
        released(page);ctx.close()
        browser.close()
    print("PASS camera startup, framing, fresh/stale alternatives, frozen decoder, 400ms acceptance, 600ms stale, late deadline, expired confirmation, canceled and stalled frame capture, no duplicate events")
finally:
    http.shutdown()
    thread.join(5)
