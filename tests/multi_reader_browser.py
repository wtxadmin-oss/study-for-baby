"""390px real React/FastAPI/PostgreSQL multi-check original-unit acceptance, synthetic PDFs."""
import os
import json
import sys
import tempfile
import threading
import subprocess
import re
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
import ai_draft
ai_draft._configuration=lambda:("https://example.invalid/v1","synthetic","fixture-only")
suggestion_calls=[]
def mock_suggestions(url,accept,headers,*,body,timeout):
    request=json.loads(body)
    assert request["model"]=="synthetic"
    assert request["max_tokens"] in (1300,1350)
    assert json.loads(request["messages"][-1]["content"])=={"pages":[
        {"page":1,"text":"Unit 1 Our new school"},{"page":2,"text":"A blue door. A green chair."}]}
    first={"page":1,"question":"What place is this?","correct":"School","alternate":"Garden","evidence":"Our new school"}
    second={"page":2,"question":"What color is the chair?","correct":"Green","alternate":"Yellow","evidence":"green chair"}
    homework={"page":2,"question":"What color is the door?","correct":"Blue","alternate":"Red","evidence":"blue door"}
    suggestion_calls.append(request["max_tokens"])
    if request["max_tokens"]==1350:
        assert "Do not generate any workbook tasks" in request["messages"][0]["content"]
        result={"objective":"Read the two classroom pages.","understanding_checks":[first,homework,second]}
    else:
        result={"objective":"Read and understand the whole unit.","understanding_checks":[second,first] if suggestion_calls.count(1300)==1 else [first,second],"homework":homework}
    return json.dumps({"choices":[{"message":{"content":json.dumps(result)}}]}).encode(),"application/json","UTF-8"
knowledge_web._request=mock_suggestions

dsn = os.environ["STUDY_TEST_DATABASE_URL"]
schema = "multi_reader_browser_" + uuid4().hex
origin = "http://127.0.0.1:18068"
with psycopg.connect(dsn) as db:
    db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server = thread = None
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["STUDY_READING_STORAGE"] = tmp
        database = PostgreSQL(dsn, schema)
        database.migrate()
        server = uvicorn.Server(uvicorn.Config(create_app(database), host="127.0.0.1", port=18068,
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
            source_voice=os.getenv("SFB_REAL_SOURCE_COACH")=="1"
            args=[]
            if source_voice:
                os.environ["STUDY_LOCAL_CLASSROOM_ASR"]="1"
                from local_classroom_speech import configured
                assert configured()
                wav=Path(tmp)/"source-coach-fake.wav"
                subprocess.run(["ffmpeg","-v","error","-stream_loop","-1","-i",
                    str(root/"frontend/public/audio/momo-greeting-v1.mp3"),"-t","40",
                    "-ar","48000","-ac","1","-c:a","pcm_s16le",str(wav)],check=True,timeout=30)
                args=["--use-fake-ui-for-media-stream","--use-fake-device-for-media-stream",
                    "--use-file-for-fake-audio-capture="+str(wav)]
            browser = pw.chromium.launch(executable_path=os.environ["SFB_CHROME"], headless=True,args=args)
            ctx = browser.new_context(viewport={"width":390,"height":844}, is_mobile=True, has_touch=True,
                                      permissions=["microphone"] if source_voice else [])
            ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
            ctx.add_init_script("""(() => {
              window.workbookSpeech=[];
              window.greetingPlays=[];
              window.Audio=class extends EventTarget{
                constructor(){super();this.paused=true;this.ended=false;}
                play(){this.paused=false;this.ended=false;this.dispatchEvent(new Event('playing'));
                  if(this.src.includes('momo-greeting-v1.mp3')){window.greetingPlays.push(this.src);window.heldGreeting=this;}
                  else setTimeout(()=>{this.ended=true;this.dispatchEvent(new Event('ended'));},25);
                  return Promise.resolve();}
                pause(){this.paused=true;this.dispatchEvent(new Event('pause'));}
              };
              window.finishGreeting=()=>{const audio=window.heldGreeting;audio.ended=true;audio.dispatchEvent(new Event('ended'));};
              window.confirm=()=>true;
              window.openMicStreams=[];
              const getUserMedia=navigator.mediaDevices?.getUserMedia.bind(navigator.mediaDevices);
              if(getUserMedia)navigator.mediaDevices.getUserMedia=async options=>{
                const stream=await getUserMedia(options);window.openMicStreams.push(stream);return stream;
              };
              window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
              Object.defineProperty(window,'speechSynthesis',{value:{
                getVoices:()=>[{localService:true,lang:'en-US'}],cancel(){},
                speak(line){window.workbookSpeech.push(line.text);line.onstart?.();if(window.holdGuideSpeech){window.heldGuidedUtterance=line;}else setTimeout(()=>line.onend?.(),10);}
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
            pupil=upload("Synthetic multi pupil",["Unit 1 Our new school","A blue door. A green chair."])
            workbook=upload("Synthetic multi workbook",["Unit 1 Our new school","2 Draw a chair."])
            def component(reader,isbn):
                return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                        "first_page":1,"last_page":2,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
            created=ctx.request.post(base+"/unit-sources",data={"unit_number":1,"unit_title":"Our new school",
                "pupil_book":component(pupil,"9781009810029"),"activity_book":component(workbook,"9781009810081")})
            assert created.status==201,created.text()
            page.reload()
            page.get_by_label("课程来源").select_option("reader")
            page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
            panel=page.locator('details[aria-label="单元原书与练习册配对"]')
            panel.get_by_role("button",name="核验固定版本").click()
            form=panel.get_by_role("form",name="原书与原练习册课堂")
            expect(form).to_be_visible()
            form.get_by_role("button",name="展开全部（高级）").click()
            form.get_by_label("本次原页学习目标").fill("Read the two classroom pages.")
            draft_path=base+"/unit-sources/"+created.json()["id"]+"/draft"
            # A partly filled form is saveable without satisfying the course's required fields.
            form.get_by_role("button",name="保存当前草稿",exact=True).click()
            expect(form.get_by_text("备课草稿 V1",exact=True)).to_be_visible()
            incomplete=ctx.request.get(draft_path).json()
            assert incomplete["revision"]==1 and incomplete["draft"]["checks"][0]["question"]==""
            assert incomplete["draft"]["exercises"][0]["hint"]==""
            assert ctx.request.get(origin+"/api/family/authoring-jobs").json()["jobs"]==[]
            first=form.get_by_role("group",name="学生用书理解检查（家长核对，可计分）",exact=True)
            def fill_check(group,n,prompt,correct,alternate,evidence):
                for label,value in [("理解题 PDF 页码",str(n)),("理解题英语问题",prompt),
                    ("理解题正确选项",correct),("理解题其他选项",alternate),("理解题原页证据",evidence)]:
                    group.get_by_label(label,exact=True).fill(value)
            fill_check(first,1,"What place is this?","School","Garden","Our new school")
            form.get_by_role("button",name="添加理解检查",exact=True).click()
            second=lambda:form.get_by_role("group",name="学生用书理解检查 2（家长核对，可计分）",exact=True)
            fill_check(second(),2,"What color is the door?","Blue","Red","blue door")
            form.get_by_role("button",name="添加理解检查",exact=True).click()
            form.get_by_role("button",name="移除理解题 3",exact=True).click()
            expect(second().get_by_label("理解题英语问题")).to_have_value("What color is the door?")
            form.get_by_role("button",name="添加理解检查",exact=True).click()
            third=form.get_by_role("group",name="学生用书理解检查 3（家长核对，可计分）",exact=True)
            fill_check(third,1,"What color is the chair?","Green","Yellow","green chair")
            for label,value in [("练习册 PDF 页码","2"),("该题印刷页码（如有）","7"),
                    ("原题编号与短语（从该页复制）","2 Draw a chair."),("Momo 的一条英语提示（家长核对）","Think of its four legs.")]:
                form.get_by_label(label,exact=True).fill(value)
            form.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            reviewed=form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。")
            reviewed.check()
            prepare=form.get_by_role("button",name="准备原书与练习册课堂",exact=True)
            expect(prepare).to_be_disabled()
            expect(form.get_by_text("请将题目页码调整为所选范围内的原页顺序。",exact=False)).to_be_visible()
            assert ctx.request.get(origin+"/api/family/authoring-jobs").json()["jobs"]==[]
            third.get_by_label("理解题 PDF 页码").fill("2")
            expect(reviewed).not_to_be_checked()
            form.get_by_label("配对 AI 理解题数量").select_option("3")
            suggest_paired=form.get_by_role("button",name="生成并替换学生用书理解题",exact=True)
            expect(suggest_paired).to_be_disabled()
            form.get_by_label("我有权发送当前固定学生用书的教育文字",exact=False).check()
            suggest_paired.click()
            expect(form.get_by_text("已填入 3 道学生用书理解题",exact=False)).to_be_visible()
            expect(suggest_paired).to_be_disabled()
            expect(reviewed).not_to_be_checked()
            expect(form.get_by_label("原题编号与短语（从该页复制）")).to_have_value("2 Draw a chair.")
            expect(form.get_by_label("Momo 的一条英语提示（家长核对）")).to_have_value("Think of its four legs.")
            expect(form.get_by_label("我核对了练习册实际题号、原文与提示。")).to_be_checked()
            assert ctx.request.get(origin+"/api/family/authoring-jobs").json()["jobs"]==[]
            reviewed.check()
            share=form.get_by_label("我有权发送当前固定学生用书的教育文字",exact=False)
            share.check()
            # Bind original page vocabulary, then explicitly re-review.
            form.get_by_text("原书词汇讲解（可选，0 条）",exact=True).click()
            form.get_by_role("button",name="添加原书词汇",exact=True).click()
            first_vocab=form.get_by_role("group",name="词汇 1",exact=True)
            first_vocab.get_by_label("原书词或短语").fill("school")
            first_vocab.get_by_label("Momo 英语解释").fill("A place where children learn.")
            form.get_by_role("button",name="添加原书词汇",exact=True).click()
            second_vocab=form.get_by_role("group",name="词汇 2",exact=True)
            second_vocab.get_by_label("词汇原书 PDF 页码").select_option("2")
            second_vocab.get_by_label("原书词或短语").fill("green chair")
            second_vocab.get_by_label("Momo 英语解释").fill("A seat that is green.")
            expect(reviewed).not_to_be_checked()
            reviewed.check()
            # Persist the actual paired form but not approval or consent flags.
            save=form.get_by_role("button",name="保存备课草稿",exact=True)
            expect(save).to_be_enabled()
            save.click()
            expect(form.get_by_text("备课草稿已保存，可在另一设备继续编辑。",exact=False)).to_be_visible()
            saved=ctx.request.get(draft_path).json()
            assert saved["revision"]==2 and len(saved["draft"]["checks"])==3
            assert saved["draft"]["reader_vocabulary"]==[
                {"page":1,"phrase":"school","explanation":"A place where children learn."},
                {"page":2,"phrase":"green chair","explanation":"A seat that is green."}]
            assert "confirm_reviewed" not in str(saved["draft"]) and "consent" not in saved["draft"]
            expect(reviewed).to_be_checked()
            expect(save).to_be_disabled()
            # Separate browser cookie jar, same family. No classroom was created.
            peer=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            peer.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
            other_page=peer.new_page()
            other_page.goto(origin+"/?mode=family")
            other_page.get_by_label("家长凭证").fill(key)
            other_page.get_by_role("button",name="家长登录",exact=True).click()
            expect(other_page.get_by_role("region",name="家庭教材架")).to_be_visible()
            def reopen_pair(target):
                target.get_by_label("课程来源").select_option("reader")
                target.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
                target.locator('details[aria-label="单元原书与练习册配对"]').get_by_role("button",name="核验固定版本").click()
                result=target.get_by_role("form",name="原书与原练习册课堂")
                result.get_by_role("button",name="展开全部（高级）").click()
                return result
            peer_form=reopen_pair(other_page)
            expect(peer_form.get_by_label("本次原页学习目标")).to_have_value("Read the two classroom pages.")
            peer_form.get_by_text("原书词汇讲解（可选，2 条）",exact=True).click()
            expect(peer_form.get_by_role("group",name="词汇 2",exact=True).get_by_label("原书词或短语")).to_have_value("green chair")
            expect(peer_form.get_by_label("原题编号与短语（从该页复制）")).to_have_value("2 Draw a chair.")
            expect(peer_form.get_by_label("我核对了练习册实际题号、原文与提示。")).not_to_be_checked()
            expect(peer_form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。")).not_to_be_checked()
            expect(peer_form.get_by_label("我有权发送当前固定学生用书的教育文字",exact=False)).not_to_be_checked()
            expect(peer_form.get_by_role("button",name="准备原书与练习册课堂")).to_be_disabled()
            peer_form.get_by_label("本次原页学习目标").fill("Restored on second device.")
            peer_form.get_by_role("button",name="保存备课草稿").click()
            expect(peer_form.get_by_text("备课草稿 V3",exact=True)).to_be_visible()
            assert peer.request.get(draft_path).json()["revision"]==3
            form.get_by_label("本次原页学习目标").fill("Unsaved on first device.")
            save.click()
            expect(form.get_by_text("保存冲突：另一设备已有新草稿。",exact=False)).to_be_visible()
            expect(form.get_by_label("本次原页学习目标")).to_have_value("Unsaved on first device.")
            expect(save).to_be_disabled()
            assert ctx.request.get(draft_path).json()["draft"]["objective"]=="Restored on second device."
            form.get_by_role("button",name="读取服务器草稿",exact=True).click()
            expect(form.get_by_label("本次原页学习目标")).to_have_value("Restored on second device.")
            expect(reviewed).not_to_be_checked()
            expect(share).not_to_be_checked()
            # Reload the original browser, re-open the pair; the saved form
            # and order are still there, but both approvals must be explicit.
            page.reload()
            form=reopen_pair(page)
            expect(form.get_by_label("本次原页学习目标")).to_have_value("Restored on second device.")
            expect(form.get_by_role("group",name="学生用书理解检查 3（家长核对，可计分）")).to_be_visible()
            expect(form.get_by_label("Momo 的一条英语提示（家长核对）")).to_have_value("Think of its four legs.")
            expect(form.get_by_label("我核对了练习册实际题号、原文与提示。")).not_to_be_checked()
            expect(form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。")).not_to_be_checked()
            assert ctx.request.get(origin+"/api/family/authoring-jobs").json()["jobs"]==[]
            peer.close()
            form.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            reviewed=form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。")
            reviewed.check()
            prepare=form.get_by_role("button",name="准备原书与练习册课堂",exact=True)
            expect(prepare).to_be_enabled()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            # First request never reaches the server; retry must retain the same
            # operation ID. Second request is committed, but lose its response.
            submitted=[]
            block_list=[False]
            queued_path=origin+"/api/family/paired-reader-authoring-jobs"
            jobs_path=origin+"/api/family/authoring-jobs"
            def prepare_route(route):
                submitted.append(route.request.post_data_json)
                if len(submitted)==1:
                    route.abort()
                else:
                    accepted=route.fetch()
                    assert accepted.status==202
                    block_list[0]=True
                    route.abort()
            def jobs_route(route):
                if block_list[0]:route.abort()
                else:route.continue_()
            page.route(queued_path,prepare_route)
            page.route(jobs_path,jobs_route)
            prepare.click()
            expect(form.get_by_text(re.compile("尚未确认|未能准备课堂")).first).to_be_visible()
            assert len(submitted)==1
            locator=page.evaluate("()=>Object.entries(sessionStorage).filter(([k])=>k.startsWith('sfb-paired-prepare:')).map(([k,v])=>JSON.parse(v))")
            assert locator==[{"id":submitted[0]["request_id"],"savedRevision":3}]
            # The original request did not reach the server. A reload restores
            # just its ID and the saved draft, never the review checkboxes.
            page.reload();form=reopen_pair(page)
            expect(form.get_by_text("本次准备尚未确认",exact=False)).to_be_visible()
            reviewer=form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。")
            workbook_reviewer=form.get_by_label("我核对了练习册实际题号、原文与提示。")
            expect(reviewer).not_to_be_checked();expect(workbook_reviewer).not_to_be_checked()
            retry=form.get_by_role("button",name="重试本次准备",exact=True)
            expect(retry).to_be_disabled()
            workbook_reviewer.check();reviewer.check()
            expect(retry).to_be_enabled()
            retry.click()
            expect(form.get_by_text("准备任务已确认，列表暂未刷新",exact=False)).to_be_visible()
            assert len(submitted)==2 and submitted[0]["request_id"]==submitted[1]["request_id"],"same checked brief allocated a second request ID"
            assert submitted[0]==submitted[1]
            job_id=submitted[0]["request_id"]
            jobs=ctx.request.get(jobs_path).json()["jobs"]
            assert len(jobs)==1 and jobs[0]["id"]==job_id
            assert jobs[0]["course_id"] is None
            expect(form.get_by_text("准备任务已确认，列表暂未刷新",exact=False)).to_be_visible()
            block_list[0]=False
            page.unroute(queued_path);page.unroute(jobs_path)
            form.get_by_role("button",name="查询上次准备任务",exact=True).click()
            confirm=page.get_by_role("button",name="确认课程",exact=True)
            expect(confirm).to_be_visible(timeout=20000)
            page.get_by_text("预览课堂内容",exact=True).click()
            expect(page.get_by_text("理解检查 · 原书第 1 页",exact=True)).to_be_visible()
            expect(page.get_by_text("理解检查 · 原书第 2 页",exact=True)).to_have_count(2)
            expect(page.get_by_text("原练习册第 2 页 · 未评分",exact=True)).to_be_visible()
            preview=page.get_by_role("region",name="已固定的原页词汇讲解")
            expect(preview.get_by_text("school",exact=True)).to_be_visible()
            expect(preview.get_by_text("A seat that is green.",exact=True)).to_be_visible()
            confirm.click()
            expect(page.get_by_role("button",name="创建孩子的学习档案",exact=True)).to_be_visible()
            learner=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic multi-check learner","consent":True}).json()["id"]
            assert ctx.request.put(origin+"/api/family/learners/"+learner+"/local-speech-consent",data={"consent":True}).ok
            page.reload()
            order=os.getenv("SFB_NARRATION_ORDER","greeting-first")
            assert order in ("greeting-first","image-first","manual-first")
            delayed=[]
            page.route("**/api/classrooms/*/reader-page/1",lambda route:delayed.append(route))
            page.get_by_role("button",name="开始上课",exact=True).click()
            expect(page.get_by_text("正在加载原书页面…",exact=True)).to_be_visible()
            assert len(delayed)==1
            page.wait_for_function("greetingPlays.length===1")
            assert page.evaluate("workbookSpeech") == []
            if order=="greeting-first":
                page.evaluate("finishGreeting()")
                page.wait_for_timeout(150)
                assert page.evaluate("workbookSpeech")==[], "source spoken before exact image"
            expect(page.get_by_role("button",name=re.compile("播放英语|重新播放|再听一次"))).to_be_disabled()
            expect(page.get_by_role("button",name="读完这一页，继续")).to_be_disabled()
            expect(page.get_by_role("button",name="Momo 讲词汇")).to_have_count(0)
            delayed.pop().continue_()
            page.unroute("**/api/classrooms/*/reader-page/1")
            first_image=page.get_by_role("img",name="原书第 1 页",exact=True)
            expect(first_image).to_have_js_property("complete",True)
            assert first_image.evaluate("el=>el.naturalWidth>0")
            if order!="greeting-first":
                assert page.evaluate("workbookSpeech")==[], "source spoken before greeting completion"
                if order=="manual-first":
                    page.get_by_role("button",name="播放英语",exact=True).click()
                    page.wait_for_function("workbookSpeech.length===1")
                page.evaluate("finishGreeting()")
            page.wait_for_function("workbookSpeech.includes('Unit 1 Our new school')")
            page.wait_for_timeout(150)
            assert page.evaluate("workbookSpeech")==["Unit 1 Our new school"], "duplicate or stale first narration"
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            room_url=origin+"/api/classrooms/"+sid
            original=ctx.request.get(room_url).json()
            def coach_click(name):
                page.get_by_role("button",name=name,exact=True).click()
            assert original["activity"]["reader_vocabulary"]==[{"phrase":"school","explanation":"A place where children learn."}]
            assert "A seat that is green." not in str(original)
            coach_click("Momo 讲词汇")
            vocab=page.get_by_role("region",name="当前原页词汇")
            expect(vocab.get_by_role("button",name="school",exact=True)).to_be_visible()
            expect(vocab.get_by_role("button",name="green chair",exact=True)).to_have_count(0)
            coach_click("school")
            expect(page.get_by_text("school. A place where children learn.",exact=True)).to_be_visible()
            page.wait_for_function("workbookSpeech.at(-1)==='school. A place where children learn.'")
            coach_click("回到原书带读")
            page.wait_for_function("workbookSpeech.at(-1)==='Unit 1 Our new school'")
            assert ctx.request.get(room_url).json()==original
            coach_click("慢一点")
            expect(page.get_by_text("Take it slowly. Unit 1 Our new school",exact=True)).to_be_visible()
            coach_click("等一下")
            expect(page.get_by_text("Momo 正在等你，不会自动开始下一题。",exact=True)).to_be_visible()
            page.get_by_text("用语音或文字请老师帮忙",exact=True).click()
            if source_voice:
                coach_click("开始本机录音")
                expect(page.get_by_role("button",name="停止录音",exact=True)).to_be_visible()
                expect(page.get_by_role("button",name="读完这一页，继续")).to_be_disabled()
                expect(page.get_by_label("课堂请求")).to_have_value(re.compile(r".+"),timeout=35000)
                expect(page.get_by_text("这是本机转写草稿，可以修改；不代表发音正确。")).to_be_visible()
                assert page.evaluate("openMicStreams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
            page.get_by_label("课堂请求").fill("Please say it again.")
            coach_click("让 Momo 回应（本地）")
            expect(page.get_by_text("Of course. Let's look again. Unit 1 Our new school",exact=True)).to_be_visible()
            expect(page.get_by_role("button",name="我准备好了",exact=True)).to_be_visible()
            coach_click("我准备好了")
            expect(page.get_by_text("Momo 正在等你，不会自动开始下一题。",exact=True)).to_have_count(0)
            expect(page.get_by_role("button",name="请求云端老师反馈")).to_have_count(0)
            expect(page.get_by_role("button",name="确认文字",exact=True)).to_have_count(0)
            assert ctx.request.get(room_url).json()==original
            page.get_by_role("button",name="读完这一页，继续").click()
            expect(page.get_by_text("理解检查第 1 / 3 题",exact=False)).to_be_visible()
            expect(page.get_by_role("button",name="请 Momo 帮忙",exact=True)).to_have_count(0)
            expect(page.get_by_role("region",name="当前原页词汇")).to_have_count(0)
            assert "reader_vocabulary" not in ctx.request.get(room_url).json()["activity"]
            assert not ctx.request.get(room_url+"/media").json()["local_speech"]
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            room_url=origin+"/api/classrooms/"+sid
            assert ctx.request.get(room_url+"/reader-page/2").status==404
            delayed=[]
            page.route("**/api/classrooms/*/reader-page/2",lambda route:delayed.append(route))
            page.get_by_role("button",name="选择School",exact=True).click()
            expect(page.get_by_text("正在加载原书页面…",exact=True)).to_be_visible()
            assert len(delayed)==1
            assert "A blue door. A green chair." not in page.evaluate("workbookSpeech")
            # Invalidate this phase's deferred auto attempt even if its image arrives later.
            page.evaluate("window.dispatchEvent(new Event('pagehide'))")
            delayed.pop().continue_()
            page.unroute("**/api/classrooms/*/reader-page/2")
            second_image=page.get_by_role("img",name="原书第 2 页",exact=True)
            expect(second_image).to_have_js_property("complete",True)
            assert second_image.evaluate("el=>el.naturalWidth>0")
            page.wait_for_timeout(150)
            assert "A blue door. A green chair." not in page.evaluate("workbookSpeech")
            expect(page.get_by_role("button",name="播放英语",exact=True)).to_be_enabled()
            pupil_page=ctx.request.get(room_url+"/reader-page/2").body()
            original=ctx.request.get(room_url).json()
            page.evaluate("window.holdGuideSpeech=true")
            coach_click("Momo 分句带读")
            guide=page.get_by_role("region",name="本页分句带读")
            expect(guide.get_by_text("A blue door.",exact=True)).to_be_visible()
            expect(guide.get_by_text("本页 1 / 2 句（或短段）",exact=True)).to_be_visible()
            expect(page.get_by_role("img",name="原书第 2 页",exact=True)).to_be_visible()
            expect(guide.get_by_role("button",name="上一句")).to_be_disabled()
            page.wait_for_function("workbookSpeech.at(-1)==='A blue door.'")
            expect(guide.locator(".guided-reading-teacher .teacher-speak")).to_be_visible()
            assert guide.bounding_box()["y"] < page.get_by_role("button",name="读完这一页，继续").bounding_box()["y"]
            if os.getenv("SFB_GUIDED_SCREENSHOT"):
                guide.screenshot(path=os.environ["SFB_GUIDED_SCREENSHOT"])
            page.evaluate("window.holdGuideSpeech=false;window.heldGuidedUtterance.onend?.()")
            assert ctx.request.get(room_url).json()==original
            coach_click("下一句")
            expect(guide.get_by_text("A green chair.",exact=True)).to_be_visible()
            expect(guide.get_by_role("button",name="下一句")).to_be_disabled()
            page.wait_for_function("workbookSpeech.at(-1)==='A green chair.'")
            assert original["activity"]["reader_vocabulary"]==[{"phrase":"green chair","explanation":"A seat that is green."}]
            expect(vocab.get_by_role("button",name="school",exact=True)).to_have_count(0)
            page.get_by_text("用语音或文字请老师帮忙",exact=True).click()
            question=page.get_by_label("课堂请求")
            question.fill("What does school mean?")
            coach_click("让 Momo 回应（本地）")
            expect(page.get_by_text("A place where children learn.",exact=False)).to_have_count(0)
            question.fill("What does green chair mean?")
            page.evaluate("window.holdGuideSpeech=true")
            coach_click("让 Momo 回应（本地）")
            expect(page.get_by_text("green chair. A seat that is green.",exact=True)).to_be_visible()
            page.wait_for_function("workbookSpeech.at(-1)==='green chair. A seat that is green.'")
            expect(vocab.locator(".guided-reading-teacher .teacher-speak")).to_be_visible()
            expect(guide.locator(".guided-reading-teacher")).to_have_count(0)
            vocab.screenshot(path=os.path.join(os.environ["TEMP"],"sfb-vocabulary-speaking-390.png"))
            page.set_viewport_size({"width":320,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            expect(vocab.get_by_role("button",name="回到原书带读")).to_be_visible()
            vocab.screenshot(path=os.path.join(os.environ["TEMP"],"sfb-vocabulary-speaking-320.png"))
            page.set_viewport_size({"width":390,"height":844})
            page.evaluate("window.holdGuideSpeech=false;window.oldVocabularyUtterance=window.heldGuidedUtterance")
            coach_click("回到原书带读")
            page.wait_for_function("workbookSpeech.at(-1)==='A green chair.'")
            page.evaluate("window.oldVocabularyUtterance.onend?.()")
            expect(guide.get_by_text("A green chair.",exact=True)).to_be_visible()
            assert ctx.request.get(room_url).json()==original
            # Narrow screen retains the selected vocabulary button without horizontal scroll.
            page.set_viewport_size({"width":320,"height":844})
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            expect(vocab.get_by_role("button",name="green chair",exact=True)).to_be_visible()
            vocab.screenshot(path=os.path.join(os.environ["TEMP"],"sfb-vocabulary-320.png"))
            page.set_viewport_size({"width":390,"height":844})
            page.get_by_text("用语音或文字请老师帮忙",exact=True).click()
            coach_click("慢一点")
            expect(page.get_by_text("Take it slowly. A green chair.",exact=True)).to_be_visible()
            page.wait_for_function("workbookSpeech.at(-1)==='Take it slowly. A green chair.'")
            coach_click("等一下")
            expect(page.get_by_text("Momo 正在等你，不会自动开始下一题。",exact=True)).to_be_visible()
            expect(guide.locator(".guided-reading-teacher .teacher-listen")).to_be_visible()
            coach_click("我准备好了")
            page.wait_for_function("workbookSpeech.at(-1)===\"Let's read this part together. A green chair.\"")
            page.get_by_text("用语音或文字请老师帮忙",exact=True).click()
            request_input=page.get_by_label("课堂请求")
            request_input.fill("Next sentence")
            coach_click("让 Momo 回应（本地）")
            expect(page.get_by_text("已经是本页最后一句；读完后请选择课堂的继续按钮。",exact=True)).to_be_visible()
            request_input.fill("Next page")
            coach_click("让 Momo 回应（本地）")
            expect(guide.get_by_text("A green chair.",exact=True)).to_be_visible()
            request_input.fill("Previous sentence please")
            coach_click("让 Momo 回应（本地）")
            expect(guide.get_by_text("A blue door.",exact=True)).to_be_visible()
            if source_voice:
                coach_click("开始本机录音")
                expect(page.get_by_role("button",name="停止录音",exact=True)).to_be_visible()
                expect(guide.get_by_role("button",name="下一句")).to_be_disabled()
                expect(page.get_by_role("button",name="读完这一页，继续")).to_be_disabled()
                expect(request_input).to_have_value(re.compile(r".+"),timeout=35000)
                expect(guide.get_by_text("A blue door.",exact=True)).to_be_visible()
                assert page.evaluate("openMicStreams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
            request_input.fill("Next sentence")
            coach_click("让 Momo 回应（本地）")
            expect(guide.get_by_text("A green chair.",exact=True)).to_be_visible()
            page.wait_for_function("workbookSpeech.at(-1)==='A green chair.'")
            assert ctx.request.get(room_url).json()==original
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            coach_click("整页带读")
            expect(guide).to_have_count(0)
            page.wait_for_function("workbookSpeech.at(-1)==='A blue door. A green chair.'")
            coach_click("开始分句带读")
            expect(guide.get_by_text("A blue door.",exact=True)).to_be_visible()
            coach_click("下一句")
            page.reload()
            expect(page.get_by_role("img",name="原书第 2 页",exact=True)).to_be_visible()
            expect(page.get_by_role("region",name="本页分句带读")).to_have_count(0)
            expect(page.get_by_role("button",name="Momo 分句带读")).to_be_visible()
            assert ctx.request.get(room_url).json()==original
            page.get_by_role("button",name="读完这一页，继续").click()
            expect(page.get_by_text("理解检查第 2 / 3 题",exact=False)).to_be_visible()
            page.get_by_role("button",name="选择Red",exact=True).click()
            expect(page.get_by_text("理解检查第 3 / 3 题",exact=False)).to_be_visible()
            assert ctx.request.get(room_url+"/reader-review/w-understanding-2").body()==pupil_page
            assert ctx.request.get(room_url+"/reader-review/w-understanding-3").status==404
            page.reload()
            expect(page.get_by_text("理解检查第 3 / 3 题",exact=False)).to_be_visible()
            page.get_by_role("button",name="暂不回答（未验证）",exact=True).click()
            expect(page.get_by_role("img",name="原练习册第 2 页",exact=True)).to_be_visible()
            expect(page.get_by_role("button",name="Momo 分句带读")).to_have_count(0)
            original=ctx.request.get(room_url).json()
            coach_click("请 Momo 帮忙")
            coach_click("帮帮我")
            expect(page.get_by_text("Read the instructions. Try one part of the exercise at a time.",exact=True)).to_be_visible()
            page.get_by_text("用语音或文字请老师帮忙",exact=True).click()
            if source_voice:
                coach_click("开始本机录音")
                expect(page.get_by_role("button",name="停止录音",exact=True)).to_be_visible()
                expect(page.get_by_role("button",name="我尝试了（未评分）")).to_be_disabled()
                coach_click("收起 Momo 互动")
                expect(page.get_by_role("button",name="我尝试了（未评分）")).to_be_enabled()
                assert page.evaluate("openMicStreams.every(s=>s.getTracks().every(t=>t.readyState==='ended'))")
                coach_click("请 Momo 帮忙")
                page.get_by_text("用语音或文字请老师帮忙",exact=True).click()
                coach_click("开始本机录音")
                expect(page.get_by_label("课堂请求")).to_have_value(re.compile(r".+"),timeout=35000)
            page.get_by_label("课堂请求").fill("Please skip.")
            coach_click("让 Momo 回应（本地）")
            expect(page.get_by_text("That's okay. Use the classroom controls when you want to move on.",exact=True)).to_be_visible()
            assert ctx.request.get(room_url).json()==original
            page.get_by_role("button",name="我尝试了（未评分）").click()
            expect(page.get_by_text("本次 3 道理解题：答对 1，需复习 1，未验证 1。",exact=True)).to_be_visible()
            final=ctx.request.get(room_url).json()
            assert final["phase"]=="done"
            assert [e["result"] for e in final["evidence"]]==["reading_viewed","comprehension_correct","reading_viewed",
                "comprehension_other","comprehension_unverified","workbook_attempted"]
            rows=ctx.request.get(origin+"/api/family/learners/"+learner+"/classrooms").json()["rooms"]
            assert rows[0]["unit_progress"]["understanding"]=={"total":3,"correct":1,"incorrect":1,"unverified":1}
            assert rows[0]["unit_progress"]["workbook"]["attempted"]==1
            page.goto(origin+"/?mode=family")
            page.get_by_role("button",name="学习记录",exact=True).click()
            card=page.get_by_role("region",name="原书单元学习证据")
            expect(card).to_have_count(1)
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            # A plain family reader, without a companion workbook, has its
            # own multi-question form and a distinct final supplemental exercise.
            page.goto(origin+"/?mode=family")
            page.get_by_label("课程来源").select_option("reader")
            section=page.get_by_role("region",name="私有原书完整单元")
            section.get_by_label("选择已上传原书").select_option(pupil["id"])
            expect(section.get_by_label("完整单元名称")).to_have_value("Synthetic multi pupil")
            section.get_by_role("textbox",name="本单元学习目标",exact=True).fill("Read and understand the whole unit.")
            def fill_plain(group,n,prompt,correct,alternate,evidence):
                for label,value in [("依据原书页",str(n)),("英语问题",prompt),("正确选项",correct),("其他选项",alternate),
                                     ("原书证据（复制该页的短语，最多 160 字符）",evidence)]:
                    group.get_by_label(label,exact=True).fill(value)
            plain_first=section.get_by_role("group",name="共读中的理解检查（家长审核的补充题）",exact=True)
            fill_plain(plain_first,1,"What place is this?","School","Garden","Our new school")
            # Only the plain-reader form's add button; paired form is collapsed.
            section.get_by_role("button",name="添加理解检查",exact=True).click()
            plain_second=section.get_by_role("group",name="共读中的理解检查 2（家长审核的补充题）",exact=True)
            fill_plain(plain_second,2,"What color is the chair?","Green","Yellow","green chair")
            fill_plain(section.get_by_role("group",name="整单元读完后的练习（家长审核的补充题）",exact=True),
                       2,"What color is the door?","Blue","Red","blue door")
            review=section.get_by_label("我已核对完整单元、页码及题目答案。")
            review.check()
            # Explicit two-check request; first fixture returns wrong page order.
            section.get_by_label("AI 理解题数量").select_option("2")
            suggest=section.get_by_role("button",name="生成并替换全部理解题",exact=True)
            consent=section.get_by_label("我有权发送这次所选原页的教育文字给",exact=False)
            expect(suggest).to_be_disabled()
            consent.check()
            suggest.click()
            expect(section.get_by_text("AI 的题目未通过原页证据验证。",exact=False)).to_be_visible()
            expect(plain_second.get_by_label("英语问题")).to_have_value("What color is the chair?")
            expect(suggest).to_be_disabled()
            expect(review).not_to_be_checked()
            # Verify successful response replaces the hand-entered set and does not queue.
            plain_second.get_by_label("英语问题").fill("Manual draft question?")
            consent.check()
            suggest.click()
            expect(section.get_by_text("已填入 2 道理解题及独立补充练习",exact=False)).to_be_visible()
            expect(plain_second.get_by_label("英语问题")).to_have_value("What color is the chair?")
            assert suggestion_calls==[1350,1300,1300]
            expect(review).not_to_be_checked()
            plain_second.get_by_label("英语问题").fill("Which color is the chair?")
            assert not any(j["result"]["draft"]["title"]=="Synthetic multi pupil" for j in ctx.request.get(origin+"/api/family/authoring-jobs").json()["jobs"] if j["status"]=="succeeded")
            # Incomplete normal-reader drafts are independent of the
            # paired manifest. Recover a committed save with the response lost.
            plain_draft_url=base+"/readers/"+pupil["id"]+"/drafts/1/2"
            partial_url=base+"/readers/"+pupil["id"]+"/drafts/2/2"
            plain_second.get_by_label("其他选项").fill("")
            save_plain=section.get_by_role("button",name="保存原书草稿",exact=True)
            save_requests=[]
            def lose_draft_receipt(route):
                if route.request.method!="PUT":
                    route.continue_();return
                save_requests.append(route.request.post_data_json)
                result=route.fetch()
                assert result.status==200
                if len(save_requests)==1:route.abort()
                else:route.fulfill(response=result)
            page.route(plain_draft_url,lose_draft_receipt)
            save_plain.click()
            expect(section.get_by_text("暂未确认保存",exact=False)).to_be_visible()
            assert ctx.request.get(plain_draft_url).json()["revision"]==1
            save_plain.click()
            expect(section.get_by_text("原书草稿 V1",exact=True)).to_be_visible()
            expect(save_plain).to_be_disabled()
            assert len(save_requests)==2 and save_requests[0]==save_requests[1]
            page.unroute(plain_draft_url)
            peer_plain=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            peer_plain.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
            peer_plain.add_init_script("window.confirm=()=>true")
            peer_page=peer_plain.new_page();peer_page.goto(origin+"/?mode=family")
            peer_page.get_by_label("家长凭证").fill(key)
            peer_page.get_by_role("button",name="家长登录",exact=True).click()
            peer_page.get_by_label("课程来源").select_option("reader")
            peer_section=peer_page.get_by_role("region",name="私有原书完整单元")
            peer_section.get_by_label("选择已上传原书").select_option(pupil["id"])
            expect(peer_section.get_by_text("原书草稿 V1",exact=True)).to_be_visible()
            peer_second=peer_section.get_by_role("group",name="共读中的理解检查 2（家长审核的补充题）",exact=True)
            expect(peer_second.get_by_label("其他选项")).to_have_value("")
            expect(peer_second.get_by_label("英语问题")).to_have_value("Which color is the chair?")
            expect(peer_section.get_by_label("我已核对完整单元、页码及题目答案。")).not_to_be_checked()
            expect(peer_section.get_by_label("我有权发送这次所选原页的教育文字给",exact=False)).not_to_be_checked()
            peer_section.get_by_role("textbox",name="本单元学习目标",exact=True).fill("Read the full unit, restored on second device.")
            peer_second.get_by_label("其他选项").fill("Yellow")
            peer_section.get_by_role("button",name="保存原书草稿",exact=True).click()
            expect(peer_section.get_by_text("原书草稿 V2",exact=True)).to_be_visible()
            section.get_by_role("textbox",name="本单元学习目标",exact=True).fill("Unsaved on first device.")
            save_plain.click()
            expect(section.get_by_text("保存冲突：另一设备已有新草稿",exact=False)).to_be_visible()
            expect(section.get_by_role("textbox",name="本单元学习目标",exact=True)).to_have_value("Unsaved on first device.")
            expect(save_plain).to_be_disabled()
            section.get_by_role("button",name="读取当前范围草稿",exact=True).click()
            expect(section.get_by_text("原书草稿 V2",exact=True)).to_be_visible()
            expect(section.get_by_role("textbox",name="本单元学习目标",exact=True)).to_have_value("Read the full unit, restored on second device.")
            expect(plain_second.get_by_label("其他选项")).to_have_value("Yellow")
            expect(review).not_to_be_checked()
            # A different range has its own draft and cannot overwrite V2.
            peer_section.get_by_label("完整单元首页（PDF 实际页码）").fill("2")
            peer_section.get_by_role("button",name="移除理解题 1",exact=True).click()
            peer_section.get_by_label("完整单元名称").fill("Second page only")
            peer_section.get_by_role("button",name="保存原书草稿",exact=True).click()
            expect(peer_section.get_by_text("原书草稿 V1",exact=True)).to_be_visible()
            assert ctx.request.get(partial_url).json()["draft"]["title"]=="Second page only"
            assert ctx.request.get(plain_draft_url).json()["revision"]==2
            peer_plain.close()
            page.reload();page.get_by_label("课程来源").select_option("reader")
            page.get_by_label("选择已上传原书").select_option(pupil["id"])
            expect(section.get_by_label("完整单元名称")).to_have_value("Second page only")
            section.get_by_label("打开其他原书草稿").select_option("1:2")
            expect(section.get_by_label("完整单元名称")).to_have_value("Synthetic multi pupil")
            expect(section.get_by_text("原书草稿 V2",exact=True)).to_be_visible()
            expect(review).not_to_be_checked()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            if os.getenv("SFB_READER_DRAFT_SCREENSHOT"):
                section.get_by_role("region",name="普通原书备课草稿").screenshot(path=os.environ["SFB_READER_DRAFT_SCREENSHOT"])
            assert len(ctx.request.get(jobs_path).json()["jobs"])==1
            review.check()
            # Lose the first POST before it reaches the API, then lose a
            # successful response and list refresh. Reload restores exact
            # stored draft range/revision, never approval or private text from storage.
            plain_path=origin+"/api/family/reader-authoring-jobs"
            plain_submitted=[]
            block_plain_list=[False]
            block_plain_status=[False]
            def drop_plain_prepare(route):
                plain_submitted.append(route.request.post_data_json)
                if len(plain_submitted)==1:
                    route.abort()
                else:
                    result=route.fetch()
                    assert result.status==202
                    block_plain_list[0]=True
                    block_plain_status[0]=True
                    route.abort()
            def drop_plain_list(route):
                if block_plain_list[0]:route.abort()
                else:route.continue_()
            page.route(plain_path,drop_plain_prepare)
            page.route(jobs_path,drop_plain_list)
            def drop_plain_status(route):
                if block_plain_status[0]:route.abort()
                else:route.continue_()
            plain_status=re.compile(re.escape(jobs_path)+r"/[^/?]+$")
            page.route(plain_status,drop_plain_status)
            section.get_by_role("button",name="准备完整原书课堂",exact=True).click()
            expect(section.get_by_text("本次原书准备尚未确认",exact=False)).to_be_visible()
            plain_locators=page.evaluate("()=>Object.entries(sessionStorage).filter(([k])=>k.startsWith('sfb-reader-prepare:')).map(([k,v])=>JSON.parse(v))")
            assert plain_locators==[{"id":plain_submitted[0]["request_id"],"savedRevision":2,"draftRange":{"first":1,"last":2}}]
            assert len(plain_submitted)==1
            assert not any(j["id"]==plain_submitted[0]["request_id"] for j in ctx.request.get(jobs_path).json()["jobs"])
            expect(review).not_to_be_checked()
            # Pending operation points to full range V2 even though range 2:2
            # was updated most recently. It must recover that exact draft.
            page.reload();page.get_by_label("课程来源").select_option("reader")
            page.get_by_label("选择已上传原书").select_option(pupil["id"])
            expect(section.get_by_text("原书草稿 V2",exact=True)).to_be_visible()
            expect(section.get_by_text("本次原书准备尚未确认",exact=False)).to_be_visible()
            expect(review).not_to_be_checked()
            expect(section.get_by_label("完整单元首页（PDF 实际页码）")).to_have_value("1")
            expect(section.get_by_role("textbox",name="本单元学习目标",exact=True)).to_have_value("Read the full unit, restored on second device.")
            retry=section.get_by_role("button",name="重试本次原书准备",exact=True)
            expect(retry).to_be_disabled()
            # No second confirmation dialog for identical persisted draft.
            page.evaluate("window.confirm=()=>false")
            review.check();retry.click()
            expect(section.get_by_text("暂时无法查询",exact=False)).to_be_visible()
            # An unavailable exact lookup never allows a new POST, even
            # after the guardian explicitly rechecks and attempts retry.
            review.check();retry.click()
            expect(section.get_by_text("暂时无法查询",exact=False)).to_be_visible()
            expect(review).not_to_be_checked()
            assert len(plain_submitted)==2 and plain_submitted[0]==plain_submitted[1]
            block_plain_status[0]=False
            section.get_by_role("button",name="查询上次原书准备任务",exact=True).click()
            expect(section.get_by_text("原书准备任务已确认，列表暂未刷新",exact=False)).to_be_visible()
            assert len([j for j in ctx.request.get(jobs_path).json()["jobs"] if j["id"]==plain_submitted[0]["request_id"]])==1
            block_plain_list[0]=False
            page.unroute(plain_path);page.unroute(jobs_path);page.unroute(plain_status)
            page.reload()
            page.get_by_label("课程来源").select_option("reader")
            page.get_by_label("选择已上传原书").select_option(pupil["id"])
            section=page.get_by_role("region",name="私有原书完整单元")
            expect(section.get_by_text("已确认原书准备任务",exact=False)).to_be_visible()
            expect(section.get_by_label("我已核对完整单元、页码及题目答案。")).not_to_be_checked()
            page.wait_for_function("()=>!Object.keys(sessionStorage).some(k=>k.startsWith('sfb-reader-prepare:'))")
            expect(page.get_by_role("button",name="确认课程",exact=True)).to_be_visible(timeout=20000)
            pending=next(j for j in ctx.request.get(origin+"/api/family/authoring-jobs").json()["jobs"] if j["status"]=="succeeded" and j["result"]["draft"]["title"]=="Synthetic multi pupil")
            assert [s["id"] for s in pending["result"]["draft"]["workflow"]]==[
                "w-read-1","w-understanding-1","w-read-2","w-understanding-2","w-homework"]
            print("PASS 390px plain and paired draft/reload/conflict and review reset, original-unit authoring, guided passage/voice requests, talking/waiting avatar states, no extra evidence, exact checks, reload, workbook, family record; actual offline ASR="+str(source_voice)+"; narration order="+order)
            browser.close()
finally:
    if server:
        server.should_exit=True
        thread.join(10)
    with psycopg.connect(dsn) as db:
        db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
