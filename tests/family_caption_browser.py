"""Actual 390px mobile layout, local captioned video, PostgreSQL and authored classroom.
No external model, speech provider, real child or copyrighted content.
"""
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
    raise SystemExit("Explicit disposable test DB required")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
for name in ("STUDY_DRAFT_MODEL_KEY","STUDY_WEB_SEARCH_KEY","STUDY_QWEN_SEARCH_KEY","STUDY_VOLCENGINE_SPEECH_API_KEY",
             "STUDY_MEDIA_SPEECH_URL","STUDY_MEDIA_VISION_URL","STUDY_DIALOGUE_URL","STUDY_TTS_STORAGE","STUDY_OPEN_LIBRARY_SEARCH"):
    os.environ.pop(name,None)
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-caption-editor-only"
import ai_draft
ai_draft._configuration=lambda:None
import knowledge_web
from knowledge_web import KnowledgeWebError
knowledge_web._request=lambda *args,**kwargs: (_ for _ in ()).throw(KnowledgeWebError("Offline fixture"))
from store import PostgreSQL
from main import create_app
from test_family_caption import caption_fixture
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="caption_browser_"+uuid4().hex
origin="http://127.0.0.1:18070"
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        clip=caption_fixture(tmp)
        media=tmp/"owned";media.mkdir()
        os.environ["STUDY_FAMILY_MEDIA_STORAGE"]=str(media)
        db=PostgreSQL(dsn,schema);db.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18070,log_level="warning",access_log=False))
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
            # Explicit synthetic device speech, not a real ASR/TTS provider.
            ctx.add_init_script("""(() => {
              const state=window.captionSpeech={spoken:[]};
              window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
              Object.defineProperty(window,'speechSynthesis',{value:{
                getVoices:()=>[{localService:true,lang:'en-US'}],cancel(){},
                speak(line){state.spoken.push(line.text);line.onstart?.();setTimeout(()=>line.onend?.(),10);}
              }});
            })()""")
            page=ctx.new_page();page.set_default_timeout(20000)
            def click(name):page.get_by_role("button",name=name,exact=True).click()
            key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page.goto(origin+"/?mode=family");page.get_by_label("家长凭证").fill(key);click("家长登录")
            click("我的素材");page.get_by_label("选择视频、音频或图片").set_input_files(str(clip));click("上传私有媒体")
            expect(page.get_by_role("heading",name=clip.name,exact=True)).to_be_visible()
            click("我的教材");page.get_by_label("课程来源").select_option("media")
            panel=page.get_by_role("region",name="按原字幕编课")
            panel.get_by_role("button",name="检查文字字幕轨").click()
            panel.get_by_label("选择原字幕轨").select_option("1")
            panel.get_by_role("button",name="提取完整字幕轨").click()
            expect(panel.get_by_text("提取 2 条字幕",exact=False)).to_be_visible()
            expect(panel.get_by_text("3.50 / 32.00 秒",exact=False)).to_be_visible()
            first=panel.get_by_role("group",name="理解检查（审核字幕依据）")
            second=panel.get_by_role("group",name="课后补充练习（不同字幕依据）")
            first.get_by_label("依据字幕").select_option("0")
            second.get_by_label("依据字幕").select_option("1")
            expect(first.get_by_label("正确选项（必须在该字幕中）")).to_have_value("blue")
            expect(second.get_by_label("正确选项（必须在该字幕中）")).to_have_value("the green boat")
            page.wait_for_function("document.querySelector('video[aria-label=核对原视频]').readyState>=1")
            second.get_by_role("button",name="定位原字幕段").click()
            assert panel.locator("video").evaluate("el=>el.currentTime")>=29.4
            assert panel.locator("video").evaluate("el=>el.paused")
            prepare=panel.get_by_role("button",name="准备字幕共学课堂");expect(prepare).to_be_disabled()
            panel.get_by_label("我有权使用该素材，已核对字幕时间、原视频和两道题的答案。").check();prepare.click()
            expect(page.get_by_role("button",name="确认课程")).to_be_visible();click("确认课程")
            click("创建孩子的学习档案");page.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic caption learner")
            page.get_by_label("我同意保留此档案的课堂事件和复习记录。").check();click("保存新档案")
            click("我的教材");click("开始上课")
            expect(page.get_by_role("heading",name="和 Momo 看原素材")).to_be_visible()
            video=page.locator("video[aria-label=家庭原素材]")
            page.wait_for_function("document.querySelector('video[aria-label=家庭原素材]').readyState>=1")
            video.evaluate("el=>{el.playbackRate=8;return el.play()}")
            expect(page.get_by_role("button",name="看完了，继续练习")).to_be_enabled(timeout=12000);click("看完了，继续练习")
            expect(page.get_by_text("What color is the kite in the caption?",exact=True)).to_be_visible()
            expect(page.get_by_role("complementary",name="本题字幕依据")).to_have_count(0)
            page.wait_for_function("captionSpeech.spoken.includes('What color is the kite in the caption?')")
            click("选择red")
            expect(page.get_by_role("complementary",name="本题字幕依据")).to_contain_text("This is a blue kite.")
            expect(page.get_by_text("What does the caption ask you to find?",exact=True)).to_be_visible()
            page.reload()
            expect(page.get_by_role("complementary",name="本题字幕依据")).to_contain_text("This is a blue kite.")
            click("选择the green boat")
            expect(page.get_by_role("complementary",name="本题字幕依据")).to_contain_text("29.500–31.000")
            expect(page.get_by_role("complementary",name="本题字幕依据")).to_contain_text("Now find the green boat.")
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            room=ctx.request.get(origin+"/api/classrooms/"+sid).json()
            assert [e["result"] for e in room["evidence"]]==["media_viewed","comprehension_other","exercise_correct"]
            assert not any("/narration/" in url for url in requests)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            browser.close()
            print("PASS 390px actual caption track selection, late cue seek, guardian review, original playback, exact questions and timed feedback, local speech, refresh preserves evidence")
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
