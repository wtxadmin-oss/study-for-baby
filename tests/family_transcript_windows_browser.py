"""Real offline model, FFmpeg, React, FastAPI and PostgreSQL at mobile width.
Requires explicit synthetic test DB and pinned local whisper.cpp dependency.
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
from test_transcript_windows import original_windows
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
        speech=original_windows(tmp)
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
            panel.get_by_label("开始时间（秒）").fill("0")
            panel.get_by_label("结束时间（秒）").fill("5")
            panel.get_by_label("选择多个不连续原音选段").check()
            extra=panel.get_by_role("group",name="额外原音选段 2")
            extra.get_by_label("开始时间（秒）").fill("95")
            extra.get_by_label("结束时间（秒）").fill("100")
            panel.get_by_role("button",name="本地转写多个原音选段").click()
            expect(panel.get_by_role("region",name="逐段核对已固定原音")).to_be_visible(timeout=120000)
            for i in [1,2]:
                click("载入并核对原音选段 "+str(i))
                track=panel.get_by_label("核对原音选段 "+str(i),exact=True)
                expect(track).to_be_visible()
                track.evaluate("el=>new Promise((resolve,reject)=>{if(el.readyState>=1)resolve();else{el.onloadedmetadata=resolve;el.onerror=reject;}})")
                assert abs(track.evaluate("el=>el.duration")-5)<.05
            first=panel.get_by_role("group",name="理解检查（审核转写依据）")
            second=panel.get_by_role("group",name="课后补充练习（不同转写依据）")
            def select(group,word):
                option=group.locator("option").filter(has_text=word).first
                expect(option).to_have_count(1)
                group.get_by_label("依据转写").select_option(option.get_attribute("value"))
            select(first,"ball")
            select(second,"red")
            for group,q,answer,alternate in [(first,"What is this?","ball","tree"),(second,"What color?","red","green")]:
                group.get_by_label("英语问题").fill(q)
                group.get_by_label("正确选项（必须在该语音转写中）").fill(answer)
                group.get_by_label("其他选项（不在该语音转写中）").fill(alternate)
            if os.getenv("SFB_TRANSCRIPT_DRAFT_BROWSER")=="1":
                # First device saves an unfinished edit and loses its committed response.
                first.get_by_label("听原音校对后的文字").fill("This is a ball")
                first.get_by_label("英语问题").fill("Temporary question")
                first.get_by_label("正确选项（必须在该语音转写中）").fill("")
                save=panel.get_by_role("button",name="保存转写备课草稿")
                paths=[]
                def lose(route):
                    if route.request.method=="PUT":
                        response=route.fetch();assert response.status==200,response.text()
                        paths.append(route.request.url);assert "proof" not in response.json();route.abort()
                    else:route.continue_()
                pattern="**/transcript-drafts/0/0-5000_95000-100000"
                page.route(pattern,lose);save.click()
                expect(panel.get_by_text("保存结果暂未确认",exact=False)).to_be_visible()
                page.unroute(pattern,lose);save.click()
                expect(panel.get_by_text("已保存转写草稿版本 1")).to_be_visible()
                expect(panel.get_by_label("从已保存的原音选段继续")).to_have_value("0:0-5000_95000-100000")
                # Independent browser can discover the exact saved selection,
                # without typing windows or persisting a signed receipt.
                peer=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
                peer.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
                pp=peer.new_page();pp.goto(origin+"/?mode=family")
                pp.get_by_label("家长凭证").fill(key);pp.get_by_role("button",name="家长登录").click()
                pp.get_by_role("button",name="我的教材").click();pp.get_by_label("课程来源").select_option("media")
                pp_panel=pp.get_by_role("region",name="按本地转写编课")
                pp_panel.get_by_role("button",name="检查本地转写能力与音轨").click()
                pp_panel.get_by_label("从已保存的原音选段继续").select_option("0:0-5000_95000-100000")
                pp_first=pp_panel.get_by_role("group",name="理解检查（审核转写依据）")
                expect(pp_first).to_have_count(0)
                transcribe=pp_panel.get_by_role("button",name="本地转写多个原音选段")
                # Corrupt only the presented digest, not actual signed source.
                def mismatch(route):
                    response=route.fetch();assert response.status==200
                    data=response.json();data["track_sha"]="c"*64
                    route.fulfill(response=response,json=data)
                pp.route("**/combine-transcriptions",mismatch);transcribe.click()
                expect(pp_panel.get_by_text("不会套用旧校对和答案",exact=False)).to_be_visible(timeout=120000)
                expect(pp_first).to_have_count(0)
                pp.unroute("**/combine-transcriptions",mismatch);transcribe.click()
                expect(pp_first.get_by_label("英语问题")).to_have_value("Temporary question",timeout=120000)
                expect(pp_first.get_by_label("听原音校对后的文字")).to_have_value("This is a ball")
                expect(pp_first.get_by_label("正确选项（必须在该语音转写中）")).to_have_value("")
                expect(pp_panel.get_by_role("button",name="准备转写共学课堂")).to_be_disabled()
                pp_first.get_by_label("英语问题").fill("What is this?")
                pp_first.get_by_label("正确选项（必须在该语音转写中）").fill("ball")
                pp_first.get_by_label("其他选项（不在该语音转写中）").fill("tree")
                pp_panel.get_by_role("button",name="保存转写备课草稿").click()
                expect(pp_panel.get_by_text("已保存转写草稿版本 2")).to_be_visible()
                peer.close()
                first.get_by_label("英语问题").fill("Stale edit")
                save.click();expect(panel.get_by_text("草稿或原音凭证已变化",exact=False)).to_be_visible()
                expect(first.get_by_label("英语问题")).to_have_value("Stale edit")
                reload=panel.get_by_role("button",name="读取最新转写草稿")
                page.once("dialog",lambda d:d.dismiss());reload.click()
                expect(first.get_by_label("英语问题")).to_have_value("Stale edit")
                page.once("dialog",lambda d:d.accept());reload.click()
                expect(panel.get_by_text("已保存转写草稿版本 2")).to_be_visible();expect(first).to_have_count(0)
                panel.get_by_role("button",name="本地转写多个原音选段").click()
                expect(first.get_by_label("英语问题")).to_have_value("What is this?",timeout=120000)
                expect(first.get_by_label("正确选项（必须在该语音转写中）")).to_have_value("ball")
                expect(panel.get_by_role("button",name="准备转写共学课堂")).to_be_disabled()
                assert ctx.request.get(paths[0]).json()["revision"]==2
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                page.screenshot(path=os.environ["SFB_TRANSCRIPT_DRAFT_SCREENSHOT"],full_page=True)
                print("PASS draft lost save, cross-device selected windows, changed digest blocked, corrections restored, conflict and explicit review")
            prepare=panel.get_by_role("button",name="准备转写共学课堂")
            expect(prepare).to_be_disabled()
            approval=panel.get_by_label("我有权使用该素材",exact=False)
            recover_preparation(page,origin,panel,prepare,approval)
            expect(page.get_by_role("button",name="确认课程")).to_be_visible(timeout=30000)
            page.get_by_text("预览课堂内容",exact=True).click()
            scope=page.get_by_role("region",name="已固定的原音选段")
            expect(scope).to_contain_text("0.000–5.000 秒")
            expect(scope).to_contain_text("95.000–100.000 秒")
            if os.getenv("SFB_TRANSCRIPT_DRAFT_BROWSER")=="1":
                expect(page.get_by_role("region",name="已固定的转写校对记录")).to_contain_text("家长已校对")
            held=[]
            if os.getenv("SFB_STALE_FAMILY_LOAD")=="1":
                # Publish refresh reads the old empty learner list before
                # its courses request. Release that response AFTER creation.
                def hold_first_refresh(route):
                    if route.request.method=="GET" and not held:
                        response=route.fetch();assert response.ok
                        held.append((route,response))
                    else:route.continue_()
                page.route("**/api/family/courses",hold_first_refresh)
            click("确认课程")
            click("创建孩子的学习档案")
            if os.getenv("SFB_STALE_FAMILY_LOAD")=="1":
                for _ in range(100):
                    if held:break
                    page.wait_for_timeout(25)
                assert held,"publication refresh did not reach held request"
            page.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic learner")
            page.get_by_label("我同意保留此档案的课堂事件和复习记录。").check();click("保存新档案")
            expect(page.get_by_role('button',name='Synthetic learner',exact=True)).to_be_visible()
            if held:
                with page.expect_response(lambda r:r.url.endswith("/api/family/courses")):
                    held[0][0].fulfill(response=held[0][1])
                page.unroute("**/api/family/courses",hold_first_refresh)
                # Wait until the held publication load has had a browser turn.
                page.wait_for_timeout(250)
                expect(page.get_by_role('button',name='Synthetic learner',exact=True)).to_be_visible(timeout=3000)
                print("PASS stale publication response cannot erase newly created learner")
            click("我的教材");click("开始上课")
            player=page.get_by_role("region",name="多原音选段共学")
            expect(player).to_be_visible()
            expect(player).to_contain_text("0.000–5.000 秒")
            expect(player.get_by_role("button",name="下一原音选段")).to_be_disabled()
            expect(player.get_by_text("This is a ball",exact=False)).to_be_visible()
            click("听 Momo 读这一句")
            page.wait_for_function("asrSpeech.spoken.some(v=>v.toLowerCase().includes('ball'))")
            audio=player.locator("audio")
            page.wait_for_function("document.querySelector('audio[aria-label=\"课堂原音选段 1\"]').readyState>=1")
            assert abs(audio.evaluate("el=>el.duration")-5)<.05
            audio.evaluate("el=>{el.playbackRate=4;}")
            click("播放本段原音")
            expect(player.get_by_role("button",name="下一原音选段")).to_be_enabled(timeout=12000)
            click("下一原音选段")
            expect(player).to_contain_text("95.000–100.000 秒")
            expect(player.get_by_role("button",name="听完所选原音，继续练习")).to_be_disabled()
            page.wait_for_function("document.querySelector('audio[aria-label=\"课堂原音选段 2\"]').readyState>=1")
            assert abs(audio.evaluate("el=>el.duration")-5)<.05
            audio.evaluate("el=>{el.playbackRate=4;}")
            click("播放本段原音")
            expect(player.get_by_role("button",name="听完所选原音，继续练习")).to_be_enabled(timeout=12000)
            click("听完所选原音，继续练习")
            expect(player).to_have_count(0)
            click("选择ball")
            expect(page.get_by_role("complementary",name="本题转写依据")).to_contain_text("ball",ignore_case=True)
            click("选择red")
            expect(page.get_by_role("complementary",name="本题转写依据")).to_contain_text("red",ignore_case=True)
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            current=ctx.request.get(origin+"/api/classrooms/"+sid).json()
            assert [e["result"] for e in current["evidence"]]==["media_viewed","comprehension_correct","exercise_correct"],current["evidence"]
            assert not any("/source-media" in url for url in requests)
            assert not any("/narration/" in url for url in requests)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            browser.close()
            print("PASS selected original PCM windows, actual Whisper, 390px guardian preview and bounded classroom playback")
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
