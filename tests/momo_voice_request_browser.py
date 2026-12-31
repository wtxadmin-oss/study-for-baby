"""Synthetic native ASR and real original-page mobile-width browser acceptance."""
import json, os, re, sys, threading, time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4
import psycopg
from psycopg import sql
from playwright.sync_api import sync_playwright, expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1" or os.getenv("SFB_NATIVE_MOMO_REQUEST")!="1":
    raise SystemExit("Explicit disposable native ASR fixture required.")
repo=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(repo/"backend"))
for name in ("STUDY_DRAFT_MODEL_KEY","STUDY_WEB_SEARCH_KEY","STUDY_QWEN_SEARCH_KEY","STUDY_VOLCENGINE_SPEECH_API_KEY",
             "STUDY_MEDIA_SPEECH_URL","STUDY_MEDIA_VISION_URL","STUDY_DIALOGUE_URL","STUDY_OPEN_LIBRARY_SEARCH"):
    os.environ.pop(name,None)
os.environ.update(STUDY_WEB_ROOT=str(repo/"frontend/dist"),STUDY_LOCAL_CLASSROOM_ASR="1",
                  STUDY_EDITOR_KEY="synthetic-momo-request-fixture-only")
from store import PostgreSQL
from test_private_reading import pdf_bytes
from main import create_app
import local_classroom_speech as speech
assert speech.configured()
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="momo_request_"+uuid4().hex
origin="http://127.0.0.1:18075"
db=PostgreSQL(dsn,schema)
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
INIT="""
(()=>{
  window.voiceTest={sends:0,received:[],streams:[],sockets:[],stopTimes:[],playing:false,audio:[],lines:[],consents:[],consent:true,hidden:false};
  const t=window.voiceTest;
  Object.defineProperty(document,'hidden',{configurable:true,get:()=>t.hidden});
  t.hide=()=>{t.hidden=true;document.dispatchEvent(new Event('visibilitychange'));};
  t.show=()=>{t.hidden=false;document.dispatchEvent(new Event('visibilitychange'));};
  window.confirm=message=>{t.consents.push(message);return t.consent;};
  window.Audio=class extends EventTarget{
    constructor(){super();this.paused=true;this.ended=false;t.audio.push(this);}
    play(){this.paused=false;this.ended=false;this.dispatchEvent(new Event('playing'));setTimeout(()=>{if(!this.paused){this.ended=true;this.paused=true;this.dispatchEvent(new Event('ended'));}},40);return Promise.resolve();}
    pause(){this.paused=true;this.dispatchEvent(new Event('pause'));}
  };
  window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
  Object.defineProperty(window,'speechSynthesis',{configurable:true,value:{
    getVoices:()=>[{localService:true,lang:'en-US'}],
    speak(line){t.playing=true;t.lines.push({text:line.text,rate:line.rate});line.onstart?.();},
    cancel(){t.playing=false;}
  }});
  const gum=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
  navigator.mediaDevices.getUserMedia=async options=>{
    if(t.playing||t.audio.some(a=>!a.paused))throw Error('teacher audio must stop before capture');
    const stream=await gum(options);t.streams.push(stream);return stream;
  };
  const Recorder=MediaRecorder;
  window.MediaRecorder=class extends Recorder {
    constructor(stream,options){super(stream,options);this.addEventListener('stop',()=>t.stopTimes.push(performance.now()));}
  };
  const send=WebSocket.prototype.send;
  WebSocket.prototype.send=function(value){t.sends++;return send.call(this,value);};
  const Native=window.WebSocket;
  window.WebSocket=class extends Native{
    constructor(url){super(url);t.sockets.push(this);this.addEventListener('message',e=>{
      const value=JSON.parse(e.data);t.received.push({status:value.status,text:value.text??'',stopToResultMs:Math.round(performance.now()-t.stopTimes.at(-1))});
    });}
  };
})();
"""

def setup(browser,vocabulary=False):
    ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,permissions=["microphone"])
    ctx.route("**/*",lambda r:r.continue_() if r.request.url.startswith(origin+"/") else r.abort())
    editor={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}
    def api(path,method="GET",data=None,status=200,headers=None,**kwargs):
        r=ctx.request.fetch(origin+path,method=method,data=data,headers=headers,**kwargs)
        assert r.status==status,(path,r.status,r.text())
        return r.json()
    key=api("/api/studio/families","POST",headers=editor)["key"]
    api("/api/family/login","POST",{"key":key})
    raw=pdf_bytes([("Unit 1 Synthetic voice unit. " if vocabulary else "")+"A red ball. A blue book.","Momo, please wait. A green chair."])
    reader=api("/api/family/library/readers","POST",status=201,multipart={
        "title":"Synthetic request unit","rights":"true","file":{"name":"original.pdf","mimeType":"application/pdf","buffer":raw}})
    brief={"request_id":str(uuid4()),"reader_id":reader["id"],"title":"Synthetic Momo request unit",
           "objective":"Read two original pages.", "first_page":1,"last_page":2,"confirm_reviewed":True,
           "understanding":{"page":2,"question":"What color is the chair?","correct":"Green","alternate":"Yellow","evidence":"green chair"},
           "homework":{"page":1,"question":"What color is the ball?","correct":"Red","alternate":"Blue","evidence":"red ball"}}
    if vocabulary:
        workbook=api("/api/family/library/readers","POST",status=201,multipart={
            "title":"Synthetic exercise","rights":"true","file":{"name":"workbook.pdf","mimeType":"application/pdf","buffer":pdf_bytes(["Unit 1 Synthetic voice unit. 2 Draw a ball.","3 Draw a chair."])}})
        def component(id):
            return {"reader_id":id,"series":"Synthetic series","edition":"first","level":"1",
                    "first_page":1,"last_page":2,"printed_first_page":1,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
        pair=api("/api/family/library/unit-sources","POST",{"unit_number":1,"unit_title":"Synthetic voice unit",
            "pupil_book":component(reader["id"]),
            "activity_book":component(workbook["id"])},status=201)
        brief={k:brief[k] for k in ("request_id","objective","understanding","confirm_reviewed")}
        brief.update(manifest_id=pair["id"],workbook={"page":2,"label":"3 Draw a chair.","hint":"Think of a seat.","confirm_reviewed":True},
            reader_vocabulary=[{"page":1,"phrase":"book","explanation":"Something with pages to read."},
                               {"page":2,"phrase":"chair","explanation":"Something to sit on."}])
        api("/api/family/paired-reader-authoring-jobs","POST",brief,status=202)
    else:
        api("/api/family/reader-authoring-jobs","POST",brief,status=202)
    job="/api/family/authoring-jobs/"+brief["request_id"]
    for _ in range(200):
        info=api(job)
        if info["status"]=="succeeded":break
        if info["status"]=="failed":raise AssertionError("Synthetic authoring failed.")
        time.sleep(.1)
    else:raise AssertionError("Synthetic authoring did not finish.")
    course=api(job+"/approve","POST")["course_id"]
    learner=api("/api/family/learners","POST",{"label":"Synthetic oral learner","consent":True},status=201)["id"]
    api("/api/family/learners/"+learner+"/local-speech-consent","PUT",{"consent":True})
    room=api("/api/family/learners/"+learner+"/classrooms","POST",{"course_id":course},status=201)
    sid=room["session_id"]
    ctx.add_init_script(INIT+"\n"+f"sessionStorage.setItem('study-for-baby-s04', {json.dumps(sid)}); history.replaceState({{sfb:'room',id:{json.dumps(sid)},source:'family'}},'',location.pathname);")
    page=ctx.new_page();page.set_default_timeout(12000);page.goto(origin+"/")
    def current():return api("/api/classrooms/"+sid)
    expect(page.get_by_role("img",name="原书第 1 页",exact=True)).to_be_visible()
    return ctx,page,current

def launch(pw,filename):
    wav=Path(os.environ[filename]).resolve(strict=True)
    return pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=[
       "--no-sandbox","--use-fake-ui-for-media-stream","--use-fake-device-for-media-stream",
       "--use-file-for-fake-audio-capture="+str(wav)])

def click(page,name):
    page.get_by_role("button",name=name,exact=True).click()

def received(page,count):
    page.wait_for_function("(n)=>voiceTest.received.length>=n",arg=count,timeout=35000)
    return page.evaluate("voiceTest.received.at(-1)")

def start_request(page):
    click(page,"向 Momo 语音求助")
    expect(page.get_by_role("button",name="结束求助录音",exact=True)).to_be_visible()
    expect(page.get_by_role("button",name="读完这一页，继续")).to_be_disabled()
    expect(page.get_by_text("Momo 在等你说",exact=True)).to_be_visible()

try:
    db.migrate()
    server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18075,log_level="warning",access_log=False))
    thread=threading.Thread(target=server.run,daemon=True);thread.start()
    for _ in range(100):
        try:
            if urlopen(origin+"/api/health",timeout=1).status==200:break
        except OSError:time.sleep(.1)
    else:raise AssertionError("API unavailable.")
    with sync_playwright() as pw:
        browser=launch(pw,"SFB_MOMO_REQUEST_WAV")
        ctx,page,current=setup(browser)
        original=current()
        click(page,"请 Momo 帮忙")
        page.get_by_text("用语音或文字请老师帮忙",exact=True).click()
        click(page,"开始本机录音")
        expect(page.get_by_role("button",name="停止录音",exact=True)).to_be_visible()
        result=received(page,1)
        assert result["status"]=="draft" and re.fullmatch(r"Momo,? please wait[.!]?",result["text"],re.I),result
        expect(page.get_by_label("课堂请求")).to_have_value(result["text"])
        expect(page.get_by_text("Momo 正在等你，不会自动开始下一题。",exact=True)).to_have_count(0)
        assert current()==original
        print("PASS native ordinary recording remains editable; no auto response",flush=True)
        page.evaluate("voiceTest.consent=false")
        count=page.evaluate("voiceTest.streams.length")
        click(page,"向 Momo 语音求助")
        assert page.evaluate("voiceTest.streams.length")==count
        assert current()==original
        page.evaluate("voiceTest.consent=true")
        start_request(page)
        result=received(page,2)
        assert result["status"]=="draft" and re.fullmatch(r"Momo,? please wait[.!]?",result["text"],re.I),result
        expect(page.get_by_text("Momo 正在等你，不会自动开始下一题。",exact=True)).to_be_visible()
        assert current()==original
        assert page.evaluate("voiceTest.streams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
        print("Native synthetic capture stop to ASR result ms:",result["stopToResultMs"],flush=True)
        click(page,"我准备好了")
        click(page,"读完这一页，继续")
        expect(page.get_by_role("img",name="原书第 2 页",exact=True)).to_be_visible()
        second=current()
        assert second["activity"]["reader_text"].startswith("Momo, please wait.")
        click(page,"请 Momo 帮忙")
        before=page.evaluate("voiceTest.lines.length")
        # Controlled stale callback injection after a real page transition.
        page.evaluate("voiceTest.sockets[1].onmessage({data:JSON.stringify({status:'draft',text:'Momo, please repeat.'})})")
        assert page.evaluate("voiceTest.lines.length")==before and current()==second
        start_request(page)
        result=received(page,3)
        assert result["status"]=="draft" and re.fullmatch(r"Momo,? please wait[.!]?",result["text"],re.I),result
        expect(page.get_by_label("课堂请求")).to_have_value(result["text"])
        expect(page.get_by_text("Momo 正在等你，不会自动开始下一题。",exact=True)).to_have_count(0)
        assert current()==second
        assert speech.SLOT.acquire(blocking=False)
        try:
            start_request(page)
            assert received(page,4)["status"]=="busy"
            expect(page.get_by_text("本机语音模型正忙，可稍后重试或输入文字。")).to_be_visible()
        finally:speech.SLOT.release()
        assert current()==second
        start_request(page)
        before=page.evaluate("voiceTest.sends")
        click(page,"取消求助录音")
        assert page.evaluate("voiceTest.sends")==before
        assert page.evaluate("voiceTest.streams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
        start_request(page)
        before=page.evaluate("voiceTest.sends")
        page.evaluate("voiceTest.hide()")
        expect(page.get_by_text("录音已取消，回到课堂后可重新开始。")).to_be_visible()
        page.evaluate("voiceTest.show()")
        assert page.evaluate("voiceTest.sends")==before
        assert page.evaluate("voiceTest.streams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
        assert current()==second
        assert any("本机" in s and "求助" in s for s in page.evaluate("voiceTest.consents"))
        print("PASS native addressed request, original-line collision remains draft, busy/hidden cancellation; no new evidence",flush=True)
        ctx.close();browser.close()
        browser=launch(pw,"SFB_MOMO_REPEAT_WAV")
        ctx,page,current=setup(browser)
        original=current()
        click(page,"Momo 分句带读")
        guide=page.get_by_role("region",name="本页分句带读")
        expect(guide.get_by_text("A red ball.",exact=True)).to_be_visible()
        start_request(page)
        result=received(page,1)
        assert result["status"]=="draft" and re.fullmatch(r"Momo,? please repeat[.!]?",result["text"],re.I),result
        reply="Of course. Let's look again. A red ball."
        expect(page.get_by_text(reply,exact=True)).to_be_visible()
        assert page.evaluate("voiceTest.lines.at(-1).text")==reply
        expect(page.locator(".teacher-avatar.teacher-speak").first).to_be_visible()
        expect(guide.get_by_text("A red ball.",exact=True)).to_be_visible()
        assert current()==original
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        if os.getenv("SFB_MOMO_QA_DIR"):
            page.locator(".voice-request-control").scroll_into_view_if_needed()
            page.screenshot(path=str(Path(os.environ["SFB_MOMO_QA_DIR"])/"momo-request-mobile.png"))
        print("PASS native repeat speaks only selected original sentence, guide unchanged",flush=True)
        ctx.close();browser.close()
        if os.getenv("SFB_MOMO_VOCABULARY_WAV"):
            browser=launch(pw,"SFB_MOMO_VOCABULARY_WAV")
            ctx,page,current=setup(browser,vocabulary=True)
            original=current();click(page,"Momo 分句带读")
            guide=page.get_by_role("region",name="本页分句带读")
            vocab=page.get_by_role("region",name="当前原页词汇")
            expect(guide.get_by_text("Unit 1 Synthetic voice unit.",exact=True)).to_be_visible()
            click(page,"下一句")
            expect(guide.get_by_text("A red ball.",exact=True)).to_be_visible()
            assert original["activity"]["reader_vocabulary"]==[{"phrase":"book","explanation":"Something with pages to read."}]
            start_request(page)
            result=received(page,1)
            assert result["status"]=="draft" and re.fullmatch(r"Mo ?mo[.,:]? what does book mean[.!?]?",result["text"],re.I),result
            expect(vocab.get_by_text("book. Something with pages to read.",exact=True)).to_be_visible()
            expect(vocab.locator(".teacher-speak")).to_be_visible()
            assert page.evaluate("voiceTest.lines.at(-1).text")=="book. Something with pages to read."
            assert current()==original
            assert page.evaluate("voiceTest.streams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
            click(page,"回到原书带读")
            expect(guide.get_by_text("A red ball.",exact=True)).to_be_visible()
            assert page.evaluate("voiceTest.lines.at(-1).text")=="A red ball."
            click(page,"读完这一页，继续")
            expect(page.get_by_role("img",name="原书第 2 页",exact=True)).to_be_visible()
            second=current();click(page,"请 Momo 帮忙")
            expect(vocab.get_by_role("button",name="chair",exact=True)).to_be_visible()
            expect(vocab.get_by_role("button",name="book",exact=True)).to_have_count(0)
            before=page.evaluate("voiceTest.lines.length")
            start_request(page)
            result=received(page,2)
            assert result["status"]=="draft" and re.fullmatch(r"Mo ?mo[.,:]? what does book mean[.!?]?",result["text"],re.I),result
            expect(page.get_by_text("没有自动执行课堂请求。",exact=False)).to_be_visible()
            assert page.evaluate("voiceTest.lines.length")==before
            assert current()==second
            print("PASS native exact vocabulary question on active page, local explanation and same passage, future/previous page rejection",flush=True)
            ctx.close();browser.close()
        browser=launch(pw,"SFB_MOMO_NOISE_WAV")
        ctx,page,current=setup(browser)
        original=current();click(page,"请 Momo 帮忙")
        before=page.evaluate("voiceTest.lines.length")
        start_request(page)
        result=received(page,1)
        expect(page.get_by_role("button",name="向 Momo 语音求助",exact=True)).to_be_enabled()
        expect(page.get_by_text("Momo 正在等你，不会自动开始下一题。",exact=True)).to_have_count(0)
        assert current()==original
        assert page.evaluate("voiceTest.lines.length")==before
        assert page.locator(".coach-reply").count()==0
        print("PASS native synthetic noise does not execute addressed request",flush=True)
        ctx.close()
        # ASR unavailable (e.g. hosted phone path): preserve typed Chinese.
        os.environ.pop("STUDY_LOCAL_CLASSROOM_ASR",None)
        ctx,page,current=setup(browser)
        original=current();click(page,"请 Momo 帮忙")
        page.get_by_text("用语音或文字请老师帮忙",exact=True).click()
        expect(page.get_by_text("语音服务未启用或未授权，可进行文字练习。")).to_be_visible()
        expect(page.get_by_role("button",name="向 Momo 语音求助",exact=True)).to_have_count(0)
        page.get_by_label("课堂请求").fill("等一下")
        click(page,"让 Momo 回应（本地）")
        expect(page.get_by_text("Momo 正在等你，不会自动开始下一题。",exact=True)).to_be_visible()
        assert current()==original and page.evaluate("voiceTest.sends")==0
        print("PASS unavailable native voice keeps typed Chinese and no microphone request",flush=True)
        ctx.close();browser.close()
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
