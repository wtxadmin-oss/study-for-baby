"""Real isolated Caddy TLS + Chromium + PG named-staff role/attribution acceptance."""
import base64
import hashlib
import os
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import sys
import threading
import time
from urllib.request import urlopen
from uuid import uuid4

import psycopg
from psycopg import sql
from playwright.sync_api import expect,sync_playwright
import uvicorn

if os.getenv("SFB_DISPOSABLE_PILOT")!="1":
    raise SystemExit("Explicit disposable pilot required.")
repo=Path(__file__).resolve().parents[1]
work=Path(os.environ["SFB_PILOT_WORK"]).resolve(strict=True)
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
candidate=Path(os.environ["SFB_PILOT_PGDATA"]).resolve(strict=True)
schema="named_staff_"+uuid4().hex
with psycopg.connect(dsn) as conn:
    directory,port,name=conn.execute("SELECT current_setting('data_directory'),inet_server_port(),current_database()").fetchone()
    assert work in candidate.parents and candidate==Path(directory).resolve() and port==25592 and name=="sfb_native_test"
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
origin="https://127.0.0.1:18443"
storage=work/schema;storage.mkdir()
for key in list(os.environ):
    if key.startswith("STUDY_"):del os.environ[key]
for setting,folder in (("KNOWLEDGE_STORAGE","objects"),("MATERIAL_STORAGE","materials"),
    ("FAMILY_MEDIA_STORAGE","family-media"),("READING_STORAGE","open-readers"),("TTS_STORAGE","narration")):
    path=storage/folder;path.mkdir();os.environ["STUDY_"+setting]=str(path)
os.environ.update(STUDY_PILOT_MODE="1",STUDY_REQUIRE_REVIEW="1",STUDY_PILOT_NAMED_STAFF="1",
    STUDY_SECURE_COOKIE="1",STUDY_PUBLIC_ORIGIN=origin,STUDY_EDITOR_KEY=secrets.token_urlsafe(32),
    STUDY_REVIEWER_KEY=secrets.token_urlsafe(32),STUDY_DATABASE_URL=dsn,STUDY_WEB_ROOT=str(repo/"frontend/dist"),
    STUDY_OPEN_LIBRARY_SEARCH="0",SFB_HTTP_PORT="18090",
    XDG_DATA_HOME=str(storage/"edge-data"),XDG_CONFIG_HOME=str(storage/"edge-config"),
    APPDATA=str(storage/"edge-appdata"),LOCALAPPDATA=str(storage/"edge-localappdata"))
sys.path.insert(0,str(repo/"backend"))
from main import create_app
from store import PostgreSQL
import staff_identity as staff

db=PostgreSQL(dsn,schema)
server=thread=proxy=None
cert=work/"tls-cert.pem";keyfile=work/"tls-key.pem"
tls=ssl.create_default_context(cafile=str(cert))
def checked(command,**kw):
    return subprocess.run(command,check=True,timeout=120,**kw)
def ready():
    for _ in range(150):
        try:
            with urlopen(origin+"/api/health",context=tls,timeout=1) as r:
                assert r.status==200 and r.headers["Cache-Control"]=="no-store";return
        except OSError:time.sleep(.1)
    raise RuntimeError("Verified TLS health failed.")
def start():
    server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18090,
        access_log=False,log_level="warning"))
    thread=threading.Thread(target=server.run,daemon=True);thread.start()
    return server,thread
def stop():
    server.should_exit=True;thread.join(10);assert not thread.is_alive()
def click(page,name):
    page.get_by_role("button",name=name,exact=True).click()
def request(page,path,method="GET",body=None,headers=None):
    return page.evaluate("""async ({path,method,body,headers})=>{
      const r=await fetch(path,{method,cache:'no-store',headers:{...headers,...(body===null?{}:{'Content-Type':'application/json'})},
        ...(body===null?{}:{body:JSON.stringify(body)})});
      return {status:r.status,data:await r.json()};
    }""",dict(path=path,method=method,body=body,headers=headers or {}))
def ok(page,path,method="GET",body=None,status=200):
    r=request(page,path,method,body);assert r["status"]==status,(path,r["status"]);return r["data"]
def cookies(ctx,name,path):
    item=next(c for c in ctx.cookies() if c["name"]==name)
    assert item["path"]==path and item["secure"] and item["httpOnly"] and item["sameSite"]=="Strict"
def red(region):
    region.get_by_role("button",name=re.compile("选择.*红色")).first.click()
def editor_login(page,key):
    page.goto(origin+"/?mode=studio");page.get_by_label("教研员凭证").fill(key)
    click(page,"进入教研工作台");expect(page.get_by_role("navigation",name="教研导航")).to_be_visible()
def reviewer_login(page,key,alias):
    page.goto(origin+"/?mode=review");page.get_by_label("审核员凭证").fill(key)
    click(page,"读取审核任务");expect(page.get_by_text("当前审核员："+alias,exact=True)).to_be_visible()
try:
    db.migrate()
    editor=staff.issue(db,"editor","Synthetic teacher A")
    peer=staff.issue(db,"editor","Synthetic teacher B")
    first=staff.issue(db,"reviewer","Synthetic reviewer A")
    second=staff.issue(db,"reviewer","Synthetic reviewer B")
    openssl=os.environ["SFB_PILOT_OPENSSL"]
    pub=checked([openssl,"x509","-in",str(cert),"-pubkey","-noout"],capture_output=True).stdout
    der=checked([openssl,"pkey","-pubin","-outform","DER"],input=pub,capture_output=True).stdout
    pin=base64.b64encode(hashlib.sha256(der).digest()).decode()
    cfg=storage/"Caddyfile"
    cfg.write_text("{\n admin off\n auto_https off\n}\n"+origin+" {\n bind 127.0.0.1\n tls \""+
        cert.as_posix()+"\" \""+keyfile.as_posix()+"\"\n import \""+(repo/"deploy/Caddyfile.pilot-routes").as_posix()+"\"\n}\n",encoding="utf8")
    caddy=os.environ["SFB_PILOT_CADDY"]
    checked([caddy,"validate","--config",str(cfg),"--adapter","caddyfile"],capture_output=True)
    with (storage/"edge.log").open("w",encoding="utf8") as log:
        proxy=subprocess.Popen([caddy,"run","--config",str(cfg),"--adapter","caddyfile"],stdout=log,stderr=log)
        server,thread=start();ready()
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=[
                "--no-sandbox","--no-proxy-server","--ignore-certificate-errors-spki-list="+pin,"--disable-background-networking"])
            external=[]
            def page(width=390):
                ctx=browser.new_context(viewport={"width":width,"height":844},is_mobile=width==390,has_touch=width==390)
                def gate(route):
                    if not route.request.url.startswith(origin+"/"):
                        external.append(route.request.url);route.abort()
                    else:route.continue_()
                ctx.route("**/*",gate)
                p=ctx.new_page();p.set_default_timeout(30000);p.on("dialog",lambda d:d.accept())
                return ctx,p
            tctx,t=page(1280);ectx,e=page(1280);rctx,r=page();sctx,s=page();fctx,f=page()
            t.goto(origin+"/?mode=studio");assert t.evaluate("isSecureContext")
            assert request(t,"/api/studio/login","POST",{"key":os.environ["STUDY_EDITOR_KEY"]})["status"]==401
            assert request(t,"/api/studio/login","POST",{"key":first["credential"]})["status"]==401
            editor_login(t,editor["credential"]);cookies(tctx,staff.EDITOR_COOKIE,"/api/studio")
            editor_login(e,peer["credential"])
            expect(t.get_by_text("Synthetic teacher A · 教研员",exact=False)).to_be_visible()
            assert request(t,"/api/reviewer/reviews",headers={"X-Reviewer-Key":os.environ["STUDY_REVIEWER_KEY"]})["status"]==401
            t.get_by_label("课程模板").select_option("my-colors")
            click(t,"复制为新课程");slug="qa-named-staff-browser"
            t.get_by_label("新课程标识").fill(slug)
            t.get_by_label("课程标题").fill("Synthetic named staff lesson")
            click(t,"启用多步骤模式");click(t,"添加跟读");click(t,"添加选图");click(t,"添加听音选图")
            with t.expect_response(lambda resp:resp.url.endswith("/api/studio/preview") and resp.request.method=="POST") as preview:
                click(t,"生成预览")
            assert preview.value.ok
            token=preview.value.json()["preview_token"]
            assert request(e,"/api/studio/rehearse","POST",{"preview_token":token,"history":[]})["status"]==409
            assert request(t,"/api/studio/publish","POST",{"preview_token":token})["status"]==409
            rehearsal=t.get_by_role("region",name="待发布演练")
            red(rehearsal);click(rehearsal,"模拟跟读（不判分）");red(rehearsal)
            click(rehearsal,"模拟播放完成");click(rehearsal,"选择第 1 张图")
            with t.expect_response(lambda resp:resp.url.endswith("/api/studio/reviews") and resp.request.method=="POST") as submission:
                click(rehearsal,"提交人工审核")
            assert submission.value.status==201;rid=submission.value.json()["id"]
            path="/api/reviewer/reviews/"+rid
            assert request(t,path+"/decision","POST",{"status":"approved","note":"wrong role"})["status"]==401
            r.goto(origin+"/?mode=review")
            assert request(r,"/api/reviewer/login","POST",{"key":editor["credential"]})["status"]==401
            assert request(r,"/api/reviewer/login","POST",{"key":os.environ["STUDY_REVIEWER_KEY"]})["status"]==401
            reviewer_login(r,first["credential"],first["alias"]);cookies(rctx,staff.REVIEWER_COOKIE,"/api/reviewer")
            assert request(r,"/api/studio/templates")["status"]==401
            assert request(r,"/api/studio/families","POST")["status"]==401
            card=r.get_by_role("article").filter(has_text="Synthetic named staff lesson")
            expect(card.get_by_text("送审人：Synthetic teacher A",exact=False)).to_be_visible()
            card.get_by_label("审核说明").fill("Synthetic independent approval");click(card,"批准")
            expect(card.get_by_text("审核人：Synthetic reviewer A",exact=False)).to_be_visible()
            click(card,"发布测试版");expect(card.get_by_text("发布人：Synthetic reviewer A",exact=True)).to_be_visible()
            assert not any(x["course_id"]==slug for x in ok(t,"/api/courses"))
            t.goto(origin+"/?mode=reviews");click(t,"生成测试邀请")
            link=t.get_by_label("试用邀请链接").input_value()
            f.goto(link)
            with f.expect_response(lambda resp:resp.url.endswith("/api/classrooms") and resp.request.method=="POST") as opened:
                click(f,"进入受邀课堂")
            assert opened.value.status==201
            trial=opened.value.json();assert trial["course"]["version"]==1
            assert request(f,"/api/reviewer/reviews")["status"]==401
            r.reload();expect(r.get_by_text("当前审核员：Synthetic reviewer A",exact=True)).to_be_visible()
            reviewer_login(s,second["credential"],second["alias"])
            assert ok(s,path+"/release","POST",{"channel":"test"})["version"]==1
            staff.revoke(db,first["id"])
            click(card,"发布灰度版")
            expect(r.get_by_label("审核员凭证")).to_be_visible()
            assert request(r, path+"/release","POST",{"channel":"gray"})["status"]==401
            current=s.get_by_role("article").filter(has_text="Synthetic named staff lesson")
            click(current,"发布灰度版");expect(current.get_by_text("V2",exact=True)).to_be_visible()
            click(current,"发布正式版");expect(current.get_by_text("V3",exact=True)).to_be_visible()
            expect(current.get_by_text("发布人：Synthetic reviewer B",exact=True)).to_have_count(2)
            assert s.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            s.screenshot(path=str(storage/"named-review-390.png"),full_page=True)
            # Actual app restart: cookies and attributed versions persist.
            stop();server,thread=start();ready()
            s.reload();expect(s.get_by_text("当前审核员：Synthetic reviewer B",exact=True)).to_be_visible()
            expect(s.get_by_text("V3",exact=True)).to_be_visible()
            assert ok(f,"/api/classrooms/"+trial["session_id"])["course"]["version"]==1
            assert next(x for x in ok(t,"/api/courses") if x["course_id"]==slug)["version"]==3
            t.reload();expect(t.get_by_text("Synthetic teacher A · 教研员",exact=False)).to_be_visible()
            assert not any(c["credential"] in (t.evaluate("JSON.stringify(localStorage)+JSON.stringify(sessionStorage)")+
                    s.evaluate("JSON.stringify(localStorage)+JSON.stringify(sessionStorage)")) for c in (editor,peer,first,second))
            click(s,"锁定审核台");expect(s.get_by_label("审核员凭证")).to_be_visible()
            s.reload();expect(s.get_by_label("审核员凭证")).to_be_visible()
            assert request(s,"/api/reviewer/reviews")["status"]==401
            staff.revoke(db,peer["id"]);e.reload();expect(e.get_by_label("教研员凭证")).to_be_visible()
            with db.transaction() as conn:
                review=conn.execute("SELECT submitted_by_staff_id,decided_by_staff_id FROM course_reviews WHERE id=%s",(rid,)).fetchone()
                assert review=={"submitted_by_staff_id":editor["id"],"decided_by_staff_id":first["id"]}
                stages=conn.execute("SELECT version,released_by_staff_id FROM course_review_releases WHERE review_id=%s ORDER BY version",(rid,)).fetchall()
                assert [row["released_by_staff_id"] for row in stages]==[first["id"],second["id"],second["id"]]
            assert not external
            browser.close()
            print("PASS real HTTPS named editor/independent reviewers, receipt isolation, revoked session, staged actor preservation, logout and API restart; pinned learner V1 with catalog V3.",flush=True)
finally:
    if server:stop()
    if proxy:proxy.terminate();proxy.wait(timeout=10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
