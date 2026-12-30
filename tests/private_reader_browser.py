"""390px integrated private whole-unit browser acceptance, using synthetic original pages only."""
import os
import re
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

if os.getenv('SFB_DISPOSABLE_FAMILY_AUTHORING') != '1':
    raise SystemExit('Explicit disposable test database required.')
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root/'backend'))
for name in ('STUDY_DRAFT_MODEL_KEY','STUDY_WEB_SEARCH_KEY','STUDY_QWEN_SEARCH_KEY','STUDY_VOLCENGINE_SPEECH_API_KEY',
             'STUDY_MEDIA_SPEECH_URL','STUDY_MEDIA_VISION_URL','STUDY_DIALOGUE_URL','STUDY_TTS_STORAGE','STUDY_OPEN_LIBRARY_SEARCH'):
    os.environ.pop(name, None)
os.environ['STUDY_WEB_ROOT'] = str(root/'frontend'/'dist')
os.environ['STUDY_EDITOR_KEY'] = 'synthetic-editor-key-for-test-only'
from test_private_reading import pdf_bytes
from test_reader_ocr import scan_pdf_bytes
from hashlib import sha256
scan_mode=os.getenv('SFB_SCAN_READER_BROWSER')=='1'
if scan_mode:
    for name,var in (('EXECUTABLE','SFB_TEST_OCR_EXECUTABLE'),('MODEL','SFB_TEST_OCR_MODEL')):
        path=Path(os.environ[var]);os.environ['STUDY_LOCAL_OCR_'+name]=str(path)
        os.environ['STUDY_LOCAL_OCR_'+name+'_SHA256']=sha256(path.read_bytes()).hexdigest()
    os.environ['STUDY_LOCAL_READER_OCR']='1'
    os.environ.pop('STUDY_PILOT_MODE',None);os.environ.pop('STUDY_PUBLIC_ORIGIN',None)
from store import PostgreSQL
from main import create_app
from knowledge_web import KnowledgeWebError
import knowledge_web
# No network search or provider use in this engineering fixture.
def forbid(*args,**kwargs):
    raise KnowledgeWebError('Offline acceptance')
knowledge_web._request=forbid

dsn=os.environ['STUDY_TEST_DATABASE_URL']
schema='private_browser_'+uuid4().hex
origin='http://127.0.0.1:18068'
with psycopg.connect(dsn) as db:
    db.execute(sql.SQL('CREATE SCHEMA {}').format(sql.Identifier(schema)))
server=thread=None
try:
    with tempfile.TemporaryDirectory() as tmp:
        storage=Path(tmp)/'open-readers';storage.mkdir()
        os.environ['STUDY_READING_STORAGE']=str(storage)
        database=PostgreSQL(dsn,schema);database.migrate()
        server=uvicorn.Server(uvicorn.Config(create_app(database),host='127.0.0.1',port=18068,log_level='warning',access_log=False))
        thread=threading.Thread(target=server.run,daemon=True);thread.start()
        for _ in range(100):
            try:
                if urlopen(origin+'/api/health',timeout=1).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError('API failed to start.')
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ['SFB_CHROME'],headless=True,args=['--no-sandbox'])
            ctx=browser.new_context(viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
            ctx.route('**/*',lambda route:route.continue_() if route.request.url.startswith(origin+'/') else route.abort())
            # Synthetic speech device: never sends lesson text to a vendor.
            # An empty voice list can become available after a deliberate tap.
            ctx.add_init_script("""(() => {
              const state={voices:[],spoken:[],cancelled:0};
              window.privateSpeechTest=state;
              class Line {constructor(text){this.text=text;}}
              const speech=new EventTarget();
              speech.getVoices=()=>state.voices;
              speech.cancel=()=>{state.cancelled++;};
              speech.speak=line=>{
                state.spoken.push({text:line.text,local:line.voice.localService,lang:line.voice.lang});
                line.onstart?.();setTimeout(()=>line.onend?.(),25);
              };
              Object.defineProperty(window,'speechSynthesis',{value:speech});
              Object.defineProperty(window,'SpeechSynthesisUtterance',{value:Line});
            })();""")
            requests=[]
            ctx.on('request',lambda request:requests.append(request.url))
            page=ctx.new_page();page.set_default_timeout(20000)
            def click(name):page.get_by_role('button',name=name,exact=True).click()
            key=ctx.request.post(origin+'/api/studio/families',headers={'X-Editor-Key':os.environ['STUDY_EDITOR_KEY']}).json()['key']
            page.goto(origin+'/?mode=family');page.get_by_label('家长凭证').fill(key);click('家长登录')
            page.get_by_label('想找什么教材？').fill('Power Up 第二版 Level 1 Unit 1');click('找教材')
            expect(page.get_by_role('link',name='学生用书 · Unit 1')).to_be_visible()
            expect(page.get_by_role('link',name='配套练习册 · Unit 1')).to_be_visible()
            # Hold the real catalog save while the parent manually chooses
            # a private PDF. A late catalog response must not discard the form.
            held_catalog=[]
            def hold_catalog(route):
                if route.request.method=='POST':held_catalog.append(route)
                else:route.continue_()
            page.route(origin+'/api/family/library/textbooks',hold_catalog)
            click('加入我的教材架')
            page.get_by_label('课程来源').select_option('reader')
            section=page.get_by_role('region',name='私有原书完整单元')
            section.get_by_label('教材名').fill('Synthetic original')
            lines=['The room has a blue chair.','The book is on the table.','The child reads the book.']
            pdf=Path(tmp)/'synthetic.pdf';pdf.write_bytes(scan_pdf_bytes(lines,os.getenv('SFB_TEST_OCR_FONT')) if scan_mode else pdf_bytes(lines))
            section.get_by_label('原书 PDF（最多 8 MB / 40 页）').set_input_files(str(pdf))
            section.get_by_label('我有权为本家庭使用此文件。').check()
            assert len(held_catalog)==1
            held_catalog[0].continue_()
            expect(page.get_by_text('已保存到当前家长的教材架。',exact=True)).to_be_visible()
            expect(page.get_by_label('课程来源')).to_have_value('reader')
            expect(section.get_by_label('教材名')).to_have_value('Synthetic original')
            expect(section.get_by_label('我有权为本家庭使用此文件。')).to_be_checked()
            assert section.get_by_label('原书 PDF（最多 8 MB / 40 页）').evaluate('input=>input.files.length')==1
            click('上传授权原书')
            expect(section.get_by_label('选择已上传原书')).to_be_visible()
            if scan_mode:
                section.get_by_text('核对原页与提取文字',exact=True).click()
                for number,line in enumerate(lines,1):
                    section.get_by_label('预览页码').fill(str(number))
                    expect(section.get_by_role('button',name='本机识别英文')).to_be_enabled()
                    expect(section.get_by_role('img',name='原书第 '+str(number)+' 页')).to_have_js_property('complete',True)
                    click('本机识别英文')
                    expect(section.get_by_label('扫描页校对文字')).to_have_value(line)
                    section.get_by_label('我已逐字对照原页并确认此文字。').check()
                    click('保存校对文字')
                    expect(section.get_by_text('此页已保存家长校对的文字。修改仅用于此后新建的课程。')).to_be_visible()
            section.get_by_label('完整单元名称').fill('My classroom reader')
            section.get_by_label('本单元学习目标').fill('Understand objects and locations in the room')
            for name,values in [('共读中的理解检查（家长审核的补充题）',('2','Where is the book?','On the table','Under the chair','book is on the table')),
                                ('整单元读完后的练习（家长审核的补充题）',('1','What color is the chair?','Blue','Red','blue chair'))]:
                group=section.get_by_role('group',name=name)
                for label,value in zip(('依据原书页','英语问题','正确选项','其他选项','原书证据（复制该页的短语，最多 160 字符）'),values):
                    group.get_by_label(label).fill(value)
            section.get_by_label('我已核对完整单元、页码及题目答案。').check();click('准备完整原书课堂')
            expect(page.get_by_role('button',name='确认课程')).to_be_visible(timeout=20000);click('确认课程')
            click('创建孩子的学习档案');page.get_by_label('儿童昵称（无需真实姓名）').fill('Synthetic learner')
            page.get_by_role('checkbox').first.check();click('保存新档案');click('我的教材')
            # Simulate disposable hosting losing the immutable PDF bytes
            # after publication. Neither text nor an audible greeting counts
            # as reading the missing original page.
            files=list(storage.rglob('*.pdf'));assert len(files)==1
            original_file=files[0];held_file=original_file.with_suffix('.held')
            original_file.rename(held_file)
            # Track a genuine same-document family handoff rather than navigation.
            page.evaluate("window.__privateReaderMarker=12345;privateSpeechTest.voices=[{localService:true,lang:'en-US'}]");click('开始上课')
            expect(page.get_by_role('heading',name='My classroom reader')).to_be_visible()
            def original(number):
                image=page.get_by_role('img',name=f'原书第 {number} 页',exact=True)
                expect(image).to_be_visible();expect(image).to_have_js_property('complete',True)
                assert image.evaluate('img=>img.naturalWidth>0')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
            expect(page.get_by_role('alert').filter(has_text='原书页面暂不可用')).to_be_visible()
            expect(page.get_by_role('button',name='读完这一页，继续')).to_be_disabled()
            expect(page.get_by_role('button',name='播放英语',exact=True)).to_be_disabled()
            # Let the actual generic greeting finish or become unavailable even
            # though the original page failed. An eligible local voice is present.
            expect(page.locator('.class-instruction .teacher-avatar')).not_to_have_class(re.compile(r'teacher-(speak|ready)'),timeout=10000)
            assert page.evaluate('privateSpeechTest.spoken.length')==0
            assert page.evaluate('window.__privateReaderMarker')==12345
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            assert sid
            assert ctx.request.get(origin+'/api/classrooms/'+sid).json()['evidence']==[]
            # Recover the same bytes and same room; no substitute or new evidence.
            held_file.rename(original_file);click('重试加载原书页');original(1)
            expect(page.get_by_role('button',name='读完这一页，继续')).to_be_enabled()
            expect(page.get_by_role('button',name='播放英语',exact=True)).to_be_enabled()
            page.wait_for_timeout(150)
            assert page.evaluate('privateSpeechTest.spoken.length')==0
            # A remote English voice and local non-English voice are ineligible.
            page.evaluate("""privateSpeechTest.voices=[
              {localService:false,lang:'en-US'},{localService:true,lang:'zh-CN'}]""")
            click('播放英语')
            expect(page.get_by_role('status').filter(has_text='声音未准备好，仍可看文字')).to_be_visible()
            assert page.evaluate('privateSpeechTest.spoken.length')==0
            # Loading a local English voice must not speak without a fresh gesture.
            page.evaluate("""privateSpeechTest.voices.push({localService:true,lang:'en-US'});
                 speechSynthesis.dispatchEvent(new Event('voiceschanged'))""")
            assert page.evaluate('privateSpeechTest.spoken.length')==0
            click('播放英语')
            expect(page.get_by_role('button',name='再听一次')).to_be_visible()
            assert page.evaluate('privateSpeechTest.spoken')==[{'text':'The room has a blue chair.','local':True,'lang':'en-US'}]
            assert ctx.request.get(origin+'/api/classrooms/'+sid).json()['evidence']==[]
            assert not any('/narration/' in url for url in requests)
            click('读完这一页，继续');original(2)
            page.reload();original(2)
            # No old page narration after reload / late voice availability.
            expect(page.get_by_role('status').filter(has_text='声音未准备好，仍可看文字')).to_be_visible()
            page.evaluate("""privateSpeechTest.voices=[{localService:true,lang:'en-GB'}];
                 speechSynthesis.dispatchEvent(new Event('voiceschanged'))""")
            assert page.evaluate('privateSpeechTest.spoken.length')==0
            click('播放英语');expect(page.get_by_role('button',name='再听一次')).to_be_visible()
            assert page.evaluate('privateSpeechTest.spoken')==[{'text':'The book is on the table.','local':True,'lang':'en-GB'}]
            click('读完这一页，继续')
            expect(page.get_by_role('button',name='和 Momo 回看原书第 2 页')).to_have_count(0)
            click('选择Under the chair');original(3)
            committed=ctx.request.get(origin+'/api/classrooms/'+sid).json()
            assert committed['source_review']['page']==2
            if scan_mode:assert committed['source_review']['text_origin']=='guardian_reviewed_scan'
            assert committed['phase']=='w-read-3'
            # Reload must preserve the committed post-answer opportunity.
            page.reload();original(3)
            click('和 Momo 回看原书第 2 页')
            expect(page.get_by_role('img',name='回看原书第 2 页')).to_be_visible()
            if scan_mode:expect(page.get_by_text('文字由家长对照扫描原页校对，请以原页为准。')).to_be_visible()
            expect(page.get_by_role('button',name='读完这一页，继续')).to_have_count(0)
            page.get_by_role('button',name='听 Momo 读这一页').wait_for()
            expect(page.get_by_role('button',name='听 Momo 读这一页')).to_be_enabled()
            page.evaluate("privateSpeechTest.voices=[{localService:true,lang:'en-GB'}]")
            click('听 Momo 读这一页')
            assert page.evaluate('privateSpeechTest.spoken.at(-1).text')=='The book is on the table.'
            assert ctx.request.get(origin+'/api/classrooms/'+sid).json()==committed
            spoken_review=page.evaluate('privateSpeechTest.spoken')
            click('返回课堂（不计分）');original(3)
            page.wait_for_timeout(150)
            assert page.evaluate('privateSpeechTest.spoken')==spoken_review
            click('读完这一页，继续')
            expect(page.get_by_role('button',name='和 Momo 回看原书第 2 页')).to_have_count(0)
            click('选择Blue')
            expect(page.get_by_role('link',name='回家长端查看学习记录')).to_be_visible()
            room=ctx.request.get(origin+'/api/classrooms/'+sid).json()
            assert room['source_review']['page']==1
            original_file.rename(held_file)
            click('和 Momo 回看原书第 1 页')
            expect(page.get_by_role('alert').filter(has_text='原书依据暂不可用')).to_be_visible()
            expect(page.get_by_role('button',name='听 Momo 读这一页')).to_be_disabled()
            held_file.rename(original_file);click('重试原书回看')
            expect(page.get_by_role('button',name='听 Momo 读这一页')).to_be_enabled()
            click('听 Momo 读这一页')
            assert page.evaluate('privateSpeechTest.spoken.at(-1).text')=='The room has a blue chair.'
            click('返回课堂（不计分）')
            assert ctx.request.get(origin+'/api/classrooms/'+sid).json()==room
            assert [e['result'] for e in room['evidence']]==['reading_viewed','reading_viewed','comprehension_other','reading_viewed','exercise_correct']
            assert browser.new_context().request.get(origin+f'/api/classrooms/{sid}/reader-page/3').status==404
            page.get_by_role('link',name='回家长端查看学习记录').click()
            expect(page.get_by_text('第 1 天',exact=False)).to_be_visible()
            learner=ctx.request.get(origin+'/api/family/learners').json()['learners'][0]['id']
            path=origin+'/api/family/learners/'+learner
            due=ctx.request.get(path+'/progress').json()['reviews'][0]['id']
            with database.transaction() as db:
                db.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(due,))
            retake=ctx.request.post(path+'/reviews/'+due).json()
            review_url=origin+'/api/classrooms/'+retake['session_id']
            page.evaluate("(sid)=>sessionStorage.setItem('study-for-baby-s04',sid)",retake['session_id'])
            page.goto(origin+'/')
            original(1);click('读完这一页，继续');original(2);click('读完这一页，继续')
            expect(page.get_by_text('这一步上次需要练习',exact=False)).to_be_visible()
            expect(page.get_by_text('刚才这道题仍需练习',exact=False)).to_have_count(0)
            click('选择Under the chair');original(3)
            expect(page.get_by_text('刚才这道题仍需练习',exact=False)).to_be_visible()
            committed=ctx.request.get(review_url).json()
            assert committed['review_coaching']=={'stage':'w-understanding','kind':'reader'}
            page.reload();original(3)
            expect(page.get_by_text('刚才这道题仍需练习',exact=False)).to_be_visible()
            click('和 Momo 回看原书第 2 页')
            expect(page.get_by_role('img',name='回看原书第 2 页')).to_be_visible()
            expect(page.get_by_role('button',name='读完这一页，继续')).to_have_count(0)
            expect(page.get_by_role('button',name='听 Momo 读这一页')).to_be_enabled()
            page.evaluate("privateSpeechTest.voices=[{localService:true,lang:'en-GB'}]")
            click('听 Momo 读这一页')
            assert page.evaluate('privateSpeechTest.spoken.at(-1).text')=='The book is on the table.'
            assert ctx.request.get(review_url).json()==committed
            click('返回课堂（不计分）');original(3)
            click('读完这一页，继续');click('选择Blue')
            expect(page.get_by_role('link',name='回家长端查看学习记录')).to_be_visible()
            expect(page.get_by_text('刚才这道题仍需练习',exact=False)).to_have_count(0)
            assert 'review_coaching' not in ctx.request.get(review_url).json()
            browser.close()
        print(('PASS scanned PDF with real local OCR and reviewed text. ' if scan_mode else '')+'PASS private PDF unit: exact publisher references, upload, family approval, same-document launch, missing-page gate/recovery, exact local narration with late voice and remote-only rejection, 3 original pages, refresh, 2 distinct source reviews, evidence, isolation, review')
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as db:
        db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
