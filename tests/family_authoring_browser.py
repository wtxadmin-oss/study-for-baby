"""Exercise the real mobile-sized React/FastAPI/PostgreSQL flow with a synthetic model."""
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
from source_preparation_recovery import recover_preparation

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1":
    raise SystemExit("Explicit disposable test environment is required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend"/"dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-editor-key-for-test-only"
os.environ.pop("STUDY_TTS_STORAGE",None)
os.environ.pop("STUDY_QWEN_SEARCH_KEY",None)
os.environ.pop("STUDY_WEB_SEARCH_KEY",None)
os.environ.pop("STUDY_KNOWLEDGE_STORAGE",None)
import ai_draft
import family_authoring
from store import PostgreSQL
from main import create_app

ai_draft._configuration=lambda:("fixture","fixture","fixture")
model_calls=[]
def synthetic_plan(*_):
    model_calls.append(True)
    return family_authoring.FamilyPlan(title="Books and pictures",stages=["demo","picture","transfer"])
family_authoring.request_family_plan=synthetic_plan
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="family_browser_"+uuid4().hex
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
database=PostgreSQL(dsn,schema)
server=None
thread=None
origin="http://127.0.0.1:18061"


def click(page,name):
    page.get_by_role("button",name=name,exact=True).click()


try:
    database.migrate()
    server=uvicorn.Server(uvicorn.Config(create_app(database),host="127.0.0.1",port=18061,log_level="warning"))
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
        ctx.route('**/*',lambda route:route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
        page=ctx.new_page()
        page.set_default_timeout(15000)
        key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
        page.goto(origin+"/?mode=family")
        page.get_by_label("家长凭证").fill(key)
        click(page,"家长登录")
        page.get_by_label("想找什么教材？").fill("Power Up original Level 1")
        click(page,"找教材")
        click(page,"加入我的教材架")
        page.get_by_label("参考单元").select_option("0")
        page.get_by_label("单元补充练习目标").select_option("book")
        scope=page.get_by_role('region',name='家庭专属课程').locator('form').first
        prepare=scope.get_by_role('button',name='生成补充练习（不含原书）')
        recover_preparation(page,origin,scope,prepare,source='book',reload_missing=True)
        expect(page.get_by_role("button",name="确认课程")).to_be_visible(timeout=20000)
        assert len(model_calls)==1
        page.reload()
        click(page,"确认课程")
        click(page,"创建孩子的学习档案")
        page.get_by_label("儿童昵称（无需真实姓名）").fill("Test child")
        page.get_by_role("checkbox").first.check()
        click(page,"保存新档案")
        click(page,"我的教材")
        click(page,"开始上课")
        expect(page.get_by_role("heading",name="Books and pictures",exact=True)).to_be_visible()
        click(page,"继续")
        click(page,"选择book")
        click(page,"选择book")
        expect(page.get_by_role("link",name="回家长端查看学习记录")).to_be_visible()
        page.reload()
        expect(page.get_by_role("link",name="回家长端查看学习记录")).to_be_visible()
        page.get_by_role("link",name="回家长端查看学习记录").click()
        click(page,"查看学习记录")
        expect(page.get_by_text("Book picture recognition",exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
        # Same family, independent browser context, durable classroom restore.
        other=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        second=other.new_page()
        second.goto(origin+"/?mode=family&tab=learning")
        second.get_by_label("家长凭证").fill(key)
        click(second,"家长登录")
        click(second,"查看课堂")
        expect(second.get_by_role("link",name="回家长端查看学习记录")).to_be_visible()
        browser.close()
        print("PASS mobile-size browser: discovery, queued generation, refresh, guardian review, classroom, evidence, new browser resume")
finally:
    if server is not None:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
