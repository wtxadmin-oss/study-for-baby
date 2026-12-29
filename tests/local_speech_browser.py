"""Actual Chromium fake-device microphone, real offline Whisper and private PostgreSQL.

Synthetic spoken source only; no child recordings, external service or physical device.
"""
import os
import json
import re
import sys
import tempfile
import threading
import time
import subprocess
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

import psycopg
from psycopg import sql
from playwright.sync_api import expect,sync_playwright
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1" or os.getenv("SFB_REAL_LOCAL_ASR")!="1":
    raise SystemExit("Explicit disposable DB and verified offline model required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
for name in ("STUDY_DRAFT_MODEL_KEY","STUDY_WEB_SEARCH_KEY","STUDY_QWEN_SEARCH_KEY","STUDY_VOLCENGINE_SPEECH_API_KEY",
             "STUDY_MEDIA_SPEECH_URL","STUDY_MEDIA_VISION_URL","STUDY_DIALOGUE_URL","STUDY_TTS_STORAGE","STUDY_OPEN_LIBRARY_SEARCH"):
    os.environ.pop(name,None)
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-local-transcript-editor"
os.environ["STUDY_LOCAL_CLASSROOM_ASR"]="1"
from store import PostgreSQL
from main import create_app
from test_local_classroom_speech import publish_speaking
import local_classroom_speech as speech
import media_runtime
media_runtime._request=lambda *args,**kw: (_ for _ in ()).throw(AssertionError("No external speech"))
cfg=speech.configured()
assert cfg
before=set(cfg[1][0].parent.iterdir())
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="local_voice_browser_"+uuid4().hex
origin="http://127.0.0.1:18072"
with psycopg.connect(dsn) as db:
    db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        wav=Path(tmp)/"synthetic.wav"
        phrase=Path(tmp)/"phrase.wav"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","flite=text='The book is on the table.':voice=slt",
                        "-af","atempo=0.85","-ac","1","-ar","48000","-c:a","pcm_s16le",str(phrase)],
                       check=True,timeout=20)
        # The fake device can keep its cursor between a canceled and new
        # recording. Repeat synthetic speech, not a one-time burst + silence.
        subprocess.run(["ffmpeg","-v","error","-stream_loop","-1","-i",str(phrase),"-t","30",
                        "-c:a","pcm_s16le",str(wav)],check=True,timeout=20)
        db=PostgreSQL(dsn,schema);db.migrate();publish_speaking(db)
        server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18072,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health",timeout=1).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("API failed to start.")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=[
                "--no-sandbox","--use-fake-ui-for-media-stream","--use-fake-device-for-media-stream",
                "--use-file-for-fake-audio-capture="+str(wav)])
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,permissions=["microphone"])
            ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
            ctx.add_init_script("""(()=>{window.localConsentPrompts=[];window.confirm=text=>{localConsentPrompts.push(text);return true;};})()""")
            page=ctx.new_page();page.set_default_timeout(30000)
            sockets=[];sent=[];received=[]
            def socket(ws):
                sockets.append(ws.url)
                ws.on("framesent",lambda payload:sent.append(payload))
                ws.on("framereceived",lambda payload:received.append(payload))
            page.on("websocket",socket)
            key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page.goto(origin+"/?mode=family")
            page.get_by_label("家长凭证").fill(key);page.get_by_role("button",name="家长登录").click()
            def click(name):page.get_by_role("button",name=name,exact=True).click()
            click("学习记录");click("添加学习档案")
            page.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic voice")
            page.get_by_label("我同意保留此档案的课堂事件和复习记录。").check();click("保存新档案")
            page.get_by_text("档案设置与隐私",exact=True).click()
            local=page.get_by_label("允许本机离线录音转写")
            cloud=page.get_by_label("允许云端媒体处理")
            expect(local).not_to_be_checked();expect(cloud).not_to_be_checked()
            local.click();expect(local).to_be_checked();expect(cloud).not_to_be_checked()
            children=ctx.request.get(origin+"/api/family/learners").json()["learners"]
            assert len(children)==1 and children[0]["local_speech_consent"] and not children[0]["media_consent"]
            room=ctx.request.post(origin+"/api/family/learners/"+children[0]["id"]+"/classrooms",data={"course_id":"my-colors"}).json()
            sid=room["session_id"]
            page.evaluate("(sid)=>sessionStorage.setItem('study-for-baby-s04',sid)",sid)
            page.goto(origin+"/")
            page.get_by_text("语音与文字练习",exact=True).click()
            expect(page.get_by_text("本机离线转写",exact=False).first).to_be_visible()
            click("开始本机录音")
            expect(page.get_by_role("button",name="停止录音",exact=True)).to_be_visible()
            click("取消录音")
            expect(page.get_by_role("button",name="开始本机录音",exact=True)).to_be_enabled()
            assert not sockets
            click("开始本机录音")
            expect(page.get_by_role("button",name="停止录音",exact=True)).to_be_visible()
            expect(page.get_by_label("练习文字")).to_have_value(re.compile("book",re.I),timeout=35000)
            expect(page.get_by_text("这是本机转写草稿，可以修改；不代表发音正确。")).to_be_visible()
            assert len(sockets)==len(sent)==len(received)==1 and sockets[0].endswith("/media/local-speech")
            assert json.loads(sent[0])["activity_id"]=="w-speak" and json.loads(received[0])["status"]=="draft"
            assert any("不交给外部服务" in t for t in page.evaluate("localConsentPrompts"))
            assert ctx.request.get(origin+"/api/classrooms/"+sid).json()["evidence"]==[]
            page.get_by_label("练习文字").fill("The book is on the table.")
            click("确认文字")
            expect(page.get_by_role("button",name="选择红色圆形")).to_be_visible()
            r=ctx.request.get(origin+"/api/classrooms/"+sid).json()
            assert r["phase"]=="w-quiz" and r["evidence"]==[{"stage":"w-speak","result":"speaking_practiced_unverified"}]
            with db.transaction() as conn:
                event=conn.execute("SELECT input FROM classroom_events WHERE session_id=%s",(sid,)).fetchone()
                assert "book" not in str(event["input"]).lower()
            click("选择红色圆形")
            expect(page.get_by_text("已练习表达，未验证发音",exact=True)).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            assert set(cfg[1][0].parent.iterdir())==before
            browser.close()
            print("PASS 390px real Chromium MediaRecorder synthetic microphone, separate guardian permission, cancel/no send, fileless real offline Whisper, editable draft and one ungraded event")
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
