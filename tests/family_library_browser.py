"""Real browser acceptance for guardian-owned content, against a disposable DB."""
import os
import sys
import threading
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_FAMILY_LIBRARY") != "1":
    raise SystemExit("Disposable database required")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from store import PostgreSQL
PostgreSQL().migrate()
from main import app

origin = "http://127.0.0.1:18059"
server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=18059, log_level="warning", access_log=False))
thread = threading.Thread(target=server.run, daemon=True)
thread.start()


def click(page, name):
    page.get_by_role("button", name=name, exact=True).click()


def family_key(admin):
    response = admin.post(origin + "/api/studio/families", headers={"X-Editor-Key": os.environ["STUDY_EDITOR_KEY"]})
    assert response.ok
    return response.json()["key"]


def login(browser, key):
    page = browser.new_page(viewport={"width":390,"height":844}, is_mobile=True, has_touch=True)
    page.set_default_timeout(12000)
    page.on("dialog", lambda dialog: dialog.accept())
    page.goto(origin + "/?mode=family")
    page.get_by_label("家长凭证").fill(key)
    click(page, "家长登录")
    expect(page.get_by_role("heading", name="为孩子找教材")).to_be_visible()
    return page


try:
    for _ in range(100):
        try:
            if urlopen(origin + "/api/health", timeout=1).status == 200:
                break
        except OSError:
            time.sleep(.1)
    else:
        raise AssertionError("API not ready")
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.environ["SFB_CHROME"], headless=True)
        admin = browser.new_context()
        parent_a = login(browser, family_key(admin.request))
        parent_b = login(browser, family_key(admin.request))
        parent_a.get_by_label("想找什么教材？").fill("我要去学 Power Up Level 1")
        click(parent_a, "找教材")
        results=parent_a.get_by_role("region", name="教材搜索结果")
        expect(results.get_by_text("Power Up Level 1", exact=True)).to_be_visible()
        expect(results.get_by_text("Power Up Second Edition Level 1", exact=True)).to_be_visible()
        original=results.get_by_role("article").filter(has=parent_a.get_by_role("heading",name="Power Up Level 1",exact=True))
        click(original, "加入我的教材架")
        shelf=parent_a.get_by_role("region",name="家庭教材架")
        expect(shelf.get_by_role("heading",name="Power Up Level 1",exact=True)).to_be_visible()
        parent_a.reload()
        expect(shelf.get_by_role("heading",name="Power Up Level 1",exact=True)).to_be_visible()
        a_books=parent_a.request.get(origin+"/api/family/library").json()["textbooks"]
        assert len(a_books)==1 and a_books[0]["study_topics"]
        assert parent_b.request.get(origin+"/api/family/library").json()["textbooks"]==[]
        assert parent_b.request.delete(origin+"/api/family/library/textbooks/"+a_books[0]["id"]).status==404
        assert parent_a.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
        # The test records a purely synthetic animated canvas, not a camera or child.
        video = bytes(parent_a.evaluate("""async () => {
            const canvas = document.createElement('canvas'); canvas.width=128; canvas.height=96;
            const ctx=canvas.getContext('2d'); const stream=canvas.captureStream(12);
            const rec=new MediaRecorder(stream,{mimeType:'video/webm'});
            const chunks=[]; rec.ondataavailable=e=>chunks.push(e.data);
            const finished=new Promise(resolve=>rec.onstop=resolve);
            rec.start(); let i=0;
            const timer=setInterval(()=>{ctx.fillStyle=i++%2?'#ffb000':'#007e88';ctx.fillRect(0,0,128,96)},60);
            await new Promise(resolve=>setTimeout(resolve,650)); rec.stop(); await finished;
            clearInterval(timer);stream.getTracks().forEach(track=>track.stop());
            return Array.from(new Uint8Array(await new Blob(chunks,{type:'video/webm'}).arrayBuffer()));
        }"""))
        click(parent_a,"我的素材")
        parent_a.get_by_label("选择视频、音频或图片").set_input_files({"name":"synthetic-lesson.webm","mimeType":"video/webm","buffer":video})
        click(parent_a,"上传私有媒体")
        expect(parent_a.get_by_role("heading",name="synthetic-lesson.webm",exact=True)).to_be_visible()
        parent_a.reload()
        click(parent_a,"我的素材")
        expect(parent_a.get_by_role("heading",name="synthetic-lesson.webm",exact=True)).to_be_visible()
        click(parent_a,"播放媒体")
        player=parent_a.locator("video")
        expect(player).to_be_visible()
        player.evaluate("video => new Promise((resolve,reject)=>{if(video.readyState>=1)return resolve();video.addEventListener('loadedmetadata',resolve,{once:true});video.addEventListener('error',()=>reject(new Error('decode failed')),{once:true});setTimeout(()=>reject(new Error('video metadata timeout')),8000)})")
        items=parent_a.request.get(origin+"/api/family/library/media").json()["items"]
        assert len(items)==1 and items[0]["size"]==len(video)
        content=origin+"/api/family/library/media/"+items[0]["id"]+"/content"
        ranged=parent_a.request.get(content,headers={"Range":"bytes=0-63"})
        assert ranged.status==206 and ranged.body()==video[:64]
        assert parent_b.request.get(origin+"/api/family/library/media").json()["items"]==[]
        assert parent_b.request.get(content).status==404
        assert parent_a.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
        click(parent_a,"删除媒体")
        expect(parent_a.get_by_role("heading",name="synthetic-lesson.webm",exact=True)).to_have_count(0)
        assert parent_a.request.get(content).status==404
        browser.close()
        print("PASS: real Chromium family A/B textbook discovery, persistence, video upload/decode/range and isolation")
finally:
    server.should_exit=True
    thread.join(10)
