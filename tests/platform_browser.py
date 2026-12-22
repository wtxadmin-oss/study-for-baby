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
server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=18058,log_level="warning",access_log=False))
thread=threading.Thread(target=server.run,daemon=True)
thread.start()

def click(page,name):
    page.get_by_role("button",name=name,exact=True).click()

def red(page):
    page.get_by_role("button",name=re.compile("选择.*红色")).first.click()

def authenticate(page):
    page.goto(origin+"/?mode=studio")
    page.get_by_label("教研密钥").fill(os.environ["STUDY_EDITOR_KEY"])
    click(page,"读取模板")

try:
    for _ in range(100):
        try:
            if urlopen(origin+"/api/health",timeout=1).status==200:break
        except OSError:time.sleep(.1)
    else:raise AssertionError("API not ready")
    with sync_playwright() as p:
        browser=p.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True)
        ctx=browser.new_context()
        teacher=ctx.new_page();teacher.on("dialog",lambda d:d.accept())
        authenticate(teacher)
        click(teacher,"生成家长凭证")
        family=teacher.get_by_label("家长凭证").input_value(timeout=8000)
        assert len(family)==43
        teacher.get_by_label("课程模板").select_option("my-colors")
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

        reviewer=browser.new_page()
        reviewer.on("dialog",lambda d:d.accept())
        reviewer.goto(origin+"/?mode=review")
        reviewer.get_by_label("审核员密钥").fill(os.environ["STUDY_REVIEWER_KEY"])
        click(reviewer,"读取审核任务")
        reviewer.get_by_label("审核说明").fill("Synthetic workflow checked")
        click(reviewer,"批准")
        click(reviewer,"发布测试版")
        expect(reviewer.get_by_text("测试 V1",exact=True)).to_be_visible()
        assert not any(x["course_id"]==slug for x in ctx.request.get(origin+"/api/courses").json())
        click(reviewer,"发布灰度版")
        click(reviewer,"发布正式版")
        expect(reviewer.get_by_text("正式 V3",exact=True)).to_be_visible()

        parent=browser.new_page()
        parent.goto(origin+"/?mode=family")
        parent.get_by_label("家长凭证").fill(family)
        click(parent,"家长登录")
        parent.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic learner")
        parent.get_by_label("我同意为这个档案保留课堂事件和复习记录。").check()
        click(parent,"添加学习档案")
        expect(parent.get_by_role("heading",name="Synthetic learner")).to_be_visible()
        parent.get_by_label("选择课程").select_option(slug)
        click(parent,"开始关联课堂")
        red(parent)
        click(parent,"我练习了")
        red(parent)
        expect(parent.get_by_role("button",name="选择第 1 张图",exact=True)).to_have_count(0)
        click(parent,"播放题目")
        click(parent,"选择第 1 张图")
        expect(parent.get_by_text("课堂回顾",exact=True)).to_be_visible()
        parent.goto(origin+"/?mode=family")
        click(parent,"查看学习记录")
        expect(parent.get_by_role("heading",name="复习任务")).to_be_visible()
        expect(parent.get_by_text("第 1 天",exact=False)).to_be_visible()
        expect(parent.get_by_text("第 7 天",exact=False)).to_be_visible()
        with PostgreSQL().transaction() as db:
            row=db.execute("SELECT course_id,version,phase,learner_id FROM classrooms").fetchone()
            assert row["course_id"]==slug and row["version"]==3 and row["phase"]=="done" and row["learner_id"]
            assert db.execute("SELECT count(*) AS n FROM classroom_events").fetchone()["n"]==5
        teacher.goto(origin+"/?mode=analytics")
        teacher.get_by_label("教研密钥（已登录试点可留空）").fill(os.environ["STUDY_EDITOR_KEY"])
        click(teacher,"读取汇总")
        expect(teacher.get_by_text(slug,exact=False).first).to_be_visible()
        print("PASS: real Windows Chromium + independent guardian/learner + repeated workflow + reviewer + test/gray/formal + progress + analytics")
        browser.close()
finally:
    server.should_exit=True;thread.join(10)
