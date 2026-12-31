"""Real Caddy TLS + native Tesseract, guardian-owned synthetic scanned originals only."""
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import secrets
import ssl
import subprocess
import sys
import threading
import time
from uuid import uuid4

import httpx
import psycopg
from psycopg import sql
from playwright.sync_api import sync_playwright,expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_PILOT")!="1":
    raise SystemExit("Explicit disposable pilot required.")
repo=Path(__file__).resolve().parents[1]
work=Path(os.environ["SFB_PILOT_WORK"]).resolve(strict=True)
cert=work/"tls-cert.pem";keyfile=work/"tls-key.pem"
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="private_ocr_"+uuid4().hex
origin="https://sfb-ocr.test:18443";host="sfb-ocr.test:18443"
edge=secrets.token_urlsafe(32)
storage=work/schema;storage.mkdir()
for name in list(os.environ):
    if name.startswith("STUDY_"):del os.environ[name]
for setting,folder in (("KNOWLEDGE_STORAGE","objects"),("MATERIAL_STORAGE","materials"),
                       ("FAMILY_MEDIA_STORAGE","family-media"),("READING_STORAGE","open-readers"),("TTS_STORAGE","narration")):
    target=storage/folder;target.mkdir();os.environ["STUDY_"+setting]=str(target)
for name,var in (("EXECUTABLE","SFB_TEST_OCR_EXECUTABLE"),("MODEL","SFB_TEST_OCR_MODEL")):
    path=Path(os.environ[var]).resolve(strict=True)
    os.environ["STUDY_LOCAL_OCR_"+name]=str(path)
    os.environ["STUDY_LOCAL_OCR_"+name+"_SHA256"]=hashlib.sha256(path.read_bytes()).hexdigest()
os.environ.update(STUDY_PILOT_MODE="1",STUDY_REQUIRE_REVIEW="1",STUDY_SECURE_COOKIE="1",
    STUDY_PUBLIC_ORIGIN=origin,STUDY_EDITOR_KEY=secrets.token_urlsafe(32),STUDY_REVIEWER_KEY=secrets.token_urlsafe(32),
    STUDY_DATABASE_URL=dsn,STUDY_WEB_ROOT=str(repo/"frontend/dist"),STUDY_OPEN_LIBRARY_SEARCH="0",
    STUDY_PILOT_PRIVATE_READER_OCR="0",STUDY_PILOT_PRIVATE_LOCAL_ASR="0",SFB_PRIVATE_OCR_EDGE_KEY=edge,
    SFB_HTTP_PORT="18090",XDG_DATA_HOME=str(storage/"edge-data"),XDG_CONFIG_HOME=str(storage/"edge-config"))
sys.path.insert(0,str(repo/"backend"))
from main import create_app
from store import PostgreSQL
from test_scan_workbook import mixed_pdf
import media_runtime
import knowledge_web

media_runtime._request=lambda *a,**kw:(_ for _ in ()).throw(AssertionError("External media forbidden"))
knowledge_web._request=lambda *a,**kw:(_ for _ in ()).throw(AssertionError("External search forbidden"))
candidate=Path(os.environ["SFB_PILOT_PGDATA"]).resolve(strict=True)
with psycopg.connect(dsn) as conn:
    directory,port,name=conn.execute("SELECT current_setting('data_directory'),inet_server_port(),current_database()").fetchone()
    assert work in candidate.parents and candidate==Path(directory).resolve() and port==25592 and name=="sfb_native_test"
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
db=PostgreSQL(dsn,schema)
server=thread=proxy=None
tls=ssl.create_default_context(cafile=str(cert))
ROOT="/api/family/library/readers"

def check(command,**kw):return subprocess.run(command,check=True,timeout=120,**kw)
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

def request(page,path,method="GET",body=None,headers=None):
    return page.evaluate("""async ({path,method,body,headers})=>{
        const r=await fetch(path,{method,cache:'no-store',headers:{...headers,...(body===null?{}:{'Content-Type':'application/json'})},
            ...(body===null?{}:{body:JSON.stringify(body)})});
        return {status:r.status,data:await r.json(),cache:r.headers.get('cache-control'),leaked:r.headers.has('x-sfb-private-ocr-edge')};
    }""",dict(path=path,method=method,body=body,headers=headers or {}))
def ok(page,path,method="GET",body=None,status=200):
    r=request(page,path,method,body);assert r["status"]==status,(path,r["status"],r["data"])
    assert r["cache"]=="no-store" and not r["leaked"];return r["data"]
def upload(page,title,data):
    result=page.evaluate("""async ({title,raw})=>{
        const form=new FormData();form.append('title',title);form.append('rights','true');
        form.append('file',new Blob([Uint8Array.from(atob(raw),x=>x.charCodeAt(0))],{type:'application/pdf'}),'synthetic.pdf');
        const r=await fetch('/api/family/library/readers',{method:'POST',body:form});return {status:r.status,data:await r.json()};
    }""",dict(title=title,raw=base64.b64encode(data).decode()))
    assert result["status"]==201,result
    return result["data"]

def click(page,name):page.get_by_role("button",name=name,exact=True).click()
def attempts():
    with db.transaction() as conn:return conn.execute("SELECT count(*) AS n FROM family_reader_ocr_attempts").fetchone()["n"]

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
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=[
                "--no-sandbox","--no-proxy-server","--ignore-certificate-errors-spki-list="+pin,
                "--host-resolver-rules=MAP sfb-ocr.test 127.0.0.1, MAP * ~NOTFOUND","--disable-background-networking"])
            editor=browser.new_context().new_page();editor.goto(origin+"/?mode=studio")
            ok(editor,"/api/studio/login","POST",{"key":os.environ["STUDY_EDITOR_KEY"]})
            key=ok(editor,"/api/studio/families","POST")["key"]
            outsider_key=ok(editor,"/api/studio/families","POST")["key"]
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            external=[]
            def gate(route):
                if not route.request.url.startswith(origin+"/"):
                    external.append(route.request.url);route.abort()
                else:route.continue_()
            ctx.route("**/*",gate)
            ctx.add_init_script("""window.ocrPrompts=[];window.ocrAllow=false;window.confirm=text=>{
                if(text.includes('私有试点服务器离线识别')){ocrPrompts.push(text);return ocrAllow}return true;
            }""")
            page=ctx.new_page();page.set_default_timeout(25000)
            response=page.goto(origin+"/?mode=family")
            assert page.evaluate("isSecureContext") and response.header_value("permissions-policy")=="camera=(self), microphone=()"
            ok(page,"/api/family/login","POST",{"key":key})
            cookie=next(c for c in ctx.cookies() if c["name"]=="sfb_guardian")
            assert cookie["secure"] and cookie["httpOnly"]
            pupil=upload(page,"Synthetic mixed pupil",mixed_pdf(["Unit 1 Our new school"],["The book is on the table."]))
            workbook=upload(page,"Synthetic mixed workbook",mixed_pdf(["Unit 1 Our new school"],["2 Draw a chair."]))
            cap=ROOT+"/ocr-capability";pupil_ocr=ROOT+"/"+pupil["id"]+"/ocr/2"
            assert not ok(page,cap)["available"]
            assert request(page,pupil_ocr,"POST",{"confirm":True,"target":"private_server"})["status"]==503
            os.environ["STUDY_PILOT_PRIVATE_READER_OCR"]="1"
            assert ok(page,cap)["target"]=="private_server"
            overwritten=request(page,cap,headers={"X-SFB-Private-OCR-Edge":"attacker-value"})
            assert overwritten["data"]["target"]=="private_server" and not overwritten["leaked"]
            with httpx.Client(trust_env=False,timeout=10,cookies={"sfb_guardian":cookie["value"]}) as direct:
                headers={"Host":host,"Origin":origin}
                fake=direct.get("http://127.0.0.1:18090"+cap,headers={**headers,"X-Forwarded-Proto":"https","X-SFB-Private-OCR-Edge":"fake"})
                assert fake.status_code==200 and not fake.json()["available"]
                raw=direct.get("http://127.0.0.1:18090"+cap,headers={**headers,"X-SFB-Private-OCR-Edge":edge})
                assert raw.status_code==200 and not raw.json()["available"]
                assert direct.post("http://127.0.0.1:18090"+pupil_ocr,headers={**headers,"X-SFB-Private-OCR-Edge":edge},json={"confirm":True,"target":"private_server"}).status_code==503
            other=browser.new_context().new_page();other.goto(origin+"/?mode=family")
            ok(other,"/api/family/login","POST",{"key":outsider_key})
            assert request(other,pupil_ocr,"POST",{"confirm":True,"target":"private_server"})["status"]==404
            assert request(page,pupil_ocr,"POST",{"confirm":True})["status"]==403
            assert request(page,pupil_ocr,"POST",{"confirm":False,"target":"private_server"})["status"]==403
            assert attempts()==0
            page.reload();page.get_by_label("课程来源").select_option("reader")
            section=page.get_by_role("region",name="私有原书完整单元")
            section.get_by_label("选择已上传原书").select_option(pupil["id"])
            section.get_by_text("核对原页与提取文字",exact=True).click()
            section.get_by_label("预览页码").fill("2")
            ocr=section.get_by_role("button",name="私有试点服务器识别英文",exact=True)
            expect(ocr).to_be_enabled()
            ocr.click()
            assert attempts()==0 and page.evaluate("ocrPrompts.length===1 && ocrPrompts[0].includes('第 2 页')")
            page.evaluate("ocrAllow=true")
            with page.expect_response(lambda r:r.url.endswith(pupil_ocr)) as parsed:ocr.click()
            assert parsed.value.status==200 and parsed.value.json()["target"]=="private_server"
            expect(section.get_by_label("扫描页校对文字")).to_have_value("The book is on the table.")
            assert ok(page,ROOT+"/"+pupil["id"]+"/text/2")["origin"]=="scan_unreviewed"
            expect(section.get_by_role("button",name="保存校对文字",exact=True)).to_be_disabled()
            section.get_by_label("我已逐字对照原页并确认此文字。").check()
            click(page,"保存校对文字")
            expect(section.get_by_text("此页已保存家长校对的文字。修改仅用于此后新建的课程。")).to_be_visible()
            def role(r,isbn):return {"reader_id":r["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                "first_page":1,"last_page":2,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
            pair=ok(page,"/api/family/library/unit-sources","POST",{"unit_number":1,"unit_title":"Our new school",
                "pupil_book":role(pupil,"9781009810029"),"activity_book":role(workbook,"9781009810081")},201)
            page.reload();page.evaluate("ocrAllow=true")
            page.get_by_label("课程来源").select_option("reader")
            page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
            click(page,"核验固定版本")
            form=page.get_by_role("form",name="原书与原练习册课堂")
            expect(form).to_be_visible();form.get_by_role("button",name="展开全部（高级）").click()
            for label,value in (("本次原页学习目标","Classroom objects"),("理解题 PDF 页码","2"),("理解题英语问题","Where is the book?"),
                ("理解题正确选项","On the table"),("理解题其他选项","Under the chair"),("理解题原页证据","book is on the table"),
                ("练习册 PDF 页码","2"),("Momo 的一条英语提示（家长核对）","Think of the four legs.")):
                form.get_by_label(label,exact=True).fill(value)
            form.get_by_text("查看原练习册活动页",exact=True).click()
            workbook_ocr=form.get_by_role("button",name="私有试点服务器识别练习册英文")
            expect(workbook_ocr).to_be_enabled()
            with page.expect_response(lambda r:r.url.endswith("/ocr/2")) as parsed:workbook_ocr.click()
            assert parsed.value.status==200 and parsed.value.json()["target"]=="private_server"
            import re
            draft=form.get_by_label("扫描练习册校对文字")
            expect(draft).to_have_value(re.compile(r"^2 Draw a .+\s*$",re.I))
            expect(form.get_by_role("button",name="保存练习册校对文字")).to_be_disabled()
            draft.fill("2 Draw a chair.")
            form.get_by_label("我已对照练习册原页校对文字。").check()
            form.get_by_role("button",name="保存练习册校对文字").click()
            expect(form.get_by_text("校对文字已保存。请选择原题短语，并在原图标记题目区域。")).to_be_visible()
            form.get_by_label("原题编号与短语（从该页复制）").fill("2 Draw a chair.")
            image=form.get_by_role("img",name="原练习册活动页")
            expect(image).to_have_js_property("complete",True);box=image.bounding_box();assert box
            image.click(position={"x":box["width"]*.04,"y":box["height"]*.08})
            image.click(position={"x":box["width"]*.85,"y":box["height"]*.25})
            expect(form.get_by_label("已框选原题区域")).to_be_visible()
            assert attempts()==2
            form.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            form.get_by_role("button",name="准备原书与练习册课堂").click()
            expect(page.get_by_role("button",name="确认课程",exact=True)).to_be_visible(timeout=30000)
            click(page,"确认课程")
            learner=ok(page,"/api/family/learners","POST",{"label":"Synthetic OCR learner","consent":True},201)["id"]
            page.reload();click(page,"开始上课")
            for _ in range(2):click(page,"读完这一页，继续")
            click(page,"选择On the table")
            expect(page.get_by_role("img",name="原练习册第 2 页")).to_be_visible()
            expect(page.get_by_label("家长核对的原题范围")).to_be_visible()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            path="/api/classrooms/"+sid
            assert ok(page,path+"/media")["local_speech"] is False
            page.set_viewport_size({"width":320,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            click(page,"我尝试了（未评分）")
            room=ok(page,path)
            assert [e["result"] for e in room["evidence"]]==["reading_viewed","reading_viewed","comprehension_correct","workbook_attempted"]
            child=browser.new_context()
            room_cookie=next(c for c in ctx.cookies() if c["name"].startswith("sfb_classroom_"))
            child.add_cookies([room_cookie]);child_page=child.new_page();child_page.goto(origin+"/")
            assert request(child_page,cap)["status"]==401
            os.environ["STUDY_PILOT_PRIVATE_READER_OCR"]="0"
            assert not ok(page,cap)["available"]
            assert request(page,pupil_ocr,"POST",{"confirm":True,"target":"private_server"})["status"]==503
            assert attempts()==2 and not external
            browser.close()
            print("PASS private Caddy HTTPS, native OCR pupil and workbook, explicit destination/cancel, exact guardian isolation and edge, no child ASR, reviewed paired publication and 390/320 classroom, two attempts.",flush=True)
finally:
    if server:server.should_exit=True;thread.join(10)
    if proxy:
        proxy.terminate()
        try:proxy.wait(timeout=10)
        except subprocess.TimeoutExpired:proxy.kill();proxy.wait()
    with psycopg.connect(dsn) as conn:conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
