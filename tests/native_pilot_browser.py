"""Exercise the actual native launcher's fresh deployment/restart/backup.
No shared database, external services, publisher material or real child.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import signal
import socket
import ssl
import subprocess
import sys
import time
from uuid import uuid4

import httpx
from playwright.sync_api import expect,sync_playwright

if os.getenv("SFB_DISPOSABLE_NATIVE_LAUNCHER")!="1":
    raise SystemExit("Explicit disposable native launcher test required.")
repo=Path(__file__).resolve().parents[1]
work=Path(os.environ["SFB_NATIVE_WORK"]).resolve(strict=True)
assert work in repo.parents
revision=subprocess.check_output(["git","rev-parse","HEAD"],cwd=repo,text=True).strip()
sys.path.insert(0,str(repo/"backend"))
from test_workbook_companion import fixture
from test_transcript_windows import original_windows
from test_reader_ocr import scan_pdf_bytes

launcher=[sys.executable,str(repo/"scripts/native_pilot.py")]
origin="https://127.0.0.1:18443"
ports=[25593,18093,18443]
root=work/"native-deployment"
cert,key=work/"native-cert.pem",work/"native-key.pem"
assert not root.exists()
subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-keyout",str(key),"-out",str(cert),
    "-days","1","-subj","/CN=127.0.0.1","-addext","subjectAltName=IP:127.0.0.1"],
    check=True,capture_output=True,timeout=30)
key.chmod(0o600)
context=ssl.create_default_context(cafile=str(cert))
pub=subprocess.run(["openssl","x509","-in",str(cert),"-pubkey","-noout"],check=True,capture_output=True).stdout
der=subprocess.run(["openssl","pkey","-pubin","-outform","DER"],input=pub,check=True,capture_output=True).stdout
pin=base64.b64encode(hashlib.sha256(der).digest()).decode()

# Hostile inherited config must not redirect the launcher or enable an API.
env={**os.environ,"PGHOSTADDR":"203.0.113.9","PGHOST":"203.0.113.9","PGPORT":"1","PGOPTIONS":"-c search_path=bogus",
    "STUDY_DATABASE_URL":"postgresql://invalid:invalid@203.0.113.9:1/invalid",
    "STUDY_DRAFT_MODEL_KEY":"synthetic-inherited-test-only","STUDY_DRAFT_MODEL_URL":"http://127.0.0.1:1",
    "STUDY_PILOT_PRIVATE_SOURCE_ASR":"1","STUDY_PILOT_PRIVATE_LOCAL_ASR":"1","STUDY_PILOT_PRIVATE_READER_OCR":"1",
    "STUDY_OPEN_LIBRARY_SEARCH":"1","STUDY_LOCAL_TOKEN_PLAN_PROTOTYPE":"1"}
def launch(command,path=root,*args,check=True):
    result=subprocess.run([*launcher,command,"--root",str(path),*args],env=env,text=True,capture_output=True,timeout=600)
    if check:assert result.returncode==0,(command,result.returncode,result.stderr[-2000:])
    return result

def port_closed(p):
    with socket.socket() as sock:
        sock.settimeout(.2);return sock.connect_ex(("127.0.0.1",p))!=0

def init(path=root,extra=()):
    args=["--revision",revision,"--origin",origin,"--pg-port",str(ports[0]),"--http-port",str(ports[1]),
          "--pg-bin",os.environ["SFB_NATIVE_PG_BIN"],"--caddy",os.environ["SFB_PILOT_CADDY"],
          "--cert",str(cert),"--key",str(key),"--ca",str(cert),"--confirm-new-independent-pilot"]
    for lib in os.environ.get("SFB_NATIVE_PG_LIBRARIES","").split(os.pathsep):
        if lib:args.extend(["--pg-library-path",lib])
    return launch("init",path,*args,*extra)

def start(path=root):
    proc=subprocess.Popen([*launcher,"serve","--root",str(path)],env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    deadline=time.monotonic()+90
    try:
        with httpx.Client(verify=context,trust_env=False) as client:
            while time.monotonic()<deadline:
                if proc.poll() is not None:
                    raise AssertionError("Native launcher exited: "+proc.stdout.read()[-1200:])
                try:
                    r=client.get(origin+"/api/health",timeout=.8)
                    if r.status_code==200 and r.headers["cache-control"]=="no-store":
                        assert launch("status",path).returncode==0
                        return proc
                except httpx.RequestError:pass
                time.sleep(.3)
        raise AssertionError("Native HTTPS not ready.")
    except BaseException:
        stop(proc);raise

def stop(proc):
    if proc and proc.poll() is None:
        proc.send_signal(signal.SIGTERM)
        try:proc.wait(timeout=45)
        except subprocess.TimeoutExpired:
            proc.kill();proc.wait();raise
    assert all(port_closed(p) for p in ports),"Owned services did not stop."
    if proc:assert proc.returncode==0,proc.stdout.read()[-1200:]

def client():
    return httpx.Client(base_url=origin,verify=context,trust_env=False,headers={"Origin":origin},timeout=30)

def ok(response,status=200):
    assert response.status_code==status,(response.status_code,response.text[:200])
    return response.json()

def provision(path=root):
    teacher=json.loads(launch("staff",path,"issue","editor","Synthetic native teacher").stdout)["credential"]
    reviewer=json.loads(launch("staff",path,"issue","reviewer","Synthetic native reviewer").stdout)["credential"]
    with client() as t,client() as r:
        assert t.post("/api/studio/login",json={"key":reviewer}).status_code==401
        ok(t.post("/api/studio/login",json={"key":teacher}))
        assert r.post("/api/reviewer/login",json={"key":teacher}).status_code==401
        ok(r.post("/api/reviewer/login",json={"key":reviewer}))
        assert r.get("/api/studio/templates").status_code==401
        return [ok(t.post("/api/studio/families"))["key"] for _ in range(2)]

def login(page,secret):
    page.goto(origin+"/?mode=family")
    page.get_by_label("家长凭证").fill(secret)
    page.get_by_role("button",name="家长登录",exact=True).click()
    expect(page.get_by_role("region",name="家庭教材架")).to_be_visible(timeout=20000)

assert all(port_closed(p) for p in ports)
init()
assert all(port_closed(p) for p in ports)
assert launch("check").returncode==0
# An existing application listener is never overwritten or stopped.
with socket.socket() as listener:
    listener.bind(("127.0.0.1",ports[1]));listener.listen(1)
    assert launch("serve",check=False).returncode!=0
    assert listener.getsockname()[1]==ports[1] and not port_closed(ports[1])
# Collision and repeated initialization refused without touching saved data.
before=hashlib.sha256((root/"pilot.json").read_bytes()).hexdigest()
assert launch("init",root,"--revision",revision,"--origin",origin,"--pg-port",str(ports[0]),"--http-port",str(ports[1]),
          "--pg-bin",os.environ["SFB_NATIVE_PG_BIN"],"--caddy",os.environ["SFB_PILOT_CADDY"],
          "--cert",str(cert),"--key",str(key),"--ca",str(cert),"--confirm-new-independent-pilot",check=False).returncode!=0
assert hashlib.sha256((root/"pilot.json").read_bytes()).hexdigest()==before
for p in (root,root/"pilot.json",root/"tls/key.pem"):
    assert p.stat().st_mode&0o077==0
proc=None
try:
    proc=start()
    family,foreign=provision()
    with client() as a,client() as b:
        ok(a.post("/api/family/login",json={"key":family}));ok(b.post("/api/family/login",json={"key":foreign}))
        assert not a.get("/api/family/library/private-unit-voice-capability").json()["available"]
        assert not a.get("/api/family/library/readers/ocr-capability").json()["available"]
        assert a.get("/api/health").headers["permissions-policy"]=="camera=(self), microphone=()"
        pair,brief,pupil,workbook,*_=fixture(a)
        assert b.get("/api/family/library/readers/"+pupil["id"]+"/page/1").status_code==404
        ok(a.post("/api/family/paired-reader-authoring-jobs",json=brief),202)
        job="/api/family/authoring-jobs/"+brief["request_id"]
        for _ in range(100):
            result=ok(a.get(job))
            if result.get("status")=="succeeded":break
            assert result.get("status") not in {"failed","cancelled"},result.get("status")
            time.sleep(.3)
        else:raise AssertionError("Actual worker did not finish paired preparation.")
        course=ok(a.post(job+"/approve"))["course_id"]
        learner=ok(a.post("/api/family/learners",json={"label":"Synthetic pilot learner","consent":True}),201)["id"]
    # Real mobile-width Chromium uses the sealed production frontend and exact
    # TLS certificate; no external browser request is allowed.
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=[
            "--no-sandbox","--ignore-certificate-errors-spki-list="+pin,"--disable-background-networking","--no-proxy-server"])
        ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
        ctx.add_init_script("""(()=>{window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
            Object.defineProperty(window,'speechSynthesis',{value:{getVoices:()=>[{localService:true,lang:'en-US'}],
            cancel(){},speak(line){line.onstart?.();setTimeout(()=>line.onend?.(),10);}}});})()""")
        page=ctx.new_page();page.set_default_timeout(30000)
        login(page,family)
        page.get_by_label("课程来源").select_option("reader")
        page.get_by_role("button",name="开始上课",exact=True).click()
        read=page.get_by_role("button",name="读完这一页，继续")
        expect(read).to_be_enabled()
        assert page.evaluate("isSecureContext")
        sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
        api=origin+"/api/classrooms/"+sid
        def room_state():
            result=page.evaluate("""async path=>{const r=await fetch(path,{cache:'no-store'});
                return {status:r.status,data:await r.json()};}""",api)
            assert result["status"]==200,result["status"]
            return result["data"]
        first=room_state()
        assert first["course"]["course_id"]==course
        read.click();expect(page.get_by_role("img",name="原书第 2 页")).to_be_visible()
        second=room_state()
        assert second["phase"]!=first["phase"] and len(second["evidence"])==1
        assert any(c["secure"] and c["httpOnly"] and c["name"].startswith("sfb_classroom_") for c in ctx.cookies())
        # Backup cannot race a running service; no process/DB killed.
        assert launch("backup",root,"--name","unsafe-running",check=False).returncode!=0
        assert launch("status").returncode==0
        stop(proc);proc=None
        assert launch("backup",root,"--name","midlesson").returncode==0
        manifest=json.loads((root/"backups/midlesson/manifest.json").read_text())
        assert manifest["revision"]==revision and len(manifest["files"])>=2
        # A changed sealed frontend must never start services.
        index=root/"release/web/index.html";original=index.read_bytes()
        index.write_bytes(original+b"\n<!-- tampered synthetic test -->")
        assert launch("check",check=False).returncode!=0
        assert launch("serve",check=False).returncode!=0 and all(port_closed(p) for p in ports)
        index.write_bytes(original)
        proc=start()
        page.reload()
        expect(page.get_by_role("img",name="原书第 2 页")).to_be_visible()
        assert room_state()==second
        expect(read).to_be_enabled();read.click()
        page.get_by_role("button",name="选择On the table",exact=True).click()
        expect(page.get_by_role("img",name="原练习册第 2 页")).to_be_visible()
        page.get_by_role("button",name="我尝试了（未评分）",exact=True).click()
        expect(page.get_by_text("已尝试 1 / 1 道原题",exact=False)).to_be_visible()
        room=room_state()
        assert room["phase"]=="done"
        assert [event["result"] for event in room["evidence"]]==[
            "reading_viewed","reading_viewed","comprehension_correct","workbook_attempted"]
        assert not any(e.get("result")=="exercise_correct" for e in room["evidence"])
        # Independent guardian session reads the real evidence and durable
        # 1/7-day review records, never another family's classroom.
        progress_path="/api/family/learners/"+learner+"/progress"
        result=page.evaluate("""async p=>{const r=await fetch(p,{cache:'no-store'});return {status:r.status,data:await r.json()};}""",progress_path)
        assert result["status"]==200
        progress=result["data"]
        assert len(progress["reviews"])==2 and any(e["result"]=="comprehension_correct" for e in progress["evidence"])
        with client() as returning:
            ok(returning.post("/api/family/login",json={"key":family}))
            recovered=ok(returning.get(progress_path))
            assert recovered["reviews"]==progress["reviews"] and recovered["evidence"]==progress["evidence"]
        with client() as b:
            ok(b.post("/api/family/login",json={"key":foreign}))
            assert b.get(progress_path).status_code==404
            assert b.get("/api/classrooms/"+sid).status_code in {401,404}
        browser.close()
finally:
    if proc:stop(proc)
assert launch("backup",root,"--name","completed").returncode==0

# Separate optional pilot starts explicit pinned offline source services only.
# Its purpose is to test the deployment wiring, not expand authoring behavior.
if os.getenv("SFB_NATIVE_OPTIONAL")=="1":
    alt=work/"native-offline"
    model=Path(os.environ["STUDY_LOCAL_ASR_MODEL"]).resolve(strict=True);model.parent.chmod(0o700)
    def pinned(executable,model):
        e=Path(executable).resolve(strict=True);m=Path(model).resolve(strict=True)
        return {"executable":str(e),"executable_sha256":hashlib.sha256(e.read_bytes()).hexdigest(),
                "model":str(m),"model_sha256":hashlib.sha256(m.read_bytes()).hexdigest()}
    cfg=work/"optional-native.json"
    cfg.write_text(json.dumps({"ocr":pinned(os.environ["SFB_TEST_OCR_EXECUTABLE"],os.environ["SFB_TEST_OCR_MODEL"]),
        "source_asr":True,"child_asr":False,"asr":pinned(os.environ["STUDY_LOCAL_ASR_EXECUTABLE"],model)}))
    cfg.chmod(0o600)
    init(alt,("--offline-config",str(cfg)))
    proc=None
    try:
        proc=start(alt);family,_=provision(alt)
        with client() as a:
            ok(a.post("/api/family/login",json={"key":family}))
            assert ok(a.get("/api/family/library/private-unit-voice-capability"))["available"]
            assert ok(a.get("/api/family/library/readers/ocr-capability"))["available"]
            assert a.get("/api/health").headers["permissions-policy"]=="camera=(self), microphone=()"
            scan=ok(a.post("/api/family/library/readers",data={"title":"Synthetic scan","rights":"true"},
                    files={"file":("scan.pdf",scan_pdf_bytes(["The book is on the table."]),"application/pdf")}),201)
            ocr=ok(a.post("/api/family/library/readers/"+scan["id"]+"/ocr/1",json={"confirm":True,"target":"private_server"}))
            assert ocr["text"]=="The book is on the table."
            wav=original_windows(work)
            media=ok(a.post("/api/family/library/media",files={"file":("original.wav",wav.read_bytes(),"audio/wav")}),201)
            route="/api/family/library/media/"+media["id"]
            data=ok(a.post(route+"/private-unit-voice-transcribe",json={"confirm":True,"target":"private_server",
                "track":0,"start_ms":0,"end_ms":5000}))
            assert data["receipt"] and "ball" in " ".join(c["text"].lower() for c in data["cues"])
            reviewed=ok(a.post(route+"/private-unit-voice-review",json={"confirm_reviewed":True,"target":"private_server",
                        "receipt":data["receipt"],"indexes":[data["cues"][0]["index"]]}),201)
            assert a.get(route+"/unit-voice/"+reviewed["id"]+"/audio?digest="+reviewed["digest"]).content.startswith(b"RIFF")
    finally:
        if proc:stop(proc)
print("PASS new sealed native launch, named staff, synthetic paired private lesson, physical process restart and backup, disabled inherited providers, tamper/lock refusal, optional actual OCR and ASR if selected.")
