"""Mobile-width browser regression for due tasks and interrupted review recovery."""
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
from test_family import seed_completed_reviews

dsn = os.environ["STUDY_TEST_DATABASE_URL"]
schema = "review_browser_" + uuid4().hex
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
database = PostgreSQL(dsn, schema)
server = None
thread = None
origin = "http://127.0.0.1:18086"


def click(page, name):
    page.get_by_role("button", name=name, exact=True).click()


def submit(ctx, sid, kind, **extra):
    result = ctx.request.post(origin + "/api/classrooms/" + sid + "/events",
                              data={"event_id": str(uuid4()), "step_id": "S04", "kind": kind, **extra})
    assert result.ok, result.text()
    return result.json()


try:
    database.migrate()
    server = uvicorn.Server(uvicorn.Config(create_app(database), host="127.0.0.1", port=18086,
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
        browser = p.chromium.launch(executable_path=os.environ["SFB_CHROME"], headless=True)
        ctx = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        key = ctx.request.post(origin + "/api/studio/families",
                               headers={"X-Editor-Key": os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
        assert ctx.request.post(origin + "/api/family/login", data={"key": key}).ok
        child = ctx.request.post(origin + "/api/family/learners",
                                 data={"label": "Synthetic review learner", "consent": True}).json()["id"]
        path = origin + "/api/family/learners/" + child
        seed_completed_reviews(database, child)
        ordinary = ctx.request.post(path + "/classrooms", data={"course_id": "my-toys"}).json()["session_id"]
        assert submit(ctx, ordinary, "camera_unavailable")["phase"] == "picture"
        assert submit(ctx, ordinary, "picture", choice="ball")["phase"] == "done"
        due = ctx.request.get(path + "/progress").json()["reviews"][0]["id"]
        with database.transaction() as db:
            db.execute("UPDATE learner_reviews SET due_at=now()-interval '1 hour' WHERE id=%s", (due,))
        retake = ctx.request.post(path + "/reviews/" + due).json()["session_id"]
        assert len(submit(ctx, retake, "camera_unavailable")["evidence"]) == 1
        with database.transaction() as db:
            db.execute("UPDATE classrooms SET expires_at=now()-interval '1 hour' WHERE session_id=%s", (retake,))
            # One additional due, never-started review, no old history can hide it.
            db.execute("UPDATE learner_reviews SET due_at=now()-interval '1 minute' WHERE session_id=%s AND delay_days=7", (ordinary,))

        # A fresh family browser (no previous classroom cookie) can continue
        # the expired retake straight from the learning tab.
        fresh = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        page = fresh.new_page()
        page.set_default_timeout(15000)
        page.goto(origin + "/?mode=family&tab=learning")
        page.get_by_label("家长凭证").fill(key)
        click(page, "家长登录")
        continue_button = page.get_by_role("region",name="Momo 推荐的下一步").get_by_role("button", name="继续推荐复习", exact=True)
        expect(continue_button).to_be_visible()
        expect(page.get_by_role("button",name="继续复习",exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="开始复习", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
        continue_position = continue_button.bounding_box()
        history = page.locator("details").filter(has=page.get_by_text("已结束复习记录", exact=True))
        assert continue_position and continue_position["y"] < 844
        assert not history.evaluate("(element) => element.open")
        history.locator("summary").click()
        expect(history.locator("li")).to_have_count(20)
        click(page, "加载更多历史记录")
        expect(history.locator("li")).to_have_count(40)
        history.locator("summary").click()
        continue_button.click()
        expect(page.get_by_role("heading", name="My Toys", exact=True)).to_be_visible()
        assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')") == retake
        assert fresh.request.get(origin + "/api/classrooms/" + retake).json()["phase"] == "picture"
        page.get_by_role("button", name="选择球", exact=True).click()
        expect(page.get_by_role("button", name="再玩一次")).to_be_visible()
        with database.transaction() as db:
            assert db.execute("SELECT count(*) AS n FROM classroom_events WHERE session_id=%s", (retake,)).fetchone()["n"] == 2
            assert str(db.execute("SELECT retake_session_id FROM learner_reviews WHERE id=%s", (due,)).fetchone()["retake_session_id"]) == retake
        page.goto(origin + "/?mode=family&tab=learning")
        expect(page.get_by_role("heading", name="复习任务")).to_be_visible()
        expect(page.get_by_role("button", name="继续复习")).to_have_count(0)
        expect(page.get_by_role("button", name="开始复习", exact=True)).to_be_visible()
        browser.close()
        print("PASS: mobile-width family review, 100 historical rows, first-page due action, history paging, same expired retake and preserved answer.")
finally:
    if server is not None:
        server.should_exit = True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
