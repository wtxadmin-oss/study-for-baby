"""Actual 390px mobile layout, reviewed silent video frames, PostgreSQL and authored classroom.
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
from source_preparation_recovery import recover_preparation
from visual_draft_browser import exercise_visual_draft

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
from test_family_scenes import scene_fixture
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="scene_browser_"+uuid4().hex
origin="http://127.0.0.1:18070"
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        clip=scene_fixture(tmp)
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
            panel=page.get_by_role("region",name="按原视频画面编课")
            panel.get_by_text("按原视频画面编课（无字幕也可以）",exact=True).click()
            panel.get_by_role("button",name="添加画面理解检查").click()
            for group_name,at,color in [("画面理解检查 1","0.2","red"),("画面理解检查 2","1.2","green"),("课后练习（不同画面）","2.2","blue")]:
                group=panel.get_by_role("group",name=group_name)
                group.get_by_label("视频位置（秒）").fill(at)
                group.get_by_role("button",name="提取并核对画面").click()
                expect(group.get_by_role("img",name="提取的原视频画面")).to_be_visible()
                group.get_by_label("家长审核的英文画面描述").fill("The "+color+" screen is visible.")
                group.get_by_label("理解问题").fill("What color is screen "+at+"?")
                group.get_by_label("正确选项（出现在审核描述中）").fill(color)
                group.get_by_label("干扰选项（不出现在审核描述中）").fill("yellow")
            exercise_visual_draft(page,browser,origin,key,panel,"scene")
            prepare=panel.get_by_role("button",name="准备画面共学课堂")
            expect(prepare).to_be_disabled()
            approval=panel.get_by_label("我有权使用该家庭视频",exact=False)
            recover_preparation(page,origin,panel,prepare,approval)
            expect(page.get_by_role("button",name="确认课程")).to_be_visible();click("确认课程")
            click("创建孩子的学习档案");page.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic scene learner")
            page.get_by_label("我同意保留此档案的课堂事件和复习记录。").check();click("保存新档案")
            click("我的教材");click("开始上课")
            teaching=page.get_by_role("region",name="Momo 审核画面带学")
            expect(teaching).to_be_visible()
            expect(teaching.get_by_text("The red screen is visible.",exact=True)).to_be_visible()
            click("听 Momo 描述画面")
            page.wait_for_function("captionSpeech.spoken.includes('The red screen is visible.')")
            video=page.locator("video[aria-label=家庭原素材]")
            video.evaluate("el=>{el.currentTime=0;el.playbackRate=2;return el.play()}")
            expect(page.get_by_text("原素材已显示或播放到结束。",exact=False)).to_be_visible()
            expect(page.get_by_role("button",name="看完了，继续练习")).to_be_disabled()
            click("下一张画面")
            expect(teaching.get_by_text("The green screen is visible.",exact=True)).to_be_visible()
            click("下一张画面")
            expect(teaching.get_by_text("The blue screen is visible.",exact=True)).to_be_visible()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            assert ctx.request.get(origin+"/api/classrooms/"+sid).json()["evidence"]==[]
            # Only original media plus all reviewed frame loads permits continue.
            expect(page.get_by_role("button",name="看完了，继续练习")).to_be_enabled()
            click("看完了，继续练习")
            expect(teaching).to_have_count(0)
            expect(page.get_by_text("What color is screen 0.2?",exact=True)).to_be_visible()
            expect(page.get_by_role("complementary",name="本题画面依据")).to_have_count(0)
            click("选择yellow")
            recap=page.get_by_role("complementary",name="本题画面依据")
            expect(recap).to_contain_text("The red screen is visible.")
            recap.get_by_role("img",name="家长审核的原视频画面").wait_for()
            page.wait_for_function("document.querySelector('.reviewed-scene img').naturalWidth>0")
            expect(page.get_by_text("The green screen is visible.",exact=True)).to_have_count(0)
            page.reload()
            expect(recap).to_contain_text("The red screen is visible.")
            click("选择green")
            expect(recap).to_contain_text("The green screen is visible.")
            click("选择blue")
            expect(recap).to_contain_text("The blue screen is visible.")
            room=ctx.request.get(origin+"/api/classrooms/"+sid).json()
            assert [e["result"] for e in room["evidence"]]==["media_viewed","comprehension_other","comprehension_correct","exercise_correct"]
            assert not any("/narration/" in url for url in requests)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            # A subsequent classroom may skip missing media, never score it.
            learner=ctx.request.get(origin+"/api/family/learners").json()["learners"][0]["id"]
            path=origin+f"/api/family/learners/{learner}"
            new=ctx.request.post(path+"/classrooms",data={"course_id":room["course"]["course_id"]}).json()
            original=next(p for p in media.rglob("*") if p.is_file());held=tmp/"held";original.rename(held)
            try:
                page.goto(origin+"/?mode=family")
                page.evaluate("(sid)=>sessionStorage.setItem('study-for-baby-s04',sid)",new["session_id"])
                page.goto(origin+"/")
                expect(page.get_by_role("alert").filter(has_text="原素材暂不可用")).to_be_visible()
                click("结束本次课堂（画面未验证）")
                expect(page.get_by_text("本次未完成的画面理解题保持未验证",exact=False)).to_be_visible()
                assert ctx.request.get(origin+"/api/classrooms/"+new["session_id"]).json()["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
            finally:held.rename(original)
            browser.close()
            print("Reviewed original video frames: actual local decode, 390px guardian/learner/independent exam and missing-source skip PASS")

finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
