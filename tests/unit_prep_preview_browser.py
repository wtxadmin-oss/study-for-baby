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
os.environ["STUDY_EDITOR_KEY"]="synthetic-unit-preview-test-only"
from main import create_app
from store import PostgreSQL
from test_private_reading import pdf_bytes
from test_reading_candidates import pupil_fact_pdf
from test_workbook_candidates import marked_workbook
from test_workbook_audio import wav_bytes

dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="unit_preview_"+uuid4().hex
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
            workbook=upload("Synthetic workbook",marked_workbook())
            scan=ctx.request.put(base+"/readers/"+pupil["id"]+"/scan-text/3",data={"text":"The cup is under the chair.","confirm":True})
            assert scan.status==200,scan.text()
            added=ctx.request.post(base+"/media",multipart={"file":{"name":"1.05.wav","mimeType":"audio/wav","buffer":wav_bytes(1000,1)}})
            assert added.status==201,added.text()
            same_name=added.json()["id"]
            def role(reader,isbn,last):
                return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                    "first_page":1,"last_page":last,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
            r=ctx.request.post(base+"/unit-sources",data={"unit_number":1,"unit_title":"Our new school",
                  "pupil_book":role(pupil,"9781009810029",4),"activity_book":role(workbook,"9781009810081",4)})
            assert r.status==201,r.text()
            pair=r.json()
            pair_base=base+"/unit-sources/"+pair["id"]
            url=pair_base+"/local-prep-preview?manifest_digest="+pair["digest"]
            def open_form():
                page.reload();page.get_by_label("课程来源").select_option("reader")
                page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
                click("核验固定版本")
                form=page.get_by_role("form",name="原书与原练习册课堂")
                expect(form.get_by_role("button",name="读取服务器草稿")).to_be_enabled()
                return form
            form=open_form()
            def go(part):
                form.get_by_role("navigation",name="备课步骤").get_by_role("button",name=part,exact=False).click()
            def preview_region():return form.get_by_role("region",name="本地整单元备课预览")
            panel=preview_region()
            goal=form.get_by_label("本次原页学习目标")
            click("预览整单元本地备课")
            expect(panel.get_by_text("可选 3 道补充理解题、5 道原练习册题",exact=False)).to_be_visible()
            expect(panel.get_by_label("加入通用带读目标",exact=False)).to_be_checked()
            expect(panel.get_by_role("button",name="加入整单元已选草稿（3 理解题 · 5 原题 · 目标）")).to_be_enabled()
            expect(goal).to_have_value("")
            assert ctx.request.get(pair_base+"/draft").json()["revision"]==0
            # One apply fills a fresh draft and generic goal but does not save.
            click("加入整单元已选草稿（3 理解题 · 5 原题 · 目标）")
            expect(panel.get_by_text("已加入 3 道理解题、5 道原题及通用目标",exact=False)).to_be_visible()
            expect(goal).to_have_value("Read Unit 1: Our new school. Check understanding; try original activities.")
            assert ctx.request.get(pair_base+"/draft").json()["revision"]==0
            page.once("dialog",lambda dialog:dialog.accept())
            click("读取服务器草稿")
            expect(goal).to_have_value("")
            click("预览整单元本地备课")
            expect(panel.get_by_text("可选 3 道补充理解题、5 道原练习册题",exact=False)).to_be_visible()
            # Changing existing content after a preview invalidates its import.
            goal.fill("Manual goal before a second preview.")
            expect(panel.get_by_role("alert")).to_contain_text("当前草稿已变化")
            expect(panel.get_by_role("button",name="加入整单元已选草稿（3 理解题 · 5 原题 · 目标）")).to_be_disabled()
            actual=ctx.request.get(url).json()
            # A swapped revision of one component invalidates the entire preview.
            wrong={**actual,"reading":{**actual["reading"],"source_sha256":workbook["sha256"]}}
            page.route(url,lambda route:route.fulfill(status=200,json=wrong))
            click("预览整单元本地备课")
            expect(panel.get_by_text("整单元预览未完成",exact=False)).to_be_visible()
            expect(goal).to_have_value("Manual goal before a second preview.")
            page.unroute(url)
            # Hold a real read response while the existing objective is edited.
            pending=[]
            def hold(route):
                pending.append(route)
            page.route(url,hold)
            with page.expect_request(lambda request:request.url==url and request.method=="GET"):
                click("预览整单元本地备课")
            expect(panel.get_by_role("button",name="正在检查两份原书…")).to_be_disabled()
            # A request event is not proof that the route callback ran.
            # Pump browser events until the response is genuinely held; then
            # deliver the previously verified real API receipt after the edit.
            for _ in range(100):
                if pending:break
                page.wait_for_timeout(50)
            assert len(pending)==1
            goal.fill("My reviewed whole-unit reading goal.")
            pending[0].fulfill(status=200,json=actual)
            page.unroute(url)
            expect(panel.get_by_text("草稿已变化，请重新预览。没有加入候选。",exact=True)).to_be_visible()
            expect(goal).to_have_value("My reviewed whole-unit reading goal.")
            assert ctx.request.get(pair_base+"/draft").json()["revision"]==0
            # Build a partially edited existing draft. One candidate from each book is already present.
            go("原书共读")
            for label,value in [("理解题 PDF 页码","2"),("理解题英语问题","Where is the book?"),
                ("理解题正确选项","On the table"),("理解题其他选项","On the floor"),("理解题原页证据","book is on the table")]:
                form.get_by_label(label,exact=True).fill(value)
            go("原练习册")
            group=form.get_by_role("group",name="原练习册第 1 题",exact=True)
            group.get_by_label("练习册 PDF 页码").fill("1")
            group.get_by_label("原题编号与短语（从该页复制）").fill("2 Circle a book.")
            group.get_by_label("Momo 的一条英语提示（家长核对）").fill("My carefully reviewed hint.")
            group.get_by_label("该题印刷页码（如有）").fill("6")
            review="我核对了练习册实际题号、原文与提示。"
            group.get_by_label(review).check()
            click("保存备课草稿")
            expect(form.get_by_text("备课草稿已保存",exact=False)).to_be_visible()
            partial=ctx.request.get(pair_base+"/draft").json()
            assert partial["revision"]==1 and len(partial["draft"]["checks"])==1 and len(partial["draft"]["exercises"])==1
            go("学习目标")
            click("预览整单元本地备课")
            expect(panel.get_by_text("可选 2 道补充理解题、4 道原练习册题",exact=False)).to_be_visible()
            expect(panel.get_by_text("学习目标已填写，不会替换。",exact=True)).to_be_visible()
            expect(panel.get_by_text("学生用书 1 页、练习册 3 页",exact=False)).to_be_visible()
            panel.get_by_text("补充理解题 · 已选 2 / 可选 2",exact=True).click()
            expect(panel.get_by_text("基于家长核对的扫描文字",exact=False)).to_be_visible()
            expect(panel.get_by_label("Where is the book?",exact=False)).to_be_disabled()
            assert not panel.get_by_text("What color is the pencil?",exact=False).count()
            door=panel.get_by_label("What color is the door?",exact=False)
            door.uncheck()
            expect(panel.get_by_role("button",name="加入整单元已选草稿（1 理解题 · 4 原题）")).to_be_enabled()
            door.check()
            panel.get_by_text("原练习册 · 已选 4 / 可选 4",exact=True).click()
            expect(panel.get_by_label("2 Circle a book.",exact=False)).to_be_disabled()
            expect(panel.get_by_text("疑似印刷音轨 1.05",exact=False)).to_be_visible()
            expect(panel.get_by_text("扫描页需先校对原文",exact=False)).to_be_visible()
            assert not panel.get_by_text("12 Draw an outside page.",exact=False).count()
            panel.get_by_role("heading",name="一次预览整单元").scroll_into_view_if_needed()
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-preview-summary-390.png"))
            panel.get_by_text("原练习册 · 已选 4 / 可选 4",exact=True).scroll_into_view_if_needed()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-preview-390.png"))
            page.set_viewport_size({"width":320,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-preview-320.png"))
            page.set_viewport_size({"width":390,"height":844})
            click("加入整单元已选草稿（2 理解题 · 4 原题）")
            expect(panel.get_by_text("已加入 2 道理解题、4 道原题",exact=False)).to_be_visible()
            expect(goal).to_have_value("My reviewed whole-unit reading goal.")
            assert ctx.request.get(pair_base+"/draft").json()==partial
            go("原书共读")
            assert [form.get_by_label("理解题英语问题",exact=True).nth(i).input_value() for i in range(3)]==["What color is the door?","Where is the book?","Where is the cup?"]
            expect(form.get_by_label("理解题其他选项",exact=True).nth(1)).to_have_value("On the floor")
            expect(form.get_by_role("group",name="学生用书理解检查 2（家长核对，可计分）",exact=True).locator("textarea")).to_have_value("book is on the table")
            go("原练习册")
            labels=form.get_by_label("原题编号与短语（从该页复制）")
            assert [labels.nth(i).input_value() for i in range(5)]==["1 Draw a desk.","2 Circle a book.","3 1.05 Listen and point.","1.06 4 Listen and match.","5 Match the pictures."]
            groups=[form.get_by_role("group",name=f"原练习册第 {i} 题",exact=True) for i in range(1,6)]
            expect(groups[1].get_by_label(review)).to_be_checked()
            expect(groups[1].get_by_label("Momo 的一条英语提示（家长核对）")).to_have_value("My carefully reviewed hint.")
            for i in (0,2,3,4):expect(groups[i].get_by_label(review)).not_to_be_checked()
            for i,marker in [(2,"1.05"),(3,"1.06")]:
                expect(groups[i].get_by_label("原页印刷音轨标识")).to_have_value(marker)
                expect(groups[i].get_by_label("已拥有的对应原音")).to_have_value("")
            groups[2].get_by_label("已拥有的对应原音").select_option(same_name)
            for i in (0,2,3,4):groups[i].get_by_label(review).check()
            click("保存备课草稿")
            expect(form.get_by_text("备课草稿已保存",exact=False)).to_be_visible()
            saved=ctx.request.get(pair_base+"/draft").json()
            assert saved["revision"]==2 and len(saved["draft"]["checks"])==3 and len(saved["draft"]["exercises"])==5
            assert saved["draft"]["exercises"][2]["audio"]=={"track_label":"1.05","media_id":same_name}
            assert saved["draft"]["exercises"][3]["audio"]=={"track_label":"1.06","media_id":None}
            form=open_form()
            expect(form.get_by_label("本次原页学习目标")).to_have_value(saved["draft"]["objective"])
            panel=preview_region()
            click("预览整单元本地备课")
            expect(panel.get_by_text("可选 0 道补充理解题、0 道原练习册题",exact=False)).to_be_visible()
            expect(panel.get_by_role("button",name="加入整单元已选草稿（0 理解题 · 0 原题）")).to_be_disabled()
            go("原练习册")
            for checkbox in form.get_by_label(review).all():
                expect(checkbox).not_to_be_checked();checkbox.check()
            go("核对并准备")
            prepare=page.get_by_role("button",name="准备原书与练习册课堂",exact=True)
            expect(prepare).to_be_disabled()
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            prepare.click()
            expect(page.get_by_role("button",name="确认课程",exact=True)).to_be_visible(timeout=25000)
            click("确认课程")
            expect(page.get_by_role("button",name="创建孩子的学习档案")).to_be_visible()
            learner=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic united learner","consent":True}).json()["id"]
            page.reload();page.get_by_label("课程来源").select_option("reader");click("开始上课")
            read=page.get_by_role("button",name="读完这一页，继续")
            expect(read).to_be_enabled()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            current=origin+"/api/classrooms/"+sid
            for q,answer in [("What color is the door?","Blue"),("Where is the book?","On the floor"),("Where is the cup?","Under the chair")]:
                expect(read).to_be_enabled();read.click()
                expect(page.get_by_text(q,exact=True)).to_be_visible()
                click("选择"+answer)
            expect(read).to_be_enabled();read.click()
            attempt=page.get_by_role("button",name="我尝试了（未评分）")
            for i in (1,2):
                expect(page.get_by_text(f"原练习册第 {i} / 5 题",exact=True)).to_be_visible()
                expect(attempt).to_be_enabled();attempt.click()
            expect(page.get_by_text("原练习册第 3 / 5 题",exact=True)).to_be_visible()
            expect(attempt).to_be_disabled();click("播放原音")
            expect(page.get_by_text("原音已完整播放",exact=False)).to_be_visible(timeout=15000)
            expect(attempt).to_be_enabled();attempt.click()
            expect(page.get_by_text("原练习册第 4 / 5 题",exact=True)).to_be_visible()
            expect(attempt).to_be_disabled();click("跳过或无法打开（未验证）")
            expect(page.get_by_text("原练习册第 5 / 5 题",exact=True)).to_be_visible()
            expect(attempt).to_be_enabled();attempt.click()
            expect(page.get_by_text("已尝试 4 / 5 道原题",exact=False)).to_be_visible()
            room=ctx.request.get(current).json()
            assert [e["result"] for e in room["evidence"]]==["reading_viewed","comprehension_correct","reading_viewed","comprehension_other","reading_viewed","comprehension_correct","reading_viewed","workbook_attempted","workbook_attempted","workbook_audio_completed","workbook_attempted","workbook_unavailable","workbook_attempted"]
            rows=ctx.request.get(origin+"/api/family/learners/"+learner+"/classrooms").json()["rooms"]
            progress=next(r["unit_progress"] for r in rows if r["session_id"]==sid)
            assert progress["reading"]["viewed"]==4 and progress["understanding"]["correct"]==2 and progress["understanding"]["incorrect"]==1
            assert progress["workbook"]["attempted"]==4 and progress["workbook"]["unverified"]==1
            assert not external,external
            print("PASS real 390/320px combined fixed-source preview: fresh draft untouched, mismatched source and delayed response rejected, existing manual checks/goal/hints preserved, one batch for both sets, no auto save or audio bind, draft re-review and no duplicates, 4 page reading/3 checks/5 original activities/actual WAV/missing track and independent evidence; no external requests.")
            browser.close()
finally:
    if server:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
