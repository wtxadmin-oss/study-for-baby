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
from source_preparation_recovery import recover_preparation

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
        extended=os.getenv("SFB_MULTI_CAPTION_BROWSER")=="1"
        clip=caption_fixture(tmp,extended=extended)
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
            expect(panel.get_by_text(f"提取 {5 if extended else 2} 条字幕",exact=False)).to_be_visible()
            expect(panel.get_by_text(("9.50" if extended else "3.50")+" / 32.00 秒",exact=False)).to_be_visible()
            first=panel.get_by_role("group",name="理解检查（审核字幕依据）")
            second=panel.get_by_role("group",name="课后补充练习（不同字幕依据）")
            first.get_by_label("依据字幕").select_option("0")
            second.get_by_label("依据字幕").select_option("4" if extended else "1")
            if extended:
                panel.get_by_role("button",name="添加理解检查",exact=True).click()
                group=panel.get_by_role("group",name="补充理解检查 2")
                group.get_by_label("依据字幕").select_option("2")
                expect(group.get_by_label("正确选项（必须在该字幕中）")).to_have_value("red")
                panel.get_by_text("补充带读段落（不出题）",exact=True).click()
                panel.get_by_label("选择补充带读段").select_option("1")
                panel.get_by_role("button",name="加入带读",exact=True).click()
            if os.getenv("SFB_CAPTION_DRAFT_BROWSER")=="1":
                # First device saves unfinished inputs. Simulate lost committed PUT.
                question=first.get_by_label("英语问题")
                correct=first.get_by_label("正确选项（必须在该字幕中）")
                question.fill("Temporary partial question")
                correct.fill("")
                save=panel.get_by_role("button",name="保存字幕备课草稿")
                paths=[]
                def lose(route):
                    if route.request.method=="PUT":
                        response=route.fetch();assert response.status==200,response.text()
                        paths.append(route.request.url);route.abort()
                    else:route.continue_()
                page.route("**/caption-drafts/1",lose)
                save.click()
                expect(panel.get_by_text("保存结果暂未确认",exact=False)).to_be_visible()
                page.unroute("**/caption-drafts/1",lose)
                save.click()
                expect(panel.get_by_text("已保存草稿版本 1")).to_be_visible()
                assert len(paths)==1
                peer=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
                peer.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
                second_page=peer.new_page();second_page.goto(origin+"/?mode=family")
                second_page.get_by_label("家长凭证").fill(key);second_page.get_by_role("button",name="家长登录").click()
                second_page.get_by_role("button",name="我的教材").click()
                second_page.get_by_label("课程来源").select_option("media")
                second_panel=second_page.get_by_role("region",name="按原字幕编课")
                second_panel.get_by_role("button",name="检查文字字幕轨").click()
                second_panel.get_by_label("选择原字幕轨").select_option("1")
                expect(second_panel.get_by_text("已保存草稿版本 1")).to_be_visible()
                expect(second_panel.get_by_role("group",name="理解检查（审核字幕依据）")).to_have_count(0)
                extract=second_panel.get_by_role("button",name="提取完整字幕轨")
                # A temporarily unavailable extractor cannot erase a durable draft.
                def unavailable(route):route.fulfill(status=503,body="unavailable")
                second_page.route("**/captions",unavailable);extract.click()
                expect(second_panel.get_by_text("本地 FFmpeg/FFprobe",exact=False)).to_be_visible()
                expect(second_panel.get_by_text("已保存草稿版本 1")).to_be_visible()
                second_page.unroute("**/captions",unavailable)
                # Simulate a changed extractor result: the real original response
                # is fetched, but its presented revision cannot authorize old input.
                def mismatch(route):
                    response=route.fetch();assert response.status==200
                    data=response.json();data["track_sha"]="c"*64
                    route.fulfill(response=response,json=data)
                second_page.route("**/captions",mismatch);extract.click()
                expect(second_panel.get_by_text("原字幕版本或段落已变化",exact=False)).to_be_visible()
                expect(extract).to_be_disabled()
                expect(second_panel.get_by_role("group",name="理解检查（审核字幕依据）")).to_have_count(0)
                second_page.unroute("**/captions",mismatch)
                second_panel.get_by_role("button",name="读取最新字幕草稿").click()
                expect(extract).to_be_enabled()
                extract.click()
                second_first=second_panel.get_by_role("group",name="理解检查（审核字幕依据）")
                expect(second_first.get_by_label("英语问题")).to_have_value("Temporary partial question")
                expect(second_first.get_by_label("正确选项（必须在该字幕中）")).to_have_value("")
                expect(second_panel.get_by_role("button",name="准备字幕共学课堂")).to_be_disabled()
                if extended:
                    expect(second_panel.get_by_role("group",name="补充理解检查 2").get_by_label("依据字幕")).to_have_value("2")
                    second_panel.get_by_text("补充带读段落（不出题）",exact=True).click()
                    expect(second_panel.get_by_text("The sun is shining.",exact=True)).to_be_visible()
                second_first.get_by_label("英语问题").fill("What color is the kite in the caption?")
                second_first.get_by_label("正确选项（必须在该字幕中）").fill("blue")
                second_panel.get_by_role("button",name="保存字幕备课草稿").click()
                expect(second_panel.get_by_text("已保存草稿版本 2")).to_be_visible()
                # Separate track has no draft, and returning restores the saved track.
                second_panel.get_by_label("选择原字幕轨").select_option("2")
                expect(second_panel.get_by_role("button",name="提取完整字幕轨")).to_be_enabled()
                expect(second_panel.get_by_text("已保存草稿版本 2")).to_have_count(0)
                second_panel.get_by_role("button",name="提取完整字幕轨").click()
                expect(second_panel.get_by_text("提取 1 条字幕",exact=False)).to_be_visible()
                second_panel.get_by_label("选择原字幕轨").select_option("1")
                expect(second_panel.get_by_text("已保存草稿版本 2")).to_be_visible()
                second_panel.get_by_role("button",name="提取完整字幕轨").click()
                expect(second_first.get_by_label("正确选项（必须在该字幕中）")).to_have_value("blue")
                peer.close()
                question.fill("Stale edit")
                save.click()
                expect(panel.get_by_text("草稿或原字幕已变化",exact=False)).to_be_visible()
                expect(question).to_have_value("Stale edit")
                reload=panel.get_by_role("button",name="读取最新字幕草稿")
                page.once("dialog",lambda dialog:dialog.dismiss());reload.click()
                expect(question).to_have_value("Stale edit")
                page.once("dialog",lambda dialog:dialog.accept());reload.click()
                expect(panel.get_by_text("已保存草稿版本 2")).to_be_visible()
                expect(first).to_have_count(0)
                panel.get_by_role("button",name="提取完整字幕轨").click()
                expect(question).to_have_value("What color is the kite in the caption?")
                expect(panel.get_by_role("button",name="准备字幕共学课堂")).to_be_disabled()
                page.screenshot(path=str(Path(os.environ["SFB_CAPTION_DRAFT_SCREENSHOT"])),full_page=True)
                assert ctx.request.get(paths[0]).json()["revision"]==2
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
                print("PASS private caption draft loss recovery, peer revision, separate tracks, exact re-extract and renewed review")
            expect(first.get_by_label("正确选项（必须在该字幕中）")).to_have_value("blue")
            expect(second.get_by_label("正确选项（必须在该字幕中）")).to_have_value("the green boat")
            page.wait_for_function("document.querySelector('video[aria-label=核对原视频]').readyState>=1")
            second.get_by_role("button",name="定位原字幕段").click()
            assert panel.locator("video").evaluate("el=>el.currentTime")>=29.4
            assert panel.locator("video").evaluate("el=>el.paused")
            prepare=panel.get_by_role("button",name="准备字幕共学课堂");expect(prepare).to_be_disabled()
            approval=panel.get_by_label("我有权使用该素材，已逐段核对全部所选字幕、原视频时间和题目答案。" if extended else "我有权使用该素材，已核对字幕时间、原视频和两道题的答案。")
            recover_preparation(page,origin,panel,prepare,approval)
            expect(page.get_by_role("button",name="确认课程")).to_be_visible();click("确认课程")
            click("创建孩子的学习档案");page.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic caption learner")
            page.get_by_label("我同意保留此档案的课堂事件和复习记录。").check();click("保存新档案")
            click("我的教材");click("开始上课")
            expect(page.get_by_role("heading",name="和 Momo 看原素材")).to_be_visible()
            video=page.locator("video[aria-label=家庭原素材]")
            page.wait_for_function("document.querySelector('video[aria-label=家庭原素材]').readyState>=1")
            teaching=page.get_by_role("region",name="Momo 原字幕带读")
            expect(teaching).to_contain_text("This is a blue kite.")
            expect(teaching).to_contain_text("Now find the green boat.")
            expect(teaching).not_to_contain_text("Bonjour")
            expect(teaching).to_contain_text("2.000–4.000")
            click("定位第 1 句")
            assert video.evaluate("el=>el.paused&&Math.abs(el.currentTime-2)<.15")
            click("听 Momo 读第 1 句")
            page.wait_for_function("captionSpeech.spoken.includes('This is a blue kite.')")
            assert video.evaluate("el=>el.paused")
            if extended:
                expect(teaching).to_contain_text("The sun is shining.")
                expect(teaching).to_contain_text("This is a red car.")
                expect(teaching).not_to_contain_text("The secret word is garden.")
                click("定位第 2 句")
                assert video.evaluate("el=>el.paused&&Math.abs(el.currentTime-8)<.15")
                click("听 Momo 读第 2 句")
                page.wait_for_function("captionSpeech.spoken.includes('The sun is shining.')")
            click("定位第 4 句" if extended else "定位第 2 句")
            assert video.evaluate("el=>el.paused&&Math.abs(el.currentTime-29.5)<.15")
            click("听 Momo 读第 4 句" if extended else "听 Momo 读第 2 句")
            page.wait_for_function("captionSpeech.spoken.includes('Now find the green boat.')")
            # Restore the same pinned classroom and present the same cues;
            # nothing is recorded until the original media is completed.
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            assert ctx.request.get(origin+"/api/classrooms/"+sid).json()["evidence"]==[]
            page.reload()
            expect(teaching).to_contain_text("This is a blue kite.")
            expect(teaching).to_contain_text("Now find the green boat.")
            video.evaluate("el=>{el.currentTime=0;el.playbackRate=8;return el.play()}")

            expect(page.get_by_role("button",name="看完了，继续练习")).to_be_enabled(timeout=12000);click("看完了，继续练习")
            expect(page.get_by_text("What color is the kite in the caption?",exact=True)).to_be_visible()
            expect(teaching).to_have_count(0)
            expect(page.get_by_text("This is a blue kite.",exact=True)).to_have_count(0)
            expect(page.get_by_text("Now find the green boat.",exact=True)).to_have_count(0)
            expect(page.get_by_role("complementary",name="本题字幕依据")).to_have_count(0)
            page.wait_for_function("captionSpeech.spoken.includes('What color is the kite in the caption?')")
            click("选择red")
            expect(page.get_by_role("complementary",name="本题字幕依据")).to_contain_text("This is a blue kite.")
            if extended:
                expect(page.get_by_text("What color is the car in the caption?",exact=True)).to_be_visible()
                expect(page.get_by_text("This is a red car.",exact=True)).to_have_count(0)
                click("选择red")
                expect(page.get_by_role("complementary",name="本题字幕依据")).to_contain_text("This is a red car.")
            expect(page.get_by_text("What does the caption ask you to find?",exact=True)).to_be_visible()
            page.reload()
            expect(page.get_by_role("complementary",name="本题字幕依据")).to_contain_text("This is a red car." if extended else "This is a blue kite.")
            click("选择the green boat")
            expect(page.get_by_role("complementary",name="本题字幕依据")).to_contain_text("29.500–31.000")
            expect(page.get_by_role("complementary",name="本题字幕依据")).to_contain_text("Now find the green boat.")
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            room=ctx.request.get(origin+"/api/classrooms/"+sid).json()
            assert [e["result"] for e in room["evidence"]]==["media_viewed","comprehension_other",*(["comprehension_correct"] if extended else []),"exercise_correct"]
            assert not any("/narration/" in url for url in requests)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            # A second room with the same approved course but missing original
            # bytes finishes unverified instead of presenting any answer.
            learner=ctx.request.get(origin+"/api/family/learners").json()["learners"][0]["id"]
            course=room["course"]["course_id"]
            path=origin+f"/api/family/learners/{learner}"
            due=ctx.request.get(path+"/progress").json()["reviews"][0]["id"]
            with db.transaction() as conn:
                conn.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(due,))
            new_room=ctx.request.post(path+"/reviews/"+due).json()
            assert new_room["course"]["course_id"]==course
            original=next(p for p in media.rglob("*") if p.is_file());held=tmp/"held";original.rename(held)
            try:
                page.goto(origin+"/?mode=family")
                page.evaluate("(sid)=>sessionStorage.setItem('study-for-baby-s04',sid)",new_room["session_id"])
                page.goto(origin+"/")
                expect(page.get_by_role("alert").filter(has_text="原素材暂不可用")).to_be_visible()
                expect(page.get_by_role("button",name="看完了，继续练习")).to_be_disabled()
                expect(teaching).to_have_count(0)
                click("结束本次课堂（字幕未验证）")
                expect(page.get_by_text("本次未完成的字幕理解题保持未验证",exact=False)).to_be_visible()
                skipped=ctx.request.get(origin+"/api/classrooms/"+new_room["session_id"]).json()
                assert skipped["phase"]=="done" and skipped["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
                expect(page.get_by_role("button",name="选择blue")).to_have_count(0)
                progress=ctx.request.get(path+"/progress").json()
                assert not progress["competencies"]
                assert len(progress["reviews"])==1 and progress["completed_reviews"][0]["status"]=="ended_unverified"
                page.goto(origin+"/?mode=family&tab=learning")
                page.get_by_text("已结束复习记录",exact=True).click()
                expect(page.get_by_text("计划第 1 天复习 · 已结束 · 未验证",exact=True)).to_be_visible()
                expect(page.get_by_text("不计为已完成复习",exact=False)).to_be_visible()
            finally:
                held.rename(original)
            # The next actual due retake: repeat the previous missed A,
            # verify the feedback follows committed A rather than next B.
            next_due=ctx.request.get(path+"/progress").json()["reviews"][0]["id"]
            with db.transaction() as conn:
                conn.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(next_due,))
            retake=ctx.request.post(path+"/reviews/"+next_due).json()
            review_url=origin+"/api/classrooms/"+retake["session_id"]
            page.evaluate("(sid)=>sessionStorage.setItem('study-for-baby-s04',sid)",retake["session_id"])
            page.goto(origin+"/")
            video=page.locator("video[aria-label=家庭原素材]")
            expect(page.get_by_role("button",name="看完了，继续练习")).to_be_visible()
            video.evaluate("el=>{el.currentTime=0;el.playbackRate=8;return el.play()}")
            expect(page.get_by_role("button",name="看完了，继续练习")).to_be_enabled(timeout=12000)
            click("看完了，继续练习")
            expect(page.get_by_text("这一步上次需要练习",exact=False)).to_be_visible()
            expect(page.get_by_role("button",name="和 Momo 回顾刚才的题")).to_have_count(0)
            click("选择red")
            expect(page.get_by_text("What color is the car in the caption?" if extended else "What does the caption ask you to find?",exact=True)).to_be_visible()
            offer=page.get_by_role("complementary",name="Momo 错题陪讲邀请")
            expect(offer).to_be_visible()
            assert page.get_by_text("Now find the green boat.",exact=True).count()==0
            committed=ctx.request.get(review_url).json()
            assert committed["review_coaching"]=={"stage":"w-caption-check","kind":"timed"}
            page.reload()
            expect(offer).to_be_visible()
            assert offer.count()==1
            click("和 Momo 回顾刚才的题")
            coaching=page.get_by_role("region",name="Momo 错题陪讲")
            expect(coaching).to_contain_text("This is a blue kite.")
            expect(coaching).to_contain_text("2.000–4.000")
            expect(page.get_by_role("button",name="选择red" if extended else "选择the green boat")).to_have_count(0)
            click("听 Momo 读这一段")
            page.wait_for_function("captionSpeech.spoken.includes('This is a blue kite.')")
            assert ctx.request.get(review_url).json()==committed
            click("返回课堂（不计分）")
            expect(page.get_by_role("button",name="选择red" if extended else "选择the green boat")).to_be_visible()
            original.rename(held)
            try:
                page.reload()
                expect(page.get_by_text("原素材暂不可用，先继续课堂",exact=False)).to_be_visible()
                expect(offer).to_have_count(0)
            finally:
                held.rename(original)
            page.reload()
            expect(offer).to_be_visible()
            if extended:
                click("选择red")
                expect(page.get_by_role("button",name="选择the green boat")).to_be_visible()
            click("选择the green boat")
            expect(page.get_by_role("link",name="回家长端查看学习记录")).to_be_visible()
            expect(offer).to_have_count(0)
            done=ctx.request.get(review_url).json()
            assert [e["result"] for e in done["evidence"]]==["media_viewed","comprehension_other",*(["comprehension_correct"] if extended else []),"exercise_correct"]
            assert not any("/narration/" in url for url in requests)
            browser.close()
            print("PASS 390px actual caption track selection, late cue seek, guardian review, pinned cue teaching/local speech, independent question concealment, timed feedback, restored evidence and missing-source unverified finish")
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
