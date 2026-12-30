"""Actual 390px original-workbook audio, using only synthetic private media."""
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
from test_workbook_audio import wav_bytes
from test_private_reading import pdf_bytes

dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="workbook_audio_browser_"+uuid4().hex
origin="http://127.0.0.1:18073"
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["STUDY_READING_STORAGE"]=tmp
        os.environ["STUDY_FAMILY_MEDIA_STORAGE"]=str(Path(tmp)/"owned-media")
        db=PostgreSQL(dsn,schema);db.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18073,log_level="warning",access_log=False))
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
                Object.defineProperty(window,'speechSynthesis',{value:{getVoices:()=>[{localService:true,lang:'en-US'}],cancel(){},speak(line){workbookSpeech.push(line.text);line.onstart?.();setTimeout(()=>line.onend?.(),10);}}});})()""")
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
            pupil=upload_reader("Synthetic original pupil",["Unit 1 Our new school. Track P1.","A blue door. Track P2."])
            workbook=upload_reader("Synthetic original workbook",["Unit 1 Our new school","2 Listen. Track 1.01.","3 Listen. Track 1.02.","4 Draw a door."])
            data=wav_bytes(1000,3)
            def upload_audio(content):
                r=ctx.request.post(base+"/media",multipart={"file":{"name":"track.wav","mimeType":"audio/wav","buffer":content}})
                assert r.status==201,r.text()
                return r.json()["id"]
            exact=upload_audio(data);other=upload_audio(wav_bytes(2000,3))
            def role(reader,isbn,last):
                return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                    "first_page":1,"last_page":last,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
            r=ctx.request.post(base+"/unit-sources",data={"unit_number":1,"unit_title":"Our new school",
                  "pupil_book":role(pupil,"9781009810029",2),"activity_book":role(workbook,"9781009810081",4)})
            assert r.status==201,r.text()
            page.reload();page.get_by_label("课程来源").select_option("reader")
            page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
            click("核验固定版本")
            form=page.get_by_role("form",name="原书与原练习册课堂")
            form.get_by_role("button",name="展开全部（高级）").click()
            for label,value in [("本次原页学习目标","Learn a classroom object."),
                ("理解题 PDF 页码","2"),("理解题英语问题","What color is the door?"),
                ("理解题正确选项","Blue"),("理解题其他选项","Red"),("理解题原页证据","blue door")]:
                form.get_by_label(label,exact=True).fill(value)
            form.get_by_text("学生用书原音（按原页选择，可选）",exact=True).click()
            for n,asset in [(1,other),(2,None)]:
                group=form.get_by_role("group",name=f"学生用书 PDF 第 {n} 页",exact=True)
                group.get_by_label("本页需要原版音频").check()
                group.get_by_label("学生用书印刷音轨标识").fill(f"Track P{n}")
                if asset:group.get_by_label("学生用书对应原音").select_option(asset)
            for index,physical,task,track,asset in [(1,2,"2 Listen.","Track 1.01",exact),
                (2,3,"3 Listen.","Track 1.02",None),(3,4,"4 Draw a door.",None,None)]:
                if index!=1:
                    form.get_by_role("button",name="添加下一道原题").click()
                group=form.get_by_role("group",name=f"原练习册第 {index} 题",exact=True)
                group.get_by_label("练习册 PDF 页码").fill(str(physical))
                group.get_by_label("原题编号与短语（从该页复制）").fill(task)
                group.get_by_label("Momo 的一条英语提示（家长核对）").fill("Take your time.")
                if track:
                    group.get_by_label("这道原题需要原版音频").check()
                    group.get_by_label("原页印刷音轨标识").fill(track)
                    if asset:
                        group.get_by_label("已拥有的对应原音").select_option(other)
                        group.get_by_label("已拥有的对应原音").select_option(asset)
                        expect(group.get_by_label("试听已选原音")).to_be_visible()
                group.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            form.get_by_role("button",name="准备原书与练习册课堂").click()
            expect(page.get_by_role("button",name="确认课程",exact=True)).to_be_visible(timeout=25000)
            page.get_by_text("预览课堂内容",exact=True).click()
            audio_sources=page.get_by_role("region",name="原练习册音频来源")
            expect(audio_sources).to_contain_text("Track 1.01 · 原音固定 SHA-256")
            expect(audio_sources).to_contain_text("Track 1.02 · 原音未提供（未验证）")
            click("确认课程")
            learner=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic audio learner","consent":True}).json()["id"]
            page.reload()
            click("开始上课")
            page.wait_for_function("sessionStorage.getItem('study-for-baby-s04') !== null")
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            url=origin+"/api/classrooms/"+sid
            reading=page.get_by_role("button",name="读完这一页，继续")
            expect(reading).to_be_disabled()
            assert ctx.request.get(url+"/pupil-audio/w-read-1").body()==wav_bytes(2000,3)
            click("播放学生用书原音")
            click("停止学生用书原音")
            expect(reading).to_be_disabled()
            click("播放学生用书原音")
            expect(reading).to_be_enabled(timeout=15000)
            page.reload()
            expect(reading).to_be_enabled()
            click("读完这一页，继续")
            expect(reading).to_be_disabled()
            click("跳过学生用书原音（未验证）")
            click("读完这一页，继续");click("选择Blue")
            expect(page.get_by_role("img",name="原练习册第 2 页")).to_be_visible()
            evidence=[e["result"] for e in ctx.request.get(url).json()["evidence"]]
            assert evidence==["pupil_audio_completed","reading_viewed","pupil_audio_unavailable","reading_viewed","comprehension_correct"],evidence
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            url=origin+"/api/classrooms/"+sid
            def room():return ctx.request.get(url).json()
            attempt=page.get_by_role("button",name="我尝试了（未评分）")
            expect(attempt).to_be_disabled()
            assert ctx.request.get(url+"/workbook-audio/w-workbook-1").body()==data
            click("播放原音")
            expect(page.get_by_role("button",name="停止原音")).to_be_visible()
            click("停止原音")
            expect(attempt).to_be_disabled()
            assert not any(e["result"]=="workbook_audio_completed" for e in room()["evidence"])
            click("播放原音")
            expect(page.get_by_text("原音已完整播放",exact=False)).to_be_visible(timeout=12000)
            assert room()["phase"]=="w-workbook-1" and room()["evidence"][-1]["result"]=="workbook_audio_completed"
            page.reload()
            expect(attempt).to_be_enabled()
            click("我尝试了（未评分）")
            expect(page.get_by_text("对应原音未提供或固定文件不可用。本题只能跳过（未验证）。")).to_be_visible()
            expect(attempt).to_be_disabled()
            click("跳过或无法打开（未验证）")
            expect(page.get_by_role("img",name="原练习册第 4 页")).to_be_visible()
            click("我尝试了（未评分）")
            expect(page.get_by_text("已尝试 2 / 3 道原题",exact=False)).to_be_visible()
            assert [e["result"] for e in room()["evidence"]][-5:]==["comprehension_correct","workbook_audio_completed","workbook_attempted","workbook_unavailable","workbook_attempted"]
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            browser.close()
            print("PASS real original WAV playback, same-name selection, cancelled playback, separate committed observation, reload, missing track unverified, next paper activity and 390px layout")
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
