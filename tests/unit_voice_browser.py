"""Actual offline reviewed original speech companion in paired original-unit classroom."""
import os
import base64
import hashlib
import secrets
import subprocess
import ssl
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4
import psycopg
from psycopg import sql
from playwright.sync_api import expect,sync_playwright
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1":
    raise SystemExit("Explicit disposable family database required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
for key in ("STUDY_DRAFT_MODEL_KEY","STUDY_WEB_SEARCH_KEY","STUDY_QWEN_SEARCH_KEY","STUDY_VOLCENGINE_SPEECH_API_KEY",
            "STUDY_TTS_STORAGE","STUDY_OPEN_LIBRARY_SEARCH"):
    os.environ.pop(key,None)
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-workbook-audio-editor"
from main import create_app
from store import PostgreSQL
from test_unit_voice import two_track_speech
from test_private_reading import pdf_bytes

dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="unit_voice_browser_"+uuid4().hex
tls=os.getenv("SFB_UNIT_VOICE_TLS")=="1"
series=os.getenv("SFB_UNIT_VOICE_SERIES")=="1"
pilot=os.getenv("SFB_UNIT_VOICE_PRIVATE_PILOT")=="1"
if pilot:
    assert tls and series and os.getenv("SFB_DISPOSABLE_PILOT")=="1"
    work=Path(os.environ["SFB_PILOT_WORK"]).resolve(strict=True)
    candidate=Path(os.environ["SFB_PILOT_PGDATA"]).resolve(strict=True)
    with psycopg.connect(dsn) as conn:
        directory,port,name=conn.execute("SELECT current_setting('data_directory'),inet_server_port(),current_database()").fetchone()
        assert work in candidate.parents and candidate==Path(directory).resolve() and port==25592 and name=="sfb_native_test"
    os.environ.update(STUDY_PILOT_MODE="1",STUDY_REQUIRE_REVIEW="1",STUDY_PUBLIC_ORIGIN="https://127.0.0.1:18092",
        STUDY_EDITOR_KEY=secrets.token_urlsafe(32),STUDY_REVIEWER_KEY=secrets.token_urlsafe(32),STUDY_PILOT_PRIVATE_SOURCE_ASR="0",
        SFB_PRIVATE_SOURCE_ASR_EDGE_KEY=secrets.token_urlsafe(32),SFB_HTTP_PORT="18093",STUDY_PILOT_PRIVATE_LOCAL_ASR="0",
        STUDY_PILOT_PRIVATE_READER_OCR="0",STUDY_OPEN_LIBRARY_SEARCH="0")
transcribe_button="私有试点服务器转写选段" if pilot else "本机转写选段"
transcribe_suffix="/private-unit-voice-transcribe" if pilot else "/transcriptions"
origin=("https" if tls else "http")+"://127.0.0.1:18092"
tls_args={}
ssl_context=None
if tls:
    work=root.parent
    cert,key=work/"tls-cert.pem",work/"tls-key.pem"
    tls_args={"ssl_certfile":str(cert),"ssl_keyfile":str(key)}
    ssl_context=ssl.create_default_context(cafile=str(cert))
    os.environ["STUDY_SECURE_COOKIE"]="1"
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=proxy=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["STUDY_READING_STORAGE"]=tmp
        os.environ["STUDY_FAMILY_MEDIA_STORAGE"]=str(Path(tmp)/"owned-media")
        db=PostgreSQL(dsn,schema);db.migrate()
        args=[]
        if pilot:
            os.environ["XDG_DATA_HOME"]=str(Path(tmp)/"edge-data")
            os.environ["XDG_CONFIG_HOME"]=str(Path(tmp)/"edge-config")
            cfg=Path(tmp)/"Caddyfile"
            cfg.write_text("{\n admin off\n auto_https off\n}\n"+origin+" {\n bind 127.0.0.1\n tls "+str(cert)+" "+str(key)+
                "\n import "+str(root/"deploy/Caddyfile.pilot-routes")+"\n}\n",encoding="utf-8")
            caddy=os.environ["SFB_PILOT_CADDY"]
            subprocess.run([caddy,"validate","--config",str(cfg),"--adapter","caddyfile"],check=True,capture_output=True,timeout=30)
            proxy=subprocess.Popen([caddy,"run","--config",str(cfg),"--adapter","caddyfile"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            openssl=os.environ["SFB_PILOT_OPENSSL"]
            pub=subprocess.run([openssl,"x509","-in",str(cert),"-pubkey","-noout"],check=True,capture_output=True).stdout
            der=subprocess.run([openssl,"pkey","-pubin","-outform","DER"],input=pub,check=True,capture_output=True).stdout
            args=["--ignore-certificate-errors-spki-list="+base64.b64encode(hashlib.sha256(der).digest()).decode()]
        server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18093 if pilot else 18092,
            log_level="warning",access_log=False,**({} if pilot else tls_args)))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health",timeout=1,context=ssl_context).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("API failed to start.")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=["--no-sandbox",*args])
            # Loopback-only synthetic certificate; the health probe above
            # independently validates its trust chain. No production override.
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,ignore_https_errors=tls,extra_http_headers={"Origin":origin} if pilot else None)
            ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
            ctx.add_init_script("""(()=>{window.workbookSpeech=[];window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
                Object.defineProperty(window,'speechSynthesis',{value:{getVoices:()=>[{localService:true,lang:'en-US'}],cancel(){},speak(line){
                workbookSpeech.push(line.text);
                if(window.failSceneSpeech&&(line.text.includes('kite.')||line.text.includes('car.'))){window.failSceneSpeech=false;line.onerror?.({error:'not-allowed'});return;}
                line.onstart?.();if(line.text.includes('kite.')||line.text.includes('car.'))window.finishSceneSpeech=()=>line.onend?.();
                else setTimeout(()=>line.onend?.(),10);}}});})()""")
            page=ctx.new_page();page.set_default_timeout(15000)
            base=origin+"/api/family/library"
            def click(name):page.get_by_role("button",name=name,exact=True).click()
            def probe_ranges(path,expected):
                # Actual browser fetch (including local TLS if enabled), not
                # the independent test client's response adapter.
                for header,start,end in [("bytes=0-1",0,1),("bytes=44-63",44,63),("bytes=-16",len(expected)-16,len(expected)-1)]:
                    result=page.evaluate("""async ([path,header])=>{
                        const r=await fetch(path,{headers:{Range:header},cache:'no-store'});
                        return {status:r.status,range:r.headers.get('content-range'),length:r.headers.get('content-length'),
                            cache:r.headers.get('cache-control'),accept:r.headers.get('accept-ranges'),
                            data:Array.from(new Uint8Array(await r.arrayBuffer()))};
                    }""",[path,header])
                    assert result["status"]==206 and result["range"]==f"bytes {start}-{end}/{len(expected)}"
                    assert result["length"]==str(end-start+1) and result["accept"]=="bytes"
                    assert "no-store" in result["cache"] and bytes(result["data"])==expected[start:end+1]
                result=page.evaluate("""async ([path,size])=>{
                    const r=await fetch(path,{headers:{Range:'bytes='+size+'-'},cache:'no-store'});
                    return {status:r.status,range:r.headers.get('content-range'),length:(await r.arrayBuffer()).byteLength};
                }""",[path,len(expected)])
                assert result=={"status":416,"range":f"bytes */{len(expected)}","length":0}
            if pilot:
                assert ctx.request.post(origin+"/api/studio/login",data={"key":os.environ["STUDY_EDITOR_KEY"]}).status==200
                key=ctx.request.post(origin+"/api/studio/families").json()["key"]
            else:
                key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page.goto(origin+"/?mode=family")
            page.get_by_label("家长凭证").fill(key);click("家长登录")
            expect(page.get_by_role("region",name="家庭教材架")).to_be_visible()
            if tls:
                cookie=next(c for c in ctx.cookies() if c["name"]=="sfb_guardian")
                assert cookie["secure"] and cookie["httpOnly"]
            def upload_reader(title,lines):
                response=ctx.request.post(base+"/readers",multipart={"title":title,"rights":"true",
                    "file":{"name":"synthetic.pdf","mimeType":"application/pdf","buffer":pdf_bytes(lines)}})
                assert response.status==201,response.text()
                return response.json()
            pupil=upload_reader("Synthetic original pupil",["Unit 1 Our new school.","A blue door."])
            workbook=upload_reader("Synthetic original workbook",["Unit 1 Our new school","2 Draw a door."])
            video=two_track_speech(Path(tmp))
            upload=ctx.request.post(base+"/media",multipart={"file":{"name":video.name,"mimeType":"video/webm","buffer":video.read_bytes()}})
            assert upload.status==201,upload.text()
            video_id=upload.json()["id"]
            if pilot:
                capability=base+"/private-unit-voice-capability"
                assert not ctx.request.get(capability).json()["available"]
                assert not ctx.request.get(base+"/transcription-capability").json()["available"]
                os.environ["STUDY_PILOT_PRIVATE_SOURCE_ASR"]="1"
                available=ctx.request.get(capability,headers={"X-SFB-Private-Source-ASR-Edge":"forged"})
                assert available.json()["available"] and "x-sfb-private-source-asr-edge" not in available.headers
                assert available.headers["permissions-policy"]=="camera=(self), microphone=()"
                body={"confirm":True,"track":2,"start_ms":0,"end_ms":5000,"target":"private_server"}
                address=base+"/media/"+video_id+transcribe_suffix
                assert ctx.request.post(address,data={**body,"target":"own_computer"}).status==422
                assert ctx.request.post(address,headers={"Origin":"https://foreign.test"},data=body).status==403
                with db.transaction() as connection:
                    assert connection.execute("SELECT count(*) AS n FROM family_source_asr_attempts").fetchone()["n"]==0
                # A direct guardian cookie and forged edge on HTTP must not suffice.
                import httpx
                with httpx.Client() as direct:
                    direct.cookies.set("sfb_guardian",cookie["value"])
                    assert direct.post("http://127.0.0.1:18093/api/family/library/media/"+video_id+transcribe_suffix,
                        headers={"Origin":origin,"X-SFB-Private-Source-ASR-Edge":os.environ["SFB_PRIVATE_SOURCE_ASR_EDGE_KEY"]},
                        json=body).status_code==503
            # Compare the pre-existing original-video FileResponse probe with
            # the newly supported verified-WAV response below.
            from hashlib import sha256
            video_bytes=video.read_bytes()
            video_probe=ctx.request.get(base+"/media/"+video_id+"/content?sha256="+sha256(video_bytes).hexdigest(),
                                        headers={"Range":"bytes=0-1"})
            assert video_probe.status==206 and video_probe.body()==video_bytes[:2]
            assert video_probe.headers["content-range"]==f"bytes 0-1/{len(video_bytes)}"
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
            form.get_by_label("本次原页学习目标").fill("Learn a classroom object.")
            go("原书共读")
            for label,value in [("理解题 PDF 页码","2"),("理解题英语问题","What color is the door?"),
                ("理解题正确选项","Blue"),("理解题其他选项","Red"),("理解题原页证据","blue door")]:
                form.get_by_label(label,exact=True).fill(value)
            form.get_by_text("加入家庭补充图片 / 视频",exact=False).click()
            form.get_by_label("插入位置").select_option("1")
            form.get_by_label("家庭补充素材").select_option(video_id)
            form.get_by_label("Momo 的英语提示").fill("Watch the original video.")
            form.get_by_role("button",name="加入课堂",exact=True).click()
            expect(form.get_by_text("PDF 第 1 页之后 · Watch the original video.",exact=True)).to_be_visible()
            form.get_by_text("Momo 原音转写陪学",exact=False).click()
            with page.expect_response(lambda r:r.url.endswith("/analyze")) as analysis:
                click("检查原音轨")
            assert analysis.value.ok,analysis.value.text()
            form.get_by_label("原音轨").select_option("2")
            form.get_by_label("结束秒数",exact=True).fill("5")
            if pilot:
                prompts=[]
                page.once("dialog",lambda dialog:(prompts.append(dialog.message),dialog.dismiss()))
                click(transcribe_button)
                assert prompts and "私有试点服务器" in prompts[0]
                with db.transaction() as connection:
                    assert connection.execute("SELECT count(*) AS n FROM family_source_asr_attempts").fetchone()["n"]==0
                page.on("dialog",lambda dialog:dialog.accept())
            with page.expect_response(lambda r:r.url.endswith(transcribe_suffix),timeout=180000) as transcribed:
                click(transcribe_button)
            assert transcribed.value.ok,transcribed.value.text()
            player=form.get_by_label("复听选段原音")
            expect(player).to_be_visible(timeout=180000)
            player.evaluate("(el)=>{el.playbackRate=8;return el.play()}")
            page.wait_for_function("document.querySelector('audio[aria-label=\\\"复听选段原音\\\"]')?.ended")
            assert player.evaluate("(el)=>Math.abs(el.duration-5)<.01")
            first=form.locator(".caption-teaching-card").filter(has=page.locator("input[type=checkbox]")).first
            first.locator("input[type=checkbox]").check()
            form.get_by_label("核对转写 1").fill("This is a ball. Listen carefully.")
            form.get_by_label("我复听了所选原音，并核对以上句子。").check()
            click("固定审核原音")
            expect(form.get_by_text("Momo 原音转写陪学（可选 · 已固定）",exact=True)).to_be_visible()
            expect(form.get_by_text("This is a ball. Listen carefully.",exact=True)).to_be_visible()
            expect(form.get_by_text("Momo 关键画面陪学",exact=False)).to_have_count(0)
            if series:
                form.get_by_label("开始秒数",exact=True).fill("4")
                form.get_by_label("结束秒数",exact=True).fill("10")
                expect(form.get_by_role("button",name=transcribe_button)).to_be_disabled()
                form.get_by_label("开始秒数",exact=True).fill("5")
                form.get_by_label("原音轨").select_option("1")
                expect(form.get_by_role("button",name=transcribe_button)).to_be_disabled()
                form.get_by_label("原音轨").select_option("2")
                with page.expect_response(lambda r:r.url.endswith(transcribe_suffix),timeout=180000) as transcribed:
                    click(transcribe_button)
                assert transcribed.value.ok,transcribed.value.text()
                player=form.get_by_label("复听选段原音")
                expect(player).to_be_visible(timeout=180000)
                player.evaluate("(el)=>{el.playbackRate=8;return el.play()}")
                page.wait_for_function("document.querySelector('audio[aria-label=\"复听选段原音\"]')?.ended")
                assert player.evaluate("(el)=>Math.abs(el.duration-5)<.01")
                first=form.locator(".caption-teaching-card").filter(has=page.locator("input[type=checkbox]")).first
                first.locator("input[type=checkbox]").check()
                second_text=form.get_by_label("核对转写 1").input_value()
                assert second_text and second_text!="This is a ball. Listen carefully."
                form.get_by_label("我复听了所选原音，并核对以上句子。").check()
                click("固定审核原音")
                expect(form.get_by_text("2 段固定原音",exact=False)).to_be_visible()
            go("原练习册")
            group=form.get_by_role("group",name="原练习册第 1 题",exact=True)
            group.get_by_label("练习册 PDF 页码").fill("2")
            group.get_by_label("原题编号与短语（从该页复制）").fill("2 Draw a door.")
            group.get_by_label("Momo 的一条英语提示（家长核对）").fill("Take your time.")
            group.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            go("核对并准备")
            form.get_by_text("查看原页顺序与所有题目",exact=True).click()
            summary_refs=form.locator(".sfb-prep-overview").get_by_text("固定原音审核版本",exact=False)
            expect(summary_refs).to_have_count(2 if series else 1)
            for ref in summary_refs.all():expect(ref).to_be_visible()
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            form.get_by_role("button",name="保存备课草稿").click()
            expect(form.get_by_text("备课草稿已保存",exact=False)).to_be_visible()
            draft=ctx.request.get(base+"/unit-sources/"+pair["id"]+"/draft").json()["draft"]
            if series:
                selections=draft["unit_media"][0]["transcripts"]
                assert len(selections)==2 and all(set(selection)=={"id","digest"} for selection in selections)
                assert "transcript" not in draft["unit_media"][0]
            else:
                selection=draft["unit_media"][0]["transcript"]
                assert set(selection)=={"id","digest"}
            assert "receipt" not in str(draft)
            assert "scenes" not in draft["unit_media"][0] and "captions" not in draft["unit_media"][0]
            form=open_form();go("原书共读")
            form.get_by_text("加入家庭补充图片 / 视频",exact=False).click()
            form.get_by_text("Momo 原音转写陪学",exact=False).click()
            click("重新核对固定原音")
            expect(form.get_by_text("This is a ball. Listen carefully.",exact=True)).to_be_visible()
            approved_audio=form.get_by_label("固定审核原音")
            assert approved_audio.count()==(2 if series else 1)
            approved_src=approved_audio.first.get_attribute("src")
            if series:
                assert approved_audio.nth(0).get_attribute("preload")=="none" and approved_audio.nth(1).get_attribute("preload")=="none"
                second_response=ctx.request.get(origin+approved_audio.nth(1).get_attribute("src"))
                assert second_response.status==200,second_response.text()
                approved_second=second_response.body()
                assert approved_second.startswith(b"RIFF")
            else:
                assert approved_audio.get_attribute("preload")=="none"
            first_response=ctx.request.get(origin+approved_src)
            assert first_response.status==200,first_response.text() if first_response.status!=200 else ""
            approved_bytes=first_response.body()
            assert approved_bytes.startswith(b"RIFF")
            probe_ranges(approved_src,approved_bytes)
            go("原练习册")
            expect(form.get_by_label("我核对了练习册实际题号、原文与提示。")).not_to_be_checked()
            form.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            go("核对并准备")
            expect(form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。")).not_to_be_checked()
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            form.get_by_role("button",name="准备原书与练习册课堂").click()
            expect(page.get_by_role("button",name="确认课程",exact=True)).to_be_visible(timeout=25000)
            page.get_by_text("预览课堂内容",exact=True).click()
            expect(page.get_by_role("region",name="家庭补充素材来源")).to_contain_text("This is a ball. Listen carefully.")
            click("确认课程")
            expect(page.get_by_role("button",name="创建孩子的学习档案")).to_be_visible()
            learner=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic caption learner","consent":True}).json()["id"]
            page.reload()
            page.get_by_label("课程来源").select_option("reader")
            page.get_by_role("button",name="开始上课",exact=True).click()
            read=page.get_by_role("button",name="读完这一页，继续")
            expect(read).to_be_enabled()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            url=origin+"/api/classrooms/"+sid
            step1="w-unit-media-1-1" if series else "w-unit-media-1"
            cue_url=url+"/source-unit-voice/"+step1
            assert ctx.request.get(cue_url).status==404
            page.route(cue_url,lambda route:route.fulfill(status=429,body="{}"))
            read.click()
            expect(page.get_by_text("固定原音暂不可用",exact=False)).to_be_visible()
            assert page.get_by_text("This is a ball. Listen carefully.",exact=True).count()==0
            next_media=page.get_by_role("button",name="看完了，继续原书课堂")
            expect(next_media).to_be_disabled()
            page.unroute(cue_url)
            click("重试核对原音")
            card=page.get_by_role("region",name="Momo 核对后原音陪学")
            expect(card.get_by_text("This is a ball. Listen carefully.",exact=True)).to_be_visible()
            assert page.locator(".teacher-owl").count()==1
            notes=ctx.request.get(cue_url).json()
            assert notes["track"]==2 and notes["start_ms"]==0 and notes["end_ms"]==5000
            assert notes["cues"][0]["text"]=="This is a ball. Listen carefully."
            assert notes["cues"][0]["text"] not in ctx.request.get(url).text()
            player=page.get_by_label("家庭原素材")
            assert player.evaluate("(el)=>el.tagName==='AUDIO' && Math.abs(el.duration-5)<.01")
            if series:
                expect(card.get_by_text("原音第 1 / 2 段",exact=True)).to_be_visible()
                assert ctx.request.get(url+"/source-unit-voice/w-unit-media-1-2").status==404
            original=ctx.request.get(url+"/source-media?step_id="+step1)
            assert original.headers.get("content-type")=="audio/wav" and original.body()==approved_bytes
            probe_ranges(url+"/source-media?step_id="+step1,approved_bytes)
            card.locator("article").evaluate("(el)=>el.scrollIntoView({block:'start'})")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-voice-390.png"))
            page.set_viewport_size({"width":320,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            assert card.locator("article").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-voice-320.png"))
            page.set_viewport_size({"width":390,"height":844})
            click("定位选段原音")
            click("听 Momo 读转写")
            page.wait_for_function("workbookSpeech.includes('This is a ball. Listen carefully.')")
            # Native seek and a real user tap on the existing audio play control.
            player.evaluate("(el)=>{el.currentTime=2;el.playbackRate=4;}")
            page.wait_for_function("Array.from(document.querySelectorAll('audio')).some(a=>a.getAttribute('aria-label')==='家庭原素材' && a.currentTime>=1.99)")
            player.click(position={"x":25,"y":25})
            page.wait_for_function("Array.from(document.querySelectorAll('audio')).some(a=>a.getAttribute('aria-label')==='家庭原素材' && a.ended)",timeout=20000)
            expect(next_media).to_be_enabled()
            next_media.click()
            if series:
                expect(card.get_by_text("原音第 2 / 2 段",exact=True)).to_be_visible()
                expect(next_media).to_be_disabled()
                expect(card.get_by_text(second_text,exact=True)).to_be_visible()
                assert ctx.request.get(cue_url).status==404
                assert ctx.request.get(url+"/source-media?step_id="+step1).status==404
                second_url=url+"/source-media?step_id=w-unit-media-1-2"
                assert ctx.request.get(second_url).body()==approved_second and approved_second!=approved_bytes
                probe_ranges(second_url,approved_second)
                page.reload()
                expect(card.get_by_text(second_text,exact=True)).to_be_visible()
                expect(next_media).to_be_disabled()
                player=page.get_by_label("家庭原素材")
                player.evaluate("(el)=>{el.playbackRate=4;return el.play()}")
                page.wait_for_function("Array.from(document.querySelectorAll('audio')).some(a=>a.getAttribute('aria-label')==='家庭原素材' && a.ended)",timeout=20000)
                expect(next_media).to_be_enabled()
                next_media.click()
            expect(page.get_by_role("img",name="原书第 2 页")).to_be_visible()
            assert ctx.request.get(cue_url).status==404
            expect(read).to_be_enabled();read.click();click("选择Blue")
            expect(page.get_by_role("img",name="原练习册第 2 页")).to_be_visible()
            click("我尝试了（未评分）")
            expect(page.get_by_text("已尝试 1 / 1 道原题",exact=False)).to_be_visible()
            assert [e["result"] for e in ctx.request.get(url).json()["evidence"]]==["reading_viewed","media_viewed"]+(["media_viewed"] if series else [])+["reading_viewed","comprehension_correct","workbook_attempted"]
            assert ctx.request.get(origin+"/api/family/learners/"+learner+"/classrooms").json()["rooms"][0]["unit_progress"]["media"]=={"total":2 if series else 1,"viewed":2 if series else 1,"unverified":0}
            if pilot:
                with db.transaction() as connection:
                    assert connection.execute("SELECT count(*) AS n FROM family_source_asr_attempts").fetchone()["n"]==6
                os.environ["STUDY_PILOT_PRIVATE_SOURCE_ASR"]="0"
                assert not ctx.request.get(base+"/private-unit-voice-capability").json()["available"]
            browser.close()
            print(f"PASS actual offline selected video audio track, exact WAV 206/416 browser ranges (TLS={tls}, series={series}, private_pilot={pilot}), native user-gesture seek/play, guardian review and paired draft/reload, 390/320 inline Momo, non-scoring observation and original workbook.")
finally:
    if server:
        server.should_exit=True;thread.join(10)
    if proxy:
        proxy.terminate();proxy.wait(timeout=10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
