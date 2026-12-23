"""Real mobile-size full-reader acceptance with a cached licensed PDF and fixture model."""
import os
import sys
import threading
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

import psycopg
from psycopg import sql
from playwright.sync_api import sync_playwright,expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1":
    raise SystemExit("Explicit disposable test environment required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend"/"dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-editor-key-for-test-only"
os.environ.pop("STUDY_TTS_STORAGE",None)
os.environ.pop("STUDY_QWEN_SEARCH_KEY",None)
os.environ.pop("STUDY_WEB_SEARCH_KEY",None)
os.environ.pop("STUDY_KNOWLEDGE_STORAGE",None)
import ai_draft
import open_reading
from store import PostgreSQL
from main import create_app

ai_draft._configuration=lambda:("fixture","fixture","fixture")
open_reading.request_reader_plan=lambda pages:open_reading.ReaderPlan(
    title="I like to read!",guides=[open_reading.Guide(page=i,hint="Look and read with me.") for i in pages])
path,digest=open_reading.reader_file()
assert path.is_file()
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="reader_browser_"+uuid4().hex
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
database=PostgreSQL(dsn,schema)
server=None
thread=None
origin="http://127.0.0.1:18062"


def click(page,name):
    page.get_by_role("button",name=name,exact=True).click()


try:
    database.migrate()
    server=uvicorn.Server(uvicorn.Config(create_app(database),host="127.0.0.1",port=18062,log_level="warning"))
    thread=threading.Thread(target=server.run,daemon=True)
    thread.start()
    for _ in range(100):
        try:
            if urlopen(origin+"/api/health",timeout=1).status==200:
                break
        except OSError:
            time.sleep(.1)
    else:
        raise RuntimeError("API did not start.")
    with sync_playwright() as playwright:
        browser=playwright.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True)
        ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        page=ctx.new_page()
        page.set_default_timeout(15000)
        key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
        page.goto(origin+"/?mode=family")
        page.get_by_label("家长凭证").fill(key)
        click(page,"家长登录")
        click(page,"试读开放授权原书")
        click(page,"加入我的教材架")
        click(page,"生成整本共读课堂")
        expect(page.get_by_role("button",name="确认课程")).to_be_visible(timeout=20000)
        click(page,"确认课程")
        click(page,"创建孩子的学习档案")
        page.get_by_label("儿童昵称（无需真实姓名）").fill("Reader test")
        page.get_by_role("checkbox").first.check()
        click(page,"保存新档案")
        click(page,"我的教材")
        click(page,"开始上课")
        pages=[]
        for number in range(2,10):
            image=page.get_by_role("img",name=f"原书第 {number} 页",exact=True)
            expect(image).to_be_visible()
            expect(image).to_have_js_property("complete",True)
            assert image.evaluate("img=>img.naturalWidth>0")
            pages.append(number)
            if number==3:
                page.reload()
                expect(page.get_by_role("img",name="原书第 3 页",exact=True)).to_be_visible()
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            click(page,"读完这一页，继续")
            if number in {4,6,9}:
                click(page,{4:"选择The sister",6:"选择Mother and grandmother",9:"选择The child themself"}[number])
        expect(page.get_by_role("link",name="回家长端查看学习记录")).to_be_visible()
        sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
        room=ctx.request.get(origin+"/api/classrooms/"+sid).json()
        assert [e["result"] for e in room["evidence"]].count("reading_viewed")==8
        assert [e["result"] for e in room["evidence"]].count("comprehension_correct")==2
        assert [e["result"] for e in room["evidence"]].count("exercise_correct")==1
        browser.close()
        print("PASS actual licensed PDF, all",len(pages),"pages, comprehension and after-reading exercise")
finally:
    if server:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
