"""390px integrated private whole-unit browser acceptance, using synthetic original pages only."""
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
            page=ctx.new_page();page.set_default_timeout(20000)
            def click(name):page.get_by_role('button',name=name,exact=True).click()
            key=ctx.request.post(origin+'/api/studio/families',headers={'X-Editor-Key':os.environ['STUDY_EDITOR_KEY']}).json()['key']
            page.goto(origin+'/?mode=family');page.get_by_label('家长凭证').fill(key);click('家长登录')
            page.get_by_label('想找什么教材？').fill('Power Up 第二版 Level 1 Unit 1');click('找教材')
            expect(page.get_by_role('link',name='学生用书 · Unit 1')).to_be_visible()
            expect(page.get_by_role('link',name='配套练习册 · Unit 1')).to_be_visible()
            click('加入我的教材架')
            page.get_by_label('课程来源').select_option('reader')
            section=page.get_by_role('region',name='私有原书完整单元')
            section.get_by_label('教材名').fill('Synthetic original')
            pdf=Path(tmp)/'synthetic.pdf';pdf.write_bytes(pdf_bytes(['The room has a blue chair.','The book is on the table.','The child reads the book.']))
            section.get_by_label('原书 PDF（最多 8 MB / 40 页）').set_input_files(str(pdf))
            section.get_by_label('我有权为本家庭使用此文件。').check();click('上传授权原书')
            expect(section.get_by_label('选择已上传原书')).to_be_visible()
            section.get_by_label('完整单元名称').fill('My classroom reader')
            section.get_by_label('本单元学习目标').fill('Understand objects and locations in the room')
            for name,values in [('共读中的理解检查（家长审核的补充题）',('2','Where is the book?','On the table','Under the chair','book is on the table')),
                                ('整单元读完后的练习（家长审核的补充题）',('3','What does the child do?','Reads a book','Runs outside','child reads the book'))]:
                group=section.get_by_role('group',name=name)
                for label,value in zip(('依据原书页','英语问题','正确选项','其他选项','原书证据（复制该页的短语，最多 160 字符）'),values):
                    group.get_by_label(label).fill(value)
            section.get_by_label('我已核对完整单元、页码及题目答案。').check();click('准备完整原书课堂')
            expect(page.get_by_role('button',name='确认课程')).to_be_visible(timeout=20000);click('确认课程')
            click('创建孩子的学习档案');page.get_by_label('儿童昵称（无需真实姓名）').fill('Synthetic learner')
            page.get_by_role('checkbox').first.check();click('保存新档案');click('我的教材')
            # Track a genuine same-document family handoff rather than navigation.
            page.evaluate('window.__privateReaderMarker = 12345');click('开始上课')
            expect(page.get_by_role('heading',name='My classroom reader')).to_be_visible()
            def original(number):
                image=page.get_by_role('img',name=f'原书第 {number} 页',exact=True)
                expect(image).to_be_visible();expect(image).to_have_js_property('complete',True)
                assert image.evaluate('img=>img.naturalWidth>0')
                assert page.evaluate('document.documentElement.scrollWidth <= innerWidth+1')
            original(1)
            assert page.evaluate('window.__privateReaderMarker')==12345
            sid=page.evaluate("sessionStorage.getItem('study-for-baby-s04')")
            assert sid
            click('读完这一页，继续');original(2)
            page.reload();original(2);click('读完这一页，继续');click('选择On the table');original(3)
            click('读完这一页，继续');click('选择Reads a book')
            expect(page.get_by_role('link',name='回家长端查看学习记录')).to_be_visible()
            room=ctx.request.get(origin+'/api/classrooms/'+sid).json()
            assert [e['result'] for e in room['evidence']]==['reading_viewed','reading_viewed','comprehension_correct','reading_viewed','exercise_correct']
            assert browser.new_context().request.get(origin+f'/api/classrooms/{sid}/reader-page/3').status==404
            page.get_by_role('link',name='回家长端查看学习记录').click()
            expect(page.get_by_text('第 1 天',exact=False)).to_be_visible()
            browser.close()
        print('PASS private PDF unit: exact publisher references, upload, family approval, same-document launch, 3 original pages, refresh, 2 distinct checks, evidence, isolation, review')
finally:
    if server:
        server.should_exit=True;thread.join(10)
    with psycopg.connect(dsn) as db:
        db.execute(sql.SQL('DROP SCHEMA {} CASCADE').format(sql.Identifier(schema)))
