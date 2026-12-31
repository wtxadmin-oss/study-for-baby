"""Actual mobile-width evidence-priority and pinned adaptive guidance."""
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
        expect(card.get_by_role("button",name="选择教材或新课程")).to_be_visible()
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
        # Actual competency-bound choices and two overdue retakes on the
        # same day: an eight-day gap and a five-minute gap, not two spaced checks.
        editor={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}
        target=next(x for x in ctx.request.get(origin+"/api/studio/knowledge/entries",headers=editor).json()["entries"] if x["kind"]=="competency")
        template=next(x["draft"] for x in ctx.request.get(origin+"/api/studio/templates",headers=editor).json() if x["course_id"]=="my-colors")
        template["workflow"]=[{**template["activities"]["picture"],"id":"w-competency","kind":"picture","competency_id":target["id"]}]
        slug="qa-spaced-browser"
        preview=ctx.request.post(origin+"/api/studio/preview",headers=editor,
            data={"course_id":slug,"expected_version":0,"draft":template})
        assert preview.ok,preview.text()
        pub=ctx.request.post(origin+"/api/studio/publish",headers=editor,data={"preview_token":preview.json()["preview_token"]})
        assert pub.ok,pub.text()
        child=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic intervals","consent":True}).json()["id"]
        child_path=origin+"/api/family/learners/"+child
        now=datetime.now(timezone.utc).replace(microsecond=0)-timedelta(minutes=10)
        def choice(room,value,actual):
            sid=room["session_id"]
            posted=ctx.request.post(origin+"/api/classrooms/"+sid+"/events",
                data={"event_id":str(uuid4()),"activity_id":"w-competency","kind":"picture","choice":value})
            assert posted.ok and posted.json()["phase"]=="done",posted.text()
            with database.transaction() as db:
                db.execute("UPDATE classroom_events SET created_at=%s WHERE session_id=%s",(actual,sid))
            return sid
        initial=choice(ctx.request.post(child_path+"/classrooms",data={"course_id":slug}).json(),"blue",now-timedelta(days=8))
        planned=ctx.request.get(child_path+"/progress").json()
        assert planned["actual_review_intervals"]==[]
        with database.transaction() as db:
            db.execute("UPDATE learner_reviews SET due_at=now()-interval '1 hour' WHERE session_id=%s",(initial,))
        due=sorted(ctx.request.get(child_path+"/progress").json()["reviews"],key=lambda r:r["delay_days"])
        choice(ctx.request.post(child_path+"/reviews/"+due[0]["id"]).json(),"red",now)
        choice(ctx.request.post(child_path+"/reviews/"+due[1]["id"]).json(),"blue",now+timedelta(minutes=5))
        page.reload()
        click(page,"Synthetic intervals")
        panel=page.get_by_role("region",name="实际间隔复习证据")
        expect(panel.get_by_text("满 24 小时：答对 1 题次 · 答错 0 题次（1 次课堂）",exact=True)).to_be_visible()
        expect(panel.get_by_text("不足 24 小时：答对 0 题次 · 答错 1 题次",exact=True)).to_be_visible()
        expect(panel.get_by_text("最近同题答题相隔 0 天 0 小时 5 分钟 · 答错",exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        click(page,"Synthetic adaptive")
        expect(panel.get_by_text("暂无可比较的同题复习答题证据。",exact=True)).to_be_visible()
        # An existing approved course with a different answer image is
        # suggested for the learner who has scored that competency, not for
        # the sibling. This starts an ordinary course, not another retake.
        import copy
        alternate=copy.deepcopy(template)
        alternate["title"]="Red Shapes Practice"
        alternate["workflow"][0]["options"][0]["asset_id"]="red-square"
        alternate["workflow"][0]["options"][0]["label"]="红色方形"
        alt_slug="qa-alternate-browser"
        preview=ctx.request.post(origin+"/api/studio/preview",headers=editor,
            data={"course_id":alt_slug,"expected_version":0,"draft":alternate})
        assert preview.ok,preview.text()
        assert ctx.request.post(origin+"/api/studio/publish",headers=editor,
            data={"preview_token":preview.json()["preview_token"]}).ok
        page.reload()
        alt_region=page.get_by_role("region",name="同能力点拓展练习")
        expect(alt_region).to_have_count(0)
        click(page,"Synthetic intervals")
        expect(alt_region.get_by_text("Red Shapes Practice",exact=False)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        # Drop the start before it reaches the API, then simulate a server
        # commit whose response never reaches the mobile browser.
        alt_url=child_path+"/alternate-practice"
        recovery=page.get_by_role("region",name="拓展练习恢复")
        page.route(alt_url,lambda route:route.abort())
        alt_region.get_by_role("button",name="开始拓展练习").click()
        expect(page.get_by_text("暂时无法确认课堂是否已开始",exact=False)).to_be_visible()
        expect(alt_region.get_by_role("button",name="开始拓展练习")).to_be_enabled()
        expect(recovery).to_have_count(0)
        assert not any(r["course_id"]==alt_slug for r in ctx.request.get(child_path+"/classrooms").json()["rooms"])
        page.unroute(alt_url)
        committed=[]
        def lose_response(route):
            response=route.fetch()
            assert response.status==201,response.text()
            committed.append(response.json()["session_id"])
            route.abort()
        page.route(alt_url,lose_response)
        alt_region.get_by_role("button",name="开始拓展练习").click()
        expect(recovery.get_by_role("button",name="继续刚才的拓展练习")).to_be_visible()
        expect(alt_region).to_have_count(0)
        assert len(committed)==1
        assert len([r for r in ctx.request.get(child_path+"/classrooms").json()["rooms"] if r["course_id"]==alt_slug])==1
        recovery.get_by_role("button",name="继续刚才的拓展练习").click()
        expect(page.get_by_role("heading",name="Red Shapes Practice",exact=True)).to_be_visible()
        sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
        assert sid==committed[0]
        page.unroute(alt_url)
        selected=ctx.request.get(origin+"/api/classrooms/"+sid).json()
        assert selected["course"]["course_id"]==alt_slug
        assert "review_guidance" not in selected and "correct_option_id" not in selected["activity"]
        page.reload()
        expect(page.get_by_role("heading",name="Red Shapes Practice",exact=True)).to_be_visible()
        click(page,"选择红色方形")
        expect(page.get_by_role("button",name="再玩一次")).to_be_visible()
        page.goto(origin+"/?mode=family&tab=learning")
        click(page,"Synthetic intervals")
        expect(alt_region).to_have_count(0)
        assert ctx.request.get(child_path+"/progress").json()["alternate_practice"]==[]
        # A delayed reconciliation for another profile must not navigate
        # or expose that profile's resumed room after the active child changes.
        third=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic switch","consent":True}).json()["id"]
        third_path=origin+"/api/family/learners/"+third
        choice(ctx.request.post(third_path+"/classrooms",data={"course_id":slug}).json(),"blue",now)
        page.reload()
        click(page,"Synthetic switch")
        expect(alt_region.get_by_role("button",name="开始拓展练习")).to_be_enabled()
        pending=[]
        dropped=[]
        third_start=third_path+"/alternate-practice"
        third_recent=third_path+"/classrooms"
        def lose_third(route):
            response=route.fetch()
            assert response.status==201,response.text()
            dropped.append(response.json()["session_id"])
            route.abort()
        def hold_recent(route):
            if dropped and route.request.method=="GET":
                pending.append(route)
            else:
                route.continue_()
        page.route(third_start,lose_third)
        page.route(third_recent,hold_recent)
        alt_region.get_by_role("button",name="开始拓展练习").click()
        expect(page.get_by_text("暂时无法确认课堂是否已开始",exact=False)).to_be_visible()
        for _ in range(30):
            if pending:break
            page.wait_for_timeout(50)
        assert pending and len(dropped)==1
        click(page,"Synthetic adaptive")
        expect(recovery).to_have_count(0)
        for request in pending:request.fulfill(response=request.fetch())
        page.unroute(third_recent)
        page.unroute(third_start)
        expect(page.get_by_role("heading",name="家长管理端")).to_be_visible()
        expect(recovery).to_have_count(0)
        click(page,"Synthetic switch")
        recent=page.locator("strong").filter(has_text="Red Shapes Practice · V")
        expect(recent).to_be_visible()
        assert len([r for r in ctx.request.get(third_path+"/classrooms").json()["rooms"] if r["course_id"]==alt_slug])==1
        browser.close()
        print("PASS alternate-practice precommit abort, committed response loss, explicit same-room resume, and learner-switch isolation.")
        print("PASS actual 24-hour versus five-minute same-item evidence and learner isolation.")
        print("PASS 390px evidence-driven due recommendation, no early launch, pinned adaptive focus, independent answer, reload and next review.")
finally:
    if server is not None:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
