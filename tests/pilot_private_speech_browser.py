"""Real DNS-alias TLS/WSS + native offline ASR, disposable synthetic family only."""
import base64, hashlib, http.client, json, os, secrets, ssl, subprocess, sys, threading, time
from pathlib import Path
from uuid import uuid4
import httpx
import psycopg
from psycopg import sql
from playwright.sync_api import sync_playwright, expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_PILOT")!="1":
    raise SystemExit("Explicit disposable pilot required.")
repo=Path(__file__).resolve().parents[1]
work=Path(os.environ["SFB_PILOT_WORK"]).resolve(strict=True)
cert=work/"tls-cert.pem";keyfile=work/"tls-key.pem"
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="private_voice_"+uuid4().hex
variant=os.getenv("SFB_PILOT_RECORDER_TEST","webm")
assert variant in {"webm","mp4","webkit"}
webkit=variant=="webkit"
host=("127.0.0.1" if webkit else "sfb-asr.test")+":18443";origin="https://"+host
edge=secrets.token_urlsafe(32)
storage=work/schema;storage.mkdir()
# Keep only the explicit native model paths/digests from the isolated runner.
engine={k:v for k,v in os.environ.items() if k.startswith("STUDY_LOCAL_ASR_")}
for name in list(os.environ):
    if name.startswith("STUDY_"):del os.environ[name]
for setting,folder in (("KNOWLEDGE_STORAGE","objects"),("MATERIAL_STORAGE","materials"),
                       ("FAMILY_MEDIA_STORAGE","family-media"),("READING_STORAGE","open-readers"),("TTS_STORAGE","narration")):
    target=storage/folder;target.mkdir();os.environ["STUDY_"+setting]=str(target)
os.environ.update(engine)
os.environ.update(STUDY_PILOT_MODE="1",STUDY_REQUIRE_REVIEW="1",STUDY_SECURE_COOKIE="1",
    STUDY_PUBLIC_ORIGIN=origin,STUDY_EDITOR_KEY=secrets.token_urlsafe(32),
    STUDY_REVIEWER_KEY=secrets.token_urlsafe(32),STUDY_DATABASE_URL=dsn,
    STUDY_WEB_ROOT=str(repo/"frontend/dist"),STUDY_OPEN_LIBRARY_SEARCH="0",
    STUDY_LOCAL_CLASSROOM_ASR="1",STUDY_PILOT_PRIVATE_LOCAL_ASR="0",SFB_PRIVATE_ASR_EDGE_KEY=edge,SFB_HTTP_PORT="18090",
    XDG_DATA_HOME=str(storage/"edge-data"),XDG_CONFIG_HOME=str(storage/"edge-config"),
    APPDATA=str(storage/"edge-appdata"),LOCALAPPDATA=str(storage/"edge-localappdata"))
sys.path.insert(0,str(repo/"backend"))
from main import create_app,cookie_name
from store import PostgreSQL
from test_private_reading import pdf_bytes
from test_choice_speech import publish_choices
import local_classroom_speech as speech
import media_runtime

calls=[]
real_recognize=speech.recognize
def observed(*args,**kwargs):
    calls.append("native")
    return real_recognize(*args,**kwargs)
speech.recognize=observed
media_runtime._request=lambda *a,**kw:(_ for _ in ()).throw(AssertionError("External provider forbidden"))
candidate=Path(os.environ["SFB_PILOT_PGDATA"]).resolve(strict=True)
with psycopg.connect(dsn) as conn:
    directory,port,name=conn.execute("SELECT current_setting('data_directory'),inet_server_port(),current_database()").fetchone()
    assert work in candidate.parents and candidate==Path(directory).resolve() and port==25592 and name=="sfb_native_test"
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
db=PostgreSQL(dsn,schema)
server=thread=proxy=None
tls=ssl.create_default_context(cafile=str(cert))

def check(command,**kw):
    return subprocess.run(command,check=True,timeout=120,**kw)
def ready():
    for _ in range(150):
        try:
            conn=http.client.HTTPSConnection("127.0.0.1",18443,context=tls,timeout=1)
            conn.request("GET","/api/health",headers={"Host":host})
            r=conn.getresponse()
            if r.status==200:
                assert r.getheader("Cache-Control")=="no-store"
                conn.close();return
            conn.close()
        except OSError:pass
        time.sleep(.1)
    raise AssertionError("Verified TLS health failed.")
def request(page,path,method="GET",body=None):
    return page.evaluate("""async ({path,method,body})=>{
      const r=await fetch(path,{method,cache:'no-store',...(body===null?{}:{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})});
      return {status:r.status,data:await r.json()};
    }""",dict(path=path,method=method,body=body))
def ok(page,path,method="GET",body=None,status=200):
    r=request(page,path,method,body)
    assert r["status"]==status,(path,r["status"])
    return r["data"]
def click(page,name):
    page.get_by_role("button",name=name,exact=True).click()
def transfer(page,room_id):
    page.evaluate("""sid=>{sessionStorage.setItem('study-for-baby-s04',sid);
      history.replaceState({sfb:'room',id:sid,source:'family'},'','/');}""",room_id)
    response=page.reload()
    assert response and response.header_value("permissions-policy")=="camera=(self), microphone=(self)"
    expect(page.get_by_role("img",name="原书第 1 页",exact=True)).to_be_visible()
def ws_replay(page,path,override=None):
    return page.evaluate("""async ({path,override})=>await new Promise(resolve=>{
      const w=new WebSocket(location.origin.replace('https:','wss:')+path);
      const timer=setTimeout(()=>{w.close();resolve('timeout')},10000);
      w.onopen=()=>w.send(JSON.stringify({...voiceTest.sent[0],...override}));
      w.onmessage=e=>{clearTimeout(timer);resolve(JSON.parse(e.data).status);w.close()};
      w.onerror=()=>{clearTimeout(timer);resolve('denied')};
      w.onclose=()=>{clearTimeout(timer);resolve('denied')};
    })""",dict(path=path,override=override or {}))
INIT="""
(()=>{
  const t=window.voiceTest={sent:[],consents:[],streams:[],receipts:[],lines:[],playing:false,audio:[]};
  window.confirm=s=>{t.consents.push(s);return true};
  window.Audio=class extends EventTarget{
    constructor(){super();this.paused=true;this.ended=false;t.audio.push(this)}
    play(){this.paused=false;this.dispatchEvent(new Event('playing'));setTimeout(()=>{if(!this.paused){this.paused=true;this.ended=true;this.dispatchEvent(new Event('ended'))}},40);return Promise.resolve()}
    pause(){this.paused=true;this.dispatchEvent(new Event('pause'))}
  };
  window.SpeechSynthesisUtterance=class{constructor(text){this.text=text}};
  Object.defineProperty(window,'speechSynthesis',{configurable:true,value:{
    getVoices:()=>[{localService:true,lang:'en-US'}],speak(line){t.playing=true;t.lines.push(line.text);line.onstart?.()},cancel(){t.playing=false}
  }});
  if(navigator.mediaDevices?.getUserMedia){
    const gum=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia=async opts=>{if(t.playing||t.audio.some(a=>!a.paused))throw Error('overlapping teacher');const s=await gum(opts);t.streams.push(s);return s};
  }
  t.meters=[];
  if(typeof AudioContext!=='undefined'){
    const NativeContext=AudioContext;
    window.AudioContext=class extends NativeContext{
      constructor(...args){super(...args);t.meters.push(this)}
    };
  }
  if(typeof MediaRecorder!=='undefined'){
    t.formatSupported=MediaRecorder.isTypeSupported.bind(MediaRecorder);
    t.requested=[];t.recordingDurations=[];
    const RealRecorder=MediaRecorder;
    window.MediaRecorder=class extends RealRecorder{
      constructor(stream,options){super(stream,options);t.requested.push(options?.mimeType)}
      start(...args){this.captureBegan=performance.now();return super.start(...args)}
      stop(){t.recordingDurations.push(Math.round(performance.now()-this.captureBegan));return super.stop()}
    };
  }
  const send=WebSocket.prototype.send;WebSocket.prototype.send=function(value){t.sent.push(JSON.parse(value));return send.call(this,value)};
  const Native=window.WebSocket;window.WebSocket=class extends Native{
    constructor(url){super(url);this.addEventListener('message',e=>t.receipts.push(JSON.parse(e.data).status))}
  };
})();
"""
def choice_flow(browser,editor,context_options):
    """Actual microphone encoding + native ASR over the existing private TLS edge."""
    publish_choices(db)
    key=ok(editor,"/api/studio/families","POST")["key"]
    ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,
                            permissions=["microphone"],**context_options)
    ctx.add_init_script(INIT)
    external=[]
    def gate(route):
        if not route.request.url.startswith(origin+"/"):
            external.append(route.request.url);route.abort()
        else:route.continue_()
    ctx.route("**/*",gate)
    page=ctx.new_page();page.set_default_timeout(30000)
    page.goto(origin+"/?mode=family")
    ok(page,"/api/family/login","POST",{"key":key})
    child=ok(page,"/api/family/learners","POST",{"label":"Synthetic private choice","consent":True},201)["id"]
    learner="/api/family/learners/"+child
    grant=learner+"/private-choice-speech-consent"
    room=ok(page,learner+"/classrooms","POST",{"course_id":"my-colors"},201)
    sid=room["session_id"];path="/api/classrooms/"+sid;media=path+"/media"
    ticket="/api/family/classrooms/"+sid+"/private-choice-speech-ticket"
    assert request(page,grant,"PUT",{"consent":True})["status"]==403
    os.environ["STUDY_PILOT_PRIVATE_LOCAL_ASR"]="1"
    assert speech.private_configured()
    for name in ("local-speech-consent","choice-speech-consent","private-speech-consent","media-consent"):
        ok(page,learner+"/"+name,"PUT",{"consent":True})
    assert not ok(page,media).get("choice_speech")
    assert request(page,ticket,"POST",{"activity_id":"w-understand"})["status"]==403
    page.reload();click(page,"学习记录")
    page.get_by_text("档案设置与隐私",exact=True).click()
    check=page.get_by_label("允许私有试点服务器语音选择题确认",exact=True)
    expect(check).not_to_be_checked();check.click();expect(check).to_be_checked()
    assert ok(page,media)=={"speech":False,"vision":False,"local_speech":False,
        "choice_speech":True,"choice_speech_target":"private_server"}
    assert request(page,ticket.replace("private-choice-speech","private-speech"),"POST",{"activity_id":"w-understand"})["status"]==403
    cookie=next(c for c in ctx.cookies() if c["name"]==cookie_name(sid))
    assert cookie["secure"] and cookie["httpOnly"]
    with httpx.Client(trust_env=False,timeout=10) as direct:
        fake=direct.get("http://127.0.0.1:18090"+media,headers={"Host":host,"X-Forwarded-Proto":"https",
             "X-SFB-Private-ASR-Edge":"fake"},cookies={cookie["name"]:cookie["value"]})
        assert fake.status_code==200 and not fake.json().get("choice_speech")
        raw=direct.get("http://127.0.0.1:18090"+media,headers={"Host":host,"X-SFB-Private-ASR-Edge":edge},cookies={cookie["name"]:cookie["value"]})
        assert not raw.json().get("choice_speech")
    conn=http.client.HTTPSConnection("127.0.0.1",18443,context=tls,timeout=5)
    conn.request("GET",media+"/choice-speech",headers={"Host":host,"Connection":"Upgrade","Upgrade":"websocket",
        "Sec-WebSocket-Version":"13","Sec-WebSocket-Key":base64.b64encode(secrets.token_bytes(16)).decode(),
        "Origin":"https://other.invalid","Cookie":cookie["name"]+"="+cookie["value"]})
    assert conn.getresponse().status==403;conn.close()
    page.evaluate("""sid=>{sessionStorage.setItem('study-for-baby-s04',sid);
        history.replaceState({sfb:'room',id:sid,source:'family'},'','/')}""",sid)
    response=page.reload()
    assert response.header_value("permissions-policy")=="camera=(self), microphone=(self)" and page.evaluate("isSecureContext")
    voice=page.get_by_role("button",name="用语音回答",exact=True)
    expect(voice).to_be_visible()
    expect(page.get_by_text("私有试点服务器离线转写（经 HTTPS",exact=False)).to_be_visible()
    # Cancellation before ticket delivery must not obtain the microphone.
    pending=[]
    page.route("**/private-choice-speech-ticket",lambda r:pending.append(r))
    voice.click();expect(page.get_by_text("正在核对家长的私有试点授权…")).to_be_visible()
    click(page,"取消录音");expect(voice).to_be_enabled()
    for held in pending:
        try:held.abort()
        except Exception:pass
    page.unroute("**/private-choice-speech-ticket")
    assert page.evaluate("voiceTest.streams.length===0 && voiceTest.sent.length===0")
    selected="audio/mp4;codecs=mp4a.40.2" if variant=="mp4" else "audio/webm;codecs=opus"
    assert page.evaluate("x=>voiceTest.formatSupported(x)",selected)
    page.evaluate("x=>MediaRecorder.isTypeSupported=y=>y===x&&voiceTest.formatSupported(y)",selected)
    voice.click();expect(page.get_by_role("button",name="停止录音",exact=True)).to_be_visible()
    expect(page.get_by_role("button",name="选择The book is on the table.",exact=True)).to_be_disabled()
    import re
    text=page.get_by_label("核对识别文字")
    expect(text).to_have_value(re.compile(r"book",re.I),timeout=35000)
    expect(page.get_by_text("这是私有试点服务器转写草稿",exact=False)).to_be_visible()
    confirm=page.get_by_role("button",name="确认选择 The book is on the table.",exact=True)
    expect(confirm).to_be_visible()
    assert len(calls)==1 and ok(page,path)==room
    assert page.evaluate("voiceTest.consents.some(x=>x.includes('私有试点服务器')&&x.includes('HTTPS')&&x.includes('确认选择'))")
    assert page.evaluate("voiceTest.sent.length===1 && voiceTest.streams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
    sent=page.evaluate("voiceTest.sent[0]")
    assert sent["activity_id"]=="w-understand" and sent["mime"]==selected.split(";")[0]
    assert ws_replay(page,media+"/choice-speech")=="unverified" and len(calls)==1
    text.fill("book");expect(page.get_by_text("还没有唯一匹配的选项",exact=False)).to_be_visible()
    expect(confirm).to_have_count(0);assert ok(page,path)==room
    text.fill("The book is on the table.");expect(confirm).to_be_visible()
    page.screenshot(path=str(storage/"private-choice-390.png"),full_page=True)
    confirm.click();expect(page.get_by_text("课后练习 · 根据故事回答")).to_be_visible()
    assert ok(page,path)["evidence"]==[{"stage":"w-understand","result":"comprehension_correct"}]
    page.set_viewport_size({"width":320,"height":740});expect(voice).to_be_visible()
    # A fresh capability response changing the destination must not silently
    # switch from private-server consent to an own-computer capture.
    def switched_target(route):
        route.fulfill(json={"speech":False,"vision":False,"local_speech":False,"choice_speech":True})
    before=page.evaluate("voiceTest.streams.length")
    page.route("**/media",switched_target)
    voice.click();expect(page.get_by_text("私有试点语音选择未获当前授权",exact=False)).to_be_visible()
    page.unroute("**/media",switched_target)
    assert page.evaluate("voiceTest.streams.length")==before
    assert ok(page,path)["phase"]=="w-exercise"
    with db.transaction() as conn:
        assert conn.execute("SELECT count(*) AS n FROM private_choice_speech_tickets WHERE session_id=%s",(sid,)).fetchone()["n"]==0
    page.reload();expect(voice).to_be_visible()
    page.evaluate("frame=>voiceTest.sent.push(frame)",sent)
    stale=ok(page,ticket,"POST",{"activity_id":"w-exercise"})["ticket"]
    ok(page,grant,"PUT",{"consent":False});ok(page,grant,"PUT",{"consent":True})
    assert ws_replay(page,media+"/choice-speech",{"private_ticket":stale,"activity_id":"w-exercise"})=="unverified"
    ok(page,grant,"PUT",{"consent":False})
    before=page.evaluate("voiceTest.streams.length")
    voice.click();expect(page.get_by_text("私有试点语音选择未获当前授权",exact=False)).to_be_visible()
    assert page.evaluate("voiceTest.streams.length")==before
    click(page,"选择The book is on the table.")
    expect(page.get_by_text("课堂回顾",exact=True).first).to_be_visible()
    final=ok(page,path)
    assert final["phase"]=="done" and final["evidence"][-1]["result"]=="exercise_other"
    with db.transaction() as conn:
        events=conn.execute("SELECT input,result FROM classroom_events WHERE session_id=%s",(sid,)).fetchall()
        assert len(events)==2 and all("The book" not in str(row["input"]) for row in events)
        assert conn.execute("SELECT count(*) AS n FROM private_choice_speech_tickets WHERE session_id=%s",(sid,)).fetchone()["n"]==0
    assert not external and len(calls)==1
    page.screenshot(path=str(storage/"private-choice-320.png"),full_page=True)
    print("PASS actual HTTPS/WSS private-server choice, explicit grant and confirmation, replay/cancel/revoke, no transcript evidence; synthetic 390/320 px.",flush=True)
    ctx.close()


try:
    db.migrate()
    openssl=os.environ["SFB_PILOT_OPENSSL"]
    pub=check([openssl,"x509","-in",str(cert),"-pubkey","-noout"],capture_output=True).stdout
    der=check([openssl,"pkey","-pubin","-outform","DER"],input=pub,capture_output=True).stdout
    pin=base64.b64encode(hashlib.sha256(der).digest()).decode()
    cfg=storage/"Caddyfile"
    cfg.write_text("{\n admin off\n auto_https off\n}\n"+origin+" {\n bind 127.0.0.1\n tls \""+
        cert.as_posix()+"\" \""+keyfile.as_posix()+"\"\n import \""+(repo/"deploy/Caddyfile.pilot-routes").as_posix()+"\"\n}\n",encoding="utf-8")
    caddy=os.environ["SFB_PILOT_CADDY"]
    check([caddy,"validate","--config",str(cfg),"--adapter","caddyfile"],capture_output=True)
    with (storage/"edge.log").open("w",encoding="utf-8") as log:
        proxy=subprocess.Popen([caddy,"run","--config",str(cfg),"--adapter","caddyfile"],stdout=log,stderr=log)
        server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18090,access_log=False,log_level="warning"))
        thread=threading.Thread(target=server.run,daemon=True);thread.start();ready()
        with sync_playwright() as pw:
            # WebKit on Windows does not necessarily expose MediaRecorder.
            # Keep that engine's compatibility/fallback lane separate from actual
            # Chromium recording. The test cert is independently verified by ready().
            browser=pw.webkit.launch(headless=True) if webkit else pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=[
                "--no-sandbox","--no-proxy-server","--ignore-certificate-errors-spki-list="+pin,
                "--host-resolver-rules=MAP sfb-asr.test 127.0.0.1, MAP * ~NOTFOUND",
                "--disable-background-networking","--use-fake-ui-for-media-stream","--use-fake-device-for-media-stream",
                "--use-file-for-fake-audio-capture="+os.environ["SFB_MOMO_REQUEST_WAV"]])
            context_options={"ignore_https_errors":True} if webkit else {}
            editor=browser.new_context(**context_options).new_page();editor.goto(origin+"/?mode=studio")
            assert editor.evaluate("isSecureContext")
            ok(editor,"/api/studio/login","POST",{"key":os.environ["STUDY_EDITOR_KEY"]})
            if os.getenv("SFB_PILOT_CHOICE_SPEECH")=="1":
                assert not webkit,"Choice trial needs actual recording support."
                choice_flow(browser,editor,context_options)
                browser.close()
                raise SystemExit(0)
            key=ok(editor,"/api/studio/families","POST")["key"]
            outsider_key=ok(editor,"/api/studio/families","POST")["key"]
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,
                **(context_options if webkit else {"permissions":["microphone"]}))
            ctx.add_init_script(INIT)
            ctx.route("**/*",lambda r:r.continue_() if r.request.url.startswith(origin+"/") else r.abort())
            page=ctx.new_page();page.set_default_timeout(20000)
            response=page.goto(origin+"/?mode=family")
            assert response.header_value("permissions-policy")=="camera=(self), microphone=()"
            ok(page,"/api/family/login","POST",{"key":key})
            conversation_lane=os.getenv("SFB_PILOT_CONVERSATION")=="1"
            raw=base64.b64encode(pdf_bytes(["Unit 1 Our new school. A red ball." if conversation_lane else "A red ball. A blue book.","A green chair."])).decode()
            uploaded=page.evaluate("""async raw=>{
              const data=new FormData();
              data.append('title','Synthetic private server original');data.append('rights','true');
              data.append('file',new Blob([Uint8Array.from(atob(raw),x=>x.charCodeAt(0))],{type:'application/pdf'}),'synthetic.pdf');
              const r=await fetch('/api/family/library/readers',{method:'POST',body:data});
              return {status:r.status,data:await r.json()};
            }""",raw)
            assert uploaded["status"]==201
            brief={"request_id":str(uuid4()),"reader_id":uploaded["data"]["id"],"title":"Synthetic HTTPS private voice",
                  "objective":"Read the two pages","first_page":1,"last_page":2,"confirm_reviewed":True,
                  "understanding":{"page":2,"question":"What color is the chair?","correct":"Green","alternate":"Red","evidence":"green chair"},
                  "homework":{"page":1,"question":"What color is the ball?","correct":"Red","alternate":"Blue","evidence":"red ball"}}
            if conversation_lane:
                workbook_raw=base64.b64encode(pdf_bytes(["Unit 1 Our new school","2 Draw a chair."])).decode()
                workbook=page.evaluate("""async raw=>{
                  const data=new FormData();data.append('title','Synthetic original workbook');data.append('rights','true');
                  data.append('file',new Blob([Uint8Array.from(atob(raw),x=>x.charCodeAt(0))],{type:'application/pdf'}),'workbook.pdf');
                  const r=await fetch('/api/family/library/readers',{method:'POST',body:data});return {status:r.status,data:await r.json()};
                }""",workbook_raw)
                assert workbook["status"]==201
                def component(reader,isbn):
                    return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                            "first_page":1,"last_page":2,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
                pair=ok(page,"/api/family/library/unit-sources","POST",{"unit_number":1,"unit_title":"Our new school",
                    "pupil_book":component(uploaded["data"],"9781009810029"),"activity_book":component(workbook["data"],"9781009810081")},201)
                brief={"request_id":brief["request_id"],"manifest_id":pair["id"],"objective":"Read the two pages",
                    "understanding":brief["understanding"],"workbook":{"page":2,"printed_page":7,"label":"2 Draw a chair.","hint":"Think about its legs.","confirm_reviewed":True},
                    "reader_vocabulary":[{"page":1,"phrase":"ball","explanation":"A round thing used for play."},{"page":2,"phrase":"chair","explanation":"A seat for one person."}],"confirm_reviewed":True}
                ok(page,"/api/family/paired-reader-authoring-jobs","POST",brief,202)
            else:ok(page,"/api/family/reader-authoring-jobs","POST",brief,202)
            job="/api/family/authoring-jobs/"+brief["request_id"]
            for _ in range(160):
                info=ok(page,job)
                if info["status"]=="succeeded":break
                if info["status"]=="failed":raise AssertionError("Synthetic authoring failed.")
                time.sleep(.1)
            else:raise AssertionError("Authoring timed out.")
            course=ok(page,job+"/approve","POST")["course_id"]
            child=ok(page,"/api/family/learners","POST",{"label":"Synthetic voice learner","consent":True},201)["id"]
            learner="/api/family/learners/"+child
            consent=learner+"/private-speech-consent"
            ok(page,learner+"/local-speech-consent","PUT",{"consent":True})
            room=ok(page,learner+"/classrooms","POST",{"course_id":course},201)
            sid=room["session_id"];path="/api/classrooms/"+sid;media=path+"/media"
            ticket_path="/api/family/classrooms/"+sid+"/private-speech-ticket";activity=room["activity"]["id"]
            assert not ok(page,media)["local_speech"]
            assert request(page,consent,"PUT",{"consent":True})["status"]==403
            os.environ["STUDY_PILOT_PRIVATE_LOCAL_ASR"]="1"
            assert speech.private_configured() and speech.configuration() is None
            assert not ok(page,media)["local_speech"]
            assert request(page,ticket_path,"POST",{"activity_id":activity})["status"]==403
            page.reload()
            click(page,"学习记录")
            page.get_by_text("档案设置与隐私",exact=True).click()
            with page.expect_response(lambda r:r.url.endswith("/private-speech-consent") and r.request.method=="PUT") as grant:
                page.get_by_label("允许私有试点服务器离线转写").click()
            assert grant.value.status==200
            expect(page.get_by_label("允许私有试点服务器离线转写")).to_be_checked()
            assert ok(page,"/api/family/learners")["learners"][0]["private_speech_consent"]
            # Even a provider config + an unrelated media consent does not permit a fallback.
            os.environ.update(STUDY_MEDIA_SPEECH_URL="https://example.invalid/speech",STUDY_MEDIA_SPEECH_KEY="synthetic")
            ok(page,learner+"/media-consent","PUT",{"consent":True})
            assert ok(page,media)=={"speech":False,"vision":False,"local_speech":True,"local_speech_target":"private_server"}
            dashboard=ok(editor,"/api/studio/admin/status")
            assert dashboard["providers"]["private_speech"] and not dashboard["providers"]["speech"]
            assert edge not in json.dumps(dashboard)
            editor.goto(origin+"/?mode=admin")
            expect(editor.get_by_text("私有试点离线语音",exact=True).locator("..").get_by_text("已配置",exact=True)).to_be_visible()
            # Public input cannot choose the private edge identity: Caddy overwrites it.
            incoming=page.evaluate("""async path=>{
              const r=await fetch(path,{headers:{'X-SFB-Private-ASR-Edge':'attacker-value'}});
              return {data:await r.json(),leaked:r.headers.has('X-SFB-Private-ASR-Edge')};
            }""",media)
            assert incoming["data"]["local_speech"] and not incoming["leaked"]
            cookie=next(c for c in ctx.cookies() if c["name"]==cookie_name(sid))
            assert cookie["secure"] and cookie["httpOnly"]
            with httpx.Client(trust_env=False,timeout=10) as direct:
                fake=direct.get("http://127.0.0.1:18090"+media,headers={"Host":host,"X-Forwarded-Proto":"https","X-SFB-Private-ASR-Edge":"fake"},cookies={cookie["name"]:cookie["value"]})
                assert fake.status_code==200 and not fake.json()["local_speech"]
                assert fake.headers["Permissions-Policy"]=="camera=(self), microphone=()"
                raw=direct.get("http://127.0.0.1:18090"+media,headers={"Host":host,"X-SFB-Private-ASR-Edge":edge},cookies={cookie["name"]:cookie["value"]})
                assert not raw.json()["local_speech"]
            stranger=browser.new_context(**context_options).new_page();stranger.goto(origin+"/?mode=family")
            ok(stranger,"/api/family/login","POST",{"key":outsider_key})
            assert request(stranger,media)["status"]==404
            assert request(stranger,ticket_path,"POST",{"activity_id":activity})["status"]==403
            # TLS handshake with incorrect Origin must deny; no raw audio sent.
            conn=http.client.HTTPSConnection("127.0.0.1",18443,context=tls,timeout=5)
            conn.request("GET",media+"/local-speech",headers={"Host":host,"Connection":"Upgrade","Upgrade":"websocket",
                "Sec-WebSocket-Version":"13","Sec-WebSocket-Key":base64.b64encode(secrets.token_bytes(16)).decode(),
                "Origin":"https://other.invalid","Cookie":cookie["name"]+"="+cookie["value"]})
            assert conn.getresponse().status==403
            conn.close()
            transfer(page,sid)
            assert page.evaluate("isSecureContext")
            if os.getenv("SFB_PILOT_CONVERSATION")=="1":
                assert not webkit
                import re
                region=page.get_by_role("region",name="Momo 三轮原页交流")
                click(page,"和 Momo 聊聊这页")
                expect(region.get_by_text("第 1 / 3 轮",exact=False)).to_be_visible()
                expect(region.get_by_text("Listen to this line. Unit 1 Our new school.",exact=False)).to_be_visible()
                assert page.evaluate("voiceTest.streams.length===0 && voiceTest.sent.length===0")
                text=region.get_by_label("本轮文字（可修改）")
                record=region.get_by_role("button",name="说给 Momo 听",exact=True)
                confirm=region.get_by_role("button",name="确认本轮并继续",exact=True)
                endpoint_trial=os.getenv("SFB_PILOT_VOICE_ENDPOINT")=="1"
                def record_round(fallback=False):
                    expect(record).to_be_visible()
                    if fallback:
                        page.evaluate("voiceTest.contextClass=window.AudioContext;window.AudioContext=undefined;window.webkitAudioContext=undefined")
                    record.click()
                    expect(region.get_by_role("button",name="结束本轮录音",exact=True)).to_be_visible()
                    words=r"(?=.*book)(?=.*table)" if os.getenv("SFB_PILOT_VOICE_PAUSE")=="1" else r"book|table"
                    expect(text).to_have_value(re.compile(words,re.I),timeout=35000)
                    expect(confirm).to_be_enabled()
                    assert page.evaluate("voiceTest.streams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
                    elapsed=page.evaluate("voiceTest.recordingDurations.at(-1)")
                    print("CONVERSATION_CAPTURE_MS",elapsed,flush=True)
                    if endpoint_trial:
                        minimum=3200 if os.getenv("SFB_PILOT_VOICE_PAUSE")=="1" else 1600
                        assert (4700<=elapsed<=5700 if fallback else minimum<=elapsed<4800),elapsed
                        assert page.evaluate("voiceTest.meters.every(c=>c.state==='closed')")
                        if not fallback:
                            assert page.evaluate("voiceTest.meters.length>0")
                    if fallback:page.evaluate("()=>{window.AudioContext=voiceTest.contextClass}")
                record_round()
                expect(region.get_by_text("第 1 / 3 轮",exact=False)).to_be_visible()
                assert ok(page,path)==room and len(calls)==1
                assert page.evaluate("voiceTest.sent[0].conversation_revision==='1'")
                text.fill("A red ball.")
                confirm.click()
                expect(region.get_by_text("第 2 / 3 轮",exact=False)).to_be_visible()
                expect(text).to_have_value("")
                expect(region.get_by_text("A round thing used for play.",exact=False)).to_be_visible()
                assert ok(page,path)==room
                region.scroll_into_view_if_needed();page.screenshot(path=str(storage/"conversation-round-two-390.png"))
                # Waiting interrupts teacher speech, not a learner answer.
                region.get_by_role("button",name="等一下",exact=True).click()
                expect(region.get_by_text("交流已暂停",exact=False)).to_be_visible()
                assert page.evaluate("!voiceTest.playing")
                region.get_by_role("button",name="我准备好了",exact=True).click()
                record_round()
                assert len(calls)==2
                ok(page,consent,"PUT",{"consent":False})
                ok(page,consent,"PUT",{"consent":True})
                if confirm.is_enabled():confirm.click()
                expect(text).to_have_value("")
                expect(region.get_by_text("第 2 / 3 轮",exact=False)).to_be_visible()
                assert ok(page,path)==room
                record_round(fallback=endpoint_trial)
                assert len(calls)==3 and page.evaluate("voiceTest.sent.at(-1).conversation_revision==='3'")
                text.fill("ball");confirm.click()
                expect(region.get_by_text("第 3 / 3 轮",exact=False)).to_be_visible()
                expect(region.get_by_text("Let's use ball in a sentence.",exact=False)).to_be_visible()
                expect(text).to_have_value("")
                # Hidden/leave boundary clears an unsubmitted draft and pauses
                # without auto-recording or auto-advancing the actual course.
                text.fill("PRIVATE_SYNTHETIC_DRAFT")
                page.evaluate("window.dispatchEvent(new Event('pagehide'))")
                expect(region.get_by_text("交流已暂停",exact=False)).to_be_visible()
                region.get_by_role("button",name="我准备好了",exact=True).click()
                expect(text).to_have_value("")
                assert page.evaluate("voiceTest.sent.length===3")
                page.set_viewport_size({"width":320,"height":740})
                text.fill("A synthetic sentence not in the book.")
                confirm.click()
                expect(region.get_by_text("和 Momo 聊完啦",exact=True)).to_be_visible()
                expect(region.get_by_text("本次确认 3 轮，跳过 0 轮",exact=False)).to_be_visible()
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                assert ok(page,path)==room
                assert page.evaluate("!voiceTest.lines.some(s=>s.includes('synthetic sentence')||s.includes('PRIVATE_SYNTHETIC'))")
                assert page.evaluate("!JSON.stringify(sessionStorage).includes('PRIVATE_SYNTHETIC')&&!JSON.stringify(localStorage).includes('synthetic sentence')")
                region.scroll_into_view_if_needed()
                page.screenshot(path=str(storage/"conversation-complete-320.png"))
                region.get_by_role("button",name="回到原书课堂",exact=True).click()
                click(page,"和 Momo 聊聊这页")
                expect(region.get_by_text("第 1 / 3 轮",exact=False)).to_be_visible()
                # Closing the panel during active capture releases the mic
                # and invalidates the recorder generation before socket send.
                expect(record).to_be_visible();record.click()
                expect(region.get_by_role("button",name="结束本轮录音",exact=True)).to_be_visible()
                click(page,"结束这次交流")
                expect(region).to_have_count(0)
                page.wait_for_timeout(600)
                assert page.evaluate("voiceTest.streams.every(s=>s.getTracks().every(t=>t.readyState==='ended')) && voiceTest.sent.length===3")
                if endpoint_trial:assert page.evaluate("voiceTest.meters.every(c=>c.state==='closed')")
                click(page,"读完这一页，继续")
                expect(page.get_by_role("img",name="原书第 2 页",exact=True)).to_be_visible()
                click(page,"和 Momo 聊聊这页")
                expect(region.get_by_text("Listen to this line. A green chair.",exact=False)).to_be_visible()
                expect(text).to_have_value("")
                region.scroll_into_view_if_needed()
                page.screenshot(path=str(storage/"conversation-next-page-320.png"))
                # Typed coaching remains available without any current voice grant.
                click(page,"结束这次交流")
                ok(page,consent,"PUT",{"consent":False})
                click(page,"和 Momo 聊聊这页")
                expect(region.get_by_text("没有当前离线语音授权",exact=False)).to_be_visible()
                expect(record).to_have_count(0)
                text.fill("Chair")
                confirm.click()
                expect(region.get_by_text("第 2 / 3 轮",exact=False)).to_be_visible()
                expect(region.get_by_text("A seat for one person.",exact=False)).to_be_visible()
                expect(region.get_by_text("A round thing used for play.",exact=False)).to_have_count(0)
                assert page.evaluate("voiceTest.sent.length===3")
                with db.transaction() as conn:
                    evidence=conn.execute("SELECT input,result FROM classroom_events WHERE session_id=%s",(sid,)).fetchall()
                    assert len(evidence)==1 and evidence[0]["result"]=="reading_viewed" and "synthetic" not in str(evidence).lower()
                    assert conn.execute("SELECT count(*) AS n FROM private_speech_tickets WHERE session_id=%s AND activity_id='w-read-1' AND expires_at>now()",(sid,)).fetchone()["n"]<=1
                assert len(calls)==3
                print("PASS actual HTTPS/WSS three-turn source conversation, native ASR/confirmation, revoke-regrant invalidated draft, hidden/close cleanup, independent page progression and no learner text persisted; 390/320 px.",flush=True)
                browser.close()
                raise SystemExit(0)
            click(page,"请 Momo 帮忙")
            expect(page.get_by_text("私有试点服务器离线英文求助",exact=False)).to_be_visible()
            unsupported="当前浏览器不支持兼容的离线录音格式，可使用文字或求助按钮。"
            # Unsupported clients must not prompt, obtain a ticket or start the mic.
            # WebKit on this host is a real browser with no MediaRecorder; never
            # pretend that this means Safari on an iPhone lacks the feature.
            ticket_attempts=[]
            def record_ticket(route):
                ticket_attempts.append(route.request.url);route.continue_()
            page.route("**/private-speech-ticket",record_ticket)
            if webkit:
                assert not page.evaluate("""()=>typeof MediaRecorder!=='undefined'&&
                    ['audio/webm;codecs=opus','audio/ogg;codecs=opus','audio/mp4;codecs=mp4a.40.2'].some(x=>MediaRecorder.isTypeSupported(x))""")
            else:
                page.evaluate("MediaRecorder.isTypeSupported=()=>false")
            click(page,"向 Momo 语音求助")
            expect(page.get_by_text(unsupported,exact=True)).to_be_visible()
            assert not ticket_attempts and page.evaluate("voiceTest.streams.length===0 && voiceTest.sent.length===0 && voiceTest.consents.length===0")
            assert ok(page,path)==room and not calls
            page.unroute("**/private-speech-ticket",record_ticket)
            if webkit:
                # The quick controls still work when recording is not available.
                click(page,"等一下")
                expect(page.get_by_text("Momo 正在等你，不会自动开始下一题。",exact=True)).to_be_visible()
                assert ok(page,path)==room and not calls
                print("PASS actual Windows WebKit unsupported recorder, no prompt/ticket/mic/upload, typed quick controls and pinned source unchanged.",flush=True)
                browser.close()
                raise SystemExit(0)
            selected="audio/mp4;codecs=mp4a.40.2" if variant=="mp4" else "audio/webm;codecs=opus"
            assert page.evaluate("x=>voiceTest.formatSupported(x)",selected)
            # Only allow the intended actual native format; true MediaRecorder
            # constructor/start/data are unmodified (no generated codec payloads).
            page.evaluate("x=>MediaRecorder.isTypeSupported=y=>y===x&&voiceTest.formatSupported(y)",selected)
            pending=[]
            def hold_ticket(route):
                pending.append(route)
            page.route("**/private-speech-ticket",hold_ticket)
            click(page,"向 Momo 语音求助")
            expect(page.get_by_text("正在核对家长的私有试点授权…")).to_be_visible()
            click(page,"取消求助录音")
            expect(page.get_by_text("录音已取消，回到课堂后可重新开始。")).to_be_visible()
            for held in pending:
                try:held.abort()
                except Exception:pass  # Browser might already abort its fetch.
            page.unroute("**/private-speech-ticket",hold_ticket)
            assert page.evaluate("voiceTest.streams.length===0 && voiceTest.sent.length===0")
            if variant=="mp4":
                # Browser advertised a valid option but constructor failed:
                # no default MediaRecorder attempt, no leaked microphone or bytes.
                page.evaluate("""()=>{
                  voiceTest.realRecorder=MediaRecorder;
                  window.MediaRecorder=class extends voiceTest.realRecorder{
                    constructor(){throw new Error('Synthetic encoder unavailable')}
                  };
                }""")
                click(page,"向 Momo 语音求助")
                expect(page.get_by_text(unsupported,exact=True)).to_be_visible()
                assert page.evaluate("voiceTest.streams.length===1 && voiceTest.streams[0].getTracks().every(t=>t.readyState==='ended') && voiceTest.sent.length===0")
                # Adversarial capability mismatch: actually record MP4/Opus,
                # although the app asked for AAC. Do not relabel/send those bytes.
                assert page.evaluate("voiceTest.formatSupported('audio/mp4;codecs=opus')")
                page.evaluate("""()=>{
                  window.MediaRecorder=class extends voiceTest.realRecorder{
                    constructor(stream){super(stream,{mimeType:'audio/mp4;codecs=opus'})}
                  };
                }""")
                click(page,"向 Momo 语音求助")
                expect(page.get_by_role("button",name="结束求助录音")).to_be_visible()
                page.wait_for_timeout(1500)
                click(page,"结束求助录音")
                expect(page.get_by_text(unsupported,exact=True)).to_be_visible()
                assert page.evaluate("voiceTest.requested.at(-1)==='audio/mp4;codecs=opus' && voiceTest.streams.length===2 && voiceTest.streams.every(s=>s.getTracks().every(t=>t.readyState==='ended')) && voiceTest.sent.length===0")
                assert ok(page,path)==room and not calls
                page.evaluate("window.MediaRecorder=voiceTest.realRecorder;voiceTest.requested=[]")
            click(page,"向 Momo 语音求助")
            expect(page.get_by_role("button",name="结束求助录音")).to_be_visible()
            # Alternate real native fixture: a deliberately unmatched address
            # (or a recognizer that mishears the synthetic name) must not act.
            # The standard exact addressed-command lane remains unchanged.
            unmatched=os.getenv("SFB_PILOT_UNMATCHED_REQUEST")=="1"
            if unmatched:
                expect(page.get_by_text("没有自动执行课堂请求",exact=False)).to_be_visible(timeout=35000)
                expect(page.get_by_text("Momo 正在等你，不会自动开始下一题。",exact=True)).to_have_count(0)
                import re
                expect(page.get_by_label("课堂请求")).to_have_value(re.compile(r"wait",re.I))
                assert ok(page,path)==room and len(calls)==1
                page.get_by_label("课堂请求").fill("Please wait.")
                click(page,"让 Momo 回应（本地）")
            expect(page.get_by_text("Momo 正在等你，不会自动开始下一题。",exact=True)).to_be_visible(timeout=35000)
            assert len(calls)==1 and ok(page,path)==room
            assert page.evaluate("voiceTest.sent.length===1 && /^[A-Za-z0-9_-]{43}$/.test(voiceTest.sent[0].private_ticket)")
            assert page.evaluate("voiceTest.requested")==[selected]
            sent=page.evaluate("voiceTest.sent[0]")
            assert sent["mime"]==selected.split(";")[0]
            encoded=base64.b64decode(sent["payload"],validate=True)
            if variant=="mp4":
                assert encoded[4:8]==b"ftyp" and b"moof" in encoded
            else:
                assert encoded[:4]==b"\x1aE\xdf\xa3"
            print("ACTUAL browser-produced",selected,"bytes",len(encoded),flush=True)
            assert page.evaluate("voiceTest.consents.some(x=>x.includes('私有试点服务器')&&x.includes('HTTPS'))")
            assert page.evaluate("voiceTest.streams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
            assert ws_replay(page,media+"/local-speech")=="unverified" and len(calls)==1
            stale=ok(page,ticket_path,"POST",{"activity_id":activity})["ticket"]
            ok(page,consent,"PUT",{"consent":False})
            assert not ok(page,media)["local_speech"]
            ok(page,consent,"PUT",{"consent":True})
            assert ws_replay(page,media+"/local-speech",{"private_ticket":stale})=="unverified" and len(calls)==1
            stale=ok(page,ticket_path,"POST",{"activity_id":activity})["ticket"]
            ok(page,"/api/family/login","DELETE")
            assert request(page,ticket_path,"POST",{"activity_id":activity})["status"]==401
            assert ws_replay(page,media+"/local-speech",{"private_ticket":stale})=="unverified" and len(calls)==1
            click(page,"我准备好了")
            count=page.evaluate("voiceTest.streams.length")
            click(page,"向 Momo 语音求助")
            expect(page.get_by_text("私有试点录音未获当前家长授权，可返回家长端检查。")).to_be_visible()
            assert page.evaluate("voiceTest.streams.length")==count
            assert ok(page,path)==room
            print("PASS real DNS-alias TLS/WSS, actual native English "+("unmatched request then explicit typed wait" if unmatched else "addressed wait")+", separate guardian consent+one-use ticket; no provider, wrong edge/origin/family/revocation/logout denied; unchanged room.",flush=True)
            browser.close()
finally:
    if server:server.should_exit=True;thread.join(10)
    if proxy:proxy.terminate();proxy.wait(timeout=10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
