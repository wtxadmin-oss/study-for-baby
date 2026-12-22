"""Isolated E-drive full-platform browser smoke; never run against regular database."""
import os,re,sys,threading,time
from pathlib import Path
from urllib.request import urlopen
from playwright.sync_api import sync_playwright,expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_PLATFORM")!="1":
    raise SystemExit("Disposable database required")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from store import PostgreSQL
PostgreSQL().migrate()
from main import app
origin="http://127.0.0.1:18058"
qa_dir=Path(os.environ["SFB_DESIGN_QA"]) if os.getenv("SFB_DESIGN_QA") else None
if qa_dir:qa_dir.mkdir(parents=True,exist_ok=True)
def screenshot(page,name):
    if qa_dir:page.screenshot(path=str(qa_dir/(name+".png")),full_page=False)
server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=18058,log_level="warning",access_log=False))
thread=threading.Thread(target=server.run,daemon=True)
thread.start()

def click(page,name):
    page.get_by_role("button",name=name,exact=True).click()

def red(page):
    page.get_by_role("button",name=re.compile("选择.*红色")).first.click()

def authenticate(page):
    page.goto(origin+"/?mode=admin")
    page.get_by_label("教研密钥").fill(os.environ["STUDY_EDITOR_KEY"])
    click(page,"进入教研工作台")
    expect(page.get_by_role("navigation",name="教研导航")).to_be_visible()

try:
    for _ in range(100):
        try:
            if urlopen(origin+"/api/health",timeout=1).status==200:break
        except OSError:time.sleep(.1)
    else:raise AssertionError("API not ready")
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True)
        ctx=browser.new_context(viewport={"width":1440,"height":900})
        teacher=ctx.new_page();teacher.set_default_timeout(12000);teacher.on("dialog",lambda d:d.accept())
        authenticate(teacher)
        expect(teacher.get_by_text("从一节好课开始。",exact=True)).to_be_visible()
        expect(teacher.locator(".metric-card strong").first).to_have_text("1")
        screenshot(teacher,"teacher-home-desktop")
        teacher.goto(origin+"/?mode=family-admin")
        click(teacher,"生成家长凭证")
        family=teacher.get_by_label("家长凭证").input_value(timeout=8000)
        assert len(family)==43
        teacher.goto(origin+"/?mode=studio")
        teacher.get_by_label("课程模板").select_option("my-colors")
        screenshot(teacher,"course-editor-desktop")
        panels=[teacher.get_by_role("complementary",name="课程与活动"),teacher.locator(".studio-canvas"),teacher.get_by_role("complementary",name="步骤配置")]
        positions=[x.bounding_box() for x in panels]
        assert all(positions) and positions[0]["x"]<positions[1]["x"]<positions[2]["x"]
        click(teacher,"复制为新课程")
        slug="qa-repeat-colors"
        teacher.get_by_label("新课程标识").fill(slug)
        teacher.get_by_label("课程标题").fill("QA Repeat Colors")
        click(teacher,"启用多步骤模式")
        click(teacher,"添加跟读")
        click(teacher,"添加选图")
        click(teacher,"添加听音选图")
        click(teacher,"生成预览")
        rehearsal=teacher.get_by_role("region",name="待发布演练")
        red(rehearsal)
        click(rehearsal,"模拟跟读（不判分）")
        red(rehearsal)
        click(rehearsal,"模拟播放完成")
        click(rehearsal,"选择第 1 张图")
        click(rehearsal,"提交人工审核")
        expect(rehearsal.get_by_text("已提交独立审核",exact=False)).to_be_visible()
        assert not any(x["course_id"]==slug for x in ctx.request.get(origin+"/api/courses").json())

        reviewer=browser.new_page();reviewer.set_default_timeout(12000)
        reviewer.on("dialog",lambda d:d.accept())
        reviewer.goto(origin+"/?mode=review")
        reviewer.get_by_label("审核员密钥").fill(os.environ["STUDY_REVIEWER_KEY"])
        click(reviewer,"读取审核任务")
        reviewer.get_by_label("审核说明").fill("Synthetic workflow checked")
        click(reviewer,"批准")
        click(reviewer,"发布测试版")
        expect(reviewer.get_by_text("V1",exact=True)).to_be_visible()
        assert not any(x["course_id"]==slug for x in ctx.request.get(origin+"/api/courses").json())
        click(reviewer,"发布灰度版")
        click(reviewer,"发布正式版")
        expect(reviewer.get_by_text("V3",exact=True)).to_be_visible()

        parent=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True);parent.set_default_timeout(12000)
        parent.goto(origin+"/?mode=family")
        parent.get_by_label("家长凭证").fill(family)
        click(parent,"家长登录")
        click(parent,"学习记录")
        click(parent,"添加学习档案")
        parent.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic learner")
        parent.get_by_label("我同意保留此档案的课堂事件和复习记录。").check()
        click(parent,"保存新档案")
        expect(parent.get_by_role("heading",name="Synthetic learner")).to_be_visible()
        parent.get_by_label("选择课程").select_option(slug)
        screenshot(parent,"family-mobile")
        click(parent,"开始关联课堂")
        expect(parent.get_by_role("button",name=re.compile("选择.*红色")).first).to_be_visible()
        screenshot(parent,"classroom-mobile")
        assert parent.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
        red(parent)
        click(parent,"我练习了")
        red(parent)
        expect(parent.get_by_role("button",name="选择第 1 张图",exact=True)).to_have_count(0)
        click(parent,"播放题目")
        click(parent,"选择第 1 张图")
        expect(parent.get_by_role("region",name="课堂回顾")).to_be_visible()
        parent.goto(origin+"/?mode=family")
        click(parent,"学习记录")
        click(parent,"查看学习记录")
        expect(parent.get_by_role("heading",name="复习任务")).to_be_visible()
        expect(parent.get_by_text("第 1 天",exact=False)).to_be_visible()
        expect(parent.get_by_text("第 7 天",exact=False)).to_be_visible()
        with PostgreSQL().transaction() as db:
            row=db.execute("SELECT course_id,version,phase,learner_id FROM classrooms").fetchone()
            assert row["course_id"]==slug and row["version"]==3 and row["phase"]=="done" and row["learner_id"]
            assert db.execute("SELECT count(*) AS n FROM classroom_events").fetchone()["n"]==5
        teacher.goto(origin+"/?mode=analytics")
        expect(teacher.get_by_role("navigation",name="教研导航")).to_be_visible()
        expect(teacher.get_by_text(slug,exact=False).first).to_be_visible()
        print("PASS: real Windows Chromium + independent guardian/learner + repeated workflow + reviewer + test/gray/formal + progress + analytics")
        browser.close()
finally:
    server.should_exit=True;thread.join(10)
