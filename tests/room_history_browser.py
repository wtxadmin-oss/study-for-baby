"""Two-room 390px browser/real FastAPI/PostgreSQL navigation regression."""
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

if os.getenv("SFB_DISPOSABLE_FAMILY_REVIEW")!="1":
    raise SystemExit("Explicit disposable test environment required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-history-test-only"
for setting in ("STUDY_DRAFT_MODEL_KEY","STUDY_QWEN_SEARCH_KEY","STUDY_WEB_SEARCH_KEY","STUDY_VOLCENGINE_SPEECH_API_KEY","STUDY_PILOT_MODE"):
    os.environ.pop(setting,None)
from main import create_app
from store import PostgreSQL

dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="room_history_"+uuid4().hex
origin="http://127.0.0.1:18087"
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
database=PostgreSQL(dsn,schema)
server=thread=None

try:
    database.migrate()
    server=uvicorn.Server(uvicorn.Config(create_app(database),host="127.0.0.1",port=18087,log_level="warning",access_log=False))
    thread=threading.Thread(target=server.run,daemon=True)
    thread.start()
    for _ in range(100):
        try:
            if urlopen(origin+"/api/health",timeout=1).status==200:break
        except OSError:time.sleep(.1)
    else:raise RuntimeError("API not ready")
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True)
        ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
        ctx.add_init_script("""(() => {window.navigationMarker=Math.random(); const Native=window.Audio; window.audioCount=0;
            window.Audio=function(...args){window.audioCount++;return new Native(...args)};window.Audio.prototype=Native.prototype;})()""")
        key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
        assert ctx.request.post(origin+"/api/family/login",data={"key":key}).ok
        learners=[]
        for name in ("Fixture learner A","Fixture learner B"):
            learners.append(ctx.request.post(origin+"/api/family/learners",data={"label":name,"consent":True}).json()["id"])
        page=ctx.new_page()
        page.set_default_timeout(12000)
        gets=[]
        page.on("request",lambda r:gets.append(r.url) if r.method=="GET" and r.url.startswith(origin+"/api/classrooms/") else None)
        def family():
            expect(page.get_by_role("heading",name="家长管理端")).to_be_visible()
        def open_room(name):
            page.get_by_role("button",name=name,exact=True).click()
            page.get_by_label("选择课程").select_option("my-toys")
            page.get_by_role("button",name="开始关联课堂",exact=True).click()
            expect(page.get_by_role("heading",name="My Toys",exact=True)).to_be_visible()
            return page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
        def counts():
            with database.transaction() as db:
                return [(str(row["session_id"]),str(row["learner_id"]),row["n"]) for row in db.execute(
                    """SELECT c.session_id,c.learner_id,count(e.event_id) AS n FROM classrooms c LEFT JOIN classroom_events e USING(session_id)
                    GROUP BY c.session_id,c.learner_id ORDER BY c.session_id""").fetchall()]
        page.goto(origin+"/?mode=family&tab=learning")
        family()
        marker=page.evaluate("navigationMarker")
        a=open_room("Fixture learner A")
        page.get_by_role("button",name="用图片继续",exact=True).click()
        expect(page.get_by_role("button",name="选择球",exact=True)).to_be_visible()
        assert page.evaluate("navigationMarker")==marker
        page.get_by_role("link",name="家长端",exact=True).click()
        family()
        page.get_by_role("button",name="学习记录",exact=True).click()
        b=open_room("Fixture learner B")
        assert a!=b
        assert page.evaluate("history.state")=={"sfb":"room","id":b,"source":"family"}
        assert a not in page.url and b not in page.url
        before=counts()
        assert {sid:(owner,n) for sid,owner,n in before}=={a:(learners[0],1),b:(learners[1],0)}
        page.go_back();family()
        gets.clear()
        page.go_back()
        page.wait_for_function("document.querySelector('main.classroom-page')!==null")
        # Exact physical entry A, not the latest tab-wide pointer B.
        expect(page.get_by_role("button",name="选择球",exact=True)).to_be_visible(timeout=8000)
        assert origin+"/api/classrooms/"+a in gets and origin+"/api/classrooms/"+b not in gets,gets
        assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==a
        assert page.evaluate("navigationMarker")==marker
        assert counts()==before
        page.reload()
        expect(page.get_by_role("button",name="选择球",exact=True)).to_be_visible()
        assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==a
        page.go_forward();family()
        gets.clear()
        page.go_forward()
        expect(page.get_by_role("button",name="用图片继续",exact=True)).to_be_visible()
        assert origin+"/api/classrooms/"+b in gets and origin+"/api/classrooms/"+a not in gets,gets
        assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==b
        assert counts()==before
        # Temporary transport loss must retry A, never resolve via B.
        page.go_back();family()
        gets.clear()
        page.route(origin+"/api/classrooms/"+a,lambda route:route.abort(),times=1)
        page.go_back()
        retry=page.get_by_role("button",name="重试恢复原课堂",exact=True)
        expect(retry).to_be_visible()
        assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==b
        retry.click()
        expect(page.get_by_role("button",name="选择球",exact=True)).to_be_visible()
        assert origin+"/api/classrooms/"+a in gets and origin+"/api/classrooms/"+b not in gets,gets
        assert counts()==before
        page.go_forward();family()
        page.go_forward()
        expect(page.get_by_role("button",name="用图片继续",exact=True)).to_be_visible()
        # Old bare-path history entries cannot safely select a room.
        page.evaluate("history.pushState(null,'',location.pathname)")
        page.go_back()
        expect(page.get_by_role("button",name="用图片继续",exact=True)).to_be_visible()
        gets.clear()
        page.go_forward()
        expect(page.get_by_role("heading",name="选一节课",exact=True)).to_be_visible()
        assert page.evaluate("history.state")=={"sfb":"lobby"}
        assert not gets,gets
        page.reload()
        expect(page.get_by_role("heading",name="选一节课",exact=True)).to_be_visible()
        assert not gets,gets
        page.go_back()
        expect(page.get_by_role("button",name="用图片继续",exact=True)).to_be_visible()
        # A has expired; do not silently fall back to B or create another session.
        with database.transaction() as db:
            db.execute("UPDATE classrooms SET expires_at=now()-interval '1 minute' WHERE session_id=%s",(a,))
        page.go_back();family()
        gets.clear()
        page.go_back();family()
        expect(page.get_by_text("原课堂已过期或当前浏览器无法访问，请在最近课堂中选择继续学习。",exact=True)).to_be_visible()
        assert origin+"/api/classrooms/"+a in gets and origin+"/api/classrooms/"+b not in gets,gets
        assert "mode=family" in page.url and "tab=learning" in page.url
        assert page.evaluate("history.state")=={"sfb":"unavailable"}
        assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==b
        assert counts()==before
        page.reload();family()
        expect(page.get_by_text("原课堂已过期或当前浏览器无法访问，请在最近课堂中选择继续学习。",exact=True)).to_be_visible()
        page.go_forward();family()
        page.go_forward()
        expect(page.get_by_role("button",name="用图片继续",exact=True)).to_be_visible()
        assert counts()==before
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        # A pending invitation survives refresh without leaving a bearer in
        # history or the address bar. It is synthetic and never redeemed.
        invite=ctx.new_page()
        invite.goto(origin+"/#invite="+"a"*40+"&course=my-toys")
        expect(invite.get_by_role("button",name="进入受邀课堂",exact=True)).to_be_visible()
        entry=invite.evaluate("history.state")
        assert set(entry)=={"sfb","id"} and entry["sfb"]=="invitation" and "a"*40 not in str(entry)
        assert not invite.evaluate("location.hash")
        invite.reload()
        expect(invite.get_by_role("button",name="进入受邀课堂",exact=True)).to_be_visible()
        invite.goto(origin+"/#invite="+"b"*40+"&course=my-toys")
        expect(invite.get_by_role("button",name="进入受邀课堂",exact=True)).to_be_visible()
        invite.wait_for_function("(id)=>history.state?.sfb==='invitation'&&history.state.id!==id",arg=entry["id"])
        invite.go_back()
        expect(invite.get_by_role("button",name="进入受邀课堂",exact=True)).to_have_count(0)
        invite.go_forward()
        expect(invite.get_by_role("button",name="进入受邀课堂",exact=True)).to_be_visible()
        assert counts()==before
        browser.close()
        print("PASS two distinct family rooms Back/Forward/refresh, exact original grants, retry, unknown/expired history recovery, pending invite refresh, no cross-room or duplicate evidence")
finally:
    if server:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
