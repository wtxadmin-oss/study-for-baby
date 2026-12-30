"""Actual 390 px React/FastAPI/PostgreSQL classroom with a synthetic WebM.
No external provider, private material, real learner or hardware is used.
"""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from subprocess import run
from urllib.request import urlopen
from uuid import uuid4
import psycopg
from psycopg import sql
from playwright.sync_api import sync_playwright, expect
import uvicorn
from source_preparation_recovery import recover_preparation

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1":
    raise SystemExit("Explicit disposable test database required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
for name in ("STUDY_DRAFT_MODEL_KEY","STUDY_WEB_SEARCH_KEY","STUDY_QWEN_SEARCH_KEY","STUDY_VOLCENGINE_SPEECH_API_KEY",
             "STUDY_MEDIA_SPEECH_URL","STUDY_MEDIA_VISION_URL","STUDY_DIALOGUE_URL","STUDY_TTS_STORAGE","STUDY_OPEN_LIBRARY_SEARCH"):
    os.environ.pop(name,None)
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend"/"dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-editor-key-for-test-only"
import ai_draft
ai_draft._configuration=lambda:None
from store import PostgreSQL
from main import create_app
import knowledge_web
from knowledge_web import KnowledgeWebError
def forbid(*args,**kwargs):
    raise KnowledgeWebError("Offline acceptance")
knowledge_web._request=forbid
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="media_browser_"+uuid4().hex
origin="http://127.0.0.1:18069"
with psycopg.connect(dsn) as db:
    db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        clip=tmp/"source.webm"
        run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc=size=240x160:rate=10",
             "-t","2","-c:v","libvpx","-threads","1",str(clip)],check=True,timeout=20)
        storage=tmp/"media";storage.mkdir()
        os.environ["STUDY_FAMILY_MEDIA_STORAGE"]=str(storage)
        database=PostgreSQL(dsn,schema);database.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(database),host="127.0.0.1",port=18069,log_level="warning",access_log=False))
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
            ctx.on("request",lambda request:requests.append(request.url))
            page=ctx.new_page();page.set_default_timeout(20000)
            def click(name):page.get_by_role("button",name=name,exact=True).click()
            key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page.goto(origin+"/?mode=family");page.get_by_label("家长凭证").fill(key);click("家长登录")
            click("我的素材")
            page.get_by_label("选择视频、音频或图片").set_input_files(str(clip))
            click("上传私有媒体")
            expect(page.get_by_role("heading",name="source.webm",exact=True)).to_be_visible()
            click("我的教材");page.get_by_label("课程来源").select_option("media")
            scope=page.get_by_role("region",name="家庭专属课程").locator("form").first
            approval=scope.get_by_label("我有权在家庭课堂使用这份原素材，先播放或查看，再做补充练习")
            prepare=scope.get_by_role("button",name="使用原素材课堂模板")
            recover_preparation(page,origin,scope,prepare,approval)
            expect(page.get_by_role("button",name="确认课程")).to_be_visible();click("确认课程")
            click("创建孩子的学习档案");page.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic learner")
            page.get_by_role("checkbox").first.check();click("保存新档案");click("我的教材")
            files=[p for p in storage.rglob("*") if p.is_file()];assert len(files)==1
            original=files[0];held=tmp/"held";original.rename(held)
            click("开始上课")
            expect(page.get_by_role("heading",name="和 Momo 看原素材")).to_be_visible()
            expect(page.get_by_role("alert").filter(has_text="原素材暂不可用")).to_be_visible()
            proceed=page.get_by_role("button",name="看完了，继续练习")
            expect(proceed).to_be_disabled()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            roomurl=origin+"/api/classrooms/"+sid
            assert ctx.request.get(roomurl).json()["evidence"]==[]
            held.rename(original);click("重试加载原素材")
            video=page.locator("video[aria-label='家庭原素材']")
            page.wait_for_function("document.querySelector('video[aria-label=家庭原素材]').readyState>=1")
            assert video.evaluate("el=>el.duration")>=1 and video.evaluate("el=>el.paused")
            expect(proceed).to_be_disabled()
            video.evaluate("el=>el.play()")
            page.evaluate("window.dispatchEvent(new Event('pagehide'))")
            assert video.evaluate("el=>el.paused")
            expect(proceed).to_be_disabled()
            video.evaluate("el=>el.play()")
            expect(proceed).to_be_enabled(timeout=10000)
            assert video.evaluate("el=>el.ended")
            assert ctx.request.get(roomurl).json()["evidence"]==[]
            assert not any("/narration/" in url for url in requests)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            click("看完了，继续练习")
            expect(page.get_by_role("button",name="继续",exact=True)).to_be_visible()
            room=ctx.request.get(roomurl).json()
            assert room["evidence"]==[{"stage":"w-original-media","result":"media_viewed"}]
            assert ctx.request.get(roomurl+"/source-media").status==404
            page.reload();expect(page.get_by_role("button",name="继续",exact=True)).to_be_visible()
            assert ctx.request.get(roomurl).json()["evidence"]==room["evidence"]
            assert all(url.startswith(origin+"/") for url in requests)
            # Exercise other supported media types through real browser decode.
            # Use the same family (different source UUIDs and immutable rooms)
            # via the authenticated API to avoid re-running identical form clicks.
            import io
            import wave
            from PIL import Image
            png=io.BytesIO();Image.new("RGB",(80,60),(30,120,200)).save(png,format="PNG")
            wav=io.BytesIO()
            with wave.open(wav,"wb") as out:
                out.setparams((1,2,8000,0,"NONE","not compressed"));out.writeframes(b"\x00"*16000)
            learner=ctx.request.get(origin+"/api/family/learners").json()["learners"][0]["id"]
            for filename,mime,data in [("picture.png","image/png",png.getvalue()),("lesson.wav","audio/wav",wav.getvalue())]:
                upload=ctx.request.post(origin+"/api/family/library/media",multipart={"file":{"name":filename,"mimeType":mime,"buffer":data}})
                assert upload.status==201,upload.text()
                jobid=str(uuid4())
                path=origin+"/api/family/authoring-jobs"
                assert ctx.request.post(path,data={"request_id":jobid,"media_id":upload.json()["id"],"include_media":True,"target":"book","mode":"template"}).status==202
                for _ in range(100):
                    status=ctx.request.get(path+"/"+jobid).json()["status"]
                    if status=="succeeded":break
                    assert status!="failed"
                    time.sleep(.1)
                else:raise AssertionError("media preparation timed out")
                course=ctx.request.post(path+"/"+jobid+"/approve").json()["course_id"]
                room=ctx.request.post(origin+"/api/family/learners/"+learner+"/classrooms",data={"course_id":course}).json()
                sid=room["session_id"]
                page.goto(origin+"/?mode=family")
                page.evaluate("(sid)=>sessionStorage.setItem('study-for-baby-s04',sid)",sid)
                page.goto(origin+"/")
                expect(page.get_by_role("heading",name="和 Momo 看原素材")).to_be_visible()
                proceed=page.get_by_role("button",name="看完了，继续练习")
                if mime=="image/png":
                    img=page.get_by_role("img",name="家庭原素材");expect(img).to_be_visible()
                    assert img.evaluate("el=>el.naturalWidth")>0
                    expect(proceed).to_be_enabled()
                else:
                    audio=page.locator("audio[aria-label='家庭原素材']")
                    page.wait_for_function("document.querySelector('audio[aria-label=家庭原素材]').readyState>=1")
                    expect(proceed).to_be_disabled()
                    # Native media element, not a fabricated ended event.
                    page.get_by_role("heading",name="和 Momo 看原素材").click()
                    audio.evaluate("el=>el.play()");expect(proceed).to_be_enabled(timeout=10000)
                    assert audio.evaluate("el=>el.ended")
                media_url=origin+"/api/classrooms/"+sid
                assert ctx.request.get(media_url).json()["evidence"]==[]
                click("看完了，继续练习")
                expect(page.get_by_role("button",name="继续",exact=True)).to_be_visible()
                assert ctx.request.get(media_url).json()["evidence"]==[{"stage":"w-original-media","result":"media_viewed"}]
            browser.close()
            print("PASS 390px actual family media upload, scoped queue/approval, missing original/retry, WebM/WAV end and PNG decode, pagehide pause, one observation per room, refresh preserves phase")
finally:
    if server:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as db:
        db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
