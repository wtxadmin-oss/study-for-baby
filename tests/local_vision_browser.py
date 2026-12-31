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
        # Observe only actual worker result metadata and capture times.
        # A test-side subclass preserves real worker transfer and inference.
        page.evaluate("""()=>{
          const Original=window.Worker,state=visionFixture;state.samples=[];
          window.Worker=class extends Original{
            constructor(...args){
              super(...args);this.scenes=new Map();
              this.addEventListener('message',({data})=>{
                if(data.kind!=='result')return;
                const score=Math.max(0,...data.detections.flatMap(d=>d.categories).filter(c=>c.categoryName==='sports ball').map(c=>c.score));
                const last=state.samples.at(-1);
                if(state.samples.length<96)state.samples.push({scene:this.scenes.get(data.sequence),duration:data.duration,gap:last?data.at-last.at:null,at:data.at,
                  label:score>=.65?'strong':score>0?'weak':'no-target'});
                this.scenes.delete(data.sequence);
              });
            }
            postMessage(data,...rest){
              if(data.kind==='frame')this.scenes.set(data.sequence,state.scene);
              super.postMessage(data,...rest);
            }
          };
        }""")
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
        print("Controlled-object browser bench only:",json.dumps(summary,ensure_ascii=False))
        ctx.close()

        # The detector can see a cup in a simulated display without proving
        # 3D physical presence. Use the actual family classroom and confirm
        # neither teacher feedback nor parent reports claim a scored answer.
        manifest=json.loads((root/"tests/fixtures/vision-eval/manifest.json").read_text(encoding="utf-8"))
        entry=next(x for x in manifest if x["id"]=="coffee-mug" and x["target"]=="cup")
        cup=(root/"tests/fixtures/vision-eval"/entry["frame"]).read_bytes()
        assert hashlib.sha256(cup).hexdigest()==entry["frame_sha256"]
        cup_init=init.replace("data:image/jpeg;base64,"+base64.b64encode(fixture).decode("ascii"),
                              "data:image/jpeg;base64,"+base64.b64encode(cup).decode("ascii"))
        cup_init=cup_init.replace("if(state.scene==='center')c.drawImage(photo,160,120,320,240);",
            """if(state.scene==='center'){c.fillStyle='#a8aaa5';c.fillRect(0,0,640,480);c.fillStyle='#27292b';c.fillRect(64,40,512,400);c.drawImage(photo,80,56,480,360);c.fillStyle='#444';c.fillRect(296,432,48,18);}""")
        ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        ctx.add_init_script(cup_init)
        writes.clear();external.clear();assets.clear()
        ctx.route("**/*",gate)
        page=ctx.new_page();page.set_default_timeout(20000)
        header={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}
        def api(path,method="GET",data=None,*,editor=False,status=200):
            response=ctx.request.fetch(origin+path,method=method,data=data,headers=header if editor else None)
            assert response.status==status,(path,response.status,response.text()[:400])
            return response.json()
        competency=api("/api/studio/knowledge/entries","POST",{"kind":"competency","term":"Cup observation fixture",
            "meaning":"Synthetic cup camera observation","metadata":{"assessment":"camera observation"}},editor=True,status=201)["id"]
        api("/api/studio/knowledge/entries/"+competency+"/review","POST",{"status":"approved"},editor=True)
        template=next(x for x in api("/api/studio/templates",editor=True) if x["course_id"]=="my-colors")["draft"]
        template["title"]="Synthetic camera observation"
        template["timeout_seconds"]=12
        template["workflow"]=[
            {"id":"w-camera","kind":"vision","target":"cup","prompt":"Show me a cup.",
                "on_correct":"done","on_skip":"w-quiz","competency_id":competency},
            {**template["activities"]["picture"],"id":"w-quiz","kind":"picture"},
        ]
        course="synthetic-camera-observation"
        preview=api("/api/studio/preview","POST",{"course_id":course,"expected_version":0,"draft":template},editor=True)
        assert preview["route_audit"]["unscored_path"]==[{"stage":"w-camera","result":"physical_correct","target":"done"}]
        api("/api/studio/publish","POST",{"preview_token":preview["preview_token"]},editor=True)
        key=api("/api/studio/families","POST",editor=True)["key"]
        api("/api/family/login","POST",{"key":key})
        learner=api("/api/family/learners","POST",{"label":"Synthetic camera learner","consent":True},status=201)["id"]
        family="/api/family/learners/"+learner
        room=api(family+"/classrooms","POST",{"course_id":course},status=201)
        sid=room["session_id"];path="/api/classrooms/"+sid
        page.goto(origin)
        page.evaluate("""sid=>{sessionStorage.setItem('study-for-baby-s04',sid);history.replaceState({sfb:'room',id:sid,source:'family'},'','/')}""",sid)
        page.reload()
        page.get_by_role("button",name="打开摄像头",exact=True).click()
        expect(page.locator(".camera-guide")).to_be_visible()
        assert page.evaluate("visionFixture.requested.audio") is False
        with page.expect_response(lambda r:r.url.endswith("/events") and r.request.method=="POST",timeout=18000) as positive:
            page.evaluate("visionFixture.scene='center'")
        finished=positive.value.json()
        assert positive.value.ok and finished["phase"]=="done" and finished["result"]=="physical_correct",finished
        expect(page.get_by_text("镜头识别到目标！本次观察已记录。",exact=True)).to_be_visible()
        expect(page.get_by_text("镜头识别到目标（观察，不证明是实物或已掌握）",exact=True)).to_be_visible()
        assert page.evaluate("visionFixture.stream.getTracks().every(t=>t.readyState==='ended')")
        page.reload()
        expect(page.get_by_text("镜头识别到目标（观察，不证明是实物或已掌握）",exact=True)).to_be_visible()
        assert api(path)==finished
        progress=api(family+"/progress")
        memory=next(x for x in progress["competencies"] if x["competency_id"]==competency)
        assert (memory["correct"],memory["valid"],memory["observation"])==(0,0,1)
        assert progress["reviews"]==[] and progress["next_review"] is None
        recent=next(x for x in api(family+"/classrooms")["rooms"] if x["session_id"]==sid)
        assert recent["phase"]=="done" and recent["scored_completion"] is False and recent["result"]=="physical_correct"
        report=api("/api/studio/analytics",editor=True)
        item=next(x for x in report["evidence"] if x["course_id"]==course)
        assert (item["valid"],item["correct"],item["observation"])==(0,0,1)
        own_events=[data for url,data in writes if url.endswith("/events")]
        assert len(own_events)==1 and own_events[0]["kind"]=="vision" and own_events[0]["choice"]=="cup"
        assert own_events[0]["source"]=="local" and set(own_events[0])<={"event_id","step_id","activity_id","kind","choice","confidence","source"}
        assert not external,external
        page.get_by_role("link",name="家长端",exact=True).click()
        page.get_by_role("button",name="学习记录",exact=True).click()
        expect(page.get_by_text("已结束 · 镜头观察（未计分）",exact=True)).to_be_visible()
        expect(page.get_by_text("答对 0/0 · 答错 0 · 未验证 0 · 观察 1",exact=True)).to_be_visible()
        if os.getenv("SFB_VISION_OBSERVATION_SCREENSHOT"):
            page.get_by_text("答对 0/0 · 答错 0 · 未验证 0 · 观察 1",exact=True).scroll_into_view_if_needed()
            page.screenshot(path=os.environ["SFB_VISION_OBSERVATION_SCREENSHOT"],full_page=False)
        print("PASS actual pinned detector found cup in synthetic display; stored observation not scored, no review or pixel transmission, reload retained.")
        ctx.close();browser.close()
finally:
    if server is not None:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
