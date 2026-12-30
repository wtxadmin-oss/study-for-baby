"""390px real React/FastAPI/PostgreSQL paired-source acceptance, synthetic PDFs."""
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
from playwright.sync_api import sync_playwright, expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_AUTHORING") != "1":
    raise SystemExit("Explicit disposable test DB required.")
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root/"backend"))
for setting in ("STUDY_DRAFT_MODEL_KEY","STUDY_WEB_SEARCH_KEY","STUDY_QWEN_SEARCH_KEY",
                "STUDY_VOLCENGINE_SPEECH_API_KEY","STUDY_OPEN_LIBRARY_SEARCH","STUDY_TTS_STORAGE"):
    os.environ.pop(setting, None)
os.environ["STUDY_WEB_ROOT"] = str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"] = "synthetic-pair-editor-only"
from test_private_reading import pdf_bytes
from store import PostgreSQL
from main import create_app
import knowledge_web
knowledge_web._request = lambda *args, **kwargs: (_ for _ in ()).throw(knowledge_web.KnowledgeWebError("Offline fixture"))

dsn = os.environ["STUDY_TEST_DATABASE_URL"]
schema = "unit_source_browser_" + uuid4().hex
origin = "http://127.0.0.1:18067"
with psycopg.connect(dsn) as db:
    db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server = thread = None
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["STUDY_READING_STORAGE"] = tmp
        database = PostgreSQL(dsn, schema)
        database.migrate()
        server = uvicorn.Server(uvicorn.Config(create_app(database), host="127.0.0.1", port=18067,
                                               log_level="warning", access_log=False))
        thread = threading.Thread(target=server.run, daemon=True)
        thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health", timeout=1).status == 200:
                    break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError("API did not start.")
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ["SFB_CHROME"], headless=True)
            ctx = browser.new_context(viewport={"width":390,"height":844}, is_mobile=True, has_touch=True)
            ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
            ctx.add_init_script("""(() => {
              window.workbookSpeech=[];
              window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
              Object.defineProperty(window,'speechSynthesis',{value:{
                getVoices:()=>[{localService:true,lang:'en-US'}],cancel(){},
                speak(line){window.workbookSpeech.push(line.text);line.onstart?.();setTimeout(()=>line.onend?.(),10);}
              }});
            })()""")
            key = ctx.request.post(origin+"/api/studio/families",
                                   headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page = ctx.new_page()
            page.set_default_timeout(15000)
            page.goto(origin+"/?mode=family")
            page.get_by_label("家长凭证").fill(key)
            page.get_by_role("button",name="家长登录",exact=True).click()
            expect(page.get_by_role("region",name="家庭教材架")).to_be_visible()
            base = origin+"/api/family/library"
            def upload(title, lines):
                r = ctx.request.post(base+"/readers", multipart={"title":title,"rights":"true",
                    "file":{"name":"synthetic.pdf","mimeType":"application/pdf","buffer":pdf_bytes(lines)}})
                assert r.status==201,r.text()
                return r.json()
            pupil = upload("Synthetic pupil", ["Cover","Introduction","Unit 1 Our new school","A blue door."])
            wrong = upload("Synthetic unit five", ["Unit 5 Happy birthday","Five balloons."])
            workbook = upload("Synthetic unit one workbook", ["1 Our new school","Practice","More practice","2 Draw a door. 3 Count the pencils.","4 Color the book."])
            page.get_by_label("课程来源").select_option("reader")
            page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
            panel = page.locator('details[aria-label="单元原书与练习册配对"]')
            pupil_group = panel.get_by_role("group",name="学生用书",exact=True)
            pupil_group.get_by_label("学生用书 PDF").select_option(pupil["id"])
            pupil_group.get_by_label("单元首页（PDF 实际页）").fill("3")
            pupil_group.get_by_label("首页印刷页码（如有）").fill("6")
            pupil_group.get_by_role("checkbox").check()
            panel.get_by_label("已有同单元配套练习册 PDF").check()
            workbook_group = panel.get_by_role("group",name="配套练习册",exact=True)
            workbook_group.get_by_label("配套练习册 PDF").select_option(wrong["id"])
            workbook_group.get_by_role("checkbox").check()
            panel.get_by_role("button",name="保存单元来源清单").click()
            expect(panel.get_by_role("alert")).to_contain_text("实际首页必须含匹配")
            assert ctx.request.get(base+"/unit-sources").json()["items"]==[]
            workbook_group.get_by_label("配套练习册 PDF").select_option(workbook["id"])
            workbook_group.get_by_role("checkbox").check()
            panel.get_by_role("button",name="保存单元来源清单").click()
            expect(panel.get_by_text("两个固定版本均可用",exact=False)).to_be_visible()
            record = ctx.request.get(base+"/unit-sources").json()["items"][0]
            assert record["manifest"]["pupil_book"]["first_page"]==3
            assert record["manifest"]["pupil_book"]["printed_first_page"]==6
            assert record["manifest"]["activity_book"]["sha256"]==workbook["sha256"]
            assert record["manifest"]["original_exercises_verified"] is False
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.reload()
            page.get_by_label("课程来源").select_option("reader")
            page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
            panel.get_by_role("button",name="核验固定版本").click()
            expect(panel.get_by_text("两个固定版本均可用",exact=False)).to_be_visible()
            original = next(Path(tmp).rglob(workbook["sha256"]+".pdf"))
            original_bytes=original.read_bytes()
            original.unlink()
            panel.get_by_role("button",name="核验固定版本").click()
            expect(panel.get_by_text("配套练习册 · 原文件缺失，未验证",exact=True)).to_be_visible()
            expect(panel.get_by_text("学生用书 · 固定版本可用",exact=True)).to_be_visible()
            assert ctx.request.get(origin+"/api/family/authoring-jobs").json()["jobs"]==[]
            original.write_bytes(original_bytes)
            panel.get_by_role("button",name="核验固定版本").click()
            companion=panel.get_by_role("form",name="原书与原练习册课堂")
            expect(companion).to_be_visible()
            companion.get_by_role("button",name="展开全部（高级）").click()
            for label,value in [
                ("本次原页学习目标","Learn a classroom object."),
                ("理解题 PDF 页码","4"),
                ("理解题英语问题","What color is the door?"),
                ("理解题正确选项","Blue"),
                ("理解题其他选项","Red"),
                ("理解题原页证据","blue door"),
                ("练习册 PDF 页码","4"),
                ("该题印刷页码（如有）","9"),
                ("原题编号与短语（从该页复制）","2 Draw a door."),
                ("Momo 的一条英语提示（家长核对）","Think about its shape.")]:
                companion.get_by_label(label,exact=True).fill(value)
            companion.get_by_label("原题编号与短语（从该页复制）").fill("")
            companion.get_by_text("查看原练习册活动页",exact=True).click()
            extracted=companion.get_by_text("2 Draw a door. 3 Count the pencils.",exact=True)
            expect(extracted).to_be_visible()
            extracted.evaluate("""el=>{const range=document.createRange();range.setStart(el.firstChild,0);
                range.setEnd(el.firstChild,'2 Draw a door.'.length);const s=getSelection();s.removeAllRanges();s.addRange(range);}""")
            companion.get_by_role("button",name="使用选中的原题短语").click()
            expect(companion.get_by_label("原题编号与短语（从该页复制）")).to_have_value("2 Draw a door.")
            companion.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            for index,page_number,printed,label,hint in [(2,4,9,"3 Count the pencils.","Point at each pencil."),
                                                          (3,5,10,"4 Color the book.","Pick a color.")]:
                companion.get_by_role("button",name="添加下一道原题").click()
                group=companion.get_by_role("group",name=f"原练习册第 {index} 题",exact=True)
                for field,value in [("练习册 PDF 页码",str(page_number)),("该题印刷页码（如有）",str(printed)),
                    ("原题编号与短语（从该页复制）",label),("Momo 的一条英语提示（家长核对）",hint)]:
                    group.get_by_label(field,exact=True).fill(value)
                group.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            expect(companion.get_by_text("已选择 3 / 12 道原题",exact=False)).to_be_visible()
            companion.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            companion.get_by_role("button",name="准备原书与练习册课堂").click()
            confirm=page.get_by_role("button",name="确认课程",exact=True)
            expect(confirm).to_be_visible(timeout=20000)
            confirm.click()
            expect(page.get_by_role("button",name="创建孩子的学习档案",exact=True)).to_be_visible()
            # Add a disposable learner via the real guardian endpoint then refresh.
            learner=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic learner","consent":True}).json()["id"]
            page.reload()
            page.get_by_role("button",name="开始上课",exact=True).click()
            page.get_by_role("button",name="读完这一页，继续").click()
            expect(page.get_by_role("img",name="原书第 4 页")).to_be_visible()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            pupil_page=ctx.request.get(origin+"/api/classrooms/"+sid+"/reader-page/4").body()
            page.get_by_role("button",name="读完这一页，继续").click()
            page.get_by_role("button",name="选择Blue",exact=True).click()
            expect(page.get_by_role("img",name="原练习册第 4 页")).to_be_visible()
            assert ctx.request.get(origin+"/api/classrooms/"+sid+"/workbook-page/4").body()!=pupil_page
            assert ctx.request.get(origin+"/api/classrooms/"+sid+"/reader-page/4").status==404
            companion=page.get_by_role("region",name="原练习册陪伴")
            hint=companion.get_by_text("需要 Momo 的提示？",exact=True)
            expect(hint).to_have_count(1)
            hint.click()
            expect(companion.get_by_text("Think about its shape.",exact=True)).to_be_visible()
            companion.get_by_role("button",name="听 Momo 提示",exact=True).click()
            page.wait_for_function("workbookSpeech.includes('Think about its shape.')")
            # The teacher cue and source coach share a phase but are separate
            # siblings. Re-renders must not duplicate the original hint.
            expect(hint).to_have_count(1)
            expect(companion.get_by_role("button",name="听 Momo 提示",exact=True)).to_have_count(1)
            page.reload()
            expect(page.get_by_role("img",name="原练习册第 4 页")).to_be_visible()
            expect(page.get_by_role("button",name="我尝试了（未评分）")).to_be_enabled()
            page.get_by_role("button",name="我尝试了（未评分）").click()
            expect(page.get_by_text("原练习册第 2 / 3 题",exact=True)).to_be_visible()
            expect(page.get_by_role("img",name="原练习册第 4 页")).to_be_visible()
            expect(page.get_by_text("需要 Momo 的提示？",exact=True)).to_have_count(1)
            page.get_by_text("需要 Momo 的提示？",exact=True).click()
            expect(page.get_by_text("Point at each pencil.",exact=True)).to_be_visible()
            expect(page.get_by_text("Think about its shape.",exact=True)).to_have_count(0)
            page.get_by_role("button",name="我尝试了（未评分）").click()
            expect(page.get_by_text("原练习册第 3 / 3 题",exact=True)).to_be_visible()
            expect(page.get_by_role("img",name="原练习册第 5 页")).to_be_visible()
            page.get_by_role("button",name="我尝试了（未评分）").click()
            expect(page.get_by_text("已尝试 3 / 3 道原题",exact=False)).to_be_visible()
            final=ctx.request.get(origin+"/api/classrooms/"+sid).json()
            assert [e["result"] for e in final["evidence"]][-4:]==["comprehension_correct","workbook_attempted","workbook_attempted","workbook_attempted"]
            progress=ctx.request.get(origin+"/api/family/learners/"+learner+"/progress").json()
            assert len(progress["reviews"])==2
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            # The next original classroom retains the genuine reading check if
            # the workbook source disappears before the separate paper activity.
            new_room=ctx.request.post(origin+"/api/family/learners/"+learner+"/classrooms",
                                      data={"course_id":final["course"]["course_id"]}).json()
            page.goto(origin+"/?mode=family")
            page.evaluate("(sid)=>sessionStorage.setItem('study-for-baby-s04',sid)",new_room["session_id"])
            page.goto(origin+"/")
            page.get_by_role("button",name="读完这一页，继续").click()
            page.get_by_role("button",name="读完这一页，继续").click()
            page.get_by_role("button",name="选择Red",exact=True).click()
            expect(page.get_by_role("img",name="原练习册第 4 页")).to_be_visible()
            original.unlink()
            page.reload()
            expect(page.get_by_role("alert").filter(has_text="原练习册页面暂不可用")).to_be_visible()
            expect(page.get_by_role("button",name="我尝试了（未评分）")).to_be_disabled()
            page.get_by_role("button",name="跳过或无法打开（未验证）").click()
            expect(page.get_by_text("原练习册第 2 / 3 题",exact=True)).to_be_visible()
            expect(page.get_by_role("button",name="我尝试了（未评分）")).to_be_disabled()
            original.write_bytes(original_bytes)
            page.reload()
            expect(page.get_by_text("原练习册第 2 / 3 题",exact=True)).to_be_visible()
            page.get_by_role("button",name="我尝试了（未评分）").click()
            expect(page.get_by_text("原练习册第 3 / 3 题",exact=True)).to_be_visible()
            page.get_by_role("button",name="我尝试了（未评分）").click()
            expect(page.get_by_text("已尝试 2 / 3 道原题",exact=False)).to_be_visible()
            skipped=ctx.request.get(origin+"/api/classrooms/"+new_room["session_id"]).json()
            assert [e["result"] for e in skipped["evidence"]][-4:]==["comprehension_other","workbook_unavailable","workbook_attempted","workbook_attempted"]
            assert len(ctx.request.get(origin+"/api/family/learners/"+learner+"/progress").json()["reviews"])==4
            recent_url=origin+"/api/family/learners/"+learner+"/classrooms"
            rows=ctx.request.get(recent_url).json()["rooms"]
            by_id={r["session_id"]:r["unit_progress"] for r in rows}
            first=by_id[sid]; second=by_id[new_room["session_id"]]
            assert first["unit_number"]=="1" and first["series"]=="Power Up"
            assert first["reading"]=={"total":2,"viewed":2,"audio_played":0,"audio_skipped":0}
            assert first["understanding"]=={"total":1,"correct":1,"incorrect":0,"unverified":0}
            assert first["workbook"]=={"total":3,"attempted":3,"unverified":0,"audio_played":0}
            assert second["understanding"]["incorrect"]==1 and second["understanding"]["correct"]==0
            assert second["workbook"]["attempted"]==2 and second["workbook"]["unverified"]==1
            assert first["review_days"] is None and second["review_days"] is None
            assert "source_snapshot" not in rows[0] and "workflow" not in rows[0]
            # Start a real scheduled retake, preserving the independent prior records.
            with database.transaction() as db:
                # Simulated historical times in a disposable database, never
                # claiming that the test actually waited a day.
                db.execute("UPDATE classroom_events SET created_at=now()-interval '2 days' WHERE session_id=%s",(sid,))
                review_id=str(db.execute("SELECT id FROM learner_reviews WHERE session_id=%s AND delay_days=1",(sid,)).fetchone()["id"])
                db.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s", (review_id,))
            review=next(r for r in ctx.request.get(origin+"/api/family/learners/"+learner+"/progress").json()["reviews"] if r["id"]==review_id)
            retake=ctx.request.post(origin+"/api/family/learners/"+learner+"/reviews/"+review["id"])
            assert retake.status==201,retake.text()
            retake_id=retake.json()["session_id"]
            rows=ctx.request.get(recent_url).json()["rooms"]
            ret=next(r["unit_progress"] for r in rows if r["session_id"]==retake_id)
            assert ret["review_days"]==review["delay_days"]
            assert ret["reading"]["viewed"]==0 and ret["workbook"]["attempted"]==0
            assert ret["understanding"]["correct"]==0
            sibling=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic sibling","consent":True}).json()["id"]
            assert not ctx.request.get(origin+"/api/family/learners/"+sibling+"/classrooms").json()["rooms"]
            other=browser.new_context()
            other_key=other.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            assert other.request.post(origin+"/api/family/login",data={"key":other_key}).status==200
            assert other.request.get(recent_url).status==404
            other.close()
            page.goto(origin+"/?mode=family")
            page.get_by_role("button",name="学习记录",exact=True).click()
            profile=page.get_by_role("button",name="Synthetic learner",exact=True)
            if profile.get_attribute("aria-pressed")!="true":
                profile.click()
            cards=page.get_by_role("region",name="原书单元学习证据")
            expect(cards).to_have_count(3)
            expect(cards.filter(has_text="3 / 3 道尝试（未评分）")).to_be_visible()
            expect(cards.filter(has_text="2 / 3 道尝试（未评分）")).to_be_visible()
            expect(cards.filter(has_text="计划第 "+str(review["delay_days"])+" 天复习")).to_contain_text("0 / 2 页")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.get_by_role("button",name="Synthetic sibling",exact=True).click()
            expect(cards).to_have_count(0)
            profile.click()
            expect(cards).to_have_count(3)
            page.reload()
            page.get_by_role("button",name="学习记录",exact=True).click()
            if profile.get_attribute("aria-pressed")!="true":
                profile.click()
            expect(cards).to_have_count(3)
            assert ret["review_comparisons"]==[]
            # Complete the existing retake through the real classroom API.
            # The other original room answered more recently but must not
            # change this original's same-item baseline.
            def get_unit(room_id):
                return next(row["unit_progress"] for row in ctx.request.get(recent_url).json()["rooms"] if row["session_id"]==room_id)
            def do_event(room, kind, **fields):
                response=ctx.request.post(origin+"/api/classrooms/"+room["session_id"]+"/events",
                    data={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind,**fields})
                assert response.status==200,response.text()
                return response.json()
            def answer_retake(room,choice):
                while room["activity"]["kind"]=="reading":
                    room=do_event(room,"continue")
                assert room["activity"]["kind"]=="comprehension"
                room=do_event(room,"picture",choice=choice)
                assert get_unit(room["session_id"])["review_comparisons"]==[]
                while room["phase"]!="done":
                    assert room["activity"]["kind"]=="workbook"
                    room=do_event(room,"workbook_attempt")
                return room
            first_retake=answer_retake(retake.json(),"choice-b")
            first_observed=get_unit(retake_id)["review_comparisons"]
            assert len(first_observed)==1
            observation=first_observed[0]
            assert observation["original_correct"] and observation["previous_correct"] and not observation["current_correct"]
            assert observation["previous_is_original"] and observation["spaced"] and observation["elapsed_seconds"]>=172800
            # The second retake's actual interval is only ten minutes since
            # the first answer, even though this is its planned day-7 review.
            with database.transaction() as db:
                db.execute("UPDATE classroom_events SET created_at=now()-interval '10 minutes' WHERE session_id=%s",(retake_id,))
                second_id=str(db.execute("SELECT id FROM learner_reviews WHERE session_id=%s AND delay_days=7",(sid,)).fetchone()["id"])
                db.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(second_id,))
            later=ctx.request.post(origin+"/api/family/learners/"+learner+"/reviews/"+second_id)
            assert later.status==201,later.text()
            later_id=later.json()["session_id"]
            answer_retake(later.json(),"choice-a")
            later_observed=get_unit(later_id)["review_comparisons"]
            assert len(later_observed)==1
            observation=later_observed[0]
            assert observation["original_correct"] and not observation["previous_correct"] and observation["current_correct"]
            assert not observation["previous_is_original"] and not observation["spaced"]
            assert 600<=observation["elapsed_seconds"]<900
            # Missing/scored-conflicting originals must not produce an
            # apparent same-item interval. These are disposable fixtures.
            with database.transaction() as db:
                db.execute("UPDATE classroom_events SET result='comprehension_unverified' WHERE session_id=%s AND stage='w-understanding'",(sid,))
            assert get_unit(retake_id)["review_comparisons"]==[]
            assert get_unit(later_id)["review_comparisons"]==[]
            with database.transaction() as db:
                db.execute("UPDATE classroom_events SET result='comprehension_correct' WHERE session_id=%s AND stage='w-understanding'",(sid,))
                conflict=db.execute("""INSERT INTO classroom_events(session_id,event_id,input,stage,result,created_at)
                  VALUES (%s,gen_random_uuid(),'{}','w-understanding','comprehension_correct',now()-interval '9 minutes')
                  RETURNING event_id""",(retake_id,)).fetchone()["event_id"]
            assert get_unit(later_id)["review_comparisons"]==[]
            with database.transaction() as db:
                db.execute("DELETE FROM classroom_events WHERE event_id=%s",(conflict,))
            assert get_unit(later_id)["review_comparisons"]==later_observed
            page.reload()
            page.get_by_role("button",name="学习记录",exact=True).click()
            if profile.get_attribute("aria-pressed")!="true":
                profile.click()
            expect(cards).to_have_count(4)
            long_card=cards.filter(has_text="计划第 1 天复习")
            short_card=cards.filter(has_text="计划第 7 天复习")
            expect(long_card).to_contain_text("相隔满 24 小时")
            expect(long_card).to_contain_text("原课堂答对 · 本次答错")
            expect(short_card).to_contain_text("相隔不足 24 小时")
            expect(short_card).to_contain_text("上一次同题答错 · 本次答对")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            print("PASS original unit actual interval: two real retakes with synthetic 48h/10m times, independent original exclusion, no unfinished/unverified/conflicting comparisons, separate plan vs elapsed and mobile rendering.")
            print("PASS parent unit evidence cards: separate original/retake, correct/other/ungraded/skipped/unanswered, private sibling/family, reload and 390px.")
            print("PASS actual 390px paired-source selection, wrong unit rejection, separate workbook authoring, three ordered exercises including same-page, distinct local hints, reload, individual ungraded/failed outcomes and recovery.")
            browser.close()
finally:
    if server:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as db:
        db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
