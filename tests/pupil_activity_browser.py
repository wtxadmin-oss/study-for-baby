"""Real React/FastAPI/PostgreSQL mobile-width original pupil activity rehearsal.

Only synthetic material and isolated schema; speech is browser-local cue
instrumentation, not physical audibility or proof of a child's work.
"""
import os
import base64
import hashlib
import json
import secrets
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

import psycopg
from psycopg import sql
from playwright.sync_api import sync_playwright, expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING") != "1":
    raise SystemExit("Explicit disposable test DB required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
for setting in ("STUDY_DRAFT_MODEL_KEY","STUDY_WEB_SEARCH_KEY","STUDY_QWEN_SEARCH_KEY",
                "STUDY_VOLCENGINE_SPEECH_API_KEY","STUDY_OPEN_LIBRARY_SEARCH","STUDY_TTS_STORAGE"):
    os.environ.pop(setting,None)
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-pupil-activity-editor-only"
from test_workbook_candidates import workbook_pdf
from store import PostgreSQL
from main import create_app
import knowledge_web
knowledge_web._request=lambda *args,**kwargs:(_ for _ in ()).throw(RuntimeError("No external request in fixture"))

dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="pupil_activity_browser_"+uuid4().hex
tls_mode=os.getenv("SFB_PUPIL_ACTIVITY_TLS")=="1"
listening=os.getenv("SFB_PUPIL_ACTIVITY_LISTENING")=="1"
mp3=listening and os.getenv("SFB_PUPIL_ACTIVITY_MP3")=="1"
origin="https://127.0.0.1:18443" if tls_mode else "http://127.0.0.1:18067"
if tls_mode:
    if os.getenv("SFB_DISPOSABLE_PILOT")!="1":
        raise SystemExit("Explicit disposable TLS pilot required.")
    work=Path(os.environ["SFB_PILOT_WORK"]).resolve(strict=True)
    candidate=Path(os.environ["SFB_PILOT_PGDATA"]).resolve(strict=True)
    cert,keyfile=work/"tls-cert.pem",work/"tls-key.pem"
    os.environ.update(STUDY_PILOT_MODE="1",STUDY_SECURE_COOKIE="1",STUDY_REQUIRE_REVIEW="1",
        STUDY_PUBLIC_ORIGIN=origin,STUDY_DATABASE_URL=dsn,STUDY_EDITOR_KEY=secrets.token_urlsafe(32),
        STUDY_REVIEWER_KEY=secrets.token_urlsafe(32),SFB_HTTP_PORT="18067")
with psycopg.connect(dsn) as db:
    if tls_mode:
        directory,port,name=db.execute("SELECT current_setting('data_directory'),inet_server_port(),current_database()").fetchone()
        assert work in candidate.parents and candidate==Path(directory).resolve() and port==25592 and name=="sfb_native_test"
    db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=proxy=None
edge_log=None

class BrowserResponse:
    def __init__(self,value):
        self.status=value["status"]
        self._body=base64.b64decode(value["body"])
    def body(self):return self._body
    def text(self):return self._body.decode()
    def json(self):return json.loads(self._body)

class BrowserAPI:
    """TLS lane uses the same pinned Chromium session, not an unverified API client."""
    def __init__(self,page):self.page=page
    def request(self,method,url,data=None,multipart=None,headers=None):
        form=None
        if multipart:
            form={key:({**value,"buffer":base64.b64encode(value["buffer"]).decode()}
                       if isinstance(value,dict) else value) for key,value in multipart.items()}
        return BrowserResponse(self.page.evaluate("""async ({method,url,data,form,headers})=>{
          const init={method,headers:{...(headers||{})},cache:'no-store',signal:AbortSignal.timeout(30000)};
          if(form){const fd=new FormData();for(const [key,val] of Object.entries(form)){
            if(typeof val==='object'){const bytes=Uint8Array.from(atob(val.buffer),c=>c.charCodeAt(0));fd.append(key,new Blob([bytes],{type:val.mimeType}),val.name);}
            else fd.append(key,val);}
            init.body=fd;
          }else if(data!==null){init.headers['Content-Type']='application/json';init.body=JSON.stringify(data);}
          const r=await fetch(url,init);const bytes=new Uint8Array(await r.arrayBuffer());
          let str='';for(let i=0;i<bytes.length;i+=8192)str+=String.fromCharCode(...bytes.subarray(i,i+8192));
          return {status:r.status,body:btoa(str)};
        }""",dict(method=method,url=url,data=data,form=form,headers=headers)))
    def get(self,url,**kwargs):return self.request("GET",url,**kwargs)
    def post(self,url,**kwargs):return self.request("POST",url,**kwargs)
    def delete(self,url,**kwargs):return self.request("DELETE",url,**kwargs)

try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["STUDY_READING_STORAGE"]=tmp
        if listening and not tls_mode:
            os.environ["STUDY_FAMILY_MEDIA_STORAGE"]=str(Path(tmp)/"family-media")
        tls=None;args=[]
        if tls_mode:
            # All storage and edge state are under this isolated test directory.
            for setting,folder in (("KNOWLEDGE_STORAGE","objects"),("MATERIAL_STORAGE","materials"),
                ("FAMILY_MEDIA_STORAGE","family-media"),("TTS_STORAGE","narration")):
                target=Path(tmp)/folder;target.mkdir();os.environ["STUDY_"+setting]=str(target)
            os.environ.update(XDG_DATA_HOME=str(Path(tmp)/"edge-data"),XDG_CONFIG_HOME=str(Path(tmp)/"edge-config"),
                APPDATA=str(Path(tmp)/"edge-appdata"),LOCALAPPDATA=str(Path(tmp)/"edge-localappdata"))
            openssl=os.environ["SFB_PILOT_OPENSSL"]
            pub=subprocess.run([openssl,"x509","-in",str(cert),"-pubkey","-noout"],check=True,capture_output=True).stdout
            der=subprocess.run([openssl,"pkey","-pubin","-outform","DER"],input=pub,check=True,capture_output=True).stdout
            pin=base64.b64encode(hashlib.sha256(der).digest()).decode()
            args=["--ignore-certificate-errors-spki-list="+pin]
            tls=ssl.create_default_context(cafile=str(cert))
            cfg=Path(tmp)/"Caddyfile"
            cfg.write_text("{\n admin off\n auto_https off\n}\n"+origin+" {\n bind 127.0.0.1\n tls \""+
                cert.as_posix()+"\" \""+keyfile.as_posix()+"\"\n import \""+(root/"deploy/Caddyfile.pilot-routes").as_posix()+"\"\n}\n",encoding="utf8")
            caddy=os.environ["SFB_PILOT_CADDY"]
            subprocess.run([caddy,"validate","--config",str(cfg),"--adapter","caddyfile"],check=True,capture_output=True)
            edge_log=(Path(os.environ["TEMP"])/"sfb-pupil-tls-edge.log").open("w")
            proxy=subprocess.Popen([caddy,"run","--config",str(cfg),"--adapter","caddyfile"],stdout=edge_log,stderr=edge_log)
        database=PostgreSQL(dsn,schema)
        database.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(database),host="127.0.0.1",port=18067,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health",timeout=1,context=tls).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("API did not start.")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=args)
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            external=[]
            def route(r):
                if r.request.url.startswith(origin+"/"):r.continue_()
                elif r.request.url.startswith(("blob:","data:")):r.continue_()
                else:external.append(r.request.url);r.abort()
            ctx.route("**/*",route)
            ctx.add_init_script("""(() => {
              window.pupilSpeech=[];
              window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
              Object.defineProperty(window,'speechSynthesis',{value:{
                getVoices:()=>[{localService:true,lang:'en-US'}],cancel(){},
                speak(line){window.pupilSpeech.push(line.text);line.onstart?.();setTimeout(()=>line.onend?.(),10);}
              }});
            })()""")
            page=ctx.new_page();page.set_default_timeout(15000)
            page.goto(origin+"/?mode=family")
            api=BrowserAPI(page) if tls_mode else ctx.request
            if tls_mode:
                assert page.evaluate("isSecureContext")
                assert api.post(origin+"/api/studio/login",data={"key":os.environ["STUDY_EDITOR_KEY"]}).status==200
                key=api.post(origin+"/api/studio/families").json()["key"]
                assert api.delete(origin+"/api/studio/login").status==200
            else:
                key=api.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page.get_by_label("家长凭证").fill(key);page.get_by_role("button",name="家长登录",exact=True).click()
            expect(page.get_by_role("region",name="家庭教材架")).to_be_visible()
            base=origin+"/api/family/library"
            def upload(title,pages):
                raw=workbook_pdf(pages)
                res=api.post(base+"/readers",multipart={"title":title,"rights":"true",
                    "file":{"name":"synthetic.pdf","mimeType":"application/pdf","buffer":raw}})
                assert res.status==201,res.text()
                return res.json(),raw
            pupil,pupil_bytes=upload("Synthetic pupil",[["Unit 1 Our new school"],["The cup is on the table.",
                "1 Circle the book.","2 Draw a chair.","3 1.07 Listen and point." if listening else "3 Listen and point."]])
            exact_audio=None;audio_id=None
            if listening:
                from test_workbook_audio import wav_bytes
                exact_audio=wav_bytes(500,seconds=3)
                audio_mime,audio_name="audio/wav","synthetic pupil.wav"
                if mp3:
                    exact_audio=subprocess.run(["ffmpeg","-v","error","-f","wav","-i","pipe:0","-c:a","libmp3lame","-f","mp3","pipe:1"],
                        input=exact_audio,check=True,capture_output=True).stdout
                    audio_mime,audio_name="audio/mpeg","synthetic pupil.mp3"
                audio_response=api.post(base+"/media",multipart={"file":{"name":audio_name,"mimeType":audio_mime,"buffer":exact_audio}})
                assert audio_response.status==201,audio_response.text()
                audio_id=audio_response.json()["id"]
            workbook,_=upload("Synthetic workbook",[["Unit 1 Our new school"],["1 Draw a desk."]])
            def component(reader,isbn):
                return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1",
                    "isbn":isbn,"first_page":1,"last_page":2,"printed_first_page":6,
                    "coverage":"guardian_reviewed_full","confirm_reviewed":True}
            res=api.post(base+"/unit-sources",data={"unit_number":1,"unit_title":"Our new school",
                "pupil_book":component(pupil,"9781009810029"),"activity_book":component(workbook,"9781009810081")})
            assert res.status==201,res.text()
            pair=res.json(); draft_url=base+"/unit-sources/"+pair["id"]+"/draft"
            def form():
                page.reload()
                page.get_by_label("课程来源").select_option("reader")
                page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
                page.get_by_role("button",name="核验固定版本").click()
                companion=page.get_by_role("form",name="原书与原练习册课堂")
                expect(companion).to_be_visible()
                companion.get_by_role("button",name="展开全部（高级）").click()
                return companion
            companion=form()
            preview=companion.get_by_role("region",name="本地整单元备课预览")
            preview.get_by_role("button",name="预览整单元本地备课").click()
            summary=preview.get_by_text("学生用书课堂原题 · 已选 2 / 可选 "+("3" if listening else "2"),exact=True)
            expect(summary).to_be_visible();summary.click()
            if listening:
                listen=preview.get_by_label("3 1.07 Listen and point.",exact=False)
                expect(listen).not_to_be_checked();listen.check()
                preview.get_by_label("2 Draw a chair.",exact=False).uncheck()
            else:expect(preview.get_by_label("3 Listen and point.",exact=False)).to_be_disabled()
            preview.get_by_role("button",name="加入整单元已选草稿（1 理解题 · 1 原题 · 2 课堂原题 · 目标）").click()
            expect(companion.get_by_text("学生用书课堂原题（可选，2 道）",exact=True)).to_be_visible()
            companion.get_by_text("学生用书课堂原题（可选，2 道）",exact=True).click()
            for i,label in [(1,"1 Circle the book."),(2,"3 1.07 Listen and point." if listening else "2 Draw a chair.")]:
                group=companion.get_by_role("group",name=f"学生用书课堂原题 {i}",exact=True)
                expect(group.get_by_label("课堂原题编号与短语")).to_have_value(label)
                group.get_by_label("课堂原题 Momo 英语提示").fill("Find the book." if i==1 else "Draw a seat.")
                if listening and i==2:
                    expect(group.get_by_label("课堂原题印刷音轨标识")).to_have_value("1.07")
                    expect(group.get_by_label("课堂原题对应原音")).to_have_value("")
                    group.get_by_label("课堂原题对应原音").select_option(audio_id)
                    group.get_by_label("课堂原题 Momo 英语提示").fill("Listen carefully.")
                group.get_by_label("我已核对这道课堂原题、提示及原音要求（含尚未提供的情况）。").check()
            companion.get_by_role("button",name="保存当前草稿").click()
            expect(companion.get_by_text("备课草稿已保存",exact=False)).to_be_visible()
            saved=api.get(draft_url).json()
            assert len(saved["draft"]["pupil_exercises"])==2
            assert all("confirm_reviewed" not in item for item in saved["draft"]["pupil_exercises"])
            if listening:
                assert saved["draft"]["pupil_exercises"][1]["audio"]=={"track_label":"1.07","media_id":audio_id}
            companion=form()
            companion.get_by_text("学生用书课堂原题（可选，2 道）",exact=True).click()
            for i in (1,2):
                group=companion.get_by_role("group",name=f"学生用书课堂原题 {i}",exact=True)
                check=group.get_by_label("我已核对这道课堂原题、提示及原音要求（含尚未提供的情况）。")
                expect(check).not_to_be_checked();check.check()
                if listening and i==2:expect(group.get_by_label("课堂原题对应原音")).to_have_value(audio_id)
            companion.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            companion.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            timeline=companion.get_by_text("查看原页顺序与所有题目",exact=True);timeline.click()
            expect(companion.get_by_text("学生用书课堂原题 · 2 道",exact=True)).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-pupil-prep-390.png"))
            companion.get_by_role("button",name="准备原书与练习册课堂").click()
            confirm=page.get_by_role("button",name="确认课程",exact=True)
            expect(confirm).to_be_visible(timeout=20000);confirm.click()
            expect(page.get_by_role("button",name="创建孩子的学习档案",exact=True)).to_be_visible()
            learner=api.post(origin+"/api/family/learners",data={"label":"Synthetic pupil","consent":True}).json()["id"]
            page.reload();page.get_by_role("button",name="开始上课",exact=True).click()
            page.get_by_role("button",name="读完这一页，继续").click()
            expect(page.get_by_role("img",name="原书第 2 页")).to_be_visible()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            room=origin+"/api/classrooms/"+sid
            original_page=api.get(room+"/reader-page/2").body()
            page.get_by_role("button",name="读完这一页，继续").click()
            expect(page.get_by_role("img",name="学生用书课堂原题第 2 页")).to_be_visible()
            assert api.get(room+"/pupil-activity-page/2").body()==original_page
            assert api.get(room+"/workbook-page/2").status==404
            activity=page.get_by_role("region",name="学生用书课堂原题陪伴")
            expect(activity.get_by_text("课堂原题 1 / 2",exact=True)).to_be_visible()
            activity.get_by_text("需要 Momo 的提示？",exact=True).click()
            expect(activity.get_by_text("Find the book.",exact=True)).to_be_visible()
            activity.get_by_role("button",name="听 Momo 提示").click()
            page.wait_for_function("pupilSpeech.includes('Find the book.')")
            page.reload()
            expect(activity.get_by_role("button",name="课堂原题我尝试了（未评分）")).to_be_enabled()
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-pupil-class-390.png"))
            activity.get_by_role("button",name="课堂原题我尝试了（未评分）").click()
            expect(activity.get_by_text("课堂原题 2 / 2",exact=True)).to_be_visible()
            if listening:
                expect(page.get_by_role("button",name="听 Momo 读题（非原音）",exact=True)).to_be_visible()
                expect(activity.get_by_role("button",name="课堂原题我尝试了（未评分）")).to_be_disabled()
                audio_url=room+"/pupil-activity-audio/w-pupil-activity-2"
                assert api.get(audio_url).body()==exact_audio
                assert api.get(room+"/pupil-audio/w-read-2").status==404
                assert api.get(room+"/workbook-audio/w-pupil-activity-2").status==404
                activity.get_by_role("button",name="播放课堂原题原音",exact=True).click()
                stop=activity.get_by_role("button",name="停止课堂原题原音",exact=True)
                expect(stop).to_be_visible();stop.click()
                assert not api.get(room).json()["activity"]["pupil_activity_audio"]["played"]
                activity.get_by_role("button",name="播放课堂原题原音",exact=True).click()
                expect(activity.get_by_role("button",name="重听课堂原题原音",exact=True)).to_be_visible(timeout=10000)
                expect(activity.get_by_role("button",name="课堂原题我尝试了（未评分）")).to_be_enabled()
                page.reload()
                expect(activity.get_by_role("button",name="课堂原题我尝试了（未评分）")).to_be_enabled()
                activity.scroll_into_view_if_needed()
                page.screenshot(path=str(Path(os.environ["TEMP"])/("sfb-pupil-listening-mp3-390.png" if mp3 else "sfb-pupil-listening-390.png")))
                assert api.get(room).json()["pupil_activity_progress"]["audio_played"]==1
            source=next(Path(tmp).rglob(pupil["sha256"]+".pdf"));source.unlink()
            page.set_viewport_size({"width":320,"height":730});page.reload()
            expect(page.get_by_role("alert").filter(has_text="学生用书课堂原题页面暂不可用")).to_be_visible()
            expect(activity.get_by_role("button",name="课堂原题我尝试了（未评分）")).to_be_disabled()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-pupil-missing-320.png"))
            source.write_bytes(pupil_bytes)
            activity.get_by_role("button",name="跳过课堂原题（未验证）").click()
            page.get_by_role("button",name="选择On the table",exact=True).wait_for(state="visible")
            current=api.get(room).json()
            assert current["phase"]=="w-understanding"
            correct=current["activity"]["options"][0]["label"]
            page.get_by_role("button",name="选择"+correct,exact=True).click()
            expect(page.get_by_role("img",name="原练习册第 2 页")).to_be_visible()
            page.get_by_role("button",name="我尝试了（未评分）",exact=True).click()
            expect(page.get_by_text("学生用书课堂原题：1 / 2 道尝试（未评分），1 道未验证。",exact=not listening)).to_be_visible()
            final=api.get(room).json()
            assert [e["result"] for e in final["evidence"]]==["reading_viewed","reading_viewed","pupil_activity_attempted"]+(["pupil_activity_audio_completed"] if listening else [])+["pupil_activity_unavailable","comprehension_correct","workbook_attempted"]
            recent=api.get(origin+"/api/family/learners/"+learner+"/classrooms").json()["rooms"]
            assert recent[0]["unit_progress"]["pupil_activities"]=={"total":2,"attempted":1,"unverified":1,**({"audio_played":1} if listening else {})}
            page.goto(origin+"/?mode=family");page.get_by_role("button",name="学习记录",exact=True).click()
            card=page.get_by_role("region",name="原书单元学习证据")
            expect(card).to_contain_text("学生用书课堂原题")
            expect(card).to_contain_text("1 / 2 道尝试（未评分）")
            expect(card).to_contain_text("1 / 1 题答对")
            if listening:expect(card).to_contain_text("课堂原题原音播放结束 1 道")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            card.scroll_into_view_if_needed()
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-pupil-parent-320.png"))
            assert not external
            if tls_mode:
                room_cookie=next(c for c in ctx.cookies() if c["path"]=="/api/classrooms/"+sid)
                assert room_cookie["secure"] and room_cookie["httpOnly"] and room_cookie["sameSite"]=="Lax"
                print("PASS exact pinned TLS browser, secure scoped classroom cookie and same-origin API.")
            browser.close()
            print("PASS real 390/320px: one combined preview, "+("explicit pupil activity track choice ("+("MP3" if mp3 else "WAV")+"), actual playback end, pause, separate source evidence" if listening else "unknown pupil audio locator excluded")+", saved draft re-review, exact rendered pupil page, Momo local cue, reload, missing original skip, scored understanding, separate workbook and parent progress.")
finally:
    if server:server.should_exit=True
    if thread:thread.join(timeout=10)
    if proxy:
        proxy.terminate()
        try:proxy.wait(timeout=10)
        except subprocess.TimeoutExpired:proxy.kill();proxy.wait(timeout=5)
    if edge_log:edge_log.close()
    with psycopg.connect(dsn) as db:db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
