"""Real local recognizer and Chromium's synthetic microphone, never a child's recording."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
from urllib.request import urlopen
from uuid import uuid4

import psycopg
from psycopg import sql
from playwright.sync_api import expect,sync_playwright
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1" or os.getenv("SFB_REAL_LOCAL_ASR")!="1":
    raise SystemExit("Explicit disposable database and verified offline engine required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-choice-test-editor-only"
os.environ["STUDY_LOCAL_CLASSROOM_ASR"]="1"
from main import create_app
from store import PostgreSQL
from test_choice_speech import publish_choices
import local_classroom_speech as speech
import media_runtime

media_runtime._request=lambda *args,**kw: (_ for _ in ()).throw(AssertionError("No external speech"))
cfg=speech.configured()
assert cfg
before=set(cfg[1][0].parent.iterdir())
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="choice_voice_"+uuid4().hex
origin="http://127.0.0.1:18098"
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        wav=Path(tmp)/"synthetic.wav"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","flite=text='The book is on the table.':voice=slt",
                        "-af","atempo=0.85,apad=pad_dur=5,atrim=duration=5",
                        "-ac","1","-ar","48000","-c:a","pcm_s16le",str(wav)],check=True,timeout=20)
        db=PostgreSQL(dsn,schema);db.migrate();publish_choices(db)
        server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18098,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health",timeout=1).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("API failed to start.")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=["--no-sandbox",
                "--use-fake-device-for-media-stream","--use-fake-ui-for-media-stream","--use-file-for-fake-audio-capture="+str(wav)])
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,permissions=["microphone"])
            external=[]
            def gate(route):
                if not route.request.url.startswith(origin+"/"):
                    external.append(route.request.url);route.abort();return
                route.continue_()
            ctx.route("**/*",gate)
            ctx.add_init_script("window.confirm=()=>true;")
            page=ctx.new_page();page.set_default_timeout(30000)
            sent=[];received=[];sockets=[]
            def socket(ws):
                sockets.append(ws.url)
                ws.on("framesent",lambda payload:sent.append(payload))
                ws.on("framereceived",lambda payload:received.append(payload))
            page.on("websocket",socket)
            def click(name):page.get_by_role("button",name=name,exact=True).click()
            key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page.goto(origin+"/?mode=family")
            page.get_by_label("家长凭证").fill(key);click("家长登录")
            click("学习记录");click("添加学习档案")
            page.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic choice")
            page.get_by_label("我同意保留此档案的课堂事件和复习记录。").check();click("保存新档案")
            page.get_by_text("档案设置与隐私",exact=True).click()
            grant=page.get_by_label("允许本机语音选择题确认")
            expect(grant).not_to_be_checked()
            grant.click();expect(grant).to_be_checked()
            expect(page.get_by_label("允许本机离线录音转写")).not_to_be_checked()
            expect(page.get_by_label("允许云端媒体处理")).not_to_be_checked()
            child=ctx.request.get(origin+"/api/family/learners").json()["learners"][0]
            assert child["choice_speech_consent"] and not child["local_speech_consent"] and not child["media_consent"]
            learner=origin+"/api/family/learners/"+child["id"]
            room=ctx.request.post(learner+"/classrooms",data={"course_id":"my-colors"}).json()
            sid=room["session_id"];url=origin+"/api/classrooms/"+sid
            page.evaluate("(sid)=>sessionStorage.setItem('study-for-baby-s04',sid)",sid)
            page.goto(origin+"/")
            voice=page.get_by_role("button",name="用语音回答",exact=True)
            expect(voice).to_be_visible();click("用语音回答")
            expect(page.get_by_role("button",name="停止录音",exact=True)).to_be_visible()
            expect(page.get_by_role("button",name="选择The book is on the table.",exact=True)).to_be_disabled()
            text=page.get_by_label("核对识别文字")
            expect(text).to_have_value(re.compile(r"book",re.I),timeout=35000)
            expect(page.get_by_role("button",name="确认选择 The book is on the table.",exact=True)).to_be_visible()
            assert ctx.request.get(url).json()["evidence"]==[]
            assert len(sockets)==len(sent)==len(received)==1 and sockets[0].endswith("/media/choice-speech")
            assert json.loads(sent[0])["activity_id"]=="w-understand" and json.loads(received[0])["status"]=="draft"
            text.fill("book")
            expect(page.get_by_text("还没有唯一匹配的选项",exact=False)).to_be_visible()
            expect(page.get_by_role("button",name=re.compile("^确认选择"))).to_have_count(0)
            assert ctx.request.get(url).json()["evidence"]==[]
            text.fill("");expect(text).to_be_visible()
            text.fill("The book is on the table.")
            if os.getenv("SFB_CHOICE_SCREENSHOT"):
                page.screenshot(path=os.environ["SFB_CHOICE_SCREENSHOT"],full_page=True)
            click("确认选择 The book is on the table.")
            expect(page.get_by_text("课后练习 · 根据故事回答")).to_be_visible()
            assert ctx.request.get(url).json()["evidence"]==[{"stage":"w-understand","result":"comprehension_correct"}]
            page.set_viewport_size({"width":320,"height":740})
            expect(voice).to_be_visible();click("用语音回答")
            expect(page.get_by_role("button",name="停止录音",exact=True)).to_be_visible()
            click("取消录音")
            expect(voice).to_be_enabled()
            assert ctx.request.get(url).json()["phase"]=="w-exercise" and len(sockets)==1
            # Revoke after the capability was shown: the preflight must fail before a microphone starts.
            assert ctx.request.put(learner+"/choice-speech-consent",data={"consent":False}).ok
            click("用语音回答")
            expect(page.get_by_text("本机语音选择未获当前授权",exact=False)).to_be_visible()
            assert len(sockets)==1
            click("选择The book is on the table.")
            expect(page.get_by_text("课堂回顾",exact=True).first).to_be_visible()
            final=ctx.request.get(url).json()
            assert final["phase"]=="done" and final["evidence"][-1]["result"]=="exercise_other"
            with db.transaction() as conn:
                events=conn.execute("SELECT input,result FROM classroom_events WHERE session_id=%s",(sid,)).fetchall()
                assert len(events)==2 and all("The book" not in str(row["input"]) for row in events)
            assert not external
            ctx.close();browser.close()
        # No generated audio or transcript artifacts beside pinned weights.
        assert set(cfg[1][0].parent.iterdir())==before
        print("PASS: local spoken choice confirmation, correction, cancel, revocation, normal choice evidence")
finally:
    if server:
        server.should_exit=True
        if thread:thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
