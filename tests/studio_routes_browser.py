"""Disposable, real-browser teacher route audit and manual rehearsal."""
import os
import sys
import threading
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

import psycopg
from psycopg import sql
from playwright.sync_api import sync_playwright, expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_PLATFORM") != "1":
    raise SystemExit("Explicit disposable DB required.")
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
os.environ["STUDY_WEB_ROOT"] = str(root / "frontend/dist")
os.environ["STUDY_EDITOR_KEY"] = "synthetic-studio-routes-editor"
os.environ["STUDY_REVIEWER_KEY"] = "synthetic-studio-routes-reviewer"
os.environ["STUDY_REQUIRE_REVIEW"] = "1"
from store import PostgreSQL
from main import create_app

dsn = os.environ["STUDY_TEST_DATABASE_URL"]
schema = "studio_routes_browser_" + uuid4().hex
origin = "http://127.0.0.1:18069"
with psycopg.connect(dsn) as db:
    db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server = thread = None
try:
    database = PostgreSQL(dsn, schema)
    database.migrate()
    server = uvicorn.Server(uvicorn.Config(create_app(database), host="127.0.0.1", port=18069,
                                           log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        try:
            if urlopen(origin + "/api/health", timeout=1).status == 200:
                break
        except OSError:
            time.sleep(.1)
    else:
        raise RuntimeError("API did not start.")
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ["SFB_CHROME"], headless=True)
        ctx = browser.new_context(viewport={"width":1440,"height":900})
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
        page = ctx.new_page()
        page.set_default_timeout(15000)
        page.goto(origin + "/?mode=studio")
        page.get_by_label("教研密钥").fill(os.environ["STUDY_EDITOR_KEY"])
        page.get_by_role("button", name="进入教研工作台", exact=True).click()
        page.get_by_label("课程模板").select_option("my-colors")
        page.get_by_role("button", name="复制为新课程", exact=True).click()
        page.get_by_label("新课程标识").fill("qa-route-audit")
        page.get_by_label("课程标题").fill("Synthetic routes")
        page.get_by_role("button", name="启用多步骤模式", exact=True).click()
        page.get_by_role("button", name="添加听音选图", exact=True).click()
        page.locator("ol.studio-outline li").filter(has_text="听音选图").get_by_role("button").click()
        page.get_by_role("button", name="上移活动", exact=True).click()
        page.get_by_text("分支与反馈", exact=True).click()
        for label in ("答对或识别到目标实物","答错或识别到其他物体","跳过或未能识别"):
            page.locator(".studio-inspector label").filter(has_text=label).locator("select").select_option("done")
        page.get_by_role("button", name="生成预览", exact=True).click()
        audit = page.get_by_role("region", name="分支路线检查")
        rehearsal = page.get_by_role("region", name="待发布演练")
        def coverage(n):
            expect(audit).to_contain_text(f"手动演练覆盖 {n} / 5 条")
        coverage(0)
        expect(audit).to_contain_text("从起点无法到达")
        expect(audit).to_contain_text("存在不经过计分活动就结束的路线")
        expect(rehearsal.get_by_role("button",name="提交人工审核")).to_be_disabled()
        audit.get_by_text("查看各活动分支及覆盖",exact=True).click()
        expect(audit.get_by_text("未演练",exact=True)).to_have_count(5)
        def click(name):
            rehearsal.get_by_role("button",name=name,exact=True).click()
        click("模拟跳过听音题")
        coverage(1)
        click("重新演练")
        coverage(1)
        click("模拟播放完成")
        coverage(2)
        click("选择第 1 张图")
        coverage(3)
        click("重新演练")
        click("模拟播放完成")
        coverage(3)
        click("选择第 2 张图")
        coverage(4)
        click("重新演练")
        click("模拟播放完成")
        click("模拟跳过听音题")
        coverage(5)
        expect(audit.get_by_text("已演练",exact=True)).to_have_count(5)
        expect(rehearsal.get_by_role("button",name="提交人工审核")).to_be_enabled()
        page.set_viewport_size({"width":390,"height":844})
        audit.scroll_into_view_if_needed()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        assert audit.evaluate("(el)=>el.scrollWidth<=el.clientWidth+1")
        page.get_by_label("课程标题").fill("Synthetic routes revised")
        expect(audit).to_have_count(0)
        page.get_by_role("button", name="生成预览", exact=True).click()
        coverage(0)
        with database.transaction() as db:
            assert db.execute("SELECT count(*) AS n FROM classrooms").fetchone()["n"]==0
            assert db.execute("SELECT count(*) AS n FROM classroom_events").fetchone()["n"]==0
            assert db.execute("SELECT count(*) AS n FROM course_versions WHERE course_id='qa-route-audit'").fetchone()["n"]==0
        assert all(c["course_id"]!="qa-route-audit" for c in ctx.request.get(origin+"/api/courses").json())
        print("PASS real desktop and 390px Studio audit: unreachable step, unscored path, five manual outcomes, draft-edit invalidation and no classroom/publication writes.")
        browser.close()
finally:
    if server:
        server.should_exit = True
        thread.join(10)
    with psycopg.connect(dsn) as db:
        db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
