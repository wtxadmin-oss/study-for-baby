"""Actual mobile-width evidence-priority and pinned adaptive guidance."""
import os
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

dsn = os.environ["STUDY_TEST_DATABASE_URL"]
schema = "adaptive_browser_" + uuid4().hex
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
database = PostgreSQL(dsn, schema)
server = None
thread = None
origin = "http://127.0.0.1:18087"


def click(page, name):
    page.get_by_role("button", name=name, exact=True).click()


def submit(ctx, sid, kind, **extra):
    result = ctx.request.post(origin + "/api/classrooms/" + sid + "/events",
                              data={"event_id": str(uuid4()), "step_id": "S04", "kind": kind, **extra})
    assert result.ok, result.text()
    return result.json()


try:
    database.migrate()
    server = uvicorn.Server(uvicorn.Config(create_app(database), host="127.0.0.1", port=18087,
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
        def original(choice):
            sid=ctx.request.post(path+"/classrooms",data={"course_id":"my-toys"}).json()["session_id"]
            assert submit(ctx,sid,"camera_unavailable")["phase"]=="picture"
            assert submit(ctx,sid,"picture",choice=choice)["phase"]=="done"
            return sid
        good=original("ball")
        missed=original("other")
        next_review=ctx.request.get(path+"/progress").json()["next_review"]
        assert next_review["action"]=="wait"
        page=ctx.new_page();page.set_default_timeout(15000)
        page.goto(origin+"/?mode=family&tab=learning")
        card=page.get_by_role("region",name="Momo 推荐的下一步")
        expect(card.get_by_text("下次计划复习",exact=False)).to_be_visible()
        expect(card.get_by_role("button")).to_have_count(0)
        with database.transaction() as db:
            db.execute("UPDATE learner_reviews SET due_at=now()-interval '2 hours' WHERE session_id=%s AND delay_days=1",(good,))
            db.execute("UPDATE learner_reviews SET due_at=now()-interval '1 hour' WHERE session_id=%s AND delay_days=1",(missed,))
        page.reload()
        expect(card.get_by_text("优先复习仍有答错记录的活动",exact=False)).to_be_visible()
        recommendation=ctx.request.get(path+"/progress").json()["next_review"]
        assert recommendation["reason"]=="recent_missed"
        btn=card.get_by_role("button",name="开始推荐复习")
        expect(btn).to_be_visible()
        assert btn.bounding_box()["y"]<844
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        btn.click()
        expect(page.get_by_role("heading",name="My Toys")).to_be_visible()
        expect(page.get_by_text("这一步上次需要练习",exact=False)).to_have_count(0)
        click(page,"用图片继续")
        focus=page.get_by_text("这一步上次需要练习",exact=False)
        expect(focus).to_be_visible()
        sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
        room=ctx.request.get(origin+"/api/classrooms/"+sid).json()
        assert room["review_guidance"]["current_focus"] is True
        assert "correct_option_id" not in room["activity"]
        page.reload()
        expect(focus).to_be_visible()
        click(page,"选择球")
        expect(page.get_by_role("button",name="再玩一次")).to_be_visible()
        expect(focus).to_have_count(0)
        page.goto(origin+"/?mode=family&tab=learning")
        expect(card.get_by_text("按计划进行下一次复习。",exact=True)).to_be_visible()
        assert ctx.request.get(path+"/progress").json()["next_review"]["review_id"]!=recommendation["review_id"]
        browser.close()
        print("PASS 390px evidence-driven due recommendation, no early launch, pinned adaptive focus, independent answer, reload and next review.")
finally:
    if server is not None:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
