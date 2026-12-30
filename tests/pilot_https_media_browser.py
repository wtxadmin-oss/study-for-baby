"""Real Caddy TLS, Chromium and PostgreSQL pilot acceptance; synthetic materials and courses only.
Requires explicitly disposable loopback instance; see docs/PILOT_DEPLOYMENT.md.
"""
import base64
import hashlib
import faulthandler
import os
import re
import secrets
import ssl
import subprocess
import sys
import threading
import time
from pathlib import Path
from urllib.request import urlopen
from uuid import uuid4

import http.client
import httpx
import psycopg
from psycopg import sql
from playwright.sync_api import expect, sync_playwright
import uvicorn

faulthandler.dump_traceback_later(45, repeat=True)

if os.getenv("SFB_DISPOSABLE_PILOT") != "1":
    raise SystemExit("Explicit disposable pilot required.")
repo = Path(__file__).resolve().parents[1]
work = Path(os.environ["SFB_PILOT_WORK"]).resolve(strict=True)
cert = work / "tls-cert.pem"
keyfile = work / "tls-key.pem"
dsn = os.environ["STUDY_TEST_DATABASE_URL"]
schema = "https_media_" + uuid4().hex
origin = "https://127.0.0.1:18443"
for name in list(os.environ):
    if name.startswith("STUDY_"):
        del os.environ[name]
storage = work / schema
storage.mkdir()
for setting, folder in (
    ("KNOWLEDGE_STORAGE", "objects"), ("MATERIAL_STORAGE", "materials"),
    ("FAMILY_MEDIA_STORAGE", "family-media"), ("READING_STORAGE", "open-readers"),
    ("TTS_STORAGE", "narration"),
):
    directory = storage / folder
    directory.mkdir()
    os.environ["STUDY_" + setting] = str(directory)
os.environ.update(
    STUDY_PILOT_MODE="1", STUDY_SECURE_COOKIE="1", STUDY_REQUIRE_REVIEW="1",
    STUDY_EDITOR_KEY=secrets.token_urlsafe(32), STUDY_REVIEWER_KEY=secrets.token_urlsafe(32),
    STUDY_PUBLIC_ORIGIN=origin, STUDY_WEB_ROOT=str(repo/"frontend"/"dist"),
    STUDY_OPEN_LIBRARY_SEARCH="0", STUDY_DATABASE_URL=dsn, SFB_HTTP_PORT="18090",
    XDG_DATA_HOME=str(storage/"edge-data"), XDG_CONFIG_HOME=str(storage/"edge-config"),
    APPDATA=str(storage/"edge-appdata"), LOCALAPPDATA=str(storage/"edge-localappdata"),
)
sys.path.insert(0, str(repo/"backend"))
from main import create_app
from store import PostgreSQL


def checked(command, **kwargs):
    return subprocess.run(command, check=True, timeout=120, **kwargs)


def wait_ready():
    context = ssl.create_default_context(cafile=str(cert))
    for _ in range(150):
        try:
            with urlopen(origin+"/api/health", context=context, timeout=1) as response:
                assert response.status == 200
                assert response.headers["Cache-Control"] == "no-store"
                return
        except OSError:
            time.sleep(.1)
    raise AssertionError("Verified TLS API health did not recover.")


def start():
    server = uvicorn.Server(uvicorn.Config(create_app(database), host="127.0.0.1",
                            port=18090, access_log=False, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    return server, thread


def stop(server, thread):
    server.should_exit = True
    thread.join(10)
    assert not thread.is_alive(), "API did not stop"


def request(page, path, method="GET", body=None):
    # Browser fetch, not Playwright's independent HTTP client: real pinned TLS and cookies.
    return page.evaluate("""async ({path,method,body})=>{
      const r=await fetch(path,{method,signal:AbortSignal.timeout(30000),...(body===null?{}:{
        headers:{"Content-Type":"application/json"},body:JSON.stringify(body)})});
      const text=await r.text();let data=null;try{data=JSON.parse(text)}catch{}
      return {status:r.status,data};
    }""", dict(path=path, method=method, body=body))


def ok(page, path, method="GET", data=None, status=200):
    result = request(page,path,method,data)
    assert result["status"]==status, (path,result["status"])
    return result["data"]


def ranges(page,path,data):
    timings=[]
    for a,b in [(0,1),(len(data)//2,len(data)//2+63),(len(data)-32,len(data)-1)]:
        result=page.evaluate("""async ({path,a,b})=>{
          const t=performance.now();const r=await fetch(path,{signal:AbortSignal.timeout(30000),headers:{Range:"bytes="+a+"-"+b}});
          return {status:r.status,range:r.headers.get("content-range"),cache:r.headers.get("cache-control"),
            mime:r.headers.get("content-type"),bytes:Array.from(new Uint8Array(await r.arrayBuffer())),ms:performance.now()-t};
        }""",dict(path=path,a=a,b=b))
        assert result["status"]==206,result["status"]
        assert result["range"]==f"bytes {a}-{b}/{len(data)}"
        assert result["cache"]=="no-store" and result["mime"]=="video/webm"
        assert bytes(result["bytes"])==data[a:b+1]
        timings.append(round(result["ms"],1))
    return timings


def deny(page,path):
    result=page.evaluate("""async path=>{
      const r=await fetch(path,{signal:AbortSignal.timeout(30000),headers:{Range:"bytes=0-1"}});
      return {status:r.status,range:r.headers.get("content-range"),mime:r.headers.get("content-type")};
    }""",path)
    assert result["status"] in (401,403,404) and result["range"] is None
    assert not (result["mime"] or "").startswith("video/")


def click(page,name):
    page.get_by_role("button",name=name,exact=True).click()


def signin(page,guardian_key):
    page.goto(origin+"/?mode=family")
    page.get_by_label("家长凭证").fill(guardian_key)
    click(page,"家长登录")
    expect(page.get_by_role("button",name="我的素材",exact=True)).to_be_visible()


def assert_cookie(context,name):
    cookie=next((c for c in context.cookies() if c["name"]==name),None)
    assert cookie and cookie["secure"] and cookie["httpOnly"],name


def media_files():
    return sorted(str(p.relative_to(storage)) for p in (storage/"family-media").rglob("*") if p.is_file())


def upload_limits(context,page):
    # Exercise actual TLS with the browser's synthetic guardian session, avoiding
    # Playwright interception copying each 30+ MiB upload over its control channel.
    guardian=next(c["value"] for c in context.cookies() if c["name"]=="sfb_guardian")
    with httpx.Client(verify=ssl.create_default_context(cafile=str(cert)),timeout=30,
                      trust_env=False,headers={"Origin":origin},cookies={"sfb_guardian":guardian}) as client:
        app=client.post(origin+"/api/family/library/media",
                        files={"file":("oversize.webm",bytes(30*1024*1024+1),"video/webm")})
        assert app.status_code==413 and app.json()["detail"]=="Family media is limited to 30 MiB."
        csrf=client.post(origin+"/api/family/learners",
                         json={"label":"Forbidden synthetic learner","consent":True},
                         headers={"Origin":"https://other.invalid"})
        assert csrf.status_code==403
    # The edge can reject HTTP/1.1 Content-Length before body upload. A
    # non-cooperating client still transmitting after rejection can see TCP reset.
    for route,size in (("/api/family/library/media",33*1024*1024),
                       ("/api/family/library/readers",11*1024*1024),
                       ("/api/studio/knowledge/documents",15*1024*1024),
                       ("/api/studio/materials",8*1024*1024),
                       ("/api/family/login",3*1024*1024)):
        conn=http.client.HTTPSConnection("127.0.0.1",18443,timeout=10,
                                        context=ssl.create_default_context(cafile=str(cert)))
        try:
            conn.putrequest("POST",route)
            conn.putheader("Origin",origin)
            conn.putheader("Cookie","sfb_guardian="+guardian)
            conn.putheader("Content-Length",str(size))
            conn.putheader("Expect","100-continue")
            conn.endheaders()
            assert conn.getresponse().status==413
        finally:
            conn.close()
    # Actual Chromium HTTP/2 multipart attempt, not merely declared length.
    status=page.evaluate("""async ()=>{
      const data=new FormData();
      data.append("file",new Blob([new Uint8Array(33*1024*1024)],{type:"video/webm"}),"oversize.webm");
      const r=await fetch("/api/family/library/media",{method:"POST",body:data,signal:AbortSignal.timeout(30000)});
      return r.status;
    }""")
    assert status==413,status


def paired_prepare_recovery(mobile,editor,outsider):
    # Separate synthetic family; one valid reviewed pair and one durable job.
    from test_private_reading import pdf_bytes
    key=ok(editor,"/api/studio/families","POST")["key"]
    context=mobile();page=context.new_page();page.set_default_timeout(20000)
    signin(page,key);assert_cookie(context,"sfb_guardian")
    guardian=next(c["value"] for c in context.cookies() if c["name"]=="sfb_guardian")
    with httpx.Client(verify=ssl.create_default_context(cafile=str(cert)),timeout=30,
                      trust_env=False,headers={"Origin":origin},cookies={"sfb_guardian":guardian}) as client:
        def upload(title,lines):
            response=client.post(origin+"/api/family/library/readers",data={"title":title,"rights":"true"},
                files={"file":("synthetic.pdf",pdf_bytes(lines),"application/pdf")})
            assert response.status_code==201,response.status_code
            return response.json()
        pupil=upload("Synthetic HTTPS pupil",["Unit 1 Our new school","The book is on the table."])
        workbook=upload("Synthetic HTTPS workbook",["Unit 1 Our new school","2 Draw a chair."])
        def component(row,isbn):
            return {"reader_id":row["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                    "first_page":1,"last_page":2,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
        manifest=ok(page,"/api/family/library/unit-sources","POST",{"unit_number":1,"unit_title":"Our new school",
            "pupil_book":component(pupil,"9781009810029"),"activity_book":component(workbook,"9781009810081")},201)

        def open_pair():
            page.get_by_label("课程来源").select_option("reader")
            page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
            page.locator('details[aria-label="单元原书与练习册配对"]').get_by_role("button",name="核验固定版本").click()
            form=page.get_by_role("form",name="原书与原练习册课堂")
            form.get_by_role("button",name="展开全部（高级）").click()
            return form

        page.reload()
        form=open_pair()
        for label,value in [("本次原页学习目标","Read the original classroom pages."),
            ("理解题 PDF 页码","2"),("理解题英语问题","Where is the book?"),
            ("理解题正确选项","On the table"),("理解题其他选项","Under the chair"),
            ("理解题原页证据","book is on the table"),("练习册 PDF 页码","2"),
            ("该题印刷页码（如有）","7"),("原题编号与短语（从该页复制）","2 Draw a chair."),
            ("Momo 的一条英语提示（家长核对）","Think about its four legs.")]:
            form.get_by_label(label,exact=True).fill(value)
        form.get_by_role("button",name="保存备课草稿",exact=True).click()
        expect(form.get_by_text("备课草稿 V1",exact=True)).to_be_visible()
        form.get_by_label("我核对了练习册实际题号、原文与提示。").check()
        form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
        sent=[];block_status=[True]
        submit_url=origin+"/api/family/paired-reader-authoring-jobs"
        jobs_url=origin+"/api/family/authoring-jobs"
        def forward_then_drop(route):
            body=route.request.post_data_json
            sent.append(body["request_id"])
            # Actual verified HTTPS edge and the authenticated browser identity.
            response=client.post(submit_url,json=body)
            assert response.status_code==202,response.status_code
            assert response.json()["id"]==sent[-1]
            route.abort()
        def hold_status(route):
            if block_status[0] and sent and route.request.url==jobs_url+"/"+sent[0]:route.abort()
            else:route.continue_()
        page.route(submit_url,forward_then_drop)
        page.route(jobs_url+"/*",hold_status)
        form.get_by_role("button",name="准备原书与练习册课堂",exact=True).click()
        expect(form.get_by_text("本次准备尚未确认，暂时无法查询",exact=False)).to_be_visible()
        assert len(sent)==1
        job_id=sent[0]
        job_path="/api/family/authoring-jobs/"+job_id
        locators=page.evaluate("""()=>Object.entries(sessionStorage).filter(([k])=>k.startsWith('sfb-paired-prepare:')).map(([k,v])=>JSON.parse(v))""")
        assert locators==[{"id":job_id,"savedRevision":1}]
        with database.transaction() as db:
            row=db.execute("SELECT family_id FROM authoring_jobs WHERE id=%s",(job_id,)).fetchone()
            assert db.execute("SELECT count(*) AS n FROM authoring_jobs WHERE family_id=%s",(row["family_id"],)).fetchone()["n"]==1
            assert db.execute("SELECT count(*) AS n FROM family_courses WHERE job_id=%s",(job_id,)).fetchone()["n"]==0
        assert request(outsider,job_path)["status"]==404
        # The original acknowledgement and lookup were both lost. Reload this
        # tab, re-open fixed source: lookup only, never another POST or publish.
        block_status[0]=False
        page.reload();form=open_pair()
        expect(form.get_by_text("已确认准备任务",exact=False)).to_be_visible()
        expect(form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。")).not_to_be_checked()
        expect(form.get_by_label("我核对了练习册实际题号、原文与提示。")).not_to_be_checked()
        assert len(sent)==1
        page.wait_for_function("!Object.keys(sessionStorage).some(k=>k.startsWith('sfb-paired-prepare:'))")
        with database.transaction() as db:
            assert db.execute("SELECT count(*) AS n FROM family_courses WHERE job_id=%s",(job_id,)).fetchone()["n"]==0
        expect(page.get_by_role("button",name="确认课程",exact=True)).to_be_visible(timeout=20000)
        with page.expect_response(lambda r:r.url.endswith(job_path+"/approve") and r.request.method=="POST") as approval:
            click(page,"确认课程")
        assert approval.value.status==200,approval.value.status
        assert len(sent)==1
        course_id="family-"+job_id.replace("-","")
        with database.transaction() as db:
            assert db.execute("SELECT course_id FROM family_courses WHERE job_id=%s",(job_id,)).fetchone()["course_id"]==course_id
        click(page,"创建孩子的学习档案")
        page.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic paired HTTPS learner")
        page.get_by_role("checkbox").first.check()
        with page.expect_response(lambda r:r.url.endswith("/api/family/learners") and r.request.method=="POST") as learner_created:
            click(page,"保存新档案")
        assert learner_created.value.status==201
        click(page,"我的教材")
        click(page,"开始上课")
        expect(page.get_by_role("img",name="原书第 1 页",exact=True)).to_be_visible()
        sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
        room_path="/api/classrooms/"+sid
        assert ok(page,room_path)["course"]["course_id"]==course_id
        assert ok(page,room_path)["evidence"]==[]
        click(page,"读完这一页，继续")
        expect(page.get_by_role("img",name="原书第 2 页",exact=True)).to_be_visible()
        second=mobile();student=second.new_page();signin(student,key)
        click(student,"学习记录");click(student,"查看学习记录");click(student,"继续学习")
        expect(student.get_by_role("img",name="原书第 2 页",exact=True)).to_be_visible()
        assert student.evaluate("sessionStorage.getItem('study-for-baby-s04')")==sid
        assert [e["result"] for e in ok(student,room_path)["evidence"]]==["reading_viewed"]
        deny(outsider,room_path+"/reader-page/2")
        click(student,"读完这一页，继续")
        click(student,"选择On the table")
        expect(student.get_by_role("img",name="原练习册第 2 页")).to_be_visible()
        click(student,"我尝试了（未评分）")
        expect(student.get_by_role("link",name="回家长端查看学习记录")).to_be_visible()
        final=ok(student,room_path)
        assert final["phase"]=="done" and [e["result"] for e in final["evidence"]]==[
            "reading_viewed","reading_viewed","comprehension_correct","workbook_attempted"]
        with database.transaction() as db:
            assert db.execute("SELECT count(*) AS n FROM authoring_jobs WHERE family_id=%s",(row["family_id"],)).fetchone()["n"]==1
            assert db.execute("SELECT count(*) AS n FROM family_courses WHERE job_id=%s",(job_id,)).fetchone()["n"]==1
        print("PASS actual HTTPS paired Prepare lost acknowledgment+lookup; reload matched one job, explicit confirmation, private source, cross-context original unit and ungraded workbook.",flush=True)
        second.close();context.close()


def reviewed_release(browser, mobile, restart):
    """Independent real editor, reviewer, and invited Chromium learners over TLS."""
    teacher_context=browser.new_context(viewport={"width":1440,"height":900})
    teacher=teacher_context.new_page()
    teacher.set_default_timeout(20000)
    teacher.on("dialog",lambda d:d.accept())
    reviewer_context=browser.new_context(viewport={"width":1280,"height":900})
    reviewer=reviewer_context.new_page()
    reviewer.set_default_timeout(20000)
    reviewer.on("dialog",lambda d:d.accept())
    teacher.goto(origin+"/?mode=studio")
    teacher.get_by_label("教研密钥").fill(os.environ["STUDY_EDITOR_KEY"])
    click(teacher,"进入教研工作台")
    expect(teacher.get_by_role("navigation",name="教研导航")).to_be_visible()
    assert_cookie(teacher_context,"__Secure-sfb-studio")
    teacher.get_by_label("课程模板").select_option("my-colors")
    click(teacher,"复制为新课程")
    slug="qa-https-reviewed-colors"
    teacher.get_by_label("新课程标识").fill(slug)
    teacher.get_by_label("课程标题").fill("Synthetic TLS reviewed colors")
    click(teacher,"启用多步骤模式")
    click(teacher,"添加跟读")
    click(teacher,"添加选图")
    click(teacher,"添加听音选图")
    click(teacher,"保存云端草稿")
    expect(teacher.get_by_text("云端草稿已保存，没有发布。刷新后可重新读取。")).to_be_visible()
    draft=ok(teacher,"/api/studio/drafts/"+slug)
    assert draft["revision"]==1 and draft["base_version"]==0
    with teacher.expect_response(lambda r:r.url.endswith("/api/studio/preview") and r.request.method=="POST") as preview:
        click(teacher,"生成预览")
    assert preview.value.status==200
    preview_token=preview.value.json()["preview_token"]
    rehearsal=teacher.get_by_role("region",name="待发布演练")
    expect(rehearsal.get_by_role("button",name="提交人工审核")).to_be_disabled()
    expect(rehearsal.get_by_role("button",name="确认发布",exact=True)).to_have_count(0)
    assert request(teacher,"/api/studio/publish","POST",{"preview_token":preview_token})["status"]==409
    assert request(teacher,"/api/studio/reviews","POST",{"preview_token":preview_token,"history":[]})["status"]==422
    def red(page):
        page.get_by_role("button",name=re.compile("选择.*红色")).first.click()
    red(rehearsal)
    click(rehearsal,"模拟跟读（不判分）")
    red(rehearsal)
    click(rehearsal,"模拟播放完成")
    click(rehearsal,"选择第 1 张图")
    with teacher.expect_response(lambda r:r.url.endswith("/api/studio/reviews") and r.request.method=="POST") as submitted:
        click(rehearsal,"提交人工审核")
    assert submitted.value.status==201
    rid=submitted.value.json()["id"]
    path="/api/reviewer/reviews/"+rid
    teacher_path="/api/studio/reviews/"+rid
    assert request(teacher,path+"/decision","POST",{"status":"approved","note":"No reviewer credential"})["status"]==401
    assert request(teacher,teacher_path+"/invite","POST",{"channel":"test"})["status"]==404
    def catalog_version(page):
        return next((x["version"] for x in ok(page,"/api/courses") if x["course_id"]==slug),None)
    assert catalog_version(teacher) is None
    reviewer.goto(origin+"/?mode=review")
    assert request(reviewer,"/api/studio/reviews")["status"]==401
    assert request(reviewer,"/api/studio/login","POST",{"key":os.environ["STUDY_REVIEWER_KEY"]})["status"]==401
    reviewer.get_by_label("审核员密钥").fill(os.environ["STUDY_REVIEWER_KEY"])
    click(reviewer,"读取审核任务")
    card=reviewer.get_by_role("article").filter(has_text="Synthetic TLS reviewed colors")
    expect(card).to_be_visible()
    card.get_by_text("检查步骤、答案及演练记录",exact=False).click()
    expect(card.get_by_text("演练结果",exact=True)).to_be_visible()
    def reviewer_request(action,body):
        return reviewer.evaluate("""async ({path,key,body})=>{
          const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json','X-Reviewer-Key':key},body:JSON.stringify(body)});
          return {status:response.status,data:await response.json()};
        }""",dict(path=path+"/"+action,key=os.environ["STUDY_REVIEWER_KEY"],body=body))
    assert reviewer_request("release",{"channel":"test"})["status"]==409
    reviewer.get_by_label("审核说明").fill("Synthetic workflow checked")
    click(card,"批准")
    expect(card.get_by_role("button",name="发布正式版")).to_be_disabled()
    assert reviewer_request("release",{"channel":"formal"})["status"]==409
    click(card,"发布测试版")
    expect(card.get_by_text("V1",exact=True)).to_be_visible()
    assert catalog_version(teacher) is None

    def issue(stage):
        teacher.goto(origin+"/?mode=reviews")
        click(teacher,"生成"+stage+"邀请")
        link=teacher.get_by_label("试用邀请链接").input_value()
        assert link.startswith(origin+"/#invite=") and "?" not in link
        return link

    def accept(link,version):
        context=mobile();student=context.new_page()
        student.set_default_timeout(20000);student.goto(link)
        expect(student.get_by_role("button",name="进入受邀课堂")).to_be_visible()
        assert "#" not in student.url
        with student.expect_response(lambda r:r.url.endswith("/api/classrooms") and r.request.method=="POST") as opened:
            click(student,"进入受邀课堂")
        assert opened.value.status==201,opened.value.status
        room=opened.value.json();sid=room["session_id"]
        assert room["course"]["version"]==version and room["course"]["course_id"]==slug
        assert_cookie(context,"sfb_classroom_"+sid.replace("-",""))
        assert student.evaluate("sessionStorage.getItem('study-for-baby-pending-invitation')") is None
        assert student.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
        return context,student,room

    test_link=issue("测试")
    trial_context,trial,trial_room=accept(test_link,1)
    trial_path="/api/classrooms/"+trial_room["session_id"]
    stranger_context=mobile();stranger=stranger_context.new_page()
    stranger.goto(test_link)
    assert request(stranger,trial_path)["status"]==404
    with stranger.expect_response(lambda r:r.url.endswith("/api/classrooms") and r.request.method=="POST") as duplicate:
        click(stranger,"进入受邀课堂")
    assert duplicate.value.status==403
    assert request(stranger,"/api/classrooms","POST",{"course_id":slug})["status"]==403
    red(trial)
    expect(trial.get_by_role("button",name="我练习了")).to_be_visible(timeout=5000)
    evidence=ok(trial,trial_path)["evidence"]
    assert len(evidence)==1
    print("PASS real TLS independent review and one-use test release V1",flush=True)
    click(card,"发布灰度版")
    expect(card.get_by_text("V2",exact=True)).to_be_visible()
    assert catalog_version(teacher) is None
    gray_link=issue("灰度")
    gray_context,gray,gray_room=accept(gray_link,2)
    gray_path="/api/classrooms/"+gray_room["session_id"]
    click(card,"发布正式版")
    expect(card.get_by_text("V3",exact=True)).to_be_visible()
    assert catalog_version(teacher)==3
    assert reviewer_request("release",{"channel":"formal"})=={"status":200,"data":{"course_id":slug,"version":3,"channel":"formal"}}
    unused_gray=issue("灰度")
    teacher.goto(origin+"/?mode=studio")
    teacher.get_by_label("课程模板").select_option(slug)
    click(teacher,"生成手机课堂邀请")
    formal_link=teacher.get_by_label("手机课堂链接").input_value()
    formal_context,formal,formal_room=accept(formal_link,3)
    formal_path="/api/classrooms/"+formal_room["session_id"]
    click(teacher,"生成手机课堂邀请")
    unused=teacher.get_by_label("手机课堂链接").input_value()
    click(teacher,"暂停开课")
    expect(teacher.get_by_role("button",name="恢复开课")).to_be_visible()
    assert catalog_version(teacher) is None
    for revoked_link in (unused,unused_gray):
        stranger.goto(revoked_link)
        with stranger.expect_response(lambda r:r.url.endswith("/api/classrooms") and r.request.method=="POST") as blocked:
            click(stranger,"进入受邀课堂")
        assert blocked.value.status==403
    # Pause applies to all newly issued invitations, including historical test/gray.
    for stage in ("test","gray"):
        result=request(teacher,teacher_path+"/invite","POST",{"channel":stage})
        assert result["status"]==404,("paused trial invitation",stage,result["status"])
    teacher.goto(origin+"/?mode=reviews")
    expect(teacher.get_by_role("button",name="生成测试邀请")).to_be_disabled()
    expect(teacher.get_by_role("button",name="生成灰度邀请")).to_be_disabled()
    restart()
    for student,room_path,version in ((trial,trial_path,1),(gray,gray_path,2),(formal,formal_path,3)):
        student.reload()
        expect(student.get_by_role("heading",name="Synthetic TLS reviewed colors")).to_be_visible()
        assert ok(student,room_path)["course"]["version"]==version
        assert request(stranger,room_path)["status"]==404
    assert ok(trial,trial_path)["evidence"]==evidence
    click(trial,"我练习了")
    red(trial)
    click(trial,"播放题目")
    click(trial,"选择第 1 张图")
    expect(trial.get_by_role("region",name="课堂回顾")).to_be_visible()
    finished=ok(trial,trial_path)
    assert finished["phase"]=="done" and len(finished["evidence"])==5
    trial.reload()
    expect(trial.get_by_role("region",name="课堂回顾")).to_be_visible()
    assert ok(trial,trial_path)["evidence"]==finished["evidence"]
    assert catalog_version(teacher) is None
    teacher.goto(origin+"/?mode=studio")
    teacher.get_by_label("课程模板").select_option(slug)
    click(teacher,"恢复开课")
    expect(teacher.get_by_role("button",name="暂停开课")).to_be_visible()
    assert catalog_version(teacher)==3
    assert request(teacher,teacher_path+"/invite","POST",{"channel":"test"})["status"]==200
    with database.transaction() as db:
        versions=db.execute("SELECT version,release_channel FROM course_versions WHERE course_id=%s ORDER BY version",(slug,)).fetchall()
        assert [(x["version"],x["release_channel"]) for x in versions]==[(1,"test"),(2,"gray"),(3,"formal")]
        rooms=db.execute("SELECT version,phase FROM classrooms WHERE course_id=%s ORDER BY version",(slug,)).fetchall()
        assert [(x["version"],x["phase"]=="done") for x in rooms]==[(1,True),(2,False),(3,False)]
    print("PASS actual HTTPS teacher/reviewer rehearsal, V1/V2 invitation and V3 formal isolation; pause, restart, pinned room, one-time code, restored evidence and reopen.",flush=True)
    # A formal link is version-bound at issuance. Rehearse two further reviewed
    # versions, one while open and one during an explicit pause.
    click(teacher,"生成手机课堂邀请")
    prior_link=teacher.get_by_label("手机课堂链接").input_value()
    expect(teacher.get_by_text("固定正式版 V3",exact=False)).to_be_visible()
    stale=teacher_context.new_page()
    stale.goto(origin+"/?mode=studio")
    stale.get_by_label("课程模板").select_option(slug)
    def followup(title,version):
        teacher.goto(origin+"/?mode=studio")
        teacher.get_by_label("课程模板").select_option(slug)
        teacher.get_by_label("课程标题").fill(title)
        click(teacher,"生成预览")
        rehearsal=teacher.get_by_role("region",name="待发布演练")
        red(rehearsal)
        click(rehearsal,"模拟跟读（不判分）")
        red(rehearsal)
        click(rehearsal,"模拟播放完成")
        click(rehearsal,"选择第 1 张图")
        with teacher.expect_response(lambda r:r.url.endswith("/api/studio/reviews") and r.request.method=="POST") as submitted:
            click(rehearsal,"提交人工审核")
        assert submitted.value.status==201
        click(reviewer,"刷新审核任务")
        next_card=reviewer.get_by_role("article").filter(has=reviewer.get_by_role("heading",name=title,exact=True))
        expect(next_card).to_be_visible()
        next_card.get_by_label("审核说明").fill("Synthetic updated version checked")
        click(next_card,"批准")
        for stage,number in (("测试",version-2),("灰度",version-1),("正式",version)):
            click(next_card,"发布"+stage+"版")
            expect(next_card.get_by_text("V"+str(number),exact=True)).to_be_visible()
    followup("Synthetic TLS revised colors",6)
    assert catalog_version(teacher)==6
    click(stale,"生成手机课堂邀请")
    expect(stale.get_by_text("草稿或正式版本已变化。请先重新读取再操作。")).to_be_visible()
    assert stale.get_by_label("手机课堂链接").count()==0
    prior_context,prior,prior_room=accept(prior_link,3)
    expect(prior.get_by_role("heading",name="Synthetic TLS reviewed colors",exact=True)).to_be_visible()
    teacher.goto(origin+"/?mode=studio")
    teacher.get_by_label("课程模板").select_option(slug)
    click(teacher,"生成手机课堂邀请")
    revised_link=teacher.get_by_label("手机课堂链接").input_value()
    expect(teacher.get_by_text("固定正式版 V6",exact=False)).to_be_visible()
    revised_context,revised,revised_room=accept(revised_link,6)
    expect(revised.get_by_role("heading",name="Synthetic TLS revised colors",exact=True)).to_be_visible()
    click(teacher,"暂停开课")
    expect(teacher.get_by_role("button",name="恢复开课")).to_be_visible()
    followup("Synthetic TLS paused new colors",9)
    assert catalog_version(teacher) is None
    teacher.goto(origin+"/?mode=studio")
    teacher.get_by_label("课程模板").select_option(slug)
    expect(teacher.get_by_role("button",name="生成手机课堂邀请")).to_be_disabled()
    expect(teacher.get_by_role("button",name="恢复开课")).to_be_visible()
    assert request(teacher,"/api/studio/invitations","POST",{"course_id":slug,"expected_version":9})["status"]==404
    restart()
    assert ok(prior,"/api/classrooms/"+prior_room["session_id"])["course"]["version"]==3
    assert ok(revised,"/api/classrooms/"+revised_room["session_id"])["course"]["version"]==6
    teacher.reload()
    teacher.get_by_label("课程模板").select_option(slug)
    expect(teacher.get_by_role("button",name="恢复开课")).to_be_visible()
    click(teacher,"恢复开课")
    expect(teacher.get_by_role("button",name="暂停开课")).to_be_visible()
    assert catalog_version(teacher)==9
    click(teacher,"生成手机课堂邀请")
    newest_link=teacher.get_by_label("手机课堂链接").input_value()
    newest_context,newest,_=accept(newest_link,9)
    expect(newest.get_by_role("heading",name="Synthetic TLS paused new colors",exact=True)).to_be_visible()
    print("PASS HTTPS formal invitation pinned to V3 after V6 publication; stale editor 409, paused V9 publication remains closed through restart and explicit resume opens V9.",flush=True)
    for context in (prior_context,revised_context,newest_context):
        context.close()
    for context in (teacher_context, reviewer_context, trial_context, gray_context, formal_context, stranger_context):
        context.close()


def invitation_network(mobile,restart):
    """Three independent failures, with actual server commitment and exact TLS."""
    studio=mobile();editor=studio.new_page();editor.goto(origin+"/?mode=studio")
    ok(editor,"/api/studio/login","POST",{"key":os.environ["STUDY_EDITOR_KEY"]})
    course_id="my-toys"
    other_guardian=ok(editor,"/api/studio/families","POST")["key"]
    def room_count():
        with database.transaction() as db:
            return db.execute("SELECT count(*) AS n FROM classrooms WHERE course_id=%s",(course_id,)).fetchone()["n"]
    def start_button(page):
        return page.get_by_role("button",name=re.compile("^(进入|继续)受邀课堂$"))
    for failure in ("before-request","before-headers","after-headers"):
        token=ok(editor,"/api/studio/invitations","POST",{"course_id":course_id},201)["token"]
        link=origin+"/#invite="+token+"&course="+course_id
        context=mobile();page=context.new_page();page.set_default_timeout(20000);page.goto(link)
        count=room_count();requests=[];committed=[]
        def intercept(route):
            if route.request.method!="POST":
                route.continue_();return
            body=route.request.post_data_json
            requests.append(body)
            if failure=="before-request":
                route.abort("failed");return
            with httpx.Client(verify=ssl.create_default_context(cafile=str(cert)),trust_env=False,timeout=30,
                              headers={"Origin":origin}) as client:
                response=client.post(origin+"/api/classrooms",json=body)
            assert response.status_code==201,response.status_code
            committed.append(response.json())
            if failure=="before-headers":
                route.abort("failed")
            else:
                # Same genuine Set-Cookie from the TLS server, invalid/truncated JSON body.
                route.fulfill(status=201,headers={"Content-Type":"application/json",
                    "Set-Cookie":response.headers["set-cookie"],"Cache-Control":"no-store"},body="{")
        page.route("**/api/classrooms",intercept)
        start_button(page).click()
        expect(page.get_by_text(re.compile("无法连接教学服务|连接中断，邀请已保留"))).to_be_visible()
        assert len(requests)==1 and room_count()==count+(failure!="before-request")
        assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')") is None
        cookies=[c for c in context.cookies() if c["name"].startswith("sfb_classroom_")]
        assert bool(cookies)==(failure=="after-headers"),failure
        if committed:
            sid=committed[0]["session_id"]
            stranger=mobile();other=stranger.new_page();signin(other,other_guardian)
            assert_cookie(stranger,"sfb_guardian")
            other.goto(link)
            with other.expect_response(lambda r:r.url.endswith("/api/classrooms") and r.request.method=="POST") as denied:
                start_button(other).click()
            assert denied.value.status==403
            assert request(other,"/api/classrooms/"+sid)["status"]==404
            stranger.close()
        if failure=="before-headers":
            # A committed existing class must remain recoverable while pausing new access.
            unused=ok(editor,"/api/studio/invitations","POST",{"course_id":course_id},201)["token"]
            ok(editor,"/api/studio/releases/"+course_id+"/pause","POST",{"expected_version":1,"paused":True})
            assert request(editor,"/api/classrooms","POST",{"course_id":course_id,"invitation":unused})["status"]==403
            restart()
        page.unroute("**/api/classrooms",intercept)
        retries=[]
        def observe(request):
            if request.url.endswith("/api/classrooms") and request.method=="POST":
                retries.append(request.post_data_json)
        page.on("request",observe)
        page.reload()
        expect(start_button(page)).to_be_enabled()
        assert not retries and room_count()==count+(failure!="before-request")
        with page.expect_response(lambda r:r.url.endswith("/api/classrooms") and r.request.method=="POST") as recovered:
            start_button(page).click()
        assert recovered.value.status==201,("weak-network retry status",failure,recovered.value.status)
        retry=recovered.value.request.post_data_json
        assert re.fullmatch("[0-9a-f]{64}",requests[0]["opening_proof"])
        assert retry==requests[0] and retries==[retry],failure
        room=recovered.value.json();sid=room["session_id"]
        if committed:
            assert sid==committed[0]["session_id"] and room["course"]==committed[0]["course"]
        assert room_count()==count+1
        assert_cookie(context,"sfb_classroom_"+sid.replace("-",""))
        page.wait_for_function("(id)=>sessionStorage.getItem('study-for-baby-s04')===id",arg=sid)
        assert page.evaluate("sessionStorage.getItem('study-for-baby-pending-invitation')") is None
        assert "#" not in page.url
        # An exactly retried learning event stays single after room recovery.
        path="/api/classrooms/"+sid
        payload={"event_id":str(uuid4()),"step_id":"S04","kind":"camera_unavailable"}
        first=ok(page,path+"/events","POST",payload)
        second=ok(page,path+"/events","POST",payload)
        assert first==second and len(first["evidence"])==1
        page.reload()
        assert ok(page,path)["evidence"]==first["evidence"]
        if failure=="before-headers":
            ok(editor,"/api/studio/releases/"+course_id+"/pause","POST",{"expected_version":1,"paused":False})
        print("PASS real TLS invitation network boundary "+failure+"; single room, one event",flush=True)
        context.close()
    studio.close()


def restart_database():
    directory=Path(os.environ["SFB_PILOT_PGDATA"]).resolve(strict=True)
    with database.transaction() as db:
        row=db.execute("SELECT current_setting('data_directory') AS data, inet_server_port() AS port").fetchone()
    assert work in directory.parents and directory==Path(row["data"]).resolve()
    assert row["port"]==25592 and directory.name=="pgdata"
    checked([os.environ["SFB_PILOT_PGCTL"],"-D",str(directory),"restart","-m","fast","-w","-l",
             str(work/"postgres.log")], stdout=subprocess.DEVNULL)


server=thread=proxy=None
with psycopg.connect(dsn) as db:
    data_dir, port, name = db.execute("SELECT current_setting('data_directory'),inet_server_port(),current_database()").fetchone()
    candidate=Path(os.environ["SFB_PILOT_PGDATA"]).resolve(strict=True)
    assert work in candidate.parents and candidate==Path(data_dir).resolve()
    assert port==25592 and name=="sfb_native_test" and candidate.name=="pgdata"
    db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
database=PostgreSQL(dsn,schema)
try:
    database.migrate()
    clip=storage/"source.webm"
    checked(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=24",
             "-vf","noise=alls=25:allf=t+u","-t","6","-c:v","libvpx-vp9","-crf","27","-b:v","0",
             "-deadline","realtime","-cpu-used","6","-threads","4",str(clip)])
    data=clip.read_bytes()
    print(f"Generated {len(data)} byte synthetic fixture",flush=True)
    assert 1024*1024<len(data)<30*1024*1024,len(data)
    openssl=os.environ["SFB_PILOT_OPENSSL"]
    pub=checked([openssl,"x509","-in",str(cert),"-pubkey","-noout"],capture_output=True).stdout
    der=checked([openssl,"pkey","-pubin","-outform","DER"],input=pub,capture_output=True).stdout
    pin=base64.b64encode(hashlib.sha256(der).digest()).decode()
    cfg=storage/"Caddyfile"
    cfg.write_text("{\n admin off\n auto_https off\n}\n"+origin+" {\n bind 127.0.0.1\n tls \""+
        cert.as_posix()+"\" \""+keyfile.as_posix()+"\"\n import \""+
        (repo/"deploy/Caddyfile.pilot-routes").as_posix()+"\"\n}\n",encoding="utf-8")
    caddy=os.environ["SFB_PILOT_CADDY"]
    checked([caddy,"validate","--config",str(cfg),"--adapter","caddyfile"],capture_output=True)
    with (storage/"edge.log").open("w",encoding="utf-8") as log:
        proxy=subprocess.Popen([caddy,"run","--config",str(cfg),"--adapter","caddyfile"],stdout=log,stderr=log)
        server,thread=start()
        wait_ready()
        print("TLS health verified",flush=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,
                args=["--no-sandbox","--ignore-certificate-errors-spki-list="+pin,
                      "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "--disable-background-networking"])
            def mobile():
                context=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
                return context
            def restart_release_lane():
                global server,thread
                stop(server,thread);server=thread=None
                restart_database();server,thread=start();wait_ready()
            studio=mobile();editor=studio.new_page();editor.goto(origin+"/?mode=studio")
            assert editor.evaluate("isSecureContext")
            assert request(editor,"/api/studio/families","POST")["status"]==401
            ok(editor,"/api/studio/login","POST",{"key":os.environ["STUDY_EDITOR_KEY"]})
            assert_cookie(studio,"__Secure-sfb-studio")
            guardian_key=ok(editor,"/api/studio/families","POST")["key"]
            other_key=ok(editor,"/api/studio/families","POST")["key"]
            ctx=mobile();page=ctx.new_page();page.set_default_timeout(20000)
            signin(page,guardian_key);assert_cookie(ctx,"sfb_guardian")
            click(page,"我的素材")
            page.get_by_label("选择视频、音频或图片").set_input_files(str(clip))
            with page.expect_response(lambda r:r.url.endswith("/api/family/library/media") and r.request.method=="POST") as accepted:
                click(page,"上传私有媒体")
            assert accepted.value.status==201,accepted.value.status
            print("Browser upload responded 201",flush=True)
            expect(page.get_by_role("heading",name="source.webm",exact=True)).to_be_visible()
            asset=ok(page,"/api/family/library/media")["items"][0];assert asset["size"]==len(data)
            before=media_files();assert len(before)==1
            print(f"Uploaded {len(data)} valid video bytes",flush=True)
            upload_limits(ctx,page)
            print("App and edge limits rejected oversized bodies",flush=True)
            assert media_files()==before and len(ok(page,"/api/family/library/media")["items"])==1
            click(page,"我的教材");page.get_by_label("课程来源").select_option("media")
            page.get_by_label("我有权在家庭课堂使用这份原素材，先播放或查看，再做补充练习").check()
            click(page,"使用原素材课堂模板");expect(page.get_by_role("button",name="确认课程")).to_be_visible()
            click(page,"确认课程");click(page,"创建孩子的学习档案")
            page.get_by_label("儿童昵称（无需真实姓名）").fill("Synthetic HTTPS learner")
            page.get_by_role("checkbox").first.check()
            with page.expect_response(lambda r:r.url.endswith("/api/family/learners") and r.request.method=="POST") as learner_created:
                click(page,"保存新档案")
            assert learner_created.value.status==201
            click(page,"我的教材")
            learner=ok(page,"/api/family/learners")["learners"][0]["id"]
            click(page,"开始上课")
            expect(page.get_by_role("heading",name="和 Momo 看原素材")).to_be_visible()
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            path="/api/classrooms/"+sid;media=path+"/source-media"
            assert_cookie(ctx,"sfb_classroom_"+sid.replace("-",""))
            room=ok(page,path);assert room["evidence"]==[]
            first_timings=ranges(page,media,data)
            print("Initial authorized 206 ranges matched",flush=True)
            other=mobile();outsider=other.new_page();signin(outsider,other_key)
            deny(outsider,media);deny(outsider,"/api/family/library/media/"+asset["id"]+"/content")
            assert request(outsider,"/api/family/learners/"+learner+"/classrooms/"+sid+"/resume","POST")["status"]==404
            anonymous=mobile().new_page();anonymous.goto(origin+"/?mode=family");deny(anonymous,media)
            video=page.locator("video[aria-label='家庭原素材']")
            page.wait_for_function("document.querySelector('video[aria-label=家庭原素材]').readyState>=1")
            assert video.evaluate("el=>el.duration")>=5
            video.evaluate("el=>{el.currentTime=3;}")
            page.wait_for_function("(()=>{let v=document.querySelector('video[aria-label=家庭原素材]');return !v.seeking&&v.currentTime>=2.9&&v.readyState>=2})()")
            second=mobile();second_page=second.new_page();signin(second_page,guardian_key)
            click(second_page,"学习记录")
            click(second_page,"查看学习记录")
            click(second_page,"继续学习")
            expect(second_page.get_by_role("heading",name="和 Momo 看原素材")).to_be_visible()
            assert second_page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==sid
            assert ok(second_page,path)["course"]==room["course"]
            deny(page,media)
            assert not any(ok(second_page,path+"/media").values())
            # Provider-disabled WebSocket must fail through HTTPS.
            outcome=second_page.evaluate("""async path=>await new Promise(resolve=>{
              const socket=new WebSocket(location.origin.replace("https:","wss:")+path+"/media/live");
              const timer=setTimeout(()=>{socket.close();resolve("timeout")},5000);
              socket.onopen=()=>{clearTimeout(timer);socket.close();resolve("opened")};
              socket.onerror=()=>{clearTimeout(timer);resolve("denied")};
              socket.onclose=()=>{clearTimeout(timer);resolve("denied")};
            })""",path)
            assert outcome=="denied"
            print("Cross-context continuation and native video seek passed",flush=True)
            stop(server,thread);server=thread=None
            restart_database();server,thread=start();wait_ready()
            second_page.reload()
            expect(second_page.get_by_role("heading",name="和 Momo 看原素材")).to_be_visible()
            second_timings=ranges(second_page,media,data)
            deny(outsider,media);deny(anonymous,media);assert ok(second_page,path)["evidence"]==[]
            v=second_page.locator("video[aria-label='家庭原素材']")
            second_page.wait_for_function("document.querySelector('video[aria-label=家庭原素材]').readyState>=1")
            v.evaluate("el=>el.play()")
            expect(second_page.get_by_role("button",name="看完了，继续练习")).to_be_enabled(timeout=20000)
            assert v.evaluate("el=>el.ended")
            click(second_page,"看完了，继续练习")
            expect(second_page.get_by_role("button",name="继续",exact=True)).to_be_visible()
            evidence=ok(second_page,path)["evidence"]
            assert evidence==[{"stage":"w-original-media","result":"media_viewed"}]
            second_page.reload();expect(second_page.get_by_role("button",name="继续",exact=True)).to_be_visible()
            assert ok(second_page,path)["evidence"]==evidence
            assert media_files()==before
            assert hashlib.sha256((storage/before[0]).read_bytes()).digest()==hashlib.sha256(data).digest()
            with database.transaction() as db:
                for table in ("family_media","classrooms","classroom_events"):
                    assert db.execute(sql.SQL("SELECT count(*) AS n FROM {}").format(sql.Identifier(table))).fetchone()["n"]==1
            print(f"PASS HTTPS: {len(data)} byte WebM, exact range round-trip ms={first_timings}/{second_timings}; "
                  "app/edge cap, no orphans, secure cookies, outsider denied, native seek/play, "
                  "cross-context resume, PostgreSQL/API restart, one unscored view.")
            paired_prepare_recovery(mobile,editor,outsider)
            reviewed_release(browser,mobile,restart_release_lane)
            invitation_network(mobile,restart_release_lane)
            browser.close()
finally:
    if server:stop(server,thread)
    if proxy:proxy.terminate();proxy.wait(timeout=10)
    with psycopg.connect(dsn) as db:
        db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
    faulthandler.cancel_dump_traceback_later()
