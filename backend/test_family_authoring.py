from uuid import uuid4

from fastapi.testclient import TestClient

import ai_draft
import knowledge_web
import family_authoring
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from main import create_app
from test_family_library import guardian_client
from test_main import HEADERS,database


def test_private_course_source_snapshot_and_classroom(database,monkeypatch):
    monkeypatch.setattr(knowledge_web,"web_available",lambda:False)
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("fixture","fixture","fixture"))
    monkeypatch.setattr(family_authoring,"request_family_plan",lambda *_:family_authoring.FamilyPlan(
        title="Books and pictures",stages=["demo","picture","transfer"]))
    a=guardian_client(database)
    b=guardian_client(database)
    public=TestClient(create_app(database))
    root="/api/family"
    discovery=a.post(root+"/library/discover",json={"query":"Power Up original Level 1"}).json()
    book=a.post(root+"/library/textbooks",json={"receipt":discovery["candidates"][0]["receipt"]}).json()
    assert [g["id"] for g in book["unit_objectives"][0]["goals"]]==["book","pencil"]
    assert [g["id"] for g in book["unit_objectives"][1]["goals"]]==["ball","car"]
    body={"request_id":str(uuid4()),"book_id":book["id"],"target":"book","topic_index":0}
    path=root+"/authoring-jobs"
    assert b.post(path,json=body).status_code==404
    assert a.post(path,json={**body,"target":"ball"}).status_code==422
    request=a.post(path,json=body)
    assert request.status_code==202,request.text
    assert a.post(path,json=body).json()==request.json()
    job_id=body["request_id"]
    job_path=path+"/"+job_id
    assert b.get(job_path).status_code==404
    assert a.get("/api/studio/knowledge/authoring-jobs/"+job_id,headers=HEADERS).status_code==404
    assert a.post(job_path+"/approve").status_code==404
    queue=AuthoringQueue(database)
    job=queue.claim()
    queue.succeed(job,prepare_family(job["request"]),[])
    result=a.get(job_path).json()["result"]
    assert result["source"]["source_url"]==book["source_url"]
    assert result["draft"]["workflow"][1]["competency_id"]=="48ce3822-2790-4bf8-8612-0ca113540014"
    assert b.post(job_path+"/approve").status_code==404
    approved=a.post(job_path+"/approve")
    assert approved.status_code==200,approved.text
    assert a.post(job_path+"/approve").json()==approved.json()
    course=approved.json()["course_id"]
    assert course in {r["course_id"] for r in a.get(root+"/courses").json()}
    assert course not in {r["course_id"] for r in b.get(root+"/courses").json()}
    assert course not in {r["course_id"] for r in public.get("/api/courses").json()}
    assert public.post("/api/classrooms",json={"course_id":course}).status_code==422
    learner=a.post(root+"/learners",json={"label":"Test child","consent":True}).json()["id"]
    other=b.post(root+"/learners",json={"label":"Other child","consent":True}).json()["id"]
    assert b.post(root+"/learners/"+other+"/classrooms",json={"course_id":course}).status_code==404
    started=a.post(root+"/learners/"+learner+"/classrooms",json={"course_id":course})
    assert started.status_code==201,started.text
    room=started.json()
    url="/api/classrooms/"+room["session_id"]
    for kind,choice in [("continue",None),("picture","target"),("picture","target")]:
        payload={"event_id":str(uuid4()),"activity_id":room["phase"],"step_id":"S04","kind":kind}
        if choice:
            payload["choice"]=choice
        answer=a.post(url+"/events",json=payload)
        assert answer.status_code==200,answer.text
        room=answer.json()
    assert room["phase"]=="done"
    assert b.get(url).status_code==404
    restarted=TestClient(create_app(database))
    restarted.cookies.update(a.cookies)
    assert restarted.get(url).json()["phase"]=="done"
    progress=restarted.get(root+"/learners/"+learner+"/progress").json()
    assert progress["competencies"][0]["correct"]==2
    assert len(progress["reviews"])==2
    assert all(row["course_id"]!=course for row in a.get("/api/studio/analytics",headers=HEADERS).json()["trend"])
    assert a.delete(root+"/library/textbooks/"+book["id"]).status_code==200
    assert restarted.get(job_path).json()["result"]["source"]["source_url"]==book["source_url"]
    assert b.post(root+"/learners/"+other+"/classrooms/"+room["session_id"]+"/resume").status_code==404
    assert restarted.get(root+"/learners/"+learner+"/classrooms").json()["rooms"][0]["phase"]=="done"
    assert restarted.post(root+"/learners/"+learner+"/classrooms/"+room["session_id"]+"/resume").status_code==200


def test_narration_requires_final_event():
    import base64
    import json
    import pytest
    from family_narration import decode_stream
    audio=b"ID3"+b"a"*200
    event=json.dumps({"event":"audio","audio":base64.b64encode(audio).decode()}).encode()
    with pytest.raises(ValueError):
        decode_stream(event)
    assert decode_stream(event+b'\n{"event":"final","is_final":true}')==audio


def test_verified_unit_template_without_model(database,monkeypatch):
    monkeypatch.setattr(knowledge_web,"web_available",lambda:False)
    monkeypatch.setattr(ai_draft,"_configuration",lambda:None)
    a=guardian_client(database)
    root="/api/family"
    search=a.post(root+"/library/discover",json={"query":"Power Up original Level 1"}).json()
    book=a.post(root+"/library/textbooks",json={"receipt":search["candidates"][0]["receipt"]}).json()
    row={"request_id":str(uuid4()),"book_id":book["id"],"topic_index":1,"target":"ball"}
    path=root+"/authoring-jobs"
    assert a.post(path,json=row).status_code==503
    assert a.post(path,json={**row,"mode":"template","target":"book"}).status_code==422
    assert a.post(path,json={**row,"mode":"template"}).status_code==202
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    assert job["request"]["mode"]=="template"
    result=prepare_family(job["request"])
    assert result["mode"]=="template" and result["target"]=="ball"
    assert result["draft"]["workflow"][1]["competency_id"]=="48ce3822-2790-4bf8-8612-0ca113540011"
    queue.succeed(job,result,[])
    assert a.post(path+"/"+row["request_id"]+"/approve").status_code==200


def test_token_plan_is_explicit_local_only(monkeypatch):
    monkeypatch.setenv("STUDY_DRAFT_MODEL_KEY","sk-sp-fixture")
    monkeypatch.setenv("STUDY_DRAFT_MODEL_ID","qwen3.7-plus")
    monkeypatch.setenv("STUDY_DRAFT_MODEL_URL","https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.delenv("STUDY_LOCAL_TOKEN_PLAN_PROTOTYPE",raising=False)
    monkeypatch.delenv("STUDY_PILOT_MODE",raising=False)
    assert not ai_draft.available()
    monkeypatch.setenv("STUDY_LOCAL_TOKEN_PLAN_PROTOTYPE","1")
    assert ai_draft.available()
    monkeypatch.setenv("STUDY_PILOT_MODE","1")
    assert not ai_draft.available()
    monkeypatch.delenv("STUDY_PILOT_MODE")
    monkeypatch.setenv("STUDY_DRAFT_MODEL_URL","https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions")
    assert not ai_draft.available()


def test_oxford_reference_generates_letter_rounds_not_vocabulary(database,monkeypatch):
    from family import COOKIE,digest
    from family_objectives import OXFORD_STAGE_ONE,OXFORD_PROGRESS,unit_objectives
    monkeypatch.setattr(ai_draft,"_configuration",lambda:None)
    a=guardian_client(database)
    bid=uuid4()
    with database.transaction() as db:
        fid=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
        db.execute("""INSERT INTO family_textbooks(id,family_id,title,edition,level,source_url,summary,source_kind,study_topics)
                   VALUES (%s,%s,%s,'未核实','未核实',%s,'Bibliography','web','{}')""",
                   (bid,fid,"Oxford Reading Tree: Stage 1+: Floppy's Phonics",OXFORD_STAGE_ONE))
    book=a.get("/api/family/library").json()["textbooks"][0]
    assert book["unit_objectives"][0]["reference_url"]==OXFORD_PROGRESS
    assert not unit_objectives({**book,"source_url":"https://example.com/book"})
    root="/api/family/authoring-jobs"
    body={"request_id":str(uuid4()),"book_id":str(bid),"topic_index":0,"target":"phonics-book-1","mode":"template"}
    assert a.post(root,json={**body,"target":"ball"}).status_code==422
    assert a.post(root,json=body).status_code==202
    queue=AuthoringQueue(database); job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    letters=[step for step in result["draft"]["workflow"] if step["kind"]=="letter"]
    assert len(letters)==8 and len({step["competency_id"] for step in letters})==4
    assert result["source"]["curriculum_reference"]["url"]==OXFORD_PROGRESS
    assert result["source"]["edition"]=="未核实"
    queue.succeed(job,result,[])
    approved=a.post(root+"/"+body["request_id"]+"/approve")
    assert approved.status_code==200,approved.text
    learner=a.post("/api/family/learners",json={"label":"Test phonics","consent":True}).json()["id"]
    start=a.post(f"/api/family/learners/{learner}/classrooms",json={"course_id":approved.json()["course_id"]})
    assert start.status_code==201,start.text
    room=start.json()
    for step in result["draft"]["workflow"]:
        kind={"demo":"continue","letter":"picture","speaking":"practice_done"}[step["kind"]]
        event={"event_id":str(uuid4()),"activity_id":room["phase"],"step_id":"S04","kind":kind}
        if kind=="picture":
            event["choice"]="target"
        r=a.post("/api/classrooms/"+room["session_id"]+"/events",json=event)
        assert r.status_code==200,r.text
        room=r.json()
    assert room["phase"]=="done"
    progress=a.get(f"/api/family/learners/{learner}/progress").json()
    assert len(progress["competencies"])==4
    assert all(row["correct"]==2 for row in progress["competencies"])


def test_private_media_reference_never_sent_to_model(database,monkeypatch):
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("fixture","fixture","fixture"))
    a=guardian_client(database)
    b=guardian_client(database)
    from family import COOKIE,digest
    with database.transaction() as db:
        fid=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
        mid=uuid4()
        db.execute("INSERT INTO family_media(id,family_id,name,mime,size) VALUES (%s,%s,%s,'video/mp4',10)",
                   (mid,fid,"private-fixture.mp4"))
    body={"request_id":str(uuid4()),"media_id":str(mid),"target":"book"}
    route="/api/family/authoring-jobs"
    assert b.post(route,json=body).status_code==404
    assert a.post(route,json=body).status_code==202
    queue=AuthoringQueue(database)
    job=queue.claim()
    def plan(_target,source):
        assert source["title"]=="Guardian-provided resource"
        assert "private-fixture" not in str(source)
        return family_authoring.FamilyPlan(title="Book",stages=["demo","picture","transfer"])
    monkeypatch.setattr(family_authoring,"request_family_plan",plan)
    result=prepare_family(job["request"])
    assert result["source"]["media_id"]==str(mid)
    queue.succeed(job,result,[])
    assert a.post(route+"/"+body["request_id"]+"/approve").status_code==200


def test_original_reader_sequence_and_page_authorization(database,monkeypatch,tmp_path):
    import open_reading
    from analytics import classify
    monkeypatch.setattr(ai_draft,"_configuration",lambda:None)
    digest="a"*64
    monkeypatch.setattr(open_reading,"reader_file",lambda:(tmp_path/"reader.pdf",digest))
    monkeypatch.setattr(open_reading,"pinned_reader_file",lambda sha:tmp_path/"reader.pdf" if sha==digest else None)
    fixture={n:"Read together." for n in open_reading.PAGES}
    fixture.update({4:"My sister is asleep.",6:"My mother and grandmother are busy.",9:"I can read to myself!"})
    monkeypatch.setattr(open_reading,"read_pages",lambda _:fixture)
    monkeypatch.setattr(open_reading,"render_page",lambda *_:b"fixture-png")
    a=guardian_client(database)
    b=guardian_client(database)
    root="/api/family"
    search=a.post(root+"/library/discover",json={"query":"I like to read!"}).json()
    assert search["method"]=="open-reader"
    book=a.post(root+"/library/textbooks",json={"receipt":search["candidates"][0]["receipt"]}).json()
    body={"request_id":str(uuid4()),"book_id":book["id"],"topic_index":0,"target":"full-reading","mode":"template"}
    path=root+"/authoring-jobs"
    assert b.post(path,json=body).status_code==404
    assert a.post(path,json=body).status_code==202
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    assert result["source"]["reader_sha"]==digest
    workflow=result["draft"]["workflow"]
    assert [s["reader_page"] for s in workflow if s["kind"]=="reading"]==list(range(2,10))
    assert workflow[-1]["kind"]=="exercise"
    queue.succeed(job,result,[])
    approved=a.post(path+"/"+body["request_id"]+"/approve")
    assert approved.status_code==200,approved.text
    learner=a.post(root+"/learners",json={"label":"Reading test","consent":True}).json()["id"]
    room=a.post(root+"/learners/"+learner+"/classrooms",json={"course_id":approved.json()["course_id"]}).json()
    sid=room["session_id"]
    assert a.get(f"/api/classrooms/{sid}/reader-page/2").status_code==200
    assert b.get(f"/api/classrooms/{sid}/reader-page/2").status_code==404
    assert a.get(f"/api/classrooms/{sid}/reader-page/9").status_code==404
    for step in workflow:
        payload={"event_id":str(uuid4()),"step_id":"S04","activity_id":room["phase"],
                 "kind":"continue" if step["kind"]=="reading" else "picture"}
        if step["kind"]!="reading":
            payload["choice"]=step["correct_option_id"]
        response=a.post(f"/api/classrooms/{sid}/events",json=payload)
        assert response.status_code==200,response.text
        room=response.json()
    assert room["phase"]=="done"
    assert sum(e["result"]=="reading_viewed" for e in room["evidence"])==8
    assert classify("reading_viewed")=="observation"
    assert classify("exercise_correct")=="correct"


def test_qwen_search_uses_metadata_and_publisher_allowlist(monkeypatch):
    import json
    monkeypatch.setenv("STUDY_QWEN_SEARCH_KEY","fixture")
    def request(url,accepts,headers,*,body,timeout):
        payload=json.loads(body)
        assert payload["parameters"]["search_options"]["assigned_site_list"][0]=="cambridge.org"
        return json.dumps({"output":{"search_info":{"search_results":[
            {"title":"Power Up Level 1","url":"https://www.cambridge.org/official"},
            {"title":"Power Up Level 1","url":"https://pirate.example/"},
        ]}}}).encode(),"application/json","utf-8"
    monkeypatch.setattr(knowledge_web,"_request",request)
    rows=knowledge_web.search_web("Cambridge Power Up")
    assert [r["url"] for r in rows]==["https://www.cambridge.org/official"]


def test_authorized_media_classroom_pins_original_and_uses_observation(database,monkeypatch,tmp_path):
    from hashlib import sha256
    from analytics import classify
    from family_media import object_path
    from test_family_media import wav
    from family import COOKIE,digest
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path))
    monkeypatch.setattr(ai_draft,"_configuration",lambda:None)
    import family_narration
    monkeypatch.setattr(family_narration,"prepare_narration",lambda text:False)
    a,b=guardian_client(database),guardian_client(database)
    data=wav()
    row=a.post("/api/family/library/media",files={"file":("own.wav",data,"audio/wav")}).json()
    route="/api/family/authoring-jobs"
    body={"request_id":str(uuid4()),"media_id":row["id"],"target":"book","mode":"template","include_media":True}
    assert b.post(route,json=body).status_code==404
    assert a.post(route,json={**body,"media_id":None,"book_id":str(uuid4())}).status_code==422
    queued=a.post(route,json=body)
    assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    assert result["draft"]["workflow"][0]["kind"]=="media"
    assert result["draft"]["workflow"][0]["media_sha"]==sha256(data).hexdigest()
    assert result["draft"]["workflow"][0]["competency_id"] is None
    queue.succeed(job,result,[])
    with database.transaction() as db:
        fid=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    from uuid import UUID
    path=object_path(fid,UUID(row["id"]))
    wrong=data[:-1]+bytes([data[-1]^1])
    path.write_bytes(wrong)
    assert a.post(route+"/"+body["request_id"]+"/approve").status_code==409
    path.write_bytes(data)
    approved=a.post(route+"/"+body["request_id"]+"/approve")
    assert approved.status_code==200,approved.text
    course=approved.json()["course_id"]
    learner=a.post("/api/family/learners",json={"label":"Test media learner","consent":True}).json()["id"]
    start=a.post(f"/api/family/learners/{learner}/classrooms",json={"course_id":course})
    assert start.status_code==201,start.text
    room=start.json()
    url="/api/classrooms/"+room["session_id"]
    assert room["activity"]["kind"]=="media" and room["evidence"]==[]
    assert b.get(url+"/source-media").status_code==404
    response=a.get(url+"/source-media",headers={"Range":"bytes=0-7"})
    assert response.status_code==206 and response.content==data[:8]
    assert "no-store" in response.headers["cache-control"]
    path.write_bytes(wrong)
    assert a.get(url+"/source-media").status_code==409
    path.write_bytes(data)
    assert a.get(url+"/source-media").content==data
    payload={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":"continue"}
    assert a.post(url+"/events",json={**payload,"kind":"picture","choice":"target"}).status_code==409
    commit=a.post(url+"/events",json=payload);assert commit.status_code==200,commit.text
    assert commit.json()["evidence"]==[{"stage":"w-original-media","result":"media_viewed"}]
    assert a.post(url+"/events",json=payload).json()==commit.json()
    assert classify("media_viewed")=="observation" and classify("media_unavailable")=="unverified"
    assert a.get(url+"/source-media").status_code==404
    # Delete is still the guardian's right; pinned course may skip, not swap to a new upload.
    assert a.delete("/api/family/library/media/"+row["id"]).status_code==204
    next_room=a.post(f"/api/family/learners/{learner}/classrooms",json={"course_id":course}).json()
    next_url="/api/classrooms/"+next_room["session_id"]
    assert a.get(next_url+"/source-media").status_code==409
    skipped=a.post(next_url+"/events",json={"event_id":str(uuid4()),"activity_id":next_room["phase"],"kind":"media_skip"})
    assert skipped.status_code==200 and skipped.json()["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    # Optional media followed by genuinely independent supplemental practice
    # still produces review tasks, even when all scored answers were wrong.
    current=skipped.json()
    while current["phase"]!="done":
        step=next(w for w in result["draft"]["workflow"] if w["id"]==current["phase"])
        body={"event_id":str(uuid4()),"activity_id":current["phase"]}
        if step["kind"] in {"picture","letter"}:
            body.update(kind="picture",choice=next(o["id"] for o in step["options"] if o["id"]!=step["correct_option_id"]))
        else:
            body["kind"]="continue" if step["kind"]=="demo" else "practice_skip"
        advanced=a.post(next_url+"/events",json=body)
        assert advanced.status_code==200,advanced.text
        current=advanced.json()
    assert any(classify(e["result"])=="incorrect" for e in current["evidence"])
    assert not any(classify(e["result"])=="correct" for e in current["evidence"])
    progress=a.get(f"/api/family/learners/{learner}/progress").json()
    assert len(progress["reviews"])==2
