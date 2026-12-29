"""390px production-bundle acceptance with fake recorder, stream and socket.

No real microphone access or external provider calls. Covers pre-send races
and the user's explicit recording/confirmation flow, not ASR accuracy.
"""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import json
import os
from playwright.sync_api import sync_playwright, expect, Error

root = Path(__file__).resolve().parents[1]
dist = root / "frontend/dist"
assert (dist / "index.html").is_file()
sid = "00000000-0000-4000-8000-000000000001"
room = {"session_id":sid,"course":{"course_id":"speaking-fixture","title":"Speaking fixture","version":1,
        "step_id":"S04","prompt":"Say hello.","flow":"picture","timeout_seconds":5},
        "phase":"w-speak","activity":{"id":"w-speak","kind":"speaking","prompt":"Say hello.",
        "teacher_action":"listen","options":[],"audio_asset_id":"show-me-red-v1"},"result":None,"evidence":[]}
init = """
(() => {
  const t=window.speechTest={hidden:false,tracks:[],sends:[],sockets:[],grant:null,finishBlob:null,stallBlob:false};
  Object.defineProperty(document,'hidden',{configurable:true,get:()=>t.hidden});
  t.hide=()=>{t.hidden=true;document.dispatchEvent(new Event('visibilitychange'));};
  t.show=()=>{t.hidden=false;document.dispatchEvent(new Event('visibilitychange'));};
  t.consent=true;t.audio=[];t.lines=[];t.localVoice=true;
  window.confirm=()=>t.consent;
  window.Audio=class extends EventTarget{
    constructor(){super();this.paused=true;this.ended=false;t.audio.push(this);}
    play(){this.paused=false;this.dispatchEvent(new Event('playing'));return Promise.resolve();}
    pause(){this.paused=true;this.dispatchEvent(new Event('pause'));}
  };
  Object.defineProperty(window,'speechSynthesis',{configurable:true,value:{
    getVoices:()=>[{localService:t.localVoice,lang:'en-US'}],
    speak(line){if(t.audio.some(a=>!a.paused))throw Error('overlap');t.lines.push(line);t.speaking=true;line.onstart?.();},
    cancel(){t.speaking=false;}
  }});
  window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};

  Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:constraints=>{
    if(t.audio.some(a=>!a.paused)||t.speaking)throw Error('microphone started before playback stopped');
    t.constraints=constraints;
    return new Promise(resolve=>{t.grant=()=>{
      const track={readyState:'live',stop(){this.readyState='ended';}};
      t.tracks.push(track);resolve({getTracks:()=>[track]});
    };});
  }});
  const original=Blob.prototype.arrayBuffer;
  Blob.prototype.arrayBuffer=function(){
    return t.stallBlob?new Promise(resolve=>{t.finishBlob=()=>original.call(this).then(resolve);}):original.call(this);
  };
  window.MediaRecorder=class {
    constructor(){this.state='inactive';this.mimeType='audio/webm';}
    start(){this.state='recording';}
    stop(){
      this.state='inactive';
      this.ondataavailable?.({data:new Blob(['synthetic'])});
      this.onstop?.();
    }
  };
  window.WebSocket=class{
    constructor(url){this.url=url;t.sockets.push(this);}
    send(value){t.sends.push(JSON.parse(value));}
    close(){this.closed=true;this.onclose?.();}
  };
  sessionStorage.setItem('study-for-baby-s04','""" + sid + """');
})()
"""

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(dist),**kwargs)
    def log_message(self,*args):
        pass

http=ThreadingHTTPServer(("127.0.0.1",0),Handler)
thread=Thread(target=http.serve_forever,daemon=True)
thread.start()
origin="http://127.0.0.1:"+str(http.server_port)

try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv("SFB_CHROME","/usr/bin/chromium"),
                                   headless=True,args=["--no-sandbox"])
        deferred_dialogue=[]
        def scenario(*,start=True,enabled=True,defer_dialogue=False):
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            ctx.add_init_script(init)
            events=[]
            def api(route):
                path=route.request.url.split(origin,1)[1]
                if path=="/api/studio/session": value={"pilot":False,"authenticated":False}
                elif path=="/api/courses": value=[]
                elif path==f"/api/classrooms/{sid}": value=room
                elif path==f"/api/classrooms/{sid}/media": value={"speech":enabled,"vision":False}
                elif path==f"/api/classrooms/{sid}/dialogue":
                    if defer_dialogue and route.request.method=="POST":
                        deferred_dialogue.append(route)
                        return
                    value={"feedback":"Great job!"} if route.request.method=="POST" else {"enabled":True}
                elif path==f"/api/classrooms/{sid}/events":
                    events.append(route.request.post_data_json)
                    value={**room,"phase":"done","activity":None,"result":"speaking_practiced_unverified",
                           "evidence":[{"stage":"w-speak","result":"speaking_practiced_unverified"}]}
                elif path.startswith("/api/family/"): value={"learners":[],"textbooks":[],"items":[],"jobs":[],"available":False}
                else: raise AssertionError(path)
                route.fulfill(status=200,content_type="application/json",body=json.dumps(value))
            page=ctx.new_page()
            page.route("**/api/**",api)
            page.goto(origin)
            page.get_by_text("语音与文字练习",exact=True).click()
            if start:
                page.get_by_role("button",name="开始录音",exact=True).click()
                page.wait_for_function("typeof speechTest.grant==='function'")
                assert page.evaluate("speechTest.constraints")=={"audio":True,"video":False}
            return ctx,page,events

        def grant(page):
            page.evaluate("speechTest.grant()")
            expect(page.get_by_role("button",name="停止录音",exact=True)).to_be_visible()
        def canceled(page,events):
            expect(page.get_by_text("录音已取消，回到课堂后可重新开始。",exact=True)).to_be_visible()
            expect(page.get_by_role("button",name="开始录音",exact=True)).to_be_enabled()
            assert page.evaluate("speechTest.tracks.every(t=>t.readyState==='ended')")
            assert page.evaluate("speechTest.sends.length===0") and events==[]

        # Even when ASR is disabled, readback uses the same classroom owner.
        ctx,page,events=scenario(start=False,enabled=False)
        page.get_by_role("button",name="播放英语",exact=True).click()
        expect(page.locator(".teacher-owl.teacher-speak")).to_be_visible()
        page.evaluate("speechTest.audio[0].dispatchEvent(new Event('waiting'))")
        expect(page.locator(".teacher-owl.teacher-ready")).to_be_visible()
        page.get_by_label("练习文字").fill("Hello Momo")
        page.get_by_role("button",name="本地朗读",exact=True).click()
        expect(page.locator(".teacher-owl.teacher-speak")).to_be_visible()
        assert page.evaluate("speechTest.audio[0].paused&&speechTest.lines[0].text==='Hello Momo'")
        page.get_by_role("button",name="停止朗读",exact=True).click()
        expect(page.locator(".teacher-owl.teacher-listen")).to_be_visible()
        assert page.evaluate("!speechTest.speaking")
        page.get_by_role("button",name="请求云端老师反馈",exact=True).click()
        page.get_by_role("button",name="朗读反馈",exact=True).click()
        expect(page.locator(".teacher-owl.teacher-speak")).to_be_visible()
        assert page.evaluate("speechTest.lines.at(-1).text==='Great job!'")
        page.get_by_text("语音与文字练习",exact=True).click()
        page.wait_for_function("!speechTest.speaking")
        assert events==[]
        page.get_by_text("语音与文字练习",exact=True).click()
        page.evaluate("speechTest.localVoice=false")
        page.get_by_role("button",name="本地朗读",exact=True).click()
        expect(page.get_by_text("声音未准备好，仍可看文字",exact=True).first).to_be_visible()
        assert page.evaluate("speechTest.lines.length===2")
        page.evaluate("speechTest.localVoice=true")
        page.get_by_role("button",name="本地朗读",exact=True).click()
        page.evaluate("speechTest.hide();speechTest.show()")
        assert page.evaluate("!speechTest.speaking") and events==[]
        page.get_by_role("button",name="本地朗读",exact=True).click()
        page.get_by_role("link",name="家长端",exact=True).click()
        assert page.evaluate("!speechTest.speaking")
        ctx.close()

        # A changed local turn invalidates an in-flight cloud response.
        # Without a local device voice the response remains legible, not
        # falsely marked spoken or completed.
        ctx,page,events=scenario(start=False,enabled=False,defer_dialogue=True)
        page.get_by_label("练习文字").fill("Hello Momo")
        page.get_by_role("button",name="请求云端老师反馈",exact=True).click()
        page.wait_for_timeout(100)
        assert len(deferred_dialogue)==1
        page.evaluate("speechTest.localVoice=false")
        page.get_by_role("button",name="慢一点",exact=True).click()
        expect(page.get_by_text("Let's say it slowly. Say hello.",exact=True)).to_be_visible()
        expect(page.get_by_text("声音未准备好，仍可看文字",exact=True).first).to_be_visible()
        try:
            deferred_dialogue[0].fulfill(status=200,content_type="application/json",body=json.dumps({"feedback":"Obsolete cloud reply"}))
        except Error:
            pass # aborted on local intervention
        expect(page.get_by_text("Obsolete cloud reply",exact=True)).to_have_count(0)
        assert events==[] and page.evaluate("speechTest.lines.length===0")
        ctx.close()

        # Declined consent leaves current MP3 alone; affirmative consent
        # pauses it before requesting permission, including a delayed grant.
        ctx,page,events=scenario(start=False)
        page.get_by_label("练习文字").fill("Hello")
        page.get_by_role("button",name="播放英语",exact=True).click()
        page.evaluate("speechTest.consent=false")
        page.get_by_role("button",name="开始录音",exact=True).click()
        assert page.evaluate("!speechTest.audio[0].paused&&speechTest.grant===null")
        page.evaluate("speechTest.consent=true")
        page.get_by_role("button",name="开始录音",exact=True).click()
        page.wait_for_function("typeof speechTest.grant==='function'")
        assert page.evaluate("speechTest.audio[0].paused")
        expect(page.get_by_role("button",name="播放英语",exact=True)).to_be_disabled()
        expect(page.get_by_role("button",name="本地朗读",exact=True)).to_be_disabled()
        expect(page.get_by_text("Momo 在等你说",exact=True)).to_be_visible()
        page.evaluate("speechTest.audio[0].dispatchEvent(new Event('playing'));speechTest.audio[0].dispatchEvent(new Event('error'))")
        assert page.evaluate("speechTest.audio[0].paused&&speechTest.lines.length===0")
        page.get_by_text("语音与文字练习",exact=True).click()
        page.wait_for_function("!document.querySelector('details').open")
        expect(page.get_by_role("button",name="开始录音",exact=True,include_hidden=True)).to_be_enabled()
        page.get_by_text("语音与文字练习",exact=True).click()
        # Wait on explicit cancellation rather than timing the toggle.
        expect(page.get_by_role("button",name="开始录音",exact=True)).to_be_enabled()
        page.evaluate("speechTest.grant()")
        page.wait_for_function("speechTest.tracks.length===1&&speechTest.tracks[0].readyState==='ended'")
        canceled(page,events)
        assert page.evaluate("speechTest.audio[0].paused&&speechTest.lines.length===0")
        page.get_by_role("button",name="播放英语",exact=True).click()
        assert page.evaluate("!speechTest.audio[0].paused")
        ctx.close()

        # Background before permission returns; late stream is disposed.
        ctx,page,events=scenario()
        page.evaluate("speechTest.hide();speechTest.grant();speechTest.show()")
        page.wait_for_function("speechTest.tracks.length===1&&speechTest.tracks[0].readyState==='ended'")
        canceled(page,events);ctx.close()

        # App switch while recording stops tracks; onstop must not upload.
        ctx,page,events=scenario()
        grant(page);page.evaluate("speechTest.hide();speechTest.show()")
        canceled(page,events)
        assert page.evaluate("speechTest.sockets.length===0")
        ctx.close()

        # Background during async Blob conversion invalidates even if resumed
        # before completion. Pagehide works independently of visibility state.
        ctx,page,events=scenario()
        grant(page);page.evaluate("speechTest.stallBlob=true")
        page.get_by_role("button",name="停止录音",exact=True).click()
        page.wait_for_function("typeof speechTest.finishBlob==='function'")
        page.evaluate("window.dispatchEvent(new Event('pagehide'));speechTest.finishBlob()")
        canceled(page,events)
        page.wait_for_timeout(100)
        assert page.evaluate("speechTest.sockets.length===0")
        ctx.close()

        # The connection may be pending too; no send on a late socket open.
        ctx,page,events=scenario()
        grant(page);page.get_by_role("button",name="停止录音",exact=True).click()
        page.wait_for_function("speechTest.sockets.length===1")
        page.evaluate("speechTest.hide();speechTest.show();speechTest.sockets[0].onopen()")
        canceled(page,events)
        assert page.evaluate("speechTest.sockets[0].closed")

        # The same classroom requires a fresh explicit Start. Record and stop,
        # receive a synthetic transcript, edit, then confirm one observation.
        page.get_by_role("button",name="开始录音",exact=True).click()
        grant(page);page.get_by_role("button",name="停止录音",exact=True).click()
        page.wait_for_function("speechTest.sockets.length===2")
        page.evaluate("speechTest.sockets[1].onopen()")
        assert page.evaluate("speechTest.sends")==[{"kind":"speech","consent":True,"mime":"audio/webm","payload":"c3ludGhldGlj"}]
        page.evaluate("""speechTest.sockets[1].onmessage({data:JSON.stringify({status:'observed',observation:{text:'Hello',confidence:.92}})})""")
        page.evaluate("""speechTest.sockets[0].onmessage({data:JSON.stringify({status:'observed',observation:{text:'Stale',confidence:.92}})})""")
        expect(page.get_by_label("练习文字")).to_have_value("Hello")
        assert events==[] and page.evaluate("speechTest.sockets[1].closed")
        page.get_by_label("练习文字").fill("Hello Momo")
        page.get_by_role("button",name="本地朗读",exact=True).click()
        expect(page.locator(".teacher-owl.teacher-speak")).to_be_visible()
        page.get_by_role("button",name="确认文字",exact=True).click()
        assert page.evaluate("!speechTest.speaking")
        expect(page.get_by_text("已练习表达，未验证发音",exact=True)).to_be_visible()
        assert len(events)==1 and events[0]["kind"]=="practice_done" and events[0]["activity_id"]=="w-speak"
        assert "Hello" not in json.dumps(events)
        ctx.close();browser.close()
    print("PASS single playback owner, local readback/feedback, capture handoff/decline/collapse, background and late-grant/blob/socket cleanup, edited transcript/one unverified event")
finally:
    http.shutdown();thread.join(5)
