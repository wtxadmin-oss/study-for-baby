"""Real 390px guardian review route, no fake learning events or provider calls."""
import os
from datetime import datetime, timedelta, timezone
import sys
import threading
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

import psycopg
from psycopg import sql
from playwright.sync_api import expect, sync_playwright
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_REVIEW") != "1":
    raise SystemExit("Explicit disposable test environment is required.")
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "backend"))
os.environ["STUDY_WEB_ROOT"] = str(root / "frontend" / "dist")
os.environ["STUDY_EDITOR_KEY"] = "synthetic-editor-key-for-test-only"
for setting in ("STUDY_TTS_STORAGE", "STUDY_QWEN_SEARCH_KEY", "STUDY_WEB_SEARCH_KEY",
                "STUDY_DRAFT_MODEL_URL", "STUDY_KNOWLEDGE_STORAGE", "STUDY_PILOT_MODE"):
    os.environ.pop(setting, None)
from main import create_app
from store import PostgreSQL
from test_review_policy import publish_plan_courses

dsn = os.environ["STUDY_TEST_DATABASE_URL"]
schema = "review_plan_browser_" + uuid4().hex
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
database = PostgreSQL(dsn, schema)
server = None
thread = None
origin = "http://127.0.0.1:18088"


def click(page, name):
    page.get_by_role("button", name=name, exact=True).click()


def submit(ctx, sid, kind, **extra):
    result = ctx.request.post(origin + "/api/classrooms/" + sid + "/events",
                              data={"event_id": str(uuid4()), "step_id": "S04", "kind": kind, **extra})
    assert result.ok, result.text()
    return result.json()


try:
    database.migrate()
    publish_plan_courses(database)
    server = uvicorn.Server(uvicorn.Config(create_app(database), host="127.0.0.1", port=18088,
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

    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True)
        ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
        key=ctx.request.post(origin+"/api/studio/families",
                             headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
        assert ctx.request.post(origin+"/api/family/login",data={"key":key}).ok
        learner=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic adaptive","consent":True}).json()["id"]
        path=origin+"/api/family/learners/"+learner
        def complete(slug):
            room=ctx.request.post(path+"/classrooms",data={"course_id":slug}).json()
            sid=room["session_id"]
            answer=ctx.request.post(origin+"/api/classrooms/"+sid+"/events",data={
                "event_id":str(uuid4()),"activity_id":"w-check","kind":"picture","choice":"blue"})
            assert answer.ok and answer.json()["phase"]=="done",answer.text()
            return sid
        first=complete("qa-plan-a");second=complete("qa-plan-b");third=complete("qa-plan-c")
        assert ctx.request.get(path+"/progress").json()["review_plan"]==[]
        with database.transaction() as db:
            for sid,hours in ((first,3),(second,2),(third,1)):
                db.execute("UPDATE learner_reviews SET due_at=now()-make_interval(hours=>%s) WHERE session_id=%s",(hours,sid))
        page=ctx.new_page();page.set_default_timeout(15000)
        page.goto(origin+"/?mode=family&tab=learning")
        route=page.get_by_role("region",name="本次复习路线")
        next_card=page.get_by_role("region",name="Momo 推荐的下一步")
        expect(route.locator("li")).to_have_count(3)
        expect(route.locator("li").nth(0)).to_contain_text("Color practice A")
        expect(route.locator("li").nth(1)).to_contain_text("Shape practice")
        expect(route.locator("li").nth(2)).to_contain_text("Color practice B")
        expect(route.get_by_text("能力点：Shape recognition",exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        primary=ctx.request.get(path+"/progress").json()["next_review"]
        next_card.get_by_role("button",name="开始推荐复习",exact=True).click()
        expect(page.get_by_role("heading",name="Color practice A",exact=True)).to_be_visible()
        sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
        # Leaving an unfinished review returns to this exact retake, not
        # another suggestion. Reusing the original session retains version.
        page.goto(origin+"/?mode=family&tab=learning")
        expect(route).to_have_count(0)
        next_card.get_by_role("button",name="继续推荐复习",exact=True).click()
        expect(page.get_by_role("heading",name="Color practice A",exact=True)).to_be_visible()
        assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==sid
        page.get_by_role("button",name="选择蓝色圆形",exact=True).click()
        expect(page.get_by_role("button",name="再玩一次")).to_be_visible()
        page.goto(origin+"/?mode=family&tab=learning")
        expect(next_card.get_by_text("最近 24 小时已完成另一课程的复习",exact=False)).to_be_visible()
        expect(next_card.get_by_text("下一步：Shape practice",exact=False)).to_be_visible()
        expect(route.locator("li").nth(0)).to_contain_text("Shape practice")
        # A different family member with no evidence has no inherited plan.
        other=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic other learner","consent":True}).json()["id"]
        page.reload();click(page,"Synthetic other learner")
        expect(route).to_have_count(0)
        expect(next_card.get_by_role("button",name="选择教材或新课程")).to_be_visible()
        click(page,"Synthetic adaptive")
        expect(route.locator("li").nth(0)).to_contain_text("Shape practice")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        with database.transaction() as db:
            assert db.execute("SELECT count(*) AS n FROM classroom_events WHERE session_id=%s",(sid,)).fetchone()["n"]==1
            assert str(db.execute("SELECT retake_session_id FROM learner_reviews WHERE id=%s",(primary["review_id"],)).fetchone()["retake_session_id"])==sid
        # Today's card selects a real ordinary room ahead of another due review;
        # stale views never turn a completed room into a duplicate new one.
        ordinary=ctx.request.post(path+"/classrooms",data={"course_id":"qa-plan-c"}).json()
        ordinary_sid=ordinary["session_id"]
        page.reload();click(page,"Synthetic adaptive")
        today=page.get_by_role("region",name="Momo 推荐的下一步")
        expect(today.get_by_role("button",name="继续上次课堂")).to_be_enabled()
        expect(today.get_by_text("Shape practice",exact=False)).to_be_visible()
        assert today.get_by_role("button").count()==1
        assert today.get_by_role("button").bounding_box()["y"]<844
        page.screenshot(path=os.path.join(os.environ["TEMP"],"sfb-today-390.png"))
        page.set_viewport_size({"width":320,"height":844})
        expect(today.get_by_role("button",name="继续上次课堂")).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        assert today.get_by_role("button").bounding_box()["y"]+today.get_by_role("button").bounding_box()["height"]<=844
        page.screenshot(path=os.path.join(os.environ["TEMP"],"sfb-today-320.png"))
        page.set_viewport_size({"width":390,"height":844})
        # Hold a real response from the old learner, switch while it is
        # pending, and release it only after the new learner's read succeeds.
        held=[]
        def hold(route):
            held.append((route,route.fetch()))
        pattern="**/api/family/learners/"+learner+"/progress"
        page.route(pattern,hold)
        click(page,"查看学习记录")
        expect(today).to_have_count(0)
        # Wait for the intercepted real response, not merely React's
        # synchronous clearing of the previous recommendation.
        for _ in range(60):
            if held:break
            page.wait_for_timeout(50)
        assert len(held)==1
        click(page,"Synthetic other learner")
        expect(today.get_by_role("button",name="选择教材或新课程")).to_be_visible()
        held[0][0].fulfill(response=held[0][1])
        expect(today.get_by_role("button",name="选择教材或新课程")).to_be_visible()
        page.unroute(pattern,hold)
        today.get_by_role("button",name="选择教材或新课程").click()
        expect(page.get_by_role("button",name="我的教材",exact=True)).to_have_attribute("aria-pressed","true")
        click(page,"学习记录")
        expect(today.get_by_role("button",name="选择教材或新课程")).to_be_visible()
        click(page,"Synthetic adaptive")
        expect(today.get_by_role("button",name="继续上次课堂")).to_be_enabled()
        # The second context finishes it after the first context read.
        second=browser.new_context(viewport={"width":390,"height":844},is_mobile=True)
        assert second.request.post(origin+"/api/family/login",data={"key":key}).ok
        assert second.request.post(path+"/classrooms/"+ordinary_sid+"/resume").ok
        answer=second.request.post(origin+"/api/classrooms/"+ordinary_sid+"/events",data={
            "event_id":str(uuid4()),"activity_id":"w-check","kind":"picture","choice":"blue"})
        assert answer.ok and answer.json()["phase"]=="done"
        today.get_by_role("button",name="继续上次课堂").click()
        expect(page.get_by_text("这项学习可能已在其他设备完成或失效。",exact=False)).to_be_visible()
        expect(today.get_by_role("button",name="开始推荐复习")).to_be_enabled()
        with database.transaction() as db:
            assert db.execute("SELECT count(*) AS n FROM classrooms WHERE learner_id=%s",(learner,)).fetchone()["n"]==5
        ordinary2=ctx.request.post(path+"/classrooms",data={"course_id":"qa-plan-b"}).json()
        click(page,"查看学习记录")
        expect(today.get_by_role("button",name="继续上次课堂")).to_be_enabled()
        today.get_by_role("button",name="继续上次课堂").click()
        expect(page.get_by_role("heading",name="Color practice B",exact=True)).to_be_visible()
        assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==ordinary2["session_id"]
        second.close()
        browser.close()
        print("PASS 390px one today action, delayed learner/refresh isolation, exact ordinary resume and stale completion, distinct review course route, no duplicated events")
finally:
    if server is not None:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
