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
            workbook = upload("Synthetic unit one workbook", ["1 Our new school","Find the blue door."])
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
            original.unlink()
            panel.get_by_role("button",name="核验固定版本").click()
            expect(panel.get_by_text("配套练习册 · 原文件缺失，未验证",exact=True)).to_be_visible()
            expect(panel.get_by_text("学生用书 · 固定版本可用",exact=True)).to_be_visible()
            assert ctx.request.get(origin+"/api/family/authoring-jobs").json()["jobs"]==[]
            print("PASS actual 390px paired-source selection, wrong-unit ISBN rejection, physical/printed page mapping, immutable reload, component-specific unavailable state.")
            browser.close()
finally:
    if server:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as db:
        db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
