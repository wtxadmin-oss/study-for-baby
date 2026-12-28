"""Production 390px family-shelf / publisher-tab / exact classroom return.

All family and publisher responses are synthetic. No account sign-in,
publisher content transfer, payment, or learning outcome is performed.
"""
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import json
import os
from playwright.sync_api import sync_playwright, expect

root=Path(__file__).resolve().parents[1]
dist=root/"frontend/dist"
assert (dist/"index.html").is_file()
sid="00000000-0000-4000-8000-000000000001"
book_base={"title":"Power Up Second Edition Level 1","edition":"second","level":"1",
           "source_url":"https://shop.cambridge.org/english/product/2700248230",
           "summary":"Publisher reference only.","source_kind":"publisher","study_topics":[]}
index="https://www.cambridge.es/en/catalogue/primary/courses/powerup2ed/digital"
resources=[{"role":role,"label":label,"unit":1,"isbn":isbn,"publisher_index_url":index,
            "component_url":f"https://shop.cambridge.org/english/product/{product}",
            "demo_url":f"https://www.blinklearning.com/v/1766063524/themes/tmpux/launch.php#responsive/book/{launch}",
            "access":"login_required","checked_on":"2026-12-28"}
           for role,label,isbn,product,launch in (
               ("pupil_book","学生用书 · Unit 1","9781009810029","2700248230","6921232/638498196"),
               ("activity_book","配套练习册 · Unit 1","9781009810081","2700248231","6921236/638498412"))]
candidate={**book_base,"publisher_resources":resources,"receipt":"fixture"}
saved={**book_base,"id":"second-synthetic","created_at":"2026-12-28","publisher_resources":resources}
original={**book_base,"id":"first-synthetic","title":"Power Up Level 1","edition":"original",
          "source_url":"https://www.cambridge.org/example","publisher_resources":[]}
room={"session_id":sid,"course":{"course_id":"family-pinned-fixture","title":"Pinned original story fixture",
       "version":2,"step_id":"S04","prompt":"Read with Momo.","flow":"full","timeout_seconds":5},
       "phase":"w-read","activity":{"id":"w-read","kind":"reading","prompt":"Read with Momo.",
       "teacher_action":"show","options":[],"reader_id":"i-like-to-read","reader_page":2},
       "result":None,"evidence":[]}
login="https://www.cambridgeone.org/login"

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(dist),**kwargs)
    def log_message(self,*args):
        pass

http=ThreadingHTTPServer(("127.0.0.1",0),Handler)
thread=Thread(target=http.serve_forever,daemon=True)
thread.start()
origin="http://127.0.0.1:"+str(http.server_port)
books=[original]
writes=[]
restores=[]
external=[]

def api(route):
    path=route.request.url.split(origin,1)[1].split("?")[0]
    if path=="/api/studio/session": value={"pilot":False,"authenticated":False}
    elif path=="/api/courses" or path=="/api/family/courses": value=[]
    elif path=="/api/family/learners": value={"learners":[]}
    elif path=="/api/family/library": value={"textbooks":books,"search_available":False}
    elif path=="/api/family/library/discover": value={"candidates":[candidate],"method":"catalog"}
    elif path=="/api/family/library/textbooks":
        writes.append(path);books.append(saved);value=saved
    elif path=="/api/classrooms/"+sid: restores.append(sid);value=room
    elif path=="/api/classrooms/"+sid+"/reader-page/2":
        route.fulfill(status=200,content_type="image/svg+xml",body='<svg xmlns="http://www.w3.org/2000/svg" width="160" height="240"><rect width="160" height="240" fill="#b9ddd3"/></svg>');return
    elif path=="/api/classrooms/"+sid+"/narration/w-read":
        route.fulfill(status=404,body="fixture");return
    else:
        if route.request.method not in ("GET","HEAD"): writes.append(path)
        value={"items":[],"jobs":[],"available":False,"search_available":False}
    route.fulfill(status=200,content_type="application/json",body=json.dumps(value))

def publisher(route):
    external.append((route.request.url,route.request.headers))
    route.fulfill(status=200,content_type="text/html",body="<h1>Synthetic publisher sign-in</h1>")

try:
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=os.getenv("SFB_CHROME","/usr/bin/chromium"),
                                   headless=True,args=["--no-sandbox"])
        ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
        ctx.add_init_script("sessionStorage.setItem('study-for-baby-s04',"+json.dumps(sid)+")")
        ctx.route("**/api/**",api)
        ctx.route("https://www.cambridgeone.org/**",publisher)
        page=ctx.new_page()
        page.goto(origin)
        expect(page.get_by_role("heading",name=room["course"]["title"])).to_be_visible()
        expect(page.get_by_role("img",name="原书第 2 页")).to_be_visible()
        assert restores==[sid]
        page.get_by_role("link",name="家长端",exact=True).click()
        shelf=page.get_by_role("region",name="家庭教材架")
        expect(shelf.get_by_role("heading",name=original["title"],exact=True)).to_be_visible()
        expect(shelf.get_by_role("link",name="已有授权？在 Cambridge One 查看")).to_have_count(0)
        page.get_by_label("想找什么教材？").fill("Power Up 第二版 Level 1 Unit 1")
        page.get_by_role("button",name="找教材",exact=True).click()
        results=page.get_by_role("region",name="教材搜索结果")
        def check(card):
            box=card.get_by_role("region",name="Cambridge One 教材授权")
            expect(box.get_by_text("学生用书 eBook",exact=True)).to_be_visible()
            expect(box.get_by_text("Practice Extra 官方在线练习",exact=True)).to_be_visible()
            expect(box.get_by_text("原练习册页面（Activity Book）",exact=True)).to_be_visible()
            expect(box.get_by_text("家庭授权与原页未核实",exact=True)).to_be_visible()
            expect(box.get_by_text("家庭授权与 Unit 1 未核实",exact=True)).to_be_visible()
            expect(box.get_by_text("未取得原页",exact=True)).to_be_visible()
            link=box.get_by_role("link",name="已有授权？在 Cambridge One 查看")
            expect(link).to_have_attribute("href",login)
            expect(link).to_have_attribute("target","_blank")
            expect(link).to_have_attribute("rel","noopener noreferrer")
            for resource in resources:
                expect(card.get_by_role("link",name=resource["label"],exact=True)).to_have_attribute("href",resource["demo_url"])
            return link
        check(results)
        results.get_by_role("button",name="加入我的教材架").click()
        card=shelf.get_by_role("article").filter(has=page.get_by_role("heading",name=book_base["title"],exact=True))
        link=check(card)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
        assert writes==["/api/family/library/textbooks"]
        with page.expect_popup() as opened:
            link.click()
        popup=opened.value
        expect(popup.get_by_role("heading",name="Synthetic publisher sign-in")).to_be_visible()
        assert popup.url==login and popup.evaluate("window.opener===null")
        assert external[0][0]==login and "referer" not in external[0][1]
        popup.close()
        assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==sid
        expect(card.get_by_role("region",name="Cambridge One 教材授权")).to_be_visible()
        page.go_back()
        expect(page.get_by_role("heading",name=room["course"]["title"])).to_be_visible()
        expect(page.get_by_role("img",name="原书第 2 页")).to_be_visible()
        assert restores==[sid,sid] and writes==["/api/family/library/textbooks"]
        browser.close()
    print("PASS edition-scoped access statuses, two previews, isolated publisher tab, exact pinned room return, no learning write")
finally:
    http.shutdown();thread.join(5)
