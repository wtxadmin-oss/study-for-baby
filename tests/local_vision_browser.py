"""Actual pinned WASM detector, real mobile-width React/FastAPI/PostgreSQL.

A controlled canvas supplies object-only CC0 photo frames to the real video
and detector. This checks inference, framing, privacy and persisted events;
it is not a physical handset or proof of learner ability.
"""
import base64
import hashlib
import json
import os
import re
import sys
import threading
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

import psycopg
from psycopg import sql
from playwright.sync_api import expect, sync_playwright
import uvicorn

if os.getenv("SFB_DISPOSABLE_VISION") != "1":
    raise SystemExit("Explicit isolated test database required")
root = Path(__file__).resolve().parents[1]
fixture = (root / "tests/fixtures/cc0-soccer-ball.jpg").read_bytes()
assert hashlib.sha256(fixture).hexdigest() == "7db4e6d820ad41c89d9ce57de7b60af4062fb4ef1a35fe31726a298c4440ff65"
assert hashlib.sha256((root / "frontend/dist/vendor/ball-detector.tflite").read_bytes()).hexdigest() == "40338edf5ec70d43e318b0a716a84d4564cd1802759a7a07170c7e43796dbf58"
sys.path.insert(0, str(root / "backend"))
os.environ["STUDY_WEB_ROOT"] = str(root / "frontend/dist")
os.environ.pop("STUDY_PUBLIC_ORIGIN",None)
os.environ.pop("STUDY_PILOT_MODE",None)
from main import create_app
from store import PostgreSQL

dsn = os.environ["STUDY_TEST_DATABASE_URL"]
schema = "vision_browser_" + uuid4().hex
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
database = PostgreSQL(dsn, schema)
origin = "http://127.0.0.1:18089"
server = None
thread = None

# The test supplies pixels, not model outputs. A new pixel in each frame
# forces fresh capture frames without any real microphone or camera access.
init = """
(() => {
  const state=window.visionFixture={scene:'blank',stream:null,requested:null};
  const photo=new Image();photo.src=__IMAGE__;
  Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:async constraints=>{
    state.requested=constraints;await photo.decode();
    const canvas=document.createElement('canvas');canvas.width=640;canvas.height=480;
    const c=canvas.getContext('2d');let frame=0;
    function draw(){
      c.fillStyle='#42654e';c.fillRect(0,0,640,480);
      if(state.scene==='small')c.drawImage(photo,0,0,100,75);
      if(state.scene==='center')c.drawImage(photo,160,120,320,240);
      c.fillStyle=frame++%2?'#42654e':'#42654f';c.fillRect(0,0,1,1);
    }
    draw();const stream=canvas.captureStream(20);state.stream=stream;
    const timer=setInterval(()=>{if(stream.getTracks().every(t=>t.readyState==='ended'))clearInterval(timer);else draw();},50);
    return stream;
  }});
})();
""".replace("__IMAGE__",json.dumps("data:image/jpeg;base64,"+base64.b64encode(fixture).decode("ascii")))

try:
    database.migrate()
    server = uvicorn.Server(uvicorn.Config(create_app(database), host="127.0.0.1", port=18089,
                                           log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        try:
            if urlopen(origin + "/api/health", timeout=1).status == 200:
                break
        except OSError:
            time.sleep(.1)
    else:
        raise RuntimeError("Isolated API did not start.")

    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True)
        ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        ctx.add_init_script(init)
        external=[]
        writes=[]
        assets=[]
        def gate(route):
            req=route.request
            if not req.url.startswith(origin+"/"):
                external.append(req.url)
                route.abort()
                return
            if req.method not in ("GET","HEAD"):
                writes.append((req.url,req.post_data_json))
            route.continue_()
        ctx.route("**/*",gate)
        page=ctx.new_page()
        page.on("response",lambda r:assets.append((r.url,r.status)) if "/vendor/" in r.url else None)
        page.set_default_timeout(25000)
        page.goto(origin)
        with page.expect_response(lambda r:r.url==origin+"/api/classrooms" and r.request.method=="POST") as created:
            page.get_by_role("button",name=re.compile("My Toys")).click()
        room=created.value.json();sid=room["session_id"]
        if room["phase"]=="demo":
            page.get_by_role("button",name="继续",exact=True).click()
        # Bench-only instrumentation wraps the *real* pinned detector;
        # record durations, capture gaps and category confidence buckets for
        # this CC0 fixture, never camera pixels or account data.
        module="/assets/"+next((root/"frontend/dist/assets").glob("vision_bundle-*.js")).name
        page.evaluate("""async path=>{
          const {ObjectDetector}=await import(path);
          const original=ObjectDetector.prototype.detectForVideo;
          const state=visionFixture;state.samples=[];
          ObjectDetector.prototype.detectForVideo=function(video,at){
            const start=performance.now(), result=original.call(this,video,at), end=performance.now();
            const score=Math.max(0,...result.detections.flatMap(d=>d.categories).filter(c=>c.categoryName==='sports ball').map(c=>c.score));
            if(state.samples.length<96){
              const last=state.samples.at(-1);
              state.samples.push({scene:state.scene,duration:end-start,gap:last?at-last.at:null,at,
                label:score>=.65?'strong':score>0?'weak':'no-target'});
            }
            return result;
          };
        }""",module)
        page.get_by_role("button",name="打开摄像头",exact=True).click()
        expect(page.locator(".camera-guide")).to_be_visible()
        assert page.evaluate("visionFixture.requested.audio") is False
        page.wait_for_function("document.querySelector('video').readyState >= 2 && document.querySelector('video').currentTime > 0")
        expect(page.get_by_text("把球放进镜头中央的框里。",exact=True)).to_be_visible()
        def evidence():
            return ctx.request.get(origin+"/api/classrooms/"+sid).json()["evidence"]
        before=len(evidence())
        page.evaluate("visionFixture.scene='small'")
        page.wait_for_timeout(1000)
        assert len(evidence())==before,"Small edge object must not advance the classroom"
        if os.getenv("SFB_VISION_SCREENSHOT"):
            page.screenshot(path=os.environ["SFB_VISION_SCREENSHOT"],full_page=False)
        with page.expect_response(lambda r:r.url.endswith("/events") and r.request.method=="POST",timeout=15000) as observed:
            page.evaluate("visionFixture.scene='center'")
        assert observed.value.ok
        page.wait_for_function("visionFixture.stream.getTracks().every(t=>t.readyState==='ended')")
        current=ctx.request.get(origin+"/api/classrooms/"+sid).json()
        # This pinned model does not confidently classify every real ball. The
        # CC0 fixture is a known uncertain object, not a manufactured positive.
        assert current["result"]=="timeout" and current["phase"]=="picture",current
        assert len(current["evidence"])==before+1,current
        assert any("/ball-detector.tflite" in u and status==200 for u,status in assets),assets
        assert any(".wasm" in u and status==200 for u,status in assets),assets
        with page.expect_response(lambda r:r.url.endswith("/events") and r.request.method=="POST") as selected:
            page.get_by_role("button",name=re.compile("选择.*球")).first.click()
        assert selected.value.ok and selected.value.json()["result"]=="picture_correct"
        events=[data for url,data in writes if url.endswith("/events")]
        assert [e["kind"] for e in events[-2:]]==["timeout","picture"],events
        assert all(e["kind"]!="vision" for e in events),events
        assert all(set(e)<={"event_id","step_id","activity_id","kind","choice","confidence","source"} for e in events),events
        assert not external,external
        samples=page.evaluate("visionFixture.samples")
        center=[v for v in samples if v["scene"]=="center"]
        assert len(samples)>=3 and center and all(v["duration"]>=0 for v in samples),samples
        durations=sorted(v["duration"] for v in samples)
        summary={"frames":len(samples),"center_frames":len(center),
                 "center_target_buckets":{label:sum(v["label"]==label for v in center) for label in ("no-target","weak","strong")},
                 "inference_ms_min_median_max":[round(durations[0],1),round(durations[len(durations)//2],1),round(durations[-1],1)],
                 "max_start_gap_ms":round(max(v["gap"] for v in samples if v["gap"] is not None),1)}
        page.reload()
        assert len(evidence())==before+2
        with database.transaction() as db:
            persisted=db.execute("SELECT count(*) AS n FROM classroom_events WHERE session_id=%s",(sid,)).fetchone()
            assert persisted["n"]==before+2,persisted
        # The samples are taken before reload because the bench data lives
        # only in the current page. Never extrapolate to a real handset.
        print("PASS real pinned WASM model, small edge and actual uncertain CC0 ball, no false physical score, picture fallback, no frame or external request, refresh retained in PostgreSQL")
        print("Windows controlled-object bench only:",json.dumps(summary,ensure_ascii=False))
        browser.close()
finally:
    if server is not None:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
