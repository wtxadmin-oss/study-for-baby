"""Pinned detector in original paired classroom: synthetic canvas photos, not phone or physical object."""
import base64
import hashlib
import json
import os
import secrets
import ssl
import subprocess
from pathlib import Path
import sys
import tempfile
import threading
import time
from urllib.request import urlopen
from uuid import uuid4

import psycopg
from psycopg import sql
from playwright.sync_api import expect,sync_playwright
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1" or os.getenv("SFB_DISPOSABLE_VISION")!="1":
    raise SystemExit("Explicit disposable family and vision database required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-object-test-only-editor"
from main import create_app
from store import PostgreSQL
from test_private_reading import pdf_bytes
import media_runtime

# The cup uses the historical synthetic display; apple uses a whole-photo
# controlled canvas. Both are observations, not proof of physical presence.
manifest=json.loads((root/"tests/fixtures/vision-eval/manifest.json").read_text(encoding="utf-8"))
target=os.environ.get("SFB_UNIT_OBJECT_TARGET","cup")
fixture_id={"cup":"coffee-mug","apple":"apple-white"}[target]
entry=next(x for x in manifest if x["id"]==fixture_id and x["target"]==target)
photo=(root/"tests/fixtures/vision-eval"/entry["frame"]).read_bytes()
assert hashlib.sha256(photo).hexdigest()==entry["frame_sha256"]
prompt=f"Show me the {target}."
assert hashlib.sha256((root/"frontend/dist/vendor/ball-detector.tflite").read_bytes()).hexdigest()=="40338edf5ec70d43e318b0a716a84d4564cd1802759a7a07170c7e43796dbf58"
init="""
(()=>{const state=window.visionFixture={scene:'blank',stream:null,requested:null};
  const photo=new Image();photo.src=__IMAGE__;
  Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:async constraints=>{
    state.requested=constraints;await photo.decode();
    const canvas=document.createElement('canvas');canvas.width=640;canvas.height=480;
    const c=canvas.getContext('2d');let frame=0;
    function draw(){
      c.fillStyle='#42654e';c.fillRect(0,0,640,480);
      if(state.scene==='small')c.drawImage(photo,0,0,132,99);
      if(state.scene==='center'&&__TARGET__==='apple')c.drawImage(photo,0,0,640,480);
      else if(state.scene==='center'){
        c.fillStyle='#a8aaa5';c.fillRect(0,0,640,480);
        c.fillStyle='#27292b';c.fillRect(64,40,512,400);
        c.drawImage(photo,80,56,480,360);c.fillStyle='#444';c.fillRect(296,432,48,18);
      }
      c.fillStyle=frame++%2?'#42654e':'#42654f';c.fillRect(0,0,1,1);
    }
    draw();const stream=canvas.captureStream(20);state.stream=stream;
    const timer=setInterval(()=>{if(stream.getTracks().every(t=>t.readyState==='ended'))clearInterval(timer);else draw();},50);
    return stream;
  }});
  window.objectSpeech=[];
  window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
  Object.defineProperty(window,'speechSynthesis',{value:{getVoices:()=>[{localService:true,lang:'en-US'}],cancel(){},speak(line){objectSpeech.push(line.text);line.onstart?.();setTimeout(()=>line.onend?.(),10);}}});
})()
""".replace("__IMAGE__",json.dumps("data:image/jpeg;base64,"+base64.b64encode(photo).decode("ascii"))).replace("__TARGET__",json.dumps(target))

provider_calls=[]
media_runtime.provider=lambda kind:("https://example.invalid","synthetic") if kind=="vision" else None
def forbidden(*args,**kwargs):
    provider_calls.append(True)
    raise AssertionError("Original unit must never upload a frame.")
media_runtime._request=forbidden

dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="unit_object_browser_"+uuid4().hex
tls=os.getenv("SFB_UNIT_OBJECT_TLS")=="1"
origin="https://127.0.0.1:18443" if tls else "http://127.0.0.1:18093"
proxy=None
if tls:
    work=Path(os.environ["SFB_PILOT_WORK"]).resolve(strict=True)
    cert=work/"tls-cert.pem";keyfile=work/"tls-key.pem"
    os.environ.update(STUDY_PILOT_MODE="1",STUDY_SECURE_COOKIE="1",STUDY_PUBLIC_ORIGIN=origin,
        STUDY_EDITOR_KEY=secrets.token_urlsafe(32),SFB_HTTP_PORT="18093",NODE_EXTRA_CA_CERTS=str(cert))
    openssl=os.environ["SFB_PILOT_OPENSSL"]
    pub=subprocess.check_output([openssl,"x509","-in",str(cert),"-pubkey","-noout"])
    der=subprocess.check_output([openssl,"pkey","-pubin","-outform","DER"],input=pub)
    pin=base64.b64encode(hashlib.sha256(der).digest()).decode()
    verify=ssl.create_default_context(cafile=str(cert))
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["STUDY_READING_STORAGE"]=tmp
        os.environ["STUDY_FAMILY_MEDIA_STORAGE"]=str(Path(tmp)/"owned-media")
        if tls:
            cfg=Path(tmp)/"Caddyfile"
            cfg.write_text("{\n admin off\n auto_https off\n}\n"+origin+" {\n bind 127.0.0.1\n tls \""+
                cert.as_posix()+"\" \""+keyfile.as_posix()+"\"\n import \""+
                (root/"deploy/Caddyfile.pilot-routes").as_posix()+"\"\n}\n",encoding="utf-8")
            caddy=os.environ["SFB_PILOT_CADDY"]
            subprocess.run([caddy,"validate","--config",str(cfg),"--adapter","caddyfile"],check=True,capture_output=True)
            proxy=subprocess.Popen([caddy,"run","--config",str(cfg),"--adapter","caddyfile"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        db=PostgreSQL(dsn,schema);db.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18093,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health",timeout=1,context=verify if tls else None).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("API failed to start.")
        with sync_playwright() as pw:
            args=["--no-sandbox"]+(["--ignore-certificate-errors-spki-list="+pin,"--disable-background-networking"] if tls else [])
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=args)
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,
                **({"extra_http_headers":{"Origin":origin}} if tls else {}))
            ctx.add_init_script(init)
            external=[];writes=[];assets=[];sockets=[]
            def gate(route):
                req=route.request
                if not req.url.startswith(origin+"/"):
                    external.append(req.url);route.abort();return
                if req.method=="POST" and req.url.endswith("/events"):
                    writes.append(req.post_data_json)
                route.continue_()
            ctx.route("**/*",gate)
            page=ctx.new_page();page.set_default_timeout(20000)
            page.on("websocket",lambda ws:sockets.append(ws.url))
            page.on("response",lambda r:assets.append((r.url,r.status)) if "/vendor/" in r.url else None)
            base=origin+"/api/family/library"
            def click(name):page.get_by_role("button",name=name,exact=True).click()
            if tls:
                editor=browser.new_context(extra_http_headers={"Origin":origin})
                signed=editor.request.post(origin+"/api/studio/login",data={"key":os.environ["STUDY_EDITOR_KEY"]})
                assert signed.ok,signed.status
                key=editor.request.post(origin+"/api/studio/families").json()["key"]
                editor.close()
            else:
                key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            response=page.goto(origin+"/?mode=family")
            assert page.evaluate("isSecureContext")
            if tls:assert response.header_value("permissions-policy")=="camera=(self), microphone=()"
            page.get_by_label("家长凭证").fill(key);click("家长登录")
            expect(page.get_by_role("region",name="家庭教材架")).to_be_visible()
            def upload_reader(title,lines):
                response=ctx.request.post(base+"/readers",multipart={"title":title,"rights":"true",
                    "file":{"name":"synthetic.pdf","mimeType":"application/pdf","buffer":pdf_bytes(lines)}})
                assert response.status==201,response.text()
                return response.json()
            pupil=upload_reader("Synthetic object pupil",[f"Unit 1 Our new school. {'An' if target=='apple' else 'A'} {target} and a football.","The book is on the table. A ball. Pineapple."])
            workbook=upload_reader("Synthetic original workbook",["Unit 1 Our new school","2 Draw a door."])
            def role(reader,isbn):
                return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                    "first_page":1,"last_page":2,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
            r=ctx.request.post(base+"/unit-sources",data={"unit_number":1,"unit_title":"Our new school",
                  "pupil_book":role(pupil,"9781009810029"),"activity_book":role(workbook,"9781009810081")})
            assert r.status==201,r.text()
            pair=r.json()
            def open_form():
                page.reload();page.get_by_label("课程来源").select_option("reader")
                page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
                click("核验固定版本")
                form=page.get_by_role("form",name="原书与原练习册课堂")
                expect(form.get_by_role("button",name="保存备课草稿")).to_be_visible()
                return form
            form=open_form()
            def go(part):
                form.get_by_role("navigation",name="备课步骤").get_by_role("button",name=part,exact=False).click()
            form.get_by_label("本次原页学习目标").fill("Learn classroom objects.")
            go("原书共读")
            for label,value in [("理解题 PDF 页码","2"),("理解题英语问题","Where is the book?"),
                ("理解题正确选项","On the table"),("理解题其他选项","On the floor"),("理解题原页证据","book is on the table")]:
                form.get_by_label(label,exact=True).fill(value)
            form.get_by_text("原书实物找一找",exact=False).click()
            form.get_by_label("实物活动 PDF 页码").select_option("1")
            click("查找本页支持的实物词")
            chooser=form.get_by_label("原页实物词")
            expect(chooser.locator(f"option[value={target}]")).to_have_count(1)
            expect(chooser.locator("option[value=ball]")).to_have_count(0)
            expect(chooser.locator("option[value=banana]")).to_have_count(0)
            chooser.select_option(target);click("加入实物互动")
            expect(form.get_by_role("region",name="原书共读").get_by_text(prompt,exact=True)).to_be_visible()
            form.get_by_label("实物活动 PDF 页码").select_option("2")
            click("查找本页支持的实物词")
            expect(chooser.locator("option[value=apple]")).to_have_count(0)
            chooser.select_option("ball");click("加入实物互动")
            expect(form.get_by_text("原书实物找一找（可选 · 2/2）",exact=True)).to_be_visible()
            go("原练习册")
            group=form.get_by_role("group",name="原练习册第 1 题",exact=True)
            group.get_by_label("练习册 PDF 页码").fill("2")
            group.get_by_label("原题编号与短语（从该页复制）").fill("2 Draw a door.")
            group.get_by_label("Momo 的一条英语提示（家长核对）").fill("Take your time.")
            group.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            go("核对并准备")
            form.get_by_text("查看原页顺序与所有题目",exact=True).click()
            expect(form.locator(".sfb-prep-overview").get_by_text(prompt,exact=True)).to_be_visible()
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            form.get_by_role("button",name="保存备课草稿").click()
            expect(form.get_by_text("备课草稿已保存",exact=False)).to_be_visible()
            saved=ctx.request.get(base+"/unit-sources/"+pair["id"]+"/draft").json()["draft"]
            assert saved["unit_objects"]==[{"page":1,"target":target},{"page":2,"target":"ball"}]
            form=open_form();go("原书共读")
            form.get_by_text("原书实物找一找",exact=False).click()
            expect(form.get_by_role("region",name="原书共读").get_by_text(prompt,exact=True)).to_be_visible()
            expect(form.get_by_role("region",name="原书共读").get_by_text("Show me the ball.",exact=True)).to_be_visible()
            go("原练习册")
            expect(form.get_by_label("我核对了练习册实际题号、原文与提示。")).not_to_be_checked()
            form.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            go("核对并准备")
            expect(form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。")).not_to_be_checked()
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            form.get_by_role("button",name="准备原书与练习册课堂").click()
            expect(page.get_by_role("button",name="确认课程",exact=True)).to_be_visible(timeout=25000)
            page.get_by_text("预览课堂内容",exact=True).click()
            expect(page.get_by_role("region",name="原书实物互动来源")).to_contain_text(prompt)
            click("确认课程")
            expect(page.get_by_role("button",name="创建孩子的学习档案")).to_be_visible()
            learner=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic object learner","consent":True}).json()["id"]
            assert ctx.request.put(origin+"/api/family/learners/"+learner+"/media-consent",data={"consent":True}).ok
            page.reload();page.get_by_label("课程来源").select_option("reader")
            click("开始上课")
            read=page.get_by_role("button",name="读完这一页，继续")
            expect(read).to_be_enabled()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            url=origin+"/api/classrooms/"+sid
            read.click()
            expect(page.get_by_text("仅在设备上识别，不上传画面，不计分。",exact=False)).to_be_visible()
            expect(page.get_by_text(prompt,exact=True)).to_be_visible()
            assert ctx.request.get(url).json()["activity"]["unit_object"]=={"page":1,"word":target}
            click("打开摄像头");expect(page.locator(".camera-guide")).to_be_visible()
            assert page.evaluate("visionFixture.requested.audio") is False
            page.locator(".camera-frame").scroll_into_view_if_needed()
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-object-390.png"))
            page.set_viewport_size({"width":320,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-object-320.png"))
            page.set_viewport_size({"width":390,"height":844})
            if target=="apple":
                page.evaluate("visionFixture.scene='small'");page.wait_for_timeout(900)
                assert ctx.request.get(url).json()["phase"]=="w-unit-object-1"
                assert not any(e["kind"]=="vision" for e in writes)
            with page.expect_response(lambda r:r.url.endswith("/events") and r.request.method=="POST",timeout=18000) as positive:
                page.evaluate("visionFixture.scene='center'")
            result=positive.value.json()
            assert result["result"]=="unit_object_observed" and result["phase"]=="w-read-2",result
            page.wait_for_function("visionFixture.stream.getTracks().every(t=>t.readyState==='ended')")
            expect(page.get_by_role("img",name="原书第 2 页")).to_be_visible()
            expect(read).to_be_enabled();read.click();click("选择On the table")
            expect(page.get_by_text("Show me the ball.",exact=True)).to_be_visible()
            assert ctx.request.get(url).json()["activity"]["unit_object"]=={"page":2,"word":"ball"}
            assert ctx.request.get(url+"/media").json()["vision"] is False
            click("打开摄像头");expect(page.locator(".camera-guide")).to_be_visible()
            # A cup/apple photograph is not the requested ball. It cannot auto-fail.
            page.wait_for_timeout(700)
            assert ctx.request.get(url).json()["phase"]=="w-unit-object-2"
            expect(page.get_by_role("button",name="确认这是我找到的其他物品")).to_have_count(0)
            click("跳过识别，继续")
            page.wait_for_function("visionFixture.stream.getTracks().every(t=>t.readyState==='ended')")
            expect(page.get_by_role("img",name="原练习册第 2 页")).to_be_visible()
            click("我尝试了（未评分）")
            expect(page.get_by_text("已尝试 1 / 1 道原题",exact=False)).to_be_visible()
            assert [e["result"] for e in ctx.request.get(url).json()["evidence"]]==["reading_viewed","unit_object_observed","reading_viewed","comprehension_correct","unit_object_unverified","workbook_attempted"]
            progress=ctx.request.get(origin+"/api/family/learners/"+learner+"/classrooms").json()["rooms"][0]["unit_progress"]
            assert progress["objects"]=={"total":2,"observed":1,"unverified":1} and progress["understanding"]["correct"]==1
            assert any("/vendor/vision-worker.js" in u and code==200 for u,code in assets)
            assert any("/ball-detector.tflite" in u and code==200 for u,code in assets)
            assert any(".wasm" in u and code==200 for u,code in assets)
            vision=[event for event in writes if event["kind"]=="vision"]
            assert len(vision)==1 and vision[0]["choice"]==target and vision[0]["source"]=="local"
            assert all(set(event)<={"event_id","step_id","activity_id","kind","choice","confidence","source"} for event in writes)
            assert not external and not sockets and not provider_calls,(external,sockets,provider_calls)
            page.get_by_role("link",name="家长端",exact=True).click()
            click("学习记录")
            profile=page.get_by_role("button",name="Synthetic object learner",exact=True)
            if profile.get_attribute("aria-pressed")!="true":profile.click()
            expect(page.get_by_role("region",name="原书单元学习证据")).to_contain_text("原页实物互动：1 / 2 项镜头匹配，1 项未验证")
            browser.close()
            print(("HTTPS pilot: " if tls else "localhost: ")+f"PASS real pinned camera detector observed {target} on controlled photo canvas; exact original page targets, explicit draft and restore, local-only structured evidence, skip second, 390/320, independent understanding and workbook, parent record.")
finally:
    if proxy:
        proxy.terminate();proxy.wait(timeout=10)
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
