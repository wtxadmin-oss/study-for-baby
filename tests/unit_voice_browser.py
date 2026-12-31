"""Actual offline reviewed original speech companion in paired original-unit classroom."""
import os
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
origin="http://127.0.0.1:18092"
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["STUDY_READING_STORAGE"]=tmp
        os.environ["STUDY_FAMILY_MEDIA_STORAGE"]=str(Path(tmp)/"owned-media")
        db=PostgreSQL(dsn,schema);db.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18092,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health",timeout=1).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("API failed to start.")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=["--no-sandbox"])
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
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
            key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page.goto(origin+"/?mode=family")
            page.get_by_label("家长凭证").fill(key);click("家长登录")
            expect(page.get_by_role("region",name="家庭教材架")).to_be_visible()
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
            click("本机转写选段")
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
            go("原练习册")
            group=form.get_by_role("group",name="原练习册第 1 题",exact=True)
            group.get_by_label("练习册 PDF 页码").fill("2")
            group.get_by_label("原题编号与短语（从该页复制）").fill("2 Draw a door.")
            group.get_by_label("Momo 的一条英语提示（家长核对）").fill("Take your time.")
            group.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            go("核对并准备")
            form.get_by_text("查看原页顺序与所有题目",exact=True).click()
            expect(form.locator(".sfb-prep-overview").get_by_text("固定原音审核版本",exact=False)).to_be_visible()
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            form.get_by_role("button",name="保存备课草稿").click()
            expect(form.get_by_text("备课草稿已保存",exact=False)).to_be_visible()
            draft=ctx.request.get(base+"/unit-sources/"+pair["id"]+"/draft").json()["draft"]
            selection=draft["unit_media"][0]["transcript"]
            assert set(selection)=={"id","digest"} and "receipt" not in str(draft)
            assert "scenes" not in draft["unit_media"][0] and "captions" not in draft["unit_media"][0]
            form=open_form();go("原书共读")
            form.get_by_text("加入家庭补充图片 / 视频",exact=False).click()
            form.get_by_text("Momo 原音转写陪学",exact=False).click()
            click("重新核对固定原音")
            expect(form.get_by_text("This is a ball. Listen carefully.",exact=True)).to_be_visible()
            assert form.get_by_label("固定审核原音").count()==1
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
            cue_url=url+"/source-unit-voice/w-unit-media-1"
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
            original=ctx.request.get(url+"/source-media?step_id=w-unit-media-1")
            assert original.headers.get("content-type")=="audio/wav" and original.body().startswith(b"RIFF")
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
            player.evaluate("(el)=>{el.playbackRate=8;return el.play()}")
            page.wait_for_function("document.querySelector('audio[aria-label=\\\"家庭原素材\\\"]')?.ended",timeout=20000)
            expect(next_media).to_be_enabled()
            next_media.click()
            expect(page.get_by_role("img",name="原书第 2 页")).to_be_visible()
            assert ctx.request.get(cue_url).status==404
            expect(read).to_be_enabled();read.click();click("选择Blue")
            expect(page.get_by_role("img",name="原练习册第 2 页")).to_be_visible()
            click("我尝试了（未评分）")
            expect(page.get_by_text("已尝试 1 / 1 道原题",exact=False)).to_be_visible()
            assert [e["result"] for e in ctx.request.get(url).json()["evidence"]]==["reading_viewed","media_viewed","reading_viewed","comprehension_correct","workbook_attempted"]
            assert ctx.request.get(origin+"/api/family/learners/"+learner+"/classrooms").json()["rooms"][0]["unit_progress"]["media"]=={"total":1,"viewed":1,"unverified":0}
            browser.close()
            print("PASS actual offline selected video audio track, guardian review and exact WAV, paired draft/reload, current verified cue retry, 390/320 inline Momo, non-scoring observation and original workbook.")
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
