"""Actual family-authored PDF, visual companions, original workbook at 390px."""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from hashlib import sha256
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
for key in ("STUDY_DRAFT_MODEL_KEY","STUDY_WEB_SEARCH_KEY","STUDY_QWEN_SEARCH_KEY","STUDY_VOLCENGINE_SPEECH_API_KEY",
            "STUDY_TTS_STORAGE","STUDY_OPEN_LIBRARY_SEARCH"):
    os.environ.pop(key,None)
os.environ["STUDY_WEB_ROOT"]=str(root/"frontend/dist")
os.environ["STUDY_EDITOR_KEY"]="synthetic-workbook-audio-editor"
from main import create_app
from store import PostgreSQL
from test_family_image_lesson import original_fixture
from test_family_scenes import scene_fixture
from test_private_reading import pdf_bytes

dsn=os.environ["STUDY_TEST_DATABASE_URL"]
schema="unit_media_browser_"+uuid4().hex
origin="http://127.0.0.1:18091"
with psycopg.connect(dsn) as conn:
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["STUDY_READING_STORAGE"]=tmp
        os.environ["STUDY_FAMILY_MEDIA_STORAGE"]=str(Path(tmp)/"owned-media")
        db=PostgreSQL(dsn,schema);db.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(db),host="127.0.0.1",port=18091,log_level="warning",access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health",timeout=1).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("API failed to start.")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True,args=["--no-sandbox"])
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
            ctx.add_init_script("""(()=>{window.workbookSpeech=[];window.SpeechSynthesisUtterance=class{constructor(text){this.text=text;}};
                Object.defineProperty(window,'speechSynthesis',{value:{getVoices:()=>[{localService:true,lang:'en-US'}],cancel(){},speak(line){
                workbookSpeech.push(line.text);
                if(window.failSceneSpeech&&line.text.includes('screen.')){window.failSceneSpeech=false;line.onerror?.({error:'not-allowed'});return;}
                line.onstart?.();if(line.text.includes('screen.'))window.finishSceneSpeech=()=>line.onend?.();
                else setTimeout(()=>line.onend?.(),10);}}});})()""")
            page=ctx.new_page();page.set_default_timeout(15000)
            base=origin+"/api/family/library"
            def click(name):page.get_by_role("button",name=name,exact=True).click()
            key=ctx.request.post(origin+"/api/studio/families",headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]}).json()["key"]
            page.goto(origin+"/?mode=family")
            page.get_by_label("家长凭证").fill(key);click("家长登录")
            expect(page.get_by_role("region",name="家庭教材架")).to_be_visible()
            def upload_reader(title,lines):
                response=ctx.request.post(base+"/readers",multipart={"title":title,"rights":"true",
                    "file":{"name":"synthetic.pdf","mimeType":"application/pdf","buffer":pdf_bytes(lines)}})
                assert response.status==201,response.text()
                return response.json()
            pupil=upload_reader("Synthetic original pupil",["Unit 1 Our new school.","A blue door."])
            workbook=upload_reader("Synthetic original workbook",["Unit 1 Our new school","2 Draw a door."])
            image=original_fixture(Path(tmp)/"original.png")
            video=scene_fixture(Path(tmp))
            def upload_media(file,mime):
                r=ctx.request.post(base+"/media",multipart={"file":{"name":file.name,"mimeType":mime,"buffer":file.read_bytes()}})
                assert r.status==201,r.text()
                return r.json()["id"]
            image_id=upload_media(image,"image/png");video_id=upload_media(video,"video/webm")
            def role(reader,isbn):
                return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                    "first_page":1,"last_page":2,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
            r=ctx.request.post(base+"/unit-sources",data={"unit_number":1,"unit_title":"Our new school",
                  "pupil_book":role(pupil,"9781009810029"),"activity_book":role(workbook,"9781009810081")})
            assert r.status==201,r.text()
            pair=r.json()
            def open_form():
                page.reload();page.get_by_label("课程来源").select_option("reader")
                page.get_by_text("配对学生用书与配套练习册（可选）",exact=True).click()
                click("核验固定版本")
                form=page.get_by_role("form",name="原书与原练习册课堂")
                expect(form.get_by_role("button",name="保存备课草稿")).to_be_visible()
                return form
            form=open_form()
            def go(part):
                form.get_by_role("navigation",name="备课步骤").get_by_role("button",name=part,exact=False).click()
            expect(form.get_by_label("本次原页学习目标")).to_be_visible()
            assert form.locator("input:visible,select:visible,textarea:visible").count()==1
            assert form.evaluate("(el)=>el.getBoundingClientRect().height")<1200
            form.evaluate("(el)=>el.scrollIntoView({block:'start'})")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-paired-prep-after.png"))
            print("STAGED visible fields",form.locator("input:visible,select:visible,textarea:visible").count(),
                  "height",form.evaluate("(el)=>Math.round(el.getBoundingClientRect().height)"))
            go("核对并准备")
            expect(form.get_by_role("button",name="准备原书与练习册课堂")).to_be_disabled()
            expect(form.get_by_text("还需完成以下内容")).to_be_visible()
            assert not ctx.request.get(origin+"/api/family/authoring-jobs").json()["jobs"]
            form.get_by_role("button",name="返回学习目标").click()
            form.get_by_label("本次原页学习目标").fill("Learn a classroom object.")
            form.get_by_role("button",name="下一步：原书共读").click()
            for label,value in [("理解题 PDF 页码","2"),("理解题英语问题","What color is the door?"),
                ("理解题正确选项","Blue"),("理解题其他选项","Red"),("理解题原页证据","blue door")]:
                form.get_by_label(label,exact=True).fill(value)
            form.get_by_text("加入家庭补充图片 / 视频",exact=False).click()
            for n,asset,label in [(1,image_id,"Look at these shapes."),(2,video_id,"Watch the colors.")]:
                form.get_by_label("插入位置").select_option(str(n))
                form.get_by_label("家庭补充素材").select_option(asset)
                form.get_by_label("Momo 的英语提示").fill(label)
                form.get_by_role("button",name="加入课堂",exact=True).click()
                expect(form.get_by_text(f"PDF 第 {n} 页之后 · {label}",exact=True)).to_be_visible()
            expect(form.get_by_role("img",name="已选补充图片")).to_be_visible()
            expect(form.get_by_label("已选补充视频")).to_be_visible()
            form.get_by_text("Momo 关键画面陪学",exact=False).click()
            for at,desc in [(".2","Look at the red screen."),("1.2","Look at the green screen."),("2.2","Look at the blue screen.")]:
                if at==".2":
                    video_player=form.get_by_label("已选补充视频")
                    video_player.evaluate("(el)=>el.currentTime=.2")
                    page.wait_for_function("document.querySelector('video[aria-label=\"已选补充视频\"]')?.currentTime>=.19")
                    form.get_by_role("button",name="使用视频当前位置").click()
                    expect(form.get_by_label("关键画面位置（秒）")).to_have_value("0.200")
                else:
                    form.get_by_label("关键画面位置（秒）").fill(at)
                form.get_by_role("button",name="提取关键画面").click()
                expect(form.get_by_role("img",name="核对原视频关键画面")).to_be_visible()
                field=form.get_by_label("家长核对的画面英文描述")
                expect(field).to_be_enabled()
                field.fill(desc)
                form.get_by_role("button",name="确认加入审核画面").click()
                expect(form.get_by_text(desc,exact=True)).to_be_visible()
            expect(form.get_by_text("Momo 关键画面陪学（可选 · 3/3）")).to_be_visible()
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-scenes-parent.png"))
            form.get_by_role("button",name="下一步：原练习册").click()
            group=form.get_by_role("group",name="原练习册第 1 题",exact=True)
            group.get_by_label("练习册 PDF 页码").fill("2")
            group.get_by_label("原题编号与短语（从该页复制）").fill("2 Draw a door.")
            group.get_by_label("Momo 的一条英语提示（家长核对）").fill("Take your time.")
            group.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            form.get_by_role("button",name="下一步：核对并准备").click()
            expect(form.get_by_text("家庭补充素材 · 2 项",exact=True)).to_be_visible()
            expect(form.get_by_text("原书共读 · 2 页",exact=True)).to_be_visible()
            form.get_by_text("查看原页顺序与所有题目",exact=True).click()
            timeline=form.locator(".sfb-prep-overview details")
            content=timeline.inner_text()
            assert content.index("PDF 1 · 原书共读")<content.index("Look at these shapes.")<content.index("PDF 2 · 原书共读")<content.index("What color is the door?")<content.index("Watch the colors.")<content.index("2 Draw a door.")
            form.get_by_text("查看原页顺序与所有题目",exact=True).click()
            expect(form.get_by_role("button",name="准备原书与练习册课堂")).to_be_disabled()
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-paired-prep-review.png"))
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            form.get_by_role("button",name="保存备课草稿").click()
            expect(form.get_by_text("备课草稿已保存",exact=False)).to_be_visible()
            draft=ctx.request.get(base+"/unit-sources/"+pair["id"]+"/draft").json()["draft"]
            assert [x["media_id"] for x in draft["unit_media"]]==[image_id,video_id]
            assert "scenes" not in draft["unit_media"][0]
            scenes=draft["unit_media"][1]["scenes"]
            assert [x["at_ms"] for x in scenes]==[200,1200,2200] and len({x["frame_sha"] for x in scenes})==3
            form=open_form()
            expect(form.get_by_label("本次原页学习目标")).to_have_value("Learn a classroom object.")
            go("核对并准备")
            expect(form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。")).not_to_be_checked()
            expect(form.get_by_role("button",name="准备原书与练习册课堂")).to_be_disabled()
            go("原书共读")
            form.get_by_text("加入家庭补充图片 / 视频",exact=False).click()
            expect(form.get_by_text("PDF 第 1 页之后 · Look at these shapes.",exact=True)).to_be_visible()
            expect(form.get_by_text("PDF 第 2 页之后 · Watch the colors.",exact=True)).to_be_visible()
            form.get_by_text("Momo 关键画面陪学",exact=False).click()
            expect(form.get_by_text("Look at the blue screen.",exact=True)).to_be_visible()
            form.get_by_role("button",name="核对画面 2").click()
            expect(form.get_by_role("img",name="核对原视频关键画面")).to_be_visible()
            go("原练习册")
            expect(form.get_by_label("我核对了练习册实际题号、原文与提示。")).not_to_be_checked()
            form.get_by_label("我核对了练习册实际题号、原文与提示。").check()
            go("核对并准备")
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            expect(form.get_by_role("button",name="准备原书与练习册课堂")).to_be_enabled()
            # Editing an earlier step must invalidate only final review, never lose selected sources.
            go("学习目标")
            form.get_by_label("本次原页学习目标").fill("Learn a classroom object. Read together.")
            go("核对并准备")
            expect(form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。")).not_to_be_checked()
            expect(form.get_by_role("button",name="准备原书与练习册课堂")).to_be_disabled()
            form.get_by_label("我核对了原书理解题、选定原页和原练习册活动。").check()
            form.get_by_role("button",name="准备原书与练习册课堂").click()
            expect(page.get_by_role("button",name="确认课程",exact=True)).to_be_visible(timeout=25000)
            page.get_by_text("预览课堂内容",exact=True).click()
            expect(page.get_by_role("region",name="家庭补充素材来源")).to_contain_text("固定版本")
            click("确认课程")
            expect(page.get_by_role("button",name="创建孩子的学习档案")).to_be_visible()
            learner=ctx.request.post(origin+"/api/family/learners",data={"label":"Synthetic media learner","consent":True}).json()["id"]
            page.reload()
            click("开始上课")
            page.wait_for_function("sessionStorage.getItem('study-for-baby-s04') !== null")
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            url=origin+"/api/classrooms/"+sid
            read=page.get_by_role("button",name="读完这一页，继续")
            expect(read).to_be_enabled();read.click()
            expect(page.get_by_role("heading",name="和 Momo 看补充素材")).to_be_visible()
            expect(page.get_by_role("img",name="家庭原素材")).to_be_visible()
            next_media=page.get_by_role("button",name="看完了，继续原书课堂")
            expect(next_media).to_be_enabled()
            expect(page.get_by_text("Look at these shapes.",exact=True)).to_be_visible()
            page.wait_for_function("window.workbookSpeech.includes('Look at these shapes.')")
            assert ctx.request.get(url+"/source-media?step_id=w-unit-media-1").body()==image.read_bytes()
            assert ctx.request.get(url+"/source-media?step_id=w-unit-media-2").status==404
            page.reload();expect(next_media).to_be_enabled()
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-media-child.png"))
            next_media.click()
            expect(read).to_be_enabled();read.click();click("选择Blue")
            expect(page.get_by_role("heading",name="和 Momo 看补充素材")).to_be_visible()
            expect(next_media).to_be_disabled()
            player=page.get_by_label("家庭原素材")
            expect(player).to_be_visible()
            page.wait_for_function("document.querySelector('video')?.readyState>=2")
            expect(page.get_by_text("Watch the colors.",exact=True)).to_be_visible()
            expect(page.get_by_text("Look at the red screen.",exact=True)).to_be_visible()
            page.wait_for_function("window.workbookSpeech.includes('Look at the red screen.')")
            scene_card=page.get_by_role("region",name="Momo 审核画面带学").locator("article")
            scene_card.evaluate("(el)=>el.scrollIntoView({block:'start'})")
            expect(scene_card.locator(".teacher-speak")).to_be_visible()
            assert page.locator(".teacher-owl").count()==1
            # Actual viewport geometry: preserved frame, inline coach and next
            # action share one focused scene with no covering of source pixels.
            assert scene_card.evaluate("""el=>{
              const frame=el.querySelector('.reviewed-scene img').getBoundingClientRect(),
                owl=el.querySelector('.teacher-owl').getBoundingClientRect(),
                next=Array.from(el.querySelectorAll('button')).find(b=>b.textContent==='下一张画面').getBoundingClientRect();
              return [frame,owl,next].every(r=>r.width>0&&r.height>0&&r.top>=-1&&r.bottom<=innerHeight+1&&r.left>=0&&r.right<=innerWidth+1)
                &&frame.bottom<=owl.top&&owl.bottom<=next.top;
            }""")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-scenes-speaking.png"))
            page.evaluate("window.finishSceneSpeech()")
            expect(scene_card.locator(".teacher-listen")).to_be_visible()
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-scenes-waiting.png"))
            page.set_viewport_size({"width":320,"height":844})
            assert scene_card.evaluate("""el=>{
              return el.scrollWidth<=el.clientWidth+1 &&
                Array.from(el.querySelectorAll('button')).every(b=>{
                  const r=b.getBoundingClientRect();return r.width>0&&r.left>=0&&r.right<=innerWidth+1;
                });
            }""")
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-scenes-320.png"))
            page.set_viewport_size({"width":390,"height":844})
            page.emulate_media(reduced_motion="reduce")
            assert scene_card.locator(".owl-hover").evaluate("(el)=>getComputedStyle(el).animationName")=="none"
            page.emulate_media(reduced_motion="no-preference")
            page.evaluate("window.failSceneSpeech=true")
            scene_card.get_by_role("button",name="听 Momo 描述画面").click()
            expect(scene_card.get_by_text("声音未准备好，仍可看文字")).to_be_visible()
            scene_card.get_by_role("button",name="听 Momo 描述画面").click()
            expect(scene_card.locator(".teacher-speak")).to_be_visible()
            scene_url=url+"/source-unit-scene/w-unit-media-2/"
            for i,scene in enumerate(scenes):
                response=ctx.request.get(scene_url+str(i))
                assert response.status==200 and sha256(response.body()).hexdigest()==scene["frame_sha"]
            assert ctx.request.get(url+"/source-unit-scene/w-unit-media-1/0").status==404
            assert ctx.request.get(url+"/source-media?step_id=w-unit-media-2").body()==video.read_bytes()
            assert ctx.request.get(url+"/source-media?step_id=w-unit-media-1").status==404
            player.evaluate("(el)=>el.play()")
            expect(scene_card.locator(".teacher-listen")).to_be_visible()
            page.evaluate("window.finishSceneSpeech()")  # A cancelled old callback cannot revive speaking.
            expect(scene_card.locator(".teacher-listen")).to_be_visible()
            page.wait_for_function("document.querySelector('video')?.ended")
            expect(next_media).to_be_disabled()
            for desc in ["Look at the green screen.","Look at the blue screen."]:
                page.get_by_role("button",name="下一张画面").click()
                expect(page.get_by_text(desc,exact=True)).to_be_visible()
                page.wait_for_function("(desc)=>window.workbookSpeech.includes(desc)",arg=desc)
                expect(scene_card.locator(".teacher-speak")).to_be_visible()
                page.evaluate("window.finishSceneSpeech()")
                expect(scene_card.locator(".teacher-listen")).to_be_visible()
            page.screenshot(path=str(Path(os.environ["TEMP"])/"sfb-unit-scenes-child.png"))
            expect(next_media).to_be_enabled(timeout=15000)
            next_media.click()
            expect(page.get_by_role("img",name="原练习册第 2 页")).to_be_visible()
            assert ctx.request.get(scene_url+"0").status==404
            click("我尝试了（未评分）")
            expect(page.get_by_text("已尝试 1 / 1 道原题",exact=False)).to_be_visible()
            room=ctx.request.get(url).json()
            assert room["phase"]=="done"
            assert [e["result"] for e in room["evidence"]]==["reading_viewed","media_viewed","reading_viewed","comprehension_correct","media_viewed","workbook_attempted"]
            history=ctx.request.get(origin+"/api/family/learners/"+learner+"/classrooms").json()["rooms"][0]
            assert history["unit_progress"]["media"]=={"total":2,"viewed":2,"unverified":0}
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            browser.close()
            print("PASS 390px four-step paired authoring, incomplete review gate, saved draft reload, edit invalidates review, reviewed local video frames, actual video playback, independent original evidence.")
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as conn:
        conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
