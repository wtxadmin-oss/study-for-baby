"""Real offline model, FFmpeg, React, FastAPI and PostgreSQL at mobile width.
Requires explicit synthetic test DB and pinned local whisper.cpp dependency.
"""
import os
import sys
import tempfile
import shutil
import threading
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4
import psycopg
from psycopg import sql
from playwright.sync_api import expect,sync_playwright
import uvicorn
from source_preparation_recovery import recover_preparation

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1" or os.getenv("SFB_REAL_LOCAL_ASR")!="1":
    raise SystemExit("Explicit disposable DB and verified local ASR are required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
for name in ("STUDY_DRAFT_MODEL_KEY","STUDY_WEB_SEARCH_KEY","STUDY_QWEN_SEARCH_KEY","STUDY_VOLCENGINE_SPEECH_API_KEY",
             "STUDY_MEDIA_SPEECH_URL","STUDY_MEDIA_VISION_URL","STUDY_DIALOGUE_URL","STUDY_TTS_STORAGE","STUDY_OPEN_LIBRARY_SEARCH"):
    os.environ.pop(name,None)
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-local-transcript-editor"
import ai_draft
ai_draft._configuration=lambda:None
import family_narration
def forbidden(*args,**kwargs):
    raise AssertionError("No provider use permitted.")
family_narration.prepare_narration=forbidden
from store import PostgreSQL
from main import create_app
from test_family_transcript import synthetic_speech,long_speech
from test_timed_lesson import multi_speech
from family_transcript import configuration
assert configuration()
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="asr_browser_"+uuid4().hex
origin="http://127.0.0.1:18071"
with psycopg.connect(dsn) as db:
    db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        selected=os.getenv("SFB_LONG_ASR_BROWSER")=="1"
        extended=os.getenv("SFB_MULTI_ASR_BROWSER")=="1"
        native_fixture=os.getenv("SFB_SYNTHETIC_TRANSCRIPT_WAV")
        if native_fixture and not (selected or extended):
            speech=tmp/"speech.wav"
            shutil.copyfile(native_fixture,speech)
        else:
            speech=multi_speech(tmp) if extended else long_speech(tmp) if selected else synthetic_speech(tmp)
        storage=tmp/"media";storage.mkdir()
        os.environ["STUDY_FAMILY_MEDIA_STORAGE"]=str(storage)
        db=PostgreSQL(dsn,schema);db.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18071,log_level="warning",access_log=False))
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
            requests=[]
            ctx.on("request",lambda req:requests.append(req.url))
            ctx.add_init_script("""(() => {
              const state=window.asrSpeech={spoken:[]};
              window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
              Object.defineProperty(window,'speechSynthesis',{value:{
                getVoices:()=>[{localService:true,lang:'en-US'}],cancel(){},
                speak(line){state.spoken.push(line.text);line.onstart?.();setTimeout(()=>line.onend?.(),10);}
              }});
            })()""")
            page=ctx.new_page();page.set_default_timeout(30000)
            def click(name):page.get_by_role("button",name=name,exact=True).click()
            key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page.goto(origin+"/?mode=family")
            page.get_by_label("家长凭证").fill(key);click("家长登录")
            click("我的素材");page.get_by_label("选择视频、音频或图片").set_input_files(str(speech));click("上传私有媒体")
            expect(page.get_by_role("heading",name=speech.name,exact=True)).to_be_visible()
            click("我的教材");page.get_by_label("课程来源").select_option("media")
            panel=page.get_by_role("region",name="按本地转写编课")
            panel.get_by_role("button",name="检查本地转写能力与音轨").click()
            panel.get_by_label("选择原音轨").select_option("0")
            if selected:
                panel.get_by_label("开始时间（秒）").fill("95")
                panel.get_by_label("结束时间（秒）").fill("103")
                expect(panel.get_by_text("所选 8.000 秒",exact=False)).to_be_visible()
                panel.get_by_role("button",name="本地转写所选原音片段").click()
            else:
                panel.get_by_role("button",name="本地转写完整短音频").click()
            expect(panel.get_by_text("离线模型生成",exact=False)).to_be_visible(timeout=120000)
            if not extended:expect(panel.get_by_text("离线模型生成 2 段候选转写",exact=False)).to_be_visible()
            first=panel.get_by_role("group",name="理解检查（审核转写依据）")
            second=panel.get_by_role("group",name="课后补充练习（不同转写依据）")
            def index(word):
                option=first.locator("option").filter(has_text=word).first
                expect(option).to_have_count(1)
                return option.get_attribute("value")
            first.get_by_label("依据转写").select_option(index("table") if extended else "0")
            second.get_by_label("依据转写").select_option(index("chair") if extended else "1")
            if extended:
                panel.get_by_role("button",name="添加理解检查",exact=True).click()
                group=panel.get_by_role("group",name="补充理解检查 2")
                group.get_by_label("依据转写").select_option(index("window"))
                expect(group.get_by_label("正确选项（必须在该语音转写中）")).to_have_value("window")
                panel.get_by_text("补充带读段落（不出题）",exact=True).click()
                panel.get_by_label("选择补充带读段").select_option(index("sun"))
                click("加入带读")
                panel.get_by_label("带读段落校对文字").fill("The sun is shining brightly!")
            expect(first.get_by_label("正确选项（必须在该语音转写中）")).to_have_value("table")
            expect(second.get_by_label("正确选项（必须在该语音转写中）")).to_have_value("chair")
            expect(first).to_contain_text("the book is on the table",ignore_case=True)
            expect(second).to_contain_text("the ball is under the chair",ignore_case=True)
            audio=panel.locator("audio")
            page.wait_for_function("document.querySelector('audio[aria-label=核对原音频]').readyState>=1")
            second.get_by_role("button",name="定位原音频段").click()
            assert audio.evaluate("el=>el.paused&&el.currentTime>"+str(99 if selected else 4))
            prepare=panel.get_by_role("button",name="准备转写共学课堂")
            expect(prepare).to_be_disabled()
            approval=panel.get_by_label("我有权使用该素材，已逐段听原音核对所有所选转写、时间和答案；校对后的文字用于编课。" if extended else "我有权使用该素材，已听原音核对两段转写、时间和答案；校对后的文字用于编课。")
            approval.check();expect(prepare).to_be_enabled()
            corrected="The book is on the table!" if extended else "The book is on the table."
            correction=first.get_by_label("听原音校对后的文字")
            if correction.input_value()==corrected:
                corrected="The book is on the table"+("." if extended else "!")
            correction.fill(corrected)
            expect(approval).not_to_be_checked();expect(prepare).to_be_disabled()
            expect(first.get_by_label("英语问题")).to_have_value("")
            first.get_by_label("英语问题").fill("Where is the book?")
            first.get_by_label("正确选项（必须在该语音转写中）").fill("table")
            first.get_by_label("其他选项（不在该语音转写中）").fill("chair")
            recover_preparation(page,origin,panel,prepare,approval)
            expect(page.get_by_role("button",name="确认课程")).to_be_visible(timeout=30000)
            page.get_by_text("预览课堂内容",exact=True).click()
            audit=page.get_by_role("region",name="已固定的转写校对记录")
            expect(audit).to_contain_text("家长已校对")
            expect(audit).to_contain_text("模型原稿：the book is on the table",ignore_case=True)
            expect(audit).to_contain_text("课堂使用："+corrected)
            if extended:
                expect(audit).to_contain_text("The sun is shining brightly!")
                expect(page.get_by_role("region",name="补充带读依据")).to_contain_text("The sun is shining brightly!")
            click("确认课程")
            click("创建孩子的学习档案");page.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic ASR learner")
            page.get_by_label("我同意保留此档案的课堂事件和复习记录。").check();click("保存新档案")
            click("我的教材");click("开始上课")
            expect(page.get_by_role("heading",name="和 Momo 看原素材")).to_be_visible()
            teaching=page.get_by_role("region",name="Momo 核对后的转写带读")
            expect(teaching).to_contain_text(corrected)
            expect(teaching).to_contain_text("the ball is under the chair",ignore_case=True)
            if extended:
                expect(teaching).to_contain_text("The sun is shining brightly!")
                expect(teaching).to_contain_text("window")
                click("听 Momo 读第 2 句")
                page.wait_for_function("asrSpeech.spoken.includes('The sun is shining brightly!')")
            click("听 Momo 读第 1 句")
            page.wait_for_function("(text)=>asrSpeech.spoken.includes(text)",arg=corrected)
            audio=page.locator("audio[aria-label=家庭原素材]")
            assert audio.evaluate("el=>el.paused")
            if selected:
                expect(page.get_by_text("本课只学习原素材 95.000–103.000 秒选段",exact=False)).to_be_visible()
                assert audio.evaluate("el=>el.currentTime>=95")
                expect(page.get_by_role("button",name="看完了，继续练习")).to_be_disabled()
                audio.evaluate("el=>{el.currentTime=95;el.playbackRate=4;return el.play()}")
            else:
                audio.evaluate("el=>{el.currentTime=0;el.playbackRate=4;return el.play()}")
            expect(page.get_by_role("button",name="看完了，继续练习")).to_be_enabled(timeout=12000)
            if selected:
                assert audio.evaluate("el=>el.paused&&el.currentTime>=102.9&&el.currentTime<=103.05&&!el.ended")
            click("看完了，继续练习")
            expect(teaching).to_have_count(0)
            expect(page.get_by_role("button",name="选择table")).to_be_visible()
            click("选择table")
            expect(page.get_by_role("complementary",name="本题转写依据")).to_contain_text(corrected)
            if extended:
                expect(page.get_by_role("button",name="选择window")).to_be_visible()
                click("选择window")
                expect(page.get_by_role("complementary",name="本题转写依据")).to_contain_text("window")
            click("选择chair")
            expect(page.get_by_role("complementary",name="本题转写依据")).to_contain_text("the ball is under the chair",ignore_case=True)
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            room=ctx.request.get(origin+"/api/classrooms/"+sid).json()
            assert [e["result"] for e in room["evidence"]]==["media_viewed","comprehension_correct",*(["comprehension_correct"] if extended else []),"exercise_correct"]
            assert room["timed_source_kind"]=="transcript" and "caption_teaching" not in room
            assert not any("/narration/" in url for url in requests)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            browser.close()
            print(f"PASS actual whisper.cpp CPU English recognition, 390px audio track/receipt/guardian review, original audio, {4 if extended else 2} pinned cue cards, local speech, independent questions and source feedback")
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
