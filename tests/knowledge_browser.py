"""Native browser acceptance against an explicitly disposable local database.

No real outbound web/model calls; provider outputs are synthetic and clearly labelled.
"""
import os
import re
import sys
import threading
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright,expect
import uvicorn

if os.environ.get("SFB_DISPOSABLE_KNOWLEDGE")!="1":
    raise SystemExit("Use a disposable E-drive test database.")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import ai_draft
import knowledge_web
from store import PostgreSQL

calls=[]
def search(query,limit=3):
    calls.append(query)
    return [{"title":"Synthetic web reference","url":"https://example.org/ball",
             "text":"A ball can roll.","retrieved_at":"2026-12-22T00:00:00Z"}]

def complete(_config,objective,context,target):
    assert context["sources"] and target=="ball"
    return {"title":"Ball practice QA","demo":"This is a ball.","picture":"Find the ball.","transfer":"Which one is a ball?"}

knowledge_web.web_available=lambda:True
knowledge_web.search_web=search
ai_draft._configuration=lambda:("https://example.org","synthetic","test")
ai_draft.plan_search=lambda objective,target,count:target
ai_draft._complete=complete
PostgreSQL().migrate()
from main import app

port=int(os.environ.get("SFB_BROWSER_PORT","18057"))
origin=f"http://127.0.0.1:{port}"
server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=port,log_level="warning",access_log=False))
thread=threading.Thread(target=server.run,daemon=True)
thread.start()
try:
    for _ in range(100):
        try:
            if urlopen(origin+"/api/health",timeout=1).status==200:
                break
        except OSError:
            time.sleep(.1)
    else:
        raise AssertionError("Test API did not start")
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ.get("SFB_CHROME"),headless=True)
        page=browser.new_page()
        page.goto(origin+"/?mode=knowledge")
        page.get_by_label("教研密钥").fill(os.environ["STUDY_EDITOR_KEY"])
        page.get_by_role("button",name="进入教研工作台",exact=True).click()
        expect(page.get_by_label("选择本地文件")).to_be_visible()
        page.get_by_label("选择本地文件").set_input_files({"name":"qa-ball.txt","mimeType":"text/plain",
            "buffer":b"Ball is a toy. Show me the ball."})
        page.get_by_role("button",name="上传并提取",exact=True).click()
        expect(page.get_by_text("qa-ball.txt",exact=True)).to_be_visible()
        for _ in range(20):
            page.get_by_role("button",name="刷新素材",exact=True).click()
            if page.get_by_text("可检索",exact=False).count():
                break
            time.sleep(.3)
        else:
            raise AssertionError("File not indexed")
        page.get_by_label("搜索内容").fill("ball")
        page.get_by_role("button",name="查找来源",exact=True).click()
        expect(page.get_by_text("Ball is a toy. Show me the ball.",exact=True)).to_be_visible()
        assert not calls
        page.get_by_label("引用此来源").check()
        page.get_by_role("button",name="用已选来源整理知识",exact=True).click()
        page.get_by_label("词条、句式或能力点").fill("Football QA")
        page.get_by_label("解释或关系说明").fill("A toy for practice")
        page.get_by_role("button",name="提交为待审核候选",exact=True).click()
        candidate=page.locator("li").filter(has=page.get_by_text("Football QA",exact=True))
        expect(candidate.get_by_role("button",name="审核通过")).to_be_visible()
        candidate.get_by_role("button",name="审核通过").click()
        expect(candidate.get_by_text("已通过",exact=False)).to_be_visible()
        page.get_by_role("button",name=re.compile("^知识库")).click()
        page.get_by_label("搜索范围").select_option("web")
        page.get_by_role("button",name="查找来源",exact=True).click()
        expect(page.get_by_text("Synthetic web reference",exact=True)).to_be_visible()
        page.get_by_role("button",name=re.compile("^AI备课")).click()
        page.get_by_label("新课程标识").fill("qa-ball-lesson")
        page.get_by_label("备课目标").fill("Teach a five-year-old Ball")
        page.get_by_label("备课参考范围").select_option("mixed")
        page.get_by_role("button",name="下一步：教学偏好",exact=True).click()
        page.get_by_role("button",name="生成备课草稿",exact=True).click()
        expect(page.get_by_text("Ball practice QA · 未发布",exact=True)).to_be_visible()
        with PostgreSQL().transaction() as db:
            assert db.execute("SELECT count(*) AS n FROM knowledge_preparations").fetchone()["n"]==1
            assert db.execute("SELECT count(*) AS n FROM course_versions WHERE course_id='qa-ball-lesson'").fetchone()["n"]==0
        page.get_by_role("button",name="带到教研工作台继续编辑",exact=True).click()
        expect(page.get_by_label("课程标题")).to_have_value("Ball practice QA")
        page.get_by_role("button",name="生成预览",exact=True).click()
        page.get_by_role("button",name="确认发布",exact=True).click()
        expect(page.get_by_text("已发布 V1",exact=False)).to_be_visible()
        with PostgreSQL().transaction() as db:
            published=db.execute("SELECT knowledge_preparation_id FROM course_versions WHERE course_id='qa-ball-lesson'").fetchone()
            assert published and published["knowledge_preparation_id"]
        page.goto(origin+"/?mode=knowledge")
        page.get_by_role("button",name=re.compile("^知识体系")).click()
        expect(page.get_by_text("Football QA",exact=True)).to_be_visible()
        print("PASS: real Windows Chromium + FastAPI + local PostgreSQL + document storage; simulated web/model.")
        browser.close()
finally:
    server.should_exit=True
    thread.join(10)
