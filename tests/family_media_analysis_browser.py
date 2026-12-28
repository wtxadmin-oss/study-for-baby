"""390px browser acceptance with synthetic teaching media and a disposable DB."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect
import uvicorn

if os.getenv("SFB_DISPOSABLE_MEDIA_ANALYSIS") != "1":
    raise SystemExit("Disposable database required")
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from store import PostgreSQL
PostgreSQL().migrate()
from main import app

origin="http://127.0.0.1:18064"
server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",port=18064,
                                    log_level="warning",access_log=False))
thread=threading.Thread(target=server.run,daemon=True)
thread.start()
try:
    for _ in range(100):
        try:
            if urlopen(origin+"/api/health",timeout=1).status==200:
                break
        except OSError:
            time.sleep(.1)
    else:
        raise AssertionError("API not ready")
    with tempfile.TemporaryDirectory() as tmp:
        clip=Path(tmp)/"sample.webm"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc=size=320x180:rate=10",
                        "-f","lavfi","-i","sine=frequency=440:sample_rate=16000","-t","2",
                        "-c:v","libvpx","-c:a","libopus","-threads","1",str(clip)],
                       timeout=20,check=True)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=os.environ["SFB_CHROME"],headless=True)
            page=browser.new_page(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            page.set_default_timeout(12000)
            page.on("dialog",lambda dialog:dialog.accept())
            response=page.request.post(origin+"/api/studio/families",
                         headers={"X-Editor-Key":os.environ["STUDY_EDITOR_KEY"]})
            assert response.ok
            page.goto(origin+"/?mode=family")
            page.get_by_label("家长凭证").fill(response.json()["key"])
            page.get_by_role("button",name="家长登录",exact=True).click()
            page.get_by_role("button",name="我的素材",exact=True).click()
            page.get_by_label("选择视频、音频或图片").set_input_files(str(clip))
            page.get_by_role("button",name="上传私有媒体").click()
            expect(page.get_by_role("heading",name="sample.webm",exact=True)).to_be_visible()
            page.get_by_role("button",name="播放媒体",exact=True).click()
            analysis=page.get_by_role("region",name="本地素材分析")
            analysis.get_by_role("button",name="本地分析媒体").click()
            expect(analysis.get_by_text("媒体时长：",exact=False)).to_be_visible()
            analysis.get_by_role("button",name="提取画面").click()
            frame=analysis.get_by_role("img")
            expect(frame).to_be_visible()
            frame.evaluate("img=>img.decode()")
            assert frame.evaluate("img=>img.naturalWidth")>0
            analysis.get_by_role("button",name="截取最多 10 秒音频").click()
            audio=analysis.locator("audio")
            expect(audio).to_be_visible()
            audio.evaluate("""el=>new Promise((resolve,reject)=>{
                if(el.readyState>=1)return resolve();
                el.addEventListener('loadedmetadata',resolve,{once:true});
                el.addEventListener('error',()=>reject(new Error('audio decode failed')),{once:true});
                setTimeout(()=>reject(new Error('metadata timeout')),8000);
            })""")
            assert 0<audio.evaluate("el=>el.duration")<=10
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
            page.get_by_role("button",name="关闭预览").click()
            expect(analysis).to_have_count(0)
            page.get_by_role("button",name="删除媒体").click()
            expect(page.get_by_role("heading",name="sample.webm",exact=True)).to_have_count(0)
            browser.close()
            print("PASS: 390px real browser synthetic WebM upload, local analysis, JPEG decode, WAV metadata, delete")
finally:
    server.should_exit=True
    thread.join(10)
