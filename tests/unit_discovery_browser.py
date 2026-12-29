"""Real 390px discovery, precise selection and exact-family start. Synthetic PDFs only."""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4
import psycopg
from psycopg import sql
from playwright.sync_api import sync_playwright,expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1":
    raise SystemExit("Explicit disposable test DB required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
for name in ("STUDY_DRAFT_MODEL_KEY","STUDY_WEB_SEARCH_KEY","STUDY_QWEN_SEARCH_KEY","STUDY_VOLCENGINE_SPEECH_API_KEY",
             "STUDY_OPEN_LIBRARY_SEARCH","STUDY_TTS_STORAGE"):
    os.environ.pop(name,None)
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-unit-discovery-key"
from main import create_app
from store import PostgreSQL
from test_private_reading import pdf_bytes
from test_workbook_audio import wav_bytes
from family_media import object_path
from uuid import UUID
import knowledge_web,textbook_bibliography
knowledge_web.web_available=lambda:False
textbook_bibliography.available=lambda:False

dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="unit_discovery_browser_"+uuid4().hex
origin="http://127.0.0.1:18074"
with psycopg.connect(dsn) as db:
    db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["STUDY_READING_STORAGE"]=str(Path(tmp)/"readers")
        os.environ["STUDY_FAMILY_MEDIA_STORAGE"]=str(Path(tmp)/"media")
        database=PostgreSQL(dsn,schema);database.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(database),host="127.0.0.1",port=18074,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health",timeout=1).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("API failed to start.")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=["--no-sandbox"])
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
            page=ctx.new_page();page.set_default_timeout(20000)
            key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            base=origin+"/api/family"
            page.goto(origin+"/?mode=family")
            page.get_by_label("家长凭证").fill(key);page.get_by_role("button",name="家长登录",exact=True).click()
            expect(page.get_by_role("region",name="家庭教材架")).to_be_visible()
            def upload(title,lines):
                r=ctx.request.post(base+"/library/readers",multipart={"title":title,"rights":"true",
                    "file":{"name":"synthetic.pdf","mimeType":"application/pdf","buffer":pdf_bytes(lines)}})
                assert r.status==201,r.text()
                return r.json()
            def pair(unit,title):
                pupil=upload(f"Synthetic pupil {unit}",[f"Unit {unit} {title}","A blue door. Track P2."])
                workbook=upload(f"Synthetic workbook {unit}",[f"Unit {unit} {title}","2 Draw a door."])
                def component(r,isbn):
                    return {"reader_id":r["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                         "first_page":1,"last_page":2,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
                result=ctx.request.post(base+"/library/unit-sources",data={"unit_number":unit,"unit_title":title,
                    "pupil_book":component(pupil,"9781009810029"),"activity_book":component(workbook,"9781009810081")})
                assert result.status==201,result.text()
                return result.json()
            one=pair(1,"Our new school");two=pair(2,"At home")
            audio=wav_bytes(1000)
            uploaded=ctx.request.post(base+"/library/media",multipart={"file":{"name":"fixture.wav","mimeType":"audio/wav","buffer":audio}})
            assert uploaded.status==201,uploaded.text()
            media_id=uploaded.json()["id"]
            job_id=str(uuid4())
            r=ctx.request.post(base+"/paired-reader-authoring-jobs",data={"request_id":job_id,"manifest_id":two["id"],
                "objective":"Learn a classroom object.","understanding":{"page":2,"question":"What color is the door?",
                "correct":"Blue","alternate":"Red","evidence":"blue door"},"workbook":{"page":2,"printed_page":7,
                "label":"2 Draw a door.","hint":"Think about its shape.","confirm_reviewed":True},"pupil_audio":[{"page":2,"track_label":"Track P2","media_id":media_id}],"confirm_reviewed":True})
            assert r.status==202,r.text()
            for _ in range(100):
                job=ctx.request.get(base+"/authoring-jobs/"+job_id).json()
                if job["status"]=="succeeded":break
                time.sleep(.15)
            else:raise AssertionError(job)
            learner=ctx.request.post(base+"/learners",data={"label":"A Synthetic family","consent":True}).json()["id"]
            sibling=ctx.request.post(base+"/learners",data={"label":"B Synthetic family","consent":True}).json()["id"]
            page.reload()
            def search(q):
                page.get_by_label("想找什么教材？").fill(q)
                page.get_by_role("button",name="找教材",exact=True).click()
                results=page.get_by_role("region",name="教材搜索结果")
                expect(results).to_be_visible()
                return results
            result=search("Power Up 第二版 Level 1 Unit 5")
            expect(result.get_by_text("尚未核实该单元",exact=False)).to_be_visible()
            expect(result.get_by_role("link",name="学生用书 · Unit 1")).to_have_count(0)
            expect(result.get_by_role("region",name="公开学生用书原页样章")).to_have_count(0)
            result.get_by_role("button",name="加入我的教材架").click()
            author=page.get_by_role("region",name="家庭专属课程")
            expect(author.get_by_label("参考单元")).to_have_value("unverified")
            expect(author.get_by_text("Unit 5 尚未核实",exact=True)).to_have_count(1)
            expect(author.get_by_role("button",name="生成补充练习（不含原书）")).to_be_disabled()
            expect(author.get_by_role("button",name="使用标准课程模板")).to_be_disabled()
            shelf=page.get_by_role("region",name="家庭教材架")
            expect(shelf.get_by_role("link",name="学生用书 · Unit 1")).to_have_count(0)
            result=search("Power Up 初版 Level 1 Unit 1")
            expect(result.get_by_role("region",name="公开学生用书原页样章")).to_have_count(0)
            result=search("Power Up 初版 Level 1 Unit 5")
            expect(result.get_by_text("仅核实该单元教学目录",exact=False)).to_be_visible()
            expect(result.get_by_role("region",name="公开学生用书原页样章")).to_have_count(0)
            result.get_by_role("button",name="加入我的教材架").click()
            expect(author.get_by_label("参考单元")).to_have_value("1") # Unit 5's actual curated topic index, NOT Unit 1.
            expect(author.get_by_role("paragraph").filter(has_text="Unit 5：识别玩具")).to_be_visible()
            assert len(ctx.request.get(base+"/authoring-jobs").json()["jobs"])==1
            page.reload()
            author=page.get_by_role("region",name="家庭专属课程")
            expect(author.get_by_label("参考单元")).to_have_value("1")
            expect(author.get_by_role("paragraph").filter(has_text="Unit 5：识别玩具")).to_be_visible()
            result=search("Power Up 第二版 Level 1 Unit 2")
            matches=result.get_by_role("region",name="本家庭匹配单元")
            expect(matches.get_by_role("heading",name="Power Up · 第二版 · Level 1 · Unit 2")).to_be_visible()
            expect(matches.get_by_text("Unit 1",exact=False)).to_have_count(0)
            expect(matches.get_by_role("button",name="开始这一版课堂")).to_have_count(0)
            existing=matches.get_by_role("region",name="本单元已有备课")
            expect(existing.get_by_text("等待家长确认",exact=True)).to_be_visible()
            existing.get_by_role("button",name="查看这份已有备课").click()
            focused=author.get_by_role("article",name="本次找到的已有备课")
            expect(focused).to_be_focused()
            expect(focused.get_by_text("预览课堂内容")).to_be_visible()
            assert focused.locator("details").evaluate("(el)=>el.open")
            focused.get_by_role("button",name="确认课程").click()
            expect(matches.get_by_role("button",name="开始这一版课堂")).to_be_enabled()
            expect(matches.get_by_role("region",name="本单元已有备课")).to_have_count(0)
            published=ctx.request.get(base+"/courses").json()
            published=next(r for r in published if r["course_id"]=="family-"+job_id.replace("-",""))
            # A selected exact manifest opens its paired editor, not another default unit.
            matches.get_by_role("button",name="用这份原书准备课堂").click()
            selected=page.get_by_role("region",name="已核对的单元来源")
            expect(selected.get_by_role("heading",name="Unit 2 · At home",exact=True)).to_be_visible()
            expect(selected.get_by_role("form",name="原书与原练习册课堂")).to_be_visible()
            assert len(ctx.request.get(base+"/authoring-jobs").json()["jobs"])==1
            expect(matches.get_by_label("搜索结果学习档案")).to_have_value(learner)
            assert not ctx.request.get(base+"/learners/"+learner+"/classrooms").json()["rooms"]
            # Commit the start on the server but drop its response; the browser
            # must read the actual room and offer explicit resume, never replay.
            posted=[]
            def lost(route):
                if route.request.method!="POST":route.continue_();return
                response=route.fetch()
                assert response.status==201,response.text()
                posted.append(response.json()["session_id"])
                route.abort()
            page.route("**/api/family/learners/"+learner+"/unit-classrooms",lost)
            matches.get_by_role("button",name="开始这一版课堂").click()
            expect(matches.get_by_role("button",name="继续这一版课堂")).to_be_visible()
            expect(matches.get_by_role("button",name="开始这一版课堂")).to_have_count(0)
            assert len(posted)==1
            page.unroute("**/api/family/learners/"+learner+"/unit-classrooms",lost)
            # Switching learner must first load the sibling's own rooms.
            matches.get_by_label("搜索结果学习档案").select_option(sibling)
            expect(matches.get_by_role("button",name="开始这一版课堂")).to_be_enabled()
            expect(matches.get_by_role("button",name="继续这一版课堂")).to_have_count(0)
            matches.get_by_label("搜索结果学习档案").select_option(learner)
            expect(matches.get_by_role("button",name="继续这一版课堂")).to_be_enabled()
            matches.get_by_role("button",name="继续这一版课堂").click()
            expect(page.get_by_role("img",name="原书第 1 页")).to_be_visible()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            assert sid==posted[0]
            room=ctx.request.get(origin+"/api/classrooms/"+sid).json()
            assert room["course"]["course_id"]==published["course_id"] and room["course"]["version"]==published["version"]
            assert room["evidence"]==[]
            page.get_by_role("button",name="读完这一页，继续").click()
            expect(page.get_by_role("img",name="原书第 2 页")).to_be_visible()
            pinned_before=ctx.request.get(origin+"/api/classrooms/"+sid).json()
            assert len(pinned_before["evidence"])==1
            page.get_by_role("link",name="家长端",exact=True).click()
            result=search("Power Up 第二版 Level 1 Unit 1")
            sample=result.get_by_role("region",name="公开学生用书原页样章")
            expect(sample).to_be_visible()
            link=sample.get_by_role("link",name="直接看公开样章 · Unit 1 部分原页（印刷页 6–13）")
            pdf="https://assets.cambridge.org/97810098/10029/excerpt/9781009810029_excerpt.pdf"
            expect(link).to_have_attribute("href",pdf+"#page=3")
            expect(link).to_have_attribute("target","_blank")
            expect(link).to_have_attribute("rel","noopener noreferrer")
            expect(link).to_have_attribute("referrerpolicy","no-referrer")
            expect(sample).to_contain_text("不是完整单元")
            expect(result).to_contain_text("公开练习册样章为 Unit 5")
            expect(result.get_by_role("link",name="已有授权？在 Cambridge One 查看")).to_be_visible()
            expect(result.get_by_role("link",name="学生用书 · Unit 1")).to_be_visible()
            # Intercept only the verified destination to test the external
            # navigation contract without downloading any protected content.
            # Publisher PDF page range was separately verified; this is not
            # a claim of actual phone PDF rendering or entitlement.
            requested=[]
            def external_sample(route):
                requested.append((route.request.url,route.request.headers.get("referer")))
                route.fulfill(content_type="text/html",body="<p>Synthetic external navigation fixture</p>")
            ctx.route(pdf,external_sample)
            with ctx.expect_page() as popup_info:
                link.click()
            popup=popup_info.value
            popup.wait_for_url(pdf+"#page=3")
            assert popup.evaluate("window.opener===null")
            assert requested==[(pdf,None)],requested
            popup.close()
            ctx.unroute(pdf,external_sample)
            assert ctx.request.get(origin+"/api/classrooms/"+sid).json()==pinned_before
            assert len(ctx.request.get(base+"/learners/"+learner+"/classrooms").json()["rooms"])==1
            assert len(ctx.request.get(base+"/authoring-jobs").json()["jobs"])==1
            result=search("Power Up 第二版 Level 1 Unit 2")
            expect(result.get_by_role("region",name="公开学生用书原页样章")).to_have_count(0)
            matches=result.get_by_role("region",name="本家庭匹配单元")
            matches.get_by_role("button",name="继续这一版课堂").click()
            expect(page.get_by_role("img",name="原书第 2 页")).to_be_visible()
            assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==sid
            assert ctx.request.get(origin+"/api/classrooms/"+sid).json()==pinned_before
            with database.transaction() as db:
                family_id=db.execute("SELECT family_id FROM learners WHERE id=%s",(learner,)).fetchone()["family_id"]
            exact_path=object_path(family_id,UUID(media_id))
            exact_path.unlink()
            page.get_by_role("link",name="家长端",exact=True).click()
            result=search("Power Up 第二版 Level 1 Unit 2")
            matches=result.get_by_role("region",name="本家庭匹配单元")
            expect(matches.get_by_text("某段原音文件缺失",exact=False)).to_be_visible()
            expect(matches.get_by_role("button",name="开始这一版课堂")).to_have_count(0)
            expect(matches.get_by_role("button",name="继续这一版课堂（原音缺失）")).to_be_enabled()
            matches.get_by_role("button",name="继续这一版课堂（原音缺失）").click()
            expect(page.get_by_role("img",name="原书第 2 页")).to_be_visible()
            assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==sid
            assert len(ctx.request.get(base+"/learners/"+learner+"/classrooms").json()["rooms"])==1
            assert len(ctx.request.get(origin+"/api/classrooms/"+sid).json()["evidence"])==1
            expect(page.get_by_role("button",name="读完这一页，继续")).to_be_disabled()
            page.get_by_role("button",name="跳过学生用书原音（未验证）").click()
            page.get_by_role("button",name="读完这一页，继续").click()
            page.get_by_role("button",name="选择Blue").click()
            expect(page.get_by_role("img",name="原练习册第 2 页")).to_be_visible()
            page.get_by_role("button",name="我尝试了（未评分）").click()
            expect(page.get_by_text("我们做完啦",exact=True)).to_be_visible()
            assert [e["result"] for e in ctx.request.get(origin+"/api/classrooms/"+sid).json()["evidence"]]==["reading_viewed","pupil_audio_unavailable","reading_viewed","comprehension_correct","workbook_attempted"]
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            browser.close()
            print("PASS exact Unit 1 public PDF external destination, no referrer/opener, wrong unit/edition denied, no writes, original room resumed; actual mobile-width discovery and retained evidence.")
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as db:
        db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
