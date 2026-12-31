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
os.environ["STUDY_EDITOR_KEY"]="synthetic-candidate-test-only"
from main import create_app
from store import PostgreSQL
from test_private_reading import pdf_bytes
from test_workbook_candidates import marked_workbook
from test_workbook_audio import wav_bytes

dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="workbook_candidates_"+uuid4().hex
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
            pupil=upload("Synthetic candidate pupil",pdf_bytes(["Unit 1 Our new school","The book is on the table."]))
            workbook=upload("Synthetic numbered workbook",marked_workbook())
            added=ctx.request.post(base+"/media",multipart={"file":{"name":"1.05.wav","mimeType":"audio/wav","buffer":wav_bytes(1000,1)}})
            assert added.status==201,added.text()
            same_name=added.json()["id"]
            def role(reader,isbn,last):
                return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                    "first_page":1,"last_page":last,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
            r=ctx.request.post(base+"/unit-sources",data={"unit_number":1,"unit_title":"Our new school",
                  "pupil_book":role(pupil,"9781009810029",2),"activity_book":role(workbook,"9781009810081",4)})
            assert r.status==201,r.text()
            pair=r.json()
            def open_form():
                page.reload();page.get_by_label("课程来源").select_option("reader")
                page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
                click("核验固定版本")
                form=page.get_by_role("form",name="原书与原练习册课堂")
                expect(form.get_by_role("button",name="保存备课草稿")).to_be_visible()
                # Wait for asynchronous server draft read rather than overwrite.
                expect(form.get_by_role("button",name="读取服务器草稿")).to_be_enabled()
                return form
            form=open_form()
            def go(part):
                form.get_by_role("navigation",name="备课步骤").get_by_role("button",name=part,exact=False).click()
            form.get_by_label("本次原页学习目标").fill("Learn classroom objects.")
            go("原书共读")
            for label,value in [("理解题 PDF 页码","2"),("理解题英语问题","Where is the book?"),
                ("理解题正确选项","On the table"),("理解题其他选项","On the floor"),("理解题原页证据","book is on the table")]:
                form.get_by_label(label,exact=True).fill(value)
            go("原练习册")
            group=form.get_by_role("group",name="原练习册第 1 题",exact=True)
            group.get_by_label("原题编号与短语（从该页复制）").fill("2 Circle a book.")
            group.get_by_label("Momo 的一条英语提示（家长核对）").fill("My carefully reviewed hint.")
            group.get_by_label("该题印刷页码（如有）").fill("6")
            group.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            candidates=form.get_by_role("region",name="整单元原题候选")
            click("查找整单元原题")
            expect(candidates.get_by_text("共 4 页 · 5 条候选",exact=False)).to_be_visible()
            expect(candidates.get_by_label("2 Circle a book.",exact=False)).to_be_disabled()
            expect(candidates.get_by_text("PDF 第 3 页",exact=False)).to_be_visible()
            expect(candidates.get_by_text("PDF 第 4 页",exact=False)).to_be_visible()
            candidates.get_by_text("PDF 第 3 页",exact=False).click()
            expect(candidates.get_by_text("扫描页须先校对原文并圈选题目。")).to_be_visible()
            assert not candidates.get_by_text("12 Draw an outside page.",exact=False).count()
            expect(candidates.get_by_text("疑似印刷音轨 1.05",exact=False)).to_be_visible()
            expect(candidates.get_by_text("疑似印刷音轨 1.06",exact=False)).to_be_visible()
            expect(candidates.get_by_text("存在跨行、不明确的编号/音轨",exact=False)).to_be_visible()
            assert candidates.get_by_text("6 Listen and",exact=False).count()==0
            assert candidates.get_by_text("7 (1.07) Draw a dog.",exact=False).count()==0
            click("选择可加入的前 4 道")
            click("加入已选原题（4）")
            expect(candidates.get_by_text("已加入 4 道原题候选",exact=False)).to_be_visible()
            labels=form.get_by_label("原题编号与短语（从该页复制）")
            assert labels.count()==5
            assert [labels.nth(i).input_value() for i in range(5)]==["1 Draw a desk.","2 Circle a book.","3 1.05 Listen and point.","1.06 4 Listen and match.","5 Match the pictures."]
            groups=[form.get_by_role("group",name=f"原练习册第 {i} 题",exact=True) for i in range(1,6)]
            review_label="我核对了练习册实际题号、原文与提示。"
            expect(groups[1].get_by_label(review_label)).to_be_checked()
            expect(groups[1].get_by_label("Momo 的一条英语提示（家长核对）")).to_have_value("My carefully reviewed hint.")
            for i in (0,2,3,4):expect(groups[i].get_by_label(review_label)).not_to_be_checked()
            for i,marker in [(2,"1.05"),(3,"1.06")]:
                expect(groups[i].get_by_label("这道原题需要原版音频")).to_be_checked()
                expect(groups[i].get_by_label("原页印刷音轨标识")).to_have_value(marker)
                expect(groups[i].get_by_label("已拥有的对应原音")).to_have_value("")
            expect(groups[2].get_by_label("已拥有的对应原音").locator("option[value='"+same_name+"']")).to_have_count(1)
            groups[2].get_by_label("已拥有的对应原音").select_option(same_name)
            for i in (0,2,3,4):groups[i].get_by_label(review_label).check()
            # Width and real visual snapshot, without uploading actual family content.
            candidates.scroll_into_view_if_needed()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-workbook-candidates-390.png"))
            page.set_viewport_size({"width":320,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-workbook-candidates-320.png"))
            page.set_viewport_size({"width":390,"height":844})
            click("保存备课草稿")
            expect(form.get_by_text("备课草稿已保存",exact=False)).to_be_visible()
            saved=ctx.request.get(base+"/unit-sources/"+pair["id"]+"/draft").json()["draft"]
            assert [e["label"] for e in saved["exercises"]]==[labels.nth(i).input_value() for i in range(5)]
            assert saved["exercises"][2]["audio"]=={"track_label":"1.05","media_id":same_name}
            assert saved["exercises"][3]["audio"]=={"track_label":"1.06","media_id":None}
            form=open_form();go("原练习册")
            assert [form.get_by_label("原题编号与短语（从该页复制）").nth(i).input_value() for i in range(5)]==[e["label"] for e in saved["exercises"]]
            for checkbox in form.get_by_label(review_label).all():
                expect(checkbox).not_to_be_checked();checkbox.check()
            click("查找整单元原题")
            expect(form.get_by_role("button",name="选择可加入的前 0 道")).to_be_disabled()
            go("核对并准备")
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            click("准备原书与练习册课堂")
            expect(page.get_by_role("button",name="确认课程",exact=True)).to_be_visible(timeout=25000)
            click("确认课程")
            expect(page.get_by_role("button",name="创建孩子的学习档案")).to_be_visible()
            learner=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic candidate learner","consent":True}).json()["id"]
            page.reload();page.get_by_label("课程来源").select_option("reader");click("开始上课")
            read=page.get_by_role("button",name="读完这一页，继续")
            expect(read).to_be_enabled();read.click();expect(read).to_be_enabled();read.click()
            click("选择On the table")
            attempt=page.get_by_role("button",name="我尝试了（未评分）")
            expect(page.get_by_text("原练习册第 1 / 5 题",exact=True)).to_be_visible()
            expect(attempt).to_be_enabled();attempt.click()
            expect(page.get_by_text("原练习册第 2 / 5 题",exact=True)).to_be_visible()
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
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            room=ctx.request.get(origin+"/api/classrooms/"+sid).json()
            assert [e["result"] for e in room["evidence"]][-7:]==["comprehension_correct","workbook_attempted","workbook_attempted","workbook_audio_completed","workbook_attempted","workbook_unavailable","workbook_attempted"]
            assert not external,external
            print("PASS 390/320px full pinned workbook candidates, preserves reviewed manual prompt and hint, batch order, scan/manual page exclusions, prefix and infix printed audio locator hints, no auto-binding even same-name asset, actual explicit selection/playback and independent missing-track skip, draft recovery and re-review, duplicate prevention, real ungraded classroom; no external requests.")
            browser.close()
finally:
    if server:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
