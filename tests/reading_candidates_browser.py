"""Actual mobile-width browser on isolated PostgreSQL; synthetic workbook only."""
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from urllib.request import urlopen
from uuid import uuid4

import psycopg
from psycopg import sql
from playwright.sync_api import expect,sync_playwright
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING")!="1":
    raise SystemExit("Explicit disposable family database required.")
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/"backend"))
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-reading-candidate-test-only"
from main import create_app
from store import PostgreSQL
from test_private_reading import pdf_bytes
from test_reading_candidates import pupil_fact_pdf

dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="reading_candidates_"+uuid4().hex
origin="http://127.0.0.1:18093"
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["STUDY_READING_STORAGE"]=tmp
        os.environ["STUDY_FAMILY_MEDIA_STORAGE"]=str(Path(tmp)/"owned-media")
        db=PostgreSQL(dsn,schema);db.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18093,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health",timeout=1).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("API failed to start.")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=["--no-sandbox"])
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            external=[]
            def gate(route):
                if not route.request.url.startswith(origin+"/"):
                    external.append(route.request.url);route.abort();return
                route.continue_()
            ctx.route("**/*",gate)
            page=ctx.new_page();page.set_default_timeout(20000)
            base=origin+"/api/family/library"
            def click(name):page.get_by_role("button",name=name,exact=True).click()
            key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page.goto(origin+"/?mode=family")
            page.get_by_label("家长凭证").fill(key);click("家长登录")
            expect(page.get_by_role("region",name="家庭教材架")).to_be_visible()
            def upload(title,data):
                response=ctx.request.post(base+"/readers",multipart={"title":title,"rights":"true",
                    "file":{"name":"synthetic.pdf","mimeType":"application/pdf","buffer":data}})
                assert response.status==201,response.text()
                return response.json()
            pupil=upload("Synthetic pupil facts",pupil_fact_pdf())
            workbook=upload("Synthetic workbook",pdf_bytes(["Unit 1 Our new school","1 Draw a desk."]))
            scan=ctx.request.put(base+"/readers/"+pupil["id"]+"/scan-text/3",data={"text":"The cup is under the chair.","confirm":True})
            assert scan.status==200,scan.text()
            def role(reader,isbn,last):
                return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                    "first_page":1,"last_page":last,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
            r=ctx.request.post(base+"/unit-sources",data={"unit_number":1,"unit_title":"Our new school",
                  "pupil_book":role(pupil,"9781009810029",4),"activity_book":role(workbook,"9781009810081",2)})
            assert r.status==201,r.text()
            pair=r.json()
            def open_form():
                page.reload();page.get_by_label("课程来源").select_option("reader")
                page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
                click("核验固定版本")
                form=page.get_by_role("form",name="原书与原练习册课堂")
                expect(form.get_by_role("button",name="保存备课草稿")).to_be_visible()
                expect(form.get_by_role("button",name="读取服务器草稿")).to_be_enabled()
                return form
            form=open_form()
            def go(part):
                form.get_by_role("navigation",name="备课步骤").get_by_role("button",name=part,exact=False).click()
            expect(form.get_by_label("本次原页学习目标")).to_have_value("")
            # The guardian's existing distinct alternative and original evidence must survive.
            go("原书共读")
            for label,value in [("理解题 PDF 页码","2"),("理解题英语问题","Where is the book?"),
                ("理解题正确选项","On the table"),("理解题其他选项","On the floor"),("理解题原页证据","book is on the table")]:
                form.get_by_label(label,exact=True).fill(value)
            candidates=form.get_by_role("region",name="本地原页理解题候选")
            click("查找本地理解题")
            expect(candidates.get_by_text("共 4 页 · 3 条候选",exact=False)).to_be_visible()
            expect(candidates.get_by_label("Where is the book?",exact=False)).to_be_disabled()
            expect(candidates.get_by_text("基于家长校对的扫描文字",exact=False)).to_be_visible()
            expect(candidates.get_by_text("PDF 第 4 页",exact=False)).to_be_visible()
            candidates.get_by_text("PDF 第 4 页",exact=False).click()
            expect(candidates.get_by_text("未发现足够明确的支持事实",exact=False)).to_be_visible()
            assert not candidates.get_by_text("What color is the ball?",exact=False).count()
            assert not candidates.get_by_text("What color is the pencil?",exact=False).count()
            expect(candidates.get_by_text("The door is blue.",exact=True)).to_be_visible()
            expect(candidates.get_by_text("The cup is under the chair.",exact=True)).to_be_visible()
            candidates.scroll_into_view_if_needed()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-reading-candidates-390.png"))
            page.set_viewport_size({"width":320,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-reading-candidates-320.png"))
            page.set_viewport_size({"width":390,"height":844})
            click("选择可加入的前 2 道理解题")
            click("加入已选理解题（2）")
            expect(candidates.get_by_text("已加入 2 道 Momo 补充理解题，并填写通用带读目标草稿",exact=False)).to_be_visible()
            questions=form.get_by_label("理解题英语问题",exact=True)
            assert [questions.nth(i).input_value() for i in range(3)]==["What color is the door?","Where is the book?","Where is the cup?"]
            assert [form.get_by_label("理解题 PDF 页码",exact=True).nth(i).input_value() for i in range(3)]==["1","2","3"]
            expect(form.get_by_label("理解题其他选项",exact=True).nth(1)).to_have_value("On the floor")
            expect(form.get_by_role("group",name="学生用书理解检查 2（家长核对，可计分）",exact=True).locator("textarea")).to_have_value("book is on the table")
            go("学习目标")
            goal=form.get_by_label("本次原页学习目标")
            expect(goal).to_have_value("Read Unit 1: Our new school. Check understanding; try original activities.")
            goal.fill("My reviewed whole-unit reading goal.")
            go("原练习册")
            group=form.get_by_role("group",name="原练习册第 1 题",exact=True)
            group.get_by_label("练习册 PDF 页码").fill("2")
            group.get_by_label("原题编号与短语（从该页复制）").fill("1 Draw a desk.")
            group.get_by_label("Momo 的一条英语提示（家长核对）").fill("Take your time.")
            review="我核对了练习册实际题号、原文与提示。"
            group.get_by_label(review).check()
            click("保存备课草稿")
            expect(form.get_by_text("备课草稿已保存",exact=False)).to_be_visible()
            saved=ctx.request.get(base+"/unit-sources/"+pair["id"]+"/draft").json()["draft"]
            assert saved["objective"]=="My reviewed whole-unit reading goal." and len(saved["checks"])==3
            assert saved["checks"][1]["alternate"]=="On the floor"
            assert saved["checks"][2]["evidence"]=="The cup is under the chair."
            form=open_form()
            expect(form.get_by_label("本次原页学习目标")).to_have_value(saved["objective"])
            go("原书共读")
            assert [form.get_by_label("理解题英语问题",exact=True).nth(i).input_value() for i in range(3)]==[c["question"] for c in saved["checks"]]
            click("查找本地理解题")
            expect(form.get_by_role("button",name="选择可加入的前 0 道理解题")).to_be_disabled()
            go("原练习册")
            expect(form.get_by_label(review)).not_to_be_checked()
            form.get_by_label(review).check()
            go("核对并准备")
            prepare=page.get_by_role("button",name="准备原书与练习册课堂",exact=True)
            expect(prepare).to_be_disabled()
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            prepare.click()
            expect(page.get_by_role("button",name="确认课程",exact=True)).to_be_visible(timeout=25000)
            click("确认课程")
            expect(page.get_by_role("button",name="创建孩子的学习档案")).to_be_visible()
            learner=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic reading candidate learner","consent":True}).json()["id"]
            page.reload();page.get_by_label("课程来源").select_option("reader");click("开始上课")
            read=page.get_by_role("button",name="读完这一页，继续")
            expect(read).to_be_enabled()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            current=origin+"/api/classrooms/"+sid
            for q,answer in [
                ("What color is the door?","Blue"),
                ("Where is the book?","On the floor"),
                ("Where is the cup?","Under the chair")]:
                expect(read).to_be_enabled();read.click()
                expect(page.get_by_text(q,exact=True)).to_be_visible()
                click("选择"+answer)
            expect(read).to_be_enabled();read.click()
            attempt=page.get_by_role("button",name="我尝试了（未评分）")
            expect(attempt).to_be_enabled();attempt.click()
            expect(page.get_by_text("已尝试 1 / 1 道原题",exact=False)).to_be_visible()
            room=ctx.request.get(current).json()
            assert [e["result"] for e in room["evidence"]]==["reading_viewed","comprehension_correct","reading_viewed","comprehension_other","reading_viewed","comprehension_correct","reading_viewed","workbook_attempted"]
            rows=ctx.request.get(origin+"/api/family/learners/"+learner+"/classrooms").json()["rooms"]
            progress=next(r["unit_progress"] for r in rows if r["session_id"]==sid)
            assert progress["reading"]["viewed"]==4 and progress["understanding"]["correct"]==2 and progress["understanding"]["incorrect"]==1
            assert progress["workbook"]["attempted"]==1
            assert not external,external
            print("PASS actual 390/320px local original reading candidates, native and reviewed raster source, no conflicting/out-of-range prompt, manual alternative and evidence preserved, generic goal only if empty, draft reload/review, original reading all pages, independent scored checks and ungraded workbook; no external requests.")
            browser.close()
finally:
    if server:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
