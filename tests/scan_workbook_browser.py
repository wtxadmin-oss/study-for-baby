"""Actual mobile paired editor OCR, visible locator, pinned ungraded classroom."""
import os,sys,tempfile,threading,time,re
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4
import psycopg
from psycopg import sql
from playwright.sync_api import sync_playwright,expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1":
    raise SystemExit("Explicit disposable DB required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
for name in ("STUDY_DRAFT_MODEL_KEY","STUDY_WEB_SEARCH_KEY","STUDY_QWEN_SEARCH_KEY",
             "STUDY_VOLCENGINE_SPEECH_API_KEY","STUDY_TTS_STORAGE","STUDY_PILOT_MODE","STUDY_PUBLIC_ORIGIN"):
    os.environ.pop(name,None)
os.environ["STUDY_EDITOR_KEY"]="synthetic-scan-workbook-editor"
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
for name,var in (("EXECUTABLE","SFB_TEST_OCR_EXECUTABLE"),("MODEL","SFB_TEST_OCR_MODEL")):
    path=Path(os.environ[var]);os.environ["STUDY_LOCAL_OCR_"+name]=str(path)
    os.environ["STUDY_LOCAL_OCR_"+name+"_SHA256"]=sha256(path.read_bytes()).hexdigest()
os.environ["STUDY_LOCAL_READER_OCR"]="1"
from test_scan_workbook import mixed_pdf
from store import PostgreSQL
from main import create_app
import knowledge_web
knowledge_web._request=lambda *a,**k: (_ for _ in ()).throw(knowledge_web.KnowledgeWebError("Offline"))
dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="scan_workbook_"+uuid4().hex
origin="http://127.0.0.1:18072"
with psycopg.connect(dsn) as db:
    db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["STUDY_READING_STORAGE"]=tmp
        database=PostgreSQL(dsn,schema);database.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(database),host="127.0.0.1",port=18072,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health",timeout=1).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("API did not start")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True)
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
            page=ctx.new_page();page.set_default_timeout(20000)
            key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page.goto(origin+"/?mode=family");page.get_by_label("家长凭证").fill(key)
            page.get_by_role("button",name="家长登录",exact=True).click()
            expect(page.get_by_role("region",name="家庭教材架")).to_be_visible()
            library=origin+"/api/family/library"
            def upload(title,data):
                r=ctx.request.post(library+"/readers",multipart={"title":title,"rights":"true",
                    "file":{"name":"fixture.pdf","mimeType":"application/pdf","buffer":data}})
                assert r.status==201,r.text()
                return r.json()
            pupil=upload("Mixed pair pupil",mixed_pdf(["Unit 1 Our new school"],["The book is on the table."],os.getenv("SFB_TEST_OCR_FONT")))
            assert ctx.request.put(library+"/readers/"+pupil["id"]+"/scan-text/2",data={"text":"The book is on the table.","confirm":True}).ok
            raw=mixed_pdf(["Unit 1 Our new school"],["2 Draw a chair."],os.getenv("SFB_TEST_OCR_FONT"))
            workbook=upload("Mixed scan workbook",raw)
            def role(r,isbn):
                return {"reader_id":r["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,"first_page":1,
                    "last_page":2,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
            pair=ctx.request.post(library+"/unit-sources",data={"unit_number":1,"unit_title":"Our new school",
                "pupil_book":role(pupil,"9781009810029"),"activity_book":role(workbook,"9781009810081")})
            assert pair.status==201,pair.text()
            page.reload();page.get_by_label("课程来源").select_option("reader")
            page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
            page.get_by_role("button",name="核验固定版本").click()
            panel=page.get_by_role("form",name="原书与原练习册课堂")
            expect(panel).to_be_visible()
            panel.get_by_role("button",name="展开全部（高级）").click()
            for label,value in (("本次原页学习目标","Classroom objects"),("理解题 PDF 页码","2"),("理解题英语问题","Where is the book?"),
                ("理解题正确选项","On the table"),("理解题其他选项","Under the chair"),("理解题原页证据","book is on the table"),
                ("练习册 PDF 页码","2"),("Momo 的一条英语提示（家长核对）","Think of the four legs.")):
                panel.get_by_label(label,exact=True).fill(value)
            panel.get_by_text("查看原练习册活动页",exact=True).click()
            button=panel.get_by_role("button",name="本机识别练习册英文")
            expect(button).to_be_enabled();button.click()
            # OCR is a draft, not authoritative. The real Windows engine
            # can return "chatr" for this synthetic Arial scan. Require a
            # plausible recognized line, then explicitly correct and review.
            from difflib import SequenceMatcher
            draft=panel.get_by_label("扫描练习册校对文字")
            expect(draft).to_have_value(re.compile(r"^2 Draw a .+\s*$",re.I))
            recognized=draft.input_value().strip()
            assert SequenceMatcher(None,recognized.casefold(),"2 draw a chair.").ratio()>=.85,recognized
            expect(panel.get_by_role("button",name="保存练习册校对文字")).to_be_disabled()
            print("Actual OCR draft:",recognized)
            draft.fill("2 Draw a chair.")
            assert ctx.request.get(library+"/readers/"+workbook["id"]+"/text/2").json()["origin"]=="scan_unreviewed"
            panel.get_by_label("我已对照练习册原页校对文字。").check()
            panel.get_by_role("button",name="保存练习册校对文字").click()
            expect(panel.get_by_text("校对文字已保存。请选择原题短语，并在原图标记题目区域。")).to_be_visible()
            panel.get_by_label("原题编号与短语（从该页复制）").fill("2 Draw a chair.")
            image=panel.get_by_role("img",name="原练习册活动页")
            expect(image).to_have_js_property("complete",True)
            box=image.bounding_box();assert box
            image.click(position={"x":box["width"]*.04,"y":box["height"]*.08})
            image.click(position={"x":box["width"]*.85,"y":box["height"]*.25})
            expect(panel.get_by_label("已框选原题区域")).to_be_visible()
            panel.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            panel.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            panel.get_by_role("button",name="准备原书与练习册课堂").click()
            page.get_by_role("button",name="确认课程",exact=True).click()
            learner=ctx.request.post(origin+"/api/family/learners",data={"label":"Scan workbook learner","consent":True}).json()["id"]
            page.reload();page.get_by_role("button",name="开始上课",exact=True).click()
            for _ in range(2):page.get_by_role("button",name="读完这一页，继续").click()
            page.get_by_role("button",name="选择On the table",exact=True).click()
            expect(page.get_by_role("img",name="原练习册第 2 页")).to_be_visible()
            expect(page.get_by_label("家长核对的原题范围")).to_be_visible()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            url=origin+"/api/classrooms/"+sid
            current=ctx.request.get(url).json()
            region=current["activity"]["workbook_region"];assert 30<=region["left"]<=60 and 800<=region["right"]<=900,region
            # Update editable transcription after release; the pinned locator
            # and original page still restore and are ungraded observations.
            assert ctx.request.put(library+"/readers/"+workbook["id"]+"/scan-text/2",
                data={"text":"Later guardian correction.","confirm":True}).ok
            page.reload();expect(page.get_by_label("家长核对的原题范围")).to_be_visible()
            assert ctx.request.get(url).json()["activity"]["workbook_region"]==region
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.get_by_role("button",name="我尝试了（未评分）").click()
            expect(page.get_by_text("已尝试 1 / 1 道原题",exact=False)).to_be_visible()
            assert [e["result"] for e in ctx.request.get(url).json()["evidence"]][-2:]==["comprehension_correct","workbook_attempted"]
            browser.close()
            print("PASS real OCR, 390px paired workbook inline review, visible region, pinned reload and ungraded attempt.")
finally:
    if server:server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as db:db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
