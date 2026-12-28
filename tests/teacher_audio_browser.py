"""390px real Chromium, synthetic same-origin rooms and existing MP3 bytes.

No database/provider accounts or private files are used. The companion backend
integration tests exercise real room ownership and evidence persistence.
This acceptance measures browser playback events, not human audibility.
Run after frontend production build: python tests/teacher_audio_browser.py
"""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import json
import os
import time
from playwright.sync_api import sync_playwright, expect

root = Path(__file__).resolve().parents[1]
assert (root/"frontend/dist/index.html").is_file()
audio = (root/"frontend/public/audio/show-me-red-v1.mp3").read_bytes()
sid = "00000000-0000-4000-8000-000000000001"
learner = "00000000-0000-4000-8000-000000000002"
course = {"course_id":"family-momo-test","title":"Reading lesson fixture","version":1,"step_id":"S04",
          "prompt":"Read with me.","flow":"full","timeout_seconds":5}
reader = {"teacher_action":"show","id":"w-read","kind":"reading","prompt":"Read this page together.","options":[],
          "reader_id":"i-like-to-read","reader_page":2}
listening = {"teacher_action":"listen","id":"w-listen","kind":"listening","prompt":None,
             "options":[{"id":"red","label":"Red","asset_id":"soccer-ball"},{"id":"blue","label":"Blue","asset_id":"car"}],
             "audio_asset_id":"show-me-red-v1"}
room = {"session_id":sid,"course":course,"phase":"w-read","activity":reader,"result":None,"evidence":[]}
submitted = []

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(root/"frontend/dist"),**kwargs)
    def log_message(self,*args):
        pass

http = ThreadingHTTPServer(("127.0.0.1",0),Handler)
thread = Thread(target=http.serve_forever,daemon=True)
thread.start()
origin = "http://127.0.0.1:"+str(http.server_port)

def api(route):
    global room
    path = route.request.url.split(origin,1)[1].split("?",1)[0]
    method = route.request.method
    def respond(value):
        route.fulfill(status=200,content_type="application/json",body=json.dumps(value))
    if path=="/api/family/learners":
        respond({"learners":[{"id":learner,"label":"Synthetic learner","media_consent":False}]})
    elif path=="/api/family/courses":
        respond([{"course_id":course["course_id"],"title":course["title"],"version":1}])
    elif path==f"/api/family/learners/{learner}/progress":
        respond({"competencies":[],"evidence":[],"reviews":[],"reviews_next":None,
                 "completed_reviews":[],"completed_reviews_next":None})
    elif path==f"/api/family/learners/{learner}/classrooms":
        if method=="POST":
            # Let the short gesture greeting play while the room prepares.
            time.sleep(.6)
            respond(room)
        else:
            respond({"rooms":[]})
    elif path==f"/api/classrooms/{sid}/events":
        event=route.request.post_data_json["kind"]
        submitted.append(event)
        if event=="continue":
            room={**room,"phase":"w-listen","activity":listening,"evidence":[{"stage":"w-read","result":"reading_viewed"}]}
        elif event=="audio_played":
            room={**room,"phase":"w-listen-choice"}
        respond(room)
    elif path==f"/api/classrooms/{sid}/narration/w-read":
        route.fulfill(status=200,content_type="audio/mpeg",body=audio)
    elif path==f"/api/classrooms/{sid}/reader-page/2":
        route.fulfill(status=200,content_type="image/svg+xml",body='<svg xmlns="http://www.w3.org/2000/svg" width="240" height="320"><rect width="240" height="320" fill="#ffa"/></svg>')
    elif path==f"/api/classrooms/{sid}":
        respond(room)
    elif path=="/api/studio/session":
        respond({"pilot":False,"authenticated":False})
    elif path=="/api/courses":
        respond([])
    else:
        # Book shelf calls are harmless but not used by this learning record fixture.
        respond({"textbooks":[],"items":[],"jobs":[],"available":False,"search_available":False})

try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv("SFB_CHROME","/usr/bin/chromium"),headless=True,args=["--no-sandbox"])
        ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,
                                reduced_motion="reduce")
        ctx.add_init_script("""(() => {
          const Native=window.Audio;
          window.momoTest={marker:Math.random(),created:0,events:[],blockNarration:true};
          window.Audio=function(...args){
            const audio=new Native(...args);
            window.momoTest.created++;
            for(const name of ['playing','waiting','ended','pause','error'])
              audio.addEventListener(name,()=>window.momoTest.events.push([name,audio.currentSrc]));
            const play=audio.play.bind(audio);
            audio.play=()=>{
              if(window.momoTest.blockNarration&&audio.src.includes('/narration/'))
                return Promise.reject(new DOMException('fixture blocked','NotAllowedError'));
              return play();
            };
            return audio;
          };
          window.Audio.prototype=Native.prototype;
        })()""")
        page=ctx.new_page()
        page.route("**/api/**",api)
        page.goto(origin+"/?mode=family&tab=learning")
        expect(page.get_by_text("Synthetic learner",exact=True).first).to_be_visible()
        marker=page.evaluate("momoTest.marker")
        page.get_by_role("button",name="开始关联课堂",exact=True).click(timeout=10000)
        expect(page.get_by_role("img",name="原书第 2 页",exact=True)).to_be_visible()
        assert page.evaluate("momoTest.marker")==marker
        expect(page.get_by_role("button",name="听 Momo 说",exact=True)).to_be_visible(timeout=10000)
        assert page.evaluate("momoTest.created")==1
        assert page.evaluate("momoTest.events.some(x=>x[0]==='playing'&&x[1].endsWith('momo-greeting-v1.mp3'))")
        assert submitted==[],submitted
        page.evaluate("momoTest.blockNarration=false")
        page.get_by_role("button",name="听 Momo 说",exact=True).click()
        page.wait_for_function("momoTest.events.some(x=>x[0]==='playing'&&x[1].includes('/narration/'))")
        expect(page.locator(".teacher-owl.teacher-speak")).to_be_visible()
        assert page.evaluate("getComputedStyle(document.querySelector('.owl-beak')).animationName")== "none"
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
        page.get_by_role("button",name="读完这一页，继续").click()
        expect(page.get_by_role("button",name="播放题目",exact=True)).to_be_visible()
        assert submitted==["continue"],submitted
        page.get_by_role("button",name="播放题目",exact=True).click()
        expect(page.get_by_role("button",name="选择第 1 张图",exact=True)).to_be_visible(timeout=10000)
        assert submitted==["continue","audio_played"],submitted
        assert page.evaluate("momoTest.created")==1 and page.evaluate("momoTest.marker")==marker
        page.go_back()
        expect(page.get_by_role("heading",name="家长管理端")).to_be_visible()
        assert page.evaluate("momoTest.marker")==marker
        page.go_forward()
        expect(page.get_by_role("button",name="选择第 1 张图",exact=True)).to_be_visible()
        assert submitted==["continue","audio_played"],submitted
        assert page.evaluate("momoTest.marker")==marker
        browser.close()
        print("PASS 390px Chromium one-tap greeting, blocked/replayed private clip, reduced-motion animation, scored gate, Back/Forward; one audio element, no duplicate evidence")
finally:
    http.shutdown()
    thread.join(5)
