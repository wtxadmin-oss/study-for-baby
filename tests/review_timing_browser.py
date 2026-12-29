"""390px production UI with synthetic day-eight catch-up response."""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import json
import os
from playwright.sync_api import sync_playwright, expect

root=Path(__file__).resolve().parents[1]
dist=root/"frontend/dist"
assert (dist/"index.html").is_file()
learner="00000000-0000-4000-8000-000000000001"
first={"id":"review-1","course_id":"my-toys","version":1,"delay_days":1,
       "due_at":"2026-12-29T12:00:00Z","started_at":"2027-01-05T11:58:00Z",
       "completed_at":"2027-01-05T12:00:00Z","due":True,"status":"completed"}
second={**first,"id":"review-7","delay_days":7,"due_at":"2027-01-04T12:00:00Z",
        "started_at":"2027-01-05T12:03:00Z","completed_at":"2027-01-05T12:05:00Z"}
older={**first,"id":"legacy-completed","course_id":"legacy","completed_at":None}
pending={**first,"id":"pending","course_id":"other-course","status":"pending",
         "started_at":None,"completed_at":None}
started={**second,"id":"started","course_id":"other-course","status":"started","completed_at":None}
competency={"competency_id":"fixture","term":"Ball","review_days":1,"latest":first["completed_at"],
            "courses":["my-toys"],"correct":1,"incorrect":0,"unverified":0,"observation":0,"valid":1,"advisory":None}
evidence={"course_id":"my-toys","version":1,"stage":"picture","result":"picture_correct","count":1,"review_days":7}
progress={"reviews":[pending,started],"reviews_next":None,
          "completed_reviews":[second,first,older],"completed_reviews_next":None,
          "competencies":[competency],"evidence":[evidence]}

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(dist),**kwargs)
    def log_message(self,*args):
        pass

http=ThreadingHTTPServer(("127.0.0.1",0),Handler)
thread=Thread(target=http.serve_forever,daemon=True)
thread.start()
origin="http://127.0.0.1:"+str(http.server_port)
writes=[]

def api(route):
    path=route.request.url.split(origin,1)[1]
    if route.request.method not in ("GET","HEAD"): writes.append(path)
    if path=="/api/family/learners": value={"learners":[{"id":learner,"label":"Synthetic","media_consent":False}]}
    elif path=="/api/family/courses": value=[]
    elif path==f"/api/family/learners/{learner}/progress": value=progress
    elif path==f"/api/family/learners/{learner}/classrooms": value={"rooms":[]}
    elif path=="/api/family/library": value={"textbooks":[],"search_available":False}
    else: value={"items":[],"jobs":[],"available":False,"search_available":False}
    route.fulfill(status=200,content_type="application/json",body=json.dumps(value))

try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv("SFB_CHROME","/usr/bin/chromium"),
                                   headless=True,args=["--no-sandbox"])
        ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True,
                                timezone_id="Asia/Shanghai",locale="zh-CN")
        page=ctx.new_page()
        page.route("**/api/**",api)
        page.goto(origin+"/?mode=family&tab=learning")
        expect(page.get_by_text("计划天数不是实际间隔。可以在同一天补做多次复习，但不代表在不同日期独立记住。",exact=True)).to_be_visible()
        expect(page.get_by_role("button",name="开始复习",exact=True)).to_be_visible()
        expect(page.get_by_role("button",name="继续复习",exact=True)).to_be_visible()
        page.get_by_text("已结束复习记录",exact=True).click()
        def check(row):
            plan=page.evaluate("(date)=>new Date(date).toLocaleString()",row["due_at"])
            actual=page.evaluate("(date)=>new Date(date).toLocaleString()",row["completed_at"])
            card=page.get_by_role("listitem").filter(has=page.get_by_text(
                f"计划第 {row['delay_days']} 天复习 · 已完成",exact=True)).filter(has_text="my-toys")
            expect(card.get_by_text("计划时间 "+plan,exact=True)).to_be_visible()
            expect(card.get_by_text("实际完成 "+actual,exact=True)).to_be_visible()
            assert plan!=actual
        check(first);check(second)
        expect(page.get_by_text("实际完成时间未记录",exact=True)).to_be_visible()
        expect(page.get_by_text("实际开始 "+page.evaluate("(date)=>new Date(date).toLocaleString()",started["started_at"]),exact=True)).to_be_visible()
        expect(page.get_by_text("计划第 1 天复习 · my-toys",exact=False)).to_be_visible()
        page.get_by_text("查看活动证据明细",exact=True).click()
        expect(page.get_by_text("my-toys V1 · 计划第 7 天复习 · picture · picture_correct：1 次",exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        assert not writes
        browser.close()
    print("PASS planned 1/7 slots, two actual day-eight timestamps, missing date fallback, pending/resume and evidence labels")
finally:
    http.shutdown();thread.join(5)
