"""Disposable 8135318 -> current release rehearsal, then independent old rollback.

Run only against a freshly initialized local PostgreSQL instance, not E data.
SFB_UPGRADE_OLD_ROOT must be an exact archive of the documented old revision.
The two app versions run in separate Python processes to avoid import mixing.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave
from uuid import uuid4

OLD_REVISION="8135318a6c7894ebf29a01b6e0bb988a28763bd1"
ROOT=Path(__file__).resolve().parents[1]
FAMILY="/api/family"
ROOTS={"STUDY_KNOWLEDGE_STORAGE":"objects","STUDY_FAMILY_MEDIA_STORAGE":"family-media",
       "STUDY_READING_STORAGE":"open-readers","STUDY_TTS_STORAGE":"narration",
       "STUDY_MATERIAL_STORAGE":"materials"}

if os.getenv("SFB_DISPOSABLE_UPGRADE")!="1":
    raise SystemExit("Explicit disposable upgrade environment required.")

PORT=int(os.environ["SFB_UPGRADE_PORT"])
PG_BIN=Path(os.environ["SFB_UPGRADE_PG_BIN"])
USER=os.environ["SFB_UPGRADE_USER"]
EDITOR="synthetic-upgrade-editor-only-not-a-secret"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def dsn(name):
    return f"host=127.0.0.1 port={PORT} user={USER} dbname={name}"


def configure(code,assets):
    for k in list(os.environ):
        if k.startswith("STUDY_"):
            os.environ.pop(k)
    for key,folder in ROOTS.items():
        os.environ[key]=str(assets/folder)
    os.environ["STUDY_EDITOR_KEY"]=EDITOR
    os.environ["STUDY_OPEN_LIBRARY_SEARCH"]="0"
    sys.path[:0]=[str(code/"backend"),str(code/"scripts")]
    import ai_draft,knowledge_web
    ai_draft._configuration=lambda:None
    def forbidden(*args,**kwargs):
        raise AssertionError("External providers forbidden in rehearsal.")
    knowledge_web._request=forbidden


def ledger(db):
    with db.transaction() as conn:
        return [row["filename"] for row in conn.execute("SELECT filename FROM study_schema_migrations ORDER BY filename").fetchall()]


def durable(db):
    """Compare existing rows, not volatile session auth fields or new columns."""
    with db.transaction() as conn:
        result={}
        for table,columns,order in (
            ("families","id,credential_hash","id"),
            ("learners","id,family_id,label,consent_at","id"),
            ("course_versions","course_id,version,definition","course_id,version"),
            ("family_courses","family_id,course_id,version,source_snapshot","family_id,course_id,version"),
            ("classrooms","session_id,course_id,version,phase,result,learner_id","session_id"),
            ("classroom_events","session_id,event_id,input,result,stage,competency_id,sequence,created_at","sequence"),
            ("learner_reviews","id,learner_id,session_id,delay_days,due_at,retake_session_id","id"),
            ("family_readers","id,family_id,sha256,size,page_count","id"),
            ("family_media","id,family_id,size,mime","id"),
            ("knowledge_documents","id,sha256,size_bytes","id"),
            ("teaching_materials","id,size_bytes","id")):
            rows=conn.execute(f"SELECT {columns} FROM {table} ORDER BY {order}").fetchall()
            result[table]={"count":len(rows),"sha256":digest(json.dumps(rows,sort_keys=True,default=str).encode())}
    return result


def json_ok(response,status=None):
    assert response.status_code==(status or 200),response.text
    return response.json()


def event(client,room,kind,choice=None):
    payload={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
    if choice is not None:payload["choice"]=choice
    path="/api/classrooms/"+room["session_id"]
    return json_ok(client.post(path+"/events",json=payload)),payload


def seed(code,name,assets,state_path,bundle):
    configure(code,assets)
    from test_private_reading import pdf_bytes
    from store import PostgreSQL
    from main import create_app
    from fastapi.testclient import TestClient
    from authoring_queue import AuthoringQueue
    from family_authoring import prepare_family
    from family_narration import _path
    from recovery_bundle import Postgres,snapshot,inventory
    from PIL import Image
    db=PostgreSQL(dsn(name));db.migrate()
    old_ledger=ledger(db)
    assert len(old_ledger)==22 and old_ledger[-1].startswith("022_")
    assets.mkdir()
    for folder in ROOTS.values():(assets/folder).mkdir()
    with TestClient(create_app(db)) as client, TestClient(create_app(db)) as other:
        header={"X-Editor-Key":EDITOR}
        key=json_ok(client.post("/api/studio/families",headers=header))["key"]
        other_key=json_ok(other.post("/api/studio/families",headers=header))["key"]
        json_ok(client.post(FAMILY+"/login",json={"key":key}))
        json_ok(other.post(FAMILY+"/login",json={"key":other_key}))
        learner=json_ok(client.post(FAMILY+"/learners",json={"label":"Synthetic upgrade","consent":True}),201)["id"]
        route=FAMILY+"/learners/"+learner
        text=b"Synthetic upgrade knowledge."
        json_ok(client.post("/api/studio/knowledge/documents",headers=header,files={"file":("fixture.txt",text,"text/plain")}),202)
        image=io.BytesIO();Image.new("RGB",(8,8),"blue").save(image,format="PNG")
        material=json_ok(client.post("/api/studio/materials",headers=header,files={"file":("fixture.png",image.getvalue(),"image/png")}),201)
        json_ok(client.post("/api/studio/materials/"+material["id"]+"/review",headers=header,json={"status":"approved"}))
        data=io.BytesIO()
        with wave.open(data,"wb") as out:
            out.setparams((1,2,8000,0,"NONE","not compressed"));out.writeframes(b"\0"*160)
        wav=data.getvalue()
        media=json_ok(client.post(FAMILY+"/library/media",files={"file":("fixture.wav",wav,"audio/wav")}),201)
        media_url=FAMILY+"/library/media/"+media["id"]+"/content"
        assert client.get(media_url).content==wav and other.get(media_url).status_code==404
        visual=json_ok(client.post(FAMILY+"/library/media",files={"file":("old-image.png",image.getvalue(),"image/png")}),201)
        visual_url=FAMILY+"/library/media/"+visual["id"]+"/content"
        assert client.get(visual_url).content==image.getvalue() and other.get(visual_url).status_code==404
        # Create an old-version video upload without importing new app code.
        import shutil
        caption=None
        if shutil.which("ffmpeg") and shutil.which("ffprobe"):
            with tempfile.TemporaryDirectory() as work:
                work=Path(work);vtt=work/"caption.vtt";video=work/"caption.webm"
                vtt.write_text("WEBVTT\n\n00:00.200 --> 00:01.800\nThis is a blue kite.\n",encoding="utf8")
                subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=blue:s=160x120:r=5:d=2",
                    "-i",str(vtt),"-map","0:v","-map","1:s","-c:v","libvpx","-c:s","webvtt","-threads","1",str(video)],
                    check=True,timeout=20)
                caption_bytes=video.read_bytes()
            caption=json_ok(client.post(FAMILY+"/library/media",files={"file":("old-caption.webm",caption_bytes,"video/webm")}),201)
            caption_url=FAMILY+"/library/media/"+caption["id"]+"/content"
            assert client.get(caption_url).content==caption_bytes and other.get(caption_url).status_code==404
        # Cache is best-effort; still include exact known project voice fixture.
        clip=(code/"frontend/public/audio/this-is-red-v1.mp3").read_bytes()
        _path("Synthetic recovery cache fixture").write_bytes(clip)
        book=pdf_bytes(["The room has a blue chair.","The book is on the table.","The child reads the book."])
        reader=json_ok(client.post(FAMILY+"/library/readers",data={"title":"Synthetic original","rights":"true"},
                   files={"file":("unit.pdf",book,"application/pdf")}),201)
        job={"request_id":str(uuid4()),"reader_id":reader["id"],"title":"Synthetic old original","objective":"Location words",
             "first_page":1,"last_page":3,"confirm_reviewed":True,
             "understanding":{"page":2,"question":"Where is the book?","correct":"On the table","alternate":"Under the chair","evidence":"book is on the table"},
             "homework":{"page":1,"question":"What color is the chair?","correct":"Blue","alternate":"Red","evidence":"blue chair"}}
        json_ok(client.post(FAMILY+"/reader-authoring-jobs",json=job),202)
        queue=AuthoringQueue(db);work=queue.claim(allow_model=False)
        queue.succeed(work,prepare_family(work["request"]),[])
        course=json_ok(client.post(FAMILY+"/authoring-jobs/"+job["request_id"]+"/approve"))
        def start():
            return json_ok(client.post(route+"/classrooms",json={"course_id":course["course_id"]}),201)
        def pause(room):
            room,_=event(client,room,"continue")
            room,_=event(client,room,"continue")
            room,committed=event(client,room,"picture","choice-b")
            assert room["phase"]=="w-read-3" and room["source_review"]["page"]==2
            return room,committed
        done,_=pause(start())
        done,_=event(client,done,"continue");done,_=event(client,done,"picture","choice-a")
        assert done["phase"]=="done"
        due=json_ok(client.get(route+"/progress"))["reviews"][0]["id"]
        with db.transaction() as conn:
            conn.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(due,))
        retake=json_ok(client.post(route+"/reviews/"+due),201)
        retake,retake_event=pause(retake)
        interrupted,interrupted_event=pause(start())
        def fingerprints(room):
            base="/api/classrooms/"+room["session_id"]
            paths=[base+"/reader-page/3",base+"/reader-review/w-understanding"]
            for path in paths:
                assert client.get(path).status_code==200 and other.get(path).status_code==404
            return {p:digest(client.get(p).content) for p in paths}
        files={**fingerprints(retake),**fingerprints(interrupted),media_url:digest(wav),visual_url:digest(image.getvalue())}
        if caption:files[caption_url]=digest(caption_bytes)
        state={"media_id":media["id"],"caption_id":caption["id"] if caption else None,"key":key,"other_key":other_key,"learner":learner,"review_id":due,
               "retake":retake,"retake_event":retake_event,"interrupted":interrupted,
               "interrupted_event":interrupted_event,"page_hashes":files,"reader_sha":reader["sha256"],"reader_id":reader["id"],
               "visual_id":visual["id"],"visual_sha":digest(image.getvalue()),
               "original_completed":done,"ledger":old_ledger,"durable":durable(db)}
    manifest=snapshot(assets,bundle,Postgres(PG_BIN,PORT,name,USER),OLD_REVISION,quiesced=True)
    assert {path.split("/")[0] for path in manifest["files"]}==set(ROOTS.values())
    assert inventory(assets)==manifest["files"]
    state_path.write_text(json.dumps(state),encoding="utf8")
    print("Old revision ledger 022; interrupted source-linked room and unfinished retake; five-root bundle verified.",flush=True)


def browser_resume(db,state):
    """Exercise the upgraded React/FastAPI entrypoint on a real narrow browser."""
    import socket
    import threading
    import time
    from urllib.request import urlopen
    import uvicorn
    from main import create_app
    from playwright.sync_api import expect,sync_playwright
    chrome=os.environ["SFB_CHROME"]
    os.environ["STUDY_WEB_ROOT"]=str(ROOT/"frontend/dist")
    assert (ROOT/"frontend/dist/index.html").is_file()
    sock=socket.socket()
    sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
    origin=f"http://127.0.0.1:{port}"
    server=uvicorn.Server(uvicorn.Config(create_app(db),log_level="warning",access_log=False))
    worker=threading.Thread(target=lambda:server.run(sockets=[sock]),daemon=True);worker.start()
    try:
        for _ in range(100):
            try:
                if urlopen(origin+"/api/health",timeout=1).status==200:break
            except OSError:time.sleep(.1)
        else:raise RuntimeError("Upgrade API failed to start.")
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=chrome,headless=True,args=["--no-sandbox"])
            ctx=browser.new_context(viewport={"width":390,"height":844},is_mobile=True,has_touch=True)
            ctx.route("**/*",lambda route:route.continue_() if route.request.url.startswith(origin+"/") else route.abort())
            assert ctx.request.post(origin+FAMILY+"/login",data={"key":state["key"]}).ok
            page=ctx.new_page();page.goto(origin+"/?mode=family&tab=learning")
            page.get_by_role("button",name="继续推荐复习",exact=True).click()
            base="/api/classrooms/"+state["retake"]["session_id"]
            expect(page.get_by_role("img",name="原书第 3 页",exact=True)).to_be_visible()
            expect(page.get_by_role("button",name="读完这一页，继续")).to_be_enabled()
            assert page.evaluate("sessionStorage.getItem('study-for-baby-s04')")==state["retake"]["session_id"]
            before=ctx.request.get(origin+base).json()
            assert before["evidence"]==state["retake"]["evidence"]
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
            page.reload()
            expect(page.get_by_role("img",name="原书第 3 页",exact=True)).to_be_visible()
            page.get_by_role("button",name="和 Momo 回看原书第 2 页",exact=True).click()
            expect(page.get_by_role("img",name="回看原书第 2 页")).to_be_visible()
            expect(page.get_by_role("button",name="听 Momo 读这一页")).to_be_enabled()
            assert digest(ctx.request.get(origin+base+"/reader-review/w-understanding").body())==state["page_hashes"][base+"/reader-review/w-understanding"]
            assert ctx.request.get(origin+base).json()==before
            page.get_by_role("button",name="返回课堂（不计分）",exact=True).click()
            expect(page.get_by_role("button",name="读完这一页，继续")).to_be_enabled()
            browser.close()
    finally:
        server.should_exit=True;worker.join(10);sock.close()
    print("PASS 390px new app resumed old retake, refresh and exact previous source review without new evidence.",flush=True)


def verify_target(code,name,assets,state_path,bundle,upgrade):
    configure(code,assets)
    from store import PostgreSQL
    from main import create_app
    from fastapi.testclient import TestClient
    from recovery_bundle import Postgres,restore,inventory,verify
    state=json.loads(state_path.read_text())
    manifest=restore(bundle,assets,Postgres(PG_BIN,PORT,name,USER,restore=True),quiesced=True)
    assert manifest==verify(bundle) and inventory(assets)==manifest["files"]
    db=PostgreSQL(dsn(name))
    assert ledger(db)==state["ledger"] and durable(db)==state["durable"]
    db.migrate()
    expected=(sorted(path.name for path in (ROOT/"backend/migrations").glob("*.sql")) if upgrade else state["ledger"])
    assert expected[:len(state["ledger"])]==state["ledger"]
    actual=ledger(db)
    # File name, not number alone, verifies exact additive ledger.
    assert actual==expected,(actual,expected)
    db.migrate()
    assert ledger(db)==actual and durable(db)==state["durable"]
    if upgrade:
        with db.transaction() as conn:
            assert conn.execute("SELECT count(*) AS n FROM family_unit_sources").fetchone()["n"]==0
            assert conn.execute("SELECT count(*) AS n FROM family_reader_scan_texts").fetchone()["n"]==0
            assert conn.execute("SELECT count(*) AS n FROM family_reader_drafts").fetchone()["n"]==0
            assert conn.execute("SELECT count(*) AS n FROM family_visual_drafts").fetchone()["n"]==0
            assert conn.execute("SELECT count(*) AS n FROM family_caption_drafts").fetchone()["n"]==0
            assert conn.execute("SELECT count(*) AS n FROM family_transcript_drafts").fetchone()["n"]==0
            assert conn.execute("SELECT count(*) AS n FROM learner_reviews WHERE focus_plan IS NOT NULL").fetchone()["n"]==0
            assert conn.execute("SELECT count(*) AS n FROM learners WHERE local_speech_consent").fetchone()["n"]==0
    with TestClient(create_app(db)) as client, TestClient(create_app(db)) as other:
        json_ok(client.post(FAMILY+"/login",json={"key":state["key"]}))
        json_ok(other.post(FAMILY+"/login",json={"key":state["other_key"]}))
        route=FAMILY+"/learners/"+state["learner"]
        assert other.get(route+"/progress").status_code==404
        for tag,path in (
            ("interrupted",route+"/classrooms/"+state["interrupted"]["session_id"]+"/resume"),
            ("retake",route+"/reviews/"+state["review_id"]+"/resume")):
            assert other.post(path).status_code==404
            resumed=json_ok(client.post(path))
            prior=state[tag]
            for field in ("session_id","phase","course","evidence","result","source_review"):
                assert resumed[field]==prior[field],field
            room_url="/api/classrooms/"+resumed["session_id"]
            assert json_ok(client.post(room_url+"/events",json=state[tag+"_event"]))==resumed
            assert json_ok(client.get(room_url))==resumed
            assert other.get(room_url).status_code==404
        assert durable(db)==state["durable"] # replay and token rotation never duplicate history
        for url,sha in state["page_hashes"].items():
            r=client.get(url);assert r.status_code==200 and digest(r.content)==sha
            assert other.get(url).status_code==404
        if upgrade:
            # A source uploaded before migration 030 can now save a private
            # incomplete draft, without changing the old publication/evidence.
            draft_url=FAMILY+"/library/readers/"+state["reader_id"]+"/drafts/1/3"
            assert json_ok(client.get(draft_url))["revision"]==0
            blank={"page":1,"question":"New draft of migrated original","correct":"","alternate":"","evidence":""}
            saved=json_ok(client.put(draft_url,json={"source_sha256":state["reader_sha"],"expected_revision":0,
                "draft":{"title":"New draft","objective":"","checks":[blank],"homework":blank}}))
            assert saved["revision"]==1 and json_ok(client.get(draft_url))==saved
            assert other.get(draft_url).status_code==404
            visual_url=FAMILY+"/library/media/"+state["visual_id"]+"/visual-draft"
            assert json_ok(client.get(visual_url))["revision"]==0
            empty={"description":"","question":"","correct":"","alternate":""}
            visual_saved=json_ok(client.put(visual_url,json={"source_sha256":state["visual_sha"],"expected_revision":0,
                "draft":{"kind":"image","reviews":[{**empty,"description":"Migrated image draft"},empty]}}))
            assert visual_saved["revision"]==1 and json_ok(client.get(visual_url))==visual_saved
            assert other.get(visual_url).status_code==404
            audio_draft=FAMILY+"/library/media/"+state["media_id"]+"/transcript-drafts/0/full"
            assert json_ok(client.get(audio_draft))["revision"]==0
            assert other.get(audio_draft).status_code==404
            if state.get("caption_id"):
                caption_root=FAMILY+"/library/media/"+state["caption_id"]
                draft_url=caption_root+"/caption-drafts/1"
                assert json_ok(client.get(draft_url))["revision"]==0
                cap=json_ok(client.post(caption_root+"/captions",json={"confirm":True,"track":1}))
                blank_caption={"cue_index":None,"question":"","correct":"","alternate":""}
                saved=json_ok(client.put(draft_url,json={"source_sha256":cap["media_sha"],"track_sha":cap["track_sha"],
                    "expected_revision":0,"draft":{"understanding":{**cap["suggestions"][0],"alternate":""},
                    "homework":blank_caption,"additional_checks":[],"additional_teaching_cues":[]}}))
                assert saved["revision"]==1 and json_ok(client.get(draft_url))==saved
                assert other.get(draft_url).status_code==404
            assert durable(db)==state["durable"]
            browser_resume(db,state)
            assert durable(db)==state["durable"]
            # Browser resume rotated the same session token. Return to the
            # synthetic API client through ordinary guardian resume.
            json_ok(client.post(route+"/reviews/"+state["review_id"]+"/resume"))
        # Continue the old interrupted retake in the restored copy normally.
        retake=json_ok(client.get("/api/classrooms/"+state["retake"]["session_id"]))
        retake,_=event(client,retake,"continue");retake,_=event(client,retake,"picture","choice-a")
        assert retake["phase"]=="done" and len(retake["evidence"])==5
        history=json_ok(client.get(route+"/progress"))["completed_reviews"]
        assert any(r["id"]==state["review_id"] and r["status"]=="completed" for r in history)
        if upgrade:
            from test_workbook_companion import fixture
            from authoring_queue import AuthoringQueue
            from family_authoring import prepare_family
            pair,brief,*_=fixture(client)
            json_ok(client.post(FAMILY+"/paired-reader-authoring-jobs",json=brief),202)
            queue=AuthoringQueue(db);job=queue.claim(allow_model=False)
            queue.succeed(job,prepare_family(job["request"]),[])
            course=json_ok(client.post(FAMILY+"/authoring-jobs/"+brief["request_id"]+"/approve"))
            room=json_ok(client.post(route+"/classrooms",json={"course_id":course["course_id"]}),201)
            for kind,choice in (("continue",None),("continue",None),("picture","choice-a")):
                room,_=event(client,room,kind,choice)
            assert room["phase"]=="w-workbook" and client.get("/api/classrooms/"+room["session_id"]+"/workbook-page/2").content.startswith(b"\x89PNG")
            room,_=event(client,room,"workbook_attempt")
            assert room["phase"]=="done" and room["workbook_progress"]["attempted"]==1
    assert verify(bundle)==manifest
    print((f"Upgrade ledger {actual[-1][:3]}, re-run, new private draft and paired workbook" if upgrade else "Old rollback ledger 022")+
          ": pinned bytes, guardian resume, idempotent events, prior counts and ordinary completion verified.",flush=True)


def main():
    import psycopg
    from psycopg import sql
    old=Path(os.environ["SFB_UPGRADE_OLD_ROOT"]).resolve()
    assert old!=ROOT and (old/"backend/migrations/022_family_reader_suggestion_requests.sql").is_file()
    assert not list((old/"backend/migrations").glob("023*"))
    suffix=uuid4().hex[:12]
    names=["sfb_source_"+suffix,"sfb_restore_upgrade_"+suffix,"sfb_restore_rollback_"+suffix]
    admin=dsn("postgres")
    with psycopg.connect(admin,autocommit=True) as conn:
        server=conn.execute("SHOW server_version").fetchone()[0]
        assert server.startswith("18."),server
        for name in names:conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        with tempfile.TemporaryDirectory(prefix="sfb-synthetic-upgrade-") as tmp:
            root=Path(tmp);state=root/"fixture.json";bundle=root/"bundle"
            def run(mode,code,name,assets):
                subprocess.run([sys.executable,str(Path(__file__).resolve()),mode,str(code),name,str(assets),str(state),str(bundle)],check=True)
            run("seed",old,names[0],root/"source")
            run("upgrade",ROOT,names[1],root/"upgrade")
            run("rollback",old,names[2],root/"rollback")
        print("PASS isolated PostgreSQL",server,"old -> migrated new -> independent old rollback.")
    finally:
        with psycopg.connect(admin,autocommit=True) as conn:
            for name in names:
                conn.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


if __name__=="__main__":
    if len(sys.argv)==1:
        main()
    else:
        mode,code,name,assets,state,bundle=sys.argv[1:]
        if mode=="seed":seed(Path(code),name,Path(assets),Path(state),Path(bundle))
        else:verify_target(Path(code),name,Path(assets),Path(state),Path(bundle),mode=="upgrade")
