from hashlib import sha256
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pypdf import PdfWriter
from pypdf.generic import NameObject, DictionaryObject, DecodedStreamObject

from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from test_family_library import guardian_client
from test_main import database

ROOT="/api/family"

def pdf_bytes(lines):
    writer=PdfWriter()
    font=DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),NameObject("/BaseFont"):NameObject("/Helvetica")})
    font_ref=writer._add_object(font)
    for line in lines:
        page=writer.add_blank_page(width=300,height=400)
        page[NameObject("/Resources")]=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):font_ref})})
        stream=DecodedStreamObject()
        stream.set_data(("BT /F1 14 Tf 20 300 Td ("+line+") Tj ET").encode())
        page[NameObject("/Contents")]=writer._add_object(stream)
    data=BytesIO()
    writer.write(data)
    return data.getvalue()

def private_env(monkeypatch,tmp_path):
    monkeypatch.setenv("STUDY_READING_STORAGE",str(tmp_path))
    monkeypatch.delenv("STUDY_DRAFT_MODEL_KEY",raising=False)
    monkeypatch.delenv("STUDY_VOLCENGINE_SPEECH_API_KEY",raising=False)

def test_digest_revisions_without_network(monkeypatch,tmp_path):
    from open_reading import pinned_reader_file
    from reader_storage import write_revision
    private_env(monkeypatch,tmp_path)
    old=pdf_bytes(["Old reader"])
    path=tmp_path/"i-like-to-read.pdf"
    path.write_bytes(old)
    digest=sha256(old).hexdigest()
    archived=pinned_reader_file(digest)
    assert archived.read_bytes()==old
    new=pdf_bytes(["New reader"])
    path.write_bytes(new)
    second,second_digest=write_revision(new)
    assert pinned_reader_file(digest).read_bytes()==old
    assert pinned_reader_file(second_digest).read_bytes()==new
    archived.unlink()
    with pytest.raises(HTTPException,match="409"):
        pinned_reader_file(digest)

def test_family_pdf_complete_unit_and_pinned_page(database,monkeypatch,tmp_path):
    from reader_storage import revision_path
    private_env(monkeypatch,tmp_path)
    a=guardian_client(database)
    b=guardian_client(database)
    file=pdf_bytes(["The room has a blue chair.","The book is on the table.","The child reads the book."])
    def upload(data):
        return a.post(ROOT+"/library/readers",data={"title":"Sample lesson","rights":"true"},
                      files={"file":("unit.pdf",data,"application/pdf")})
    assert a.post(ROOT+"/library/readers",data={"title":"No rights","rights":"false"},
        files={"file":("unit.pdf",file,"application/pdf")}).status_code==422
    result=upload(file)
    assert result.status_code==201,result.text
    reader=result.json()
    assert upload(file).json()["id"]==reader["id"]
    second=upload(pdf_bytes(["Another version"])).json()
    assert second["sha256"]!=reader["sha256"]
    rid=reader["id"]
    assert b.get(ROOT+"/library/readers").json()["items"]==[]
    assert b.get(f"{ROOT}/library/readers/{rid}/page/1").status_code==404
    assert a.get(f"{ROOT}/library/readers/{rid}/text/2").json()["text"]=="The book is on the table."
    brief={"request_id":str(uuid4()),"reader_id":rid,"title":"Unit 1 · Classroom","objective":"Understand location words",
        "first_page":1,"last_page":3,"confirm_reviewed":True,
        "understanding":{"page":2,"question":"Where is the book?","correct":"On the table","alternate":"Under the chair","evidence":"book is on the table"},
        "homework":{"page":1,"question":"What color is the chair?","correct":"Blue","alternate":"Red","evidence":"blue chair"}}
    url=ROOT+"/reader-authoring-jobs"
    assert b.post(url,json=brief).status_code==404
    assert a.post(url,json={**brief,"last_page":4}).status_code==422
    assert a.post(url,json={**brief,"understanding":{**brief["understanding"],"evidence":"not in the original"}}).status_code==422
    queued=a.post(url,json=brief)
    assert queued.status_code==202,queued.text
    assert a.post(url,json=brief).json()==queued.json()
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    prepared=prepare_family(job["request"])
    steps=prepared["draft"]["workflow"]
    assert [s["reader_page"] for s in steps if s["kind"]=="reading"]==[1,2,3]
    assert [s["kind"] for s in steps]==["reading","reading","comprehension","reading","exercise"]
    assert steps[0]["reader_text"]=="The room has a blue chair."
    assert prepared["voice_ready"]==0
    assert [s["review_source_step"] for s in steps if s["kind"] in {"comprehension","exercise"}]==["w-read-2","w-read-1"]
    # Legacy private releases still validate without source references.
    from copy import deepcopy
    from curriculum import Draft, committed_source_review
    legacy=deepcopy(prepared["draft"])
    for step in legacy["workflow"]:
        step.pop("review_source_step",None)
    assert committed_source_review(Draft.model_validate(legacy),[
        {"stage":"w-read-2","result":"reading_viewed"},{"stage":"w-understanding","result":"comprehension_other"}]) is None
    forged=deepcopy(prepared["draft"])
    forged["workflow"][2]["review_source_step"]="w-read-3"
    with pytest.raises(ValueError,match="earlier private original"):
        Draft.model_validate(forged)
    queue.succeed(job,prepared,[])
    approval=a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve")
    assert approval.status_code==200,approval.text
    learner=a.post(ROOT+"/learners",json={"label":"Fixture","consent":True}).json()["id"]
    room=a.post(ROOT+"/learners/"+learner+"/classrooms",json={"course_id":approval.json()["course_id"]}).json()
    sid=room["session_id"]
    page_url=f"/api/classrooms/{sid}/reader-page/1"
    r=a.get(page_url)
    assert r.status_code==200 and r.content.startswith(b"\x89PNG")
    assert b.get(page_url).status_code==404
    assert a.get(f"/api/classrooms/{sid}/reader-page/2").status_code==404
    owner=job["request"]["source"]["reader_owner"]
    original=revision_path(reader["sha256"],owner)
    original.unlink()
    assert a.get(page_url).status_code==409
    # Restoring exact bytes is sufficient, and neither substitute revision can
    # satisfy it. Re-upload of the same source repairs an absent object.
    assert upload(file).status_code==201
    assert a.get(page_url).content==r.content
    def submit(kind,choice=None,event_id=None):
        nonlocal room
        body={"event_id":event_id or str(uuid4()),"step_id":"S04","activity_id":room["phase"],"kind":kind}
        if choice is not None:body["choice"]=choice
        response=a.post(f"/api/classrooms/{sid}/events",json=body)
        assert response.status_code==200,response.text
        room=response.json()
        return body
    review_url=f"/api/classrooms/{sid}/reader-review/"
    assert a.get(review_url+"w-understanding").status_code==404
    submit("continue")
    page2=a.get(f"/api/classrooms/{sid}/reader-page/2").content
    submit("continue")
    assert room["phase"]=="w-understanding" and "source_review" not in room
    assert "review_source_step" not in room["activity"] and "teacher_note" not in room["activity"]
    assert a.get(review_url+"w-understanding").status_code==404
    body=submit("picture","choice-b")
    assert room["phase"]=="w-read-3" and room["source_review"]["page"]==2
    committed=room
    assert a.get(review_url+"w-understanding").content==page2
    assert b.get(review_url+"w-understanding").status_code==404
    assert a.get(review_url+"w-homework").status_code==404
    assert a.get(f"/api/classrooms/{sid}/reader-page/2").status_code==404
    # Retry after a lost response and reload return the same committed review.
    assert a.post(f"/api/classrooms/{sid}/events",json=body).json()==committed
    assert a.get(f"/api/classrooms/{sid}").json()==committed
    original.unlink()
    assert a.get(review_url+"w-understanding").status_code==409
    # A different source can be separately prepared and published, but cannot
    # replace the pinned source bytes of this existing classroom.
    newer=upload(pdf_bytes(["The room has a red chair.","The book is on the shelf.","The child reads a new book."])).json()
    new_brief={**brief,"request_id":str(uuid4()),"reader_id":newer["id"],
        "understanding":{**brief["understanding"],"correct":"On the shelf","evidence":"book is on the shelf"},
        "homework":{**brief["homework"],"correct":"Red","alternate":"Blue","evidence":"red chair"}}
    assert a.post(url,json=new_brief).status_code==202
    next_job=queue.claim(allow_model=False)
    queue.succeed(next_job,prepare_family(next_job["request"]),[])
    new_release=a.post(ROOT+"/authoring-jobs/"+new_brief["request_id"]+"/approve")
    assert new_release.status_code==200 and new_release.json()["course_id"]!=room["course"]["course_id"]
    assert a.get(review_url+"w-understanding").status_code==409
    assert upload(file).status_code==201
    assert a.get(review_url+"w-understanding").content==page2
    assert a.get(f"/api/classrooms/{sid}").json()==committed
    submit("continue")
    assert room["phase"]=="w-homework" and "source_review" not in room
    assert a.get(review_url+"w-understanding").status_code==404
    assert a.get(review_url+"w-homework").status_code==404
    submit("picture","choice-a")
    assert room["phase"]=="done" and room["source_review"]["page"]==1
    assert a.get(review_url+"w-homework").content==r.content
    assert a.get(review_url+"w-understanding").status_code==404
    assert [e["result"] for e in room["evidence"]]==["reading_viewed","reading_viewed","comprehension_other","reading_viewed","exercise_correct"]
    assert a.get(f"/api/classrooms/{sid}").json()==room
    assert "review_coaching" not in room
    # Repeat the missed question on the exact pinned original, then return
    # to the next reading activity. Coaching refers to the committed miss,
    # not the advanced phase, and cannot create new evidence.
    route=ROOT+"/learners/"+learner
    due=a.get(route+"/progress").json()["reviews"][0]["id"]
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(due,))
    room=a.post(route+"/reviews/"+due).json()
    sid=room["session_id"]
    review_url=f"/api/classrooms/{sid}/reader-review/"
    submit("continue");submit("continue")
    assert room["review_guidance"]["current_focus"] and "review_coaching" not in room
    body=submit("picture","choice-b")
    assert room["phase"]=="w-read-3" and not room["review_guidance"]["current_focus"]
    assert room["review_coaching"]=={"stage":"w-understanding","kind":"reader"}
    assert a.get(review_url+"w-understanding").content==page2
    assert b.get(review_url+"w-understanding").status_code==404
    assert a.get(review_url+"w-homework").status_code==404
    assert a.post(f"/api/classrooms/{sid}/events",json=body).json()==room
    assert a.get(f"/api/classrooms/{sid}").json()==room
    submit("continue")
    assert "review_coaching" not in room
    submit("picture","choice-a")
    assert room["phase"]=="done" and "review_coaching" not in room


def test_private_ai_suggestions_explicit_local_consent_and_review(database,monkeypatch,tmp_path):
    import json
    from copy import deepcopy
    import ai_draft
    import knowledge_web
    private_env(monkeypatch,tmp_path)
    monkeypatch.delenv("STUDY_PILOT_MODE",raising=False)
    monkeypatch.delenv("STUDY_PUBLIC_ORIGIN",raising=False)
    monkeypatch.setattr(ai_draft,"_configuration",lambda:None)
    a=guardian_client(database)
    b=guardian_client(database)
    file=pdf_bytes(["The room has a blue chair.","The book is on the table.","The child reads the book."])
    result=a.post(ROOT+"/library/readers",data={"title":"Fixture PRIVATE TITLE","rights":"true"},
                   files={"file":("private-name.pdf",file,"application/pdf")})
    assert result.status_code==201,result.text
    row=result.json()
    rid=row["id"]
    url=f"{ROOT}/library/readers/{rid}/suggestions"
    cap=ROOT+"/library/readers/suggestion-capability"
    body={"first_page":1,"last_page":3,"consent":True}
    calls=[]
    template={"objective":"Describe classroom locations and reading.",
        "understanding":{"page":2,"question":"Where is the book?","correct":"On the table","alternate":"Under the chair","evidence":"book is on the table"},
        "homework":{"page":3,"question":"What does the child do?","correct":"Reads a book","alternate":"Runs outside","evidence":"child reads the book"}}
    suggestion=deepcopy(template)
    def request(url,accept,headers,*,body,timeout):
        payload=json.loads(body)
        refs=json.loads(payload["messages"][-1]["content"])
        assert set(refs)=={"pages"}
        assert refs["pages"]==[
            {"page":1,"text":"The room has a blue chair."},
            {"page":2,"text":"The book is on the table."},
            {"page":3,"text":"The child reads the book."}]
        assert "Fixture PRIVATE TITLE" not in body.decode() and str(rid) not in body.decode()
        assert payload["max_tokens"]==900 and timeout==35
        calls.append(refs)
        return json.dumps({"choices":[{"message":{"content":json.dumps(suggestion)}}]}).encode(),"application/json","utf-8"
    monkeypatch.setattr(knowledge_web,"_request",request)
    assert a.get(cap).json()["available"] is False
    assert a.post(url,json=body).status_code==503
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("https://model.example/v1","fake","fixture"))
    assert a.get(cap).json()["available"] is True
    assert b.post(url,json=body).status_code==404
    assert a.post(url,json={**body,"consent":False}).status_code==403
    assert a.post(url,json={**body,"consent":"true"}).status_code==422
    assert a.post(url,json={**body,"last_page":20}).status_code==422
    monkeypatch.setenv("STUDY_PILOT_MODE","1")
    assert a.post(url,json=body).status_code==503
    monkeypatch.delenv("STUDY_PILOT_MODE")
    monkeypatch.setenv("STUDY_PUBLIC_ORIGIN","https://public.example")
    assert a.post(url,json=body).status_code==503
    monkeypatch.delenv("STUDY_PUBLIC_ORIGIN")
    assert not calls
    suggestion["understanding"]["evidence"]="Invented fact"
    assert a.post(url,json=body).status_code==502
    suggestion=deepcopy(template)
    suggestion["homework"]["page"]=4
    assert a.post(url,json=body).status_code==502
    suggestion=deepcopy(template)
    response=a.post(url,json=body)
    assert response.status_code==200,response.text
    assert response.json()=={"suggestion":template,"source_sha256":row["sha256"],"first_page":1,"last_page":3,"requires_review":True}
    assert len(calls)==3
    assert a.get(ROOT+"/authoring-jobs").json()["jobs"]==[]
    assert not any(c.get("private") for c in a.get(ROOT+"/courses").json())
    # The authoring endpoint still requires a separate explicit reviewed brief.
    brief={"request_id":str(uuid4()),"reader_id":rid,"title":"Unit","first_page":1,"last_page":3,
        "confirm_reviewed":False,**template}
    assert a.post(ROOT+"/reader-authoring-jobs",json=brief).status_code==422

def test_suggestion_character_budget(monkeypatch):
    import ai_draft,knowledge_web
    from private_reading import suggest_unit
    monkeypatch.delenv("STUDY_PILOT_MODE",raising=False)
    monkeypatch.delenv("STUDY_PUBLIC_ORIGIN",raising=False)
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("https://model.example","fake","fixture"))
    monkeypatch.setattr(knowledge_web,"_request",lambda *a,**kw:pytest.fail("Must not make a partial-unit request"))
    with pytest.raises(HTTPException,match="422"):
        suggest_unit({i:"a"*1800 for i in range(1,5)})


def test_hosted_private_suggestion_opt_in_budget_and_review(database,monkeypatch,tmp_path):
    import json
    from copy import deepcopy
    from threading import Event,Lock
    from concurrent.futures import ThreadPoolExecutor
    from fastapi.testclient import TestClient
    import knowledge_web
    from main import create_app
    from test_main import EDITOR_KEY
    from private_reading import MAX_SUGGESTIONS_DAILY
    private_env(monkeypatch,tmp_path)
    origin="https://pilot.example.test"
    monkeypatch.setenv("STUDY_PILOT_MODE","1")
    monkeypatch.setenv("STUDY_PUBLIC_ORIGIN",origin)
    monkeypatch.delenv("STUDY_HOSTED_PRIVATE_SUGGESTIONS",raising=False)
    monkeypatch.delenv("STUDY_LOCAL_TOKEN_PLAN_PROTOTYPE",raising=False)
    monkeypatch.setenv("STUDY_DRAFT_MODEL_URL","https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("STUDY_DRAFT_MODEL_ID","fake-model")
    monkeypatch.setenv("STUDY_DRAFT_MODEL_KEY","sk-fixture-only")
    def client():
        return TestClient(create_app(database),base_url=origin,headers={"Origin":origin})
    def guardian():
        c=client()
        assert c.post("/api/studio/login",json={"key":EDITOR_KEY}).status_code==200
        key=c.post("/api/studio/families").json()["key"]
        assert c.post(ROOT+"/login",json={"key":key}).status_code==200
        return c,key
    a,key=guardian()
    sibling=client()
    assert sibling.post(ROOT+"/login",json={"key":key}).status_code==200
    b,_=guardian()
    file=pdf_bytes(["The room has a blue chair.","The book is on the table.","The child reads the book."])
    def upload(c):
        response=c.post(ROOT+"/library/readers",data={"title":"PRIVATE TITLE","rights":"true"},
                        files={"file":("private-name.pdf",file,"application/pdf")})
        assert response.status_code==201,response.text
        return response.json()
    row=upload(a)
    b_row=upload(b)
    rid=row["id"]
    route=f"{ROOT}/library/readers/{rid}/suggestions"
    cap=ROOT+"/library/readers/suggestion-capability"
    payload={"first_page":1,"last_page":3,"consent":True,"scope":"hosted"}
    calls=[]
    lock=Lock()
    started=Event()
    release=Event()
    template={"objective":"Describe classroom locations and reading.",
        "understanding":{"page":2,"question":"Where is the book?","correct":"On the table","alternate":"Under the chair","evidence":"book is on the table"},
        "homework":{"page":3,"question":"What does the child do?","correct":"Reads a book","alternate":"Runs outside","evidence":"child reads the book"}}
    def request(url,accept,headers,*,body,timeout):
        assert url=="https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"
        payload=json.loads(body)
        refs=json.loads(payload["messages"][-1]["content"])
        assert set(refs)=={"pages"}
        assert refs["pages"]==[
            {"page":1,"text":"The room has a blue chair."},
            {"page":2,"text":"The book is on the table."},
            {"page":3,"text":"The child reads the book."}]
        assert "PRIVATE TITLE" not in body.decode() and str(rid) not in body.decode()
        assert payload["max_tokens"]==900 and timeout==35
        with lock:
            calls.append(refs)
            n=len(calls)
        answer=deepcopy(template)
        if n==1:
            started.set()
            assert release.wait(10)
        if n==2:
            answer["homework"]["evidence"]="Invented fact"
        return json.dumps({"choices":[{"message":{"content":json.dumps(answer)}}]}).encode(),"application/json","utf-8"
    monkeypatch.setattr(knowledge_web,"_request",request)
    assert a.get(cap).json()["available"] is False
    assert a.post(route,json=payload).status_code==503
    monkeypatch.setenv("STUDY_HOSTED_PRIVATE_SUGGESTIONS","1")
    capdata=a.get(cap).json()
    assert capdata["scope"]=="hosted" and capdata["available"] is True and capdata["daily_limit"]==MAX_SUGGESTIONS_DAILY
    assert b.post(route,json=payload).status_code==404
    assert a.post(route,json={**payload,"consent":False}).status_code==403
    assert a.post(route,json={k:v for k,v in payload.items() if k!="scope"}).status_code==403
    assert a.post(route,json={**payload,"scope":"local"}).status_code==403
    assert a.post(route,json=payload,headers={"Origin":"https://another.example.test"}).status_code==403
    monkeypatch.setenv("STUDY_DRAFT_MODEL_KEY","sk-sp-fixture")
    assert a.post(route,json=payload).status_code==503
    monkeypatch.setenv("STUDY_DRAFT_MODEL_KEY","sk-fixture-only")
    monkeypatch.setenv("STUDY_DRAFT_MODEL_URL","https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    assert a.post(route,json=payload).status_code==503
    monkeypatch.setenv("STUDY_DRAFT_MODEL_URL","https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.setenv("STUDY_LOCAL_TOKEN_PLAN_PROTOTYPE","1")
    assert a.post(route,json=payload).status_code==503
    monkeypatch.delenv("STUDY_LOCAL_TOKEN_PLAN_PROTOTYPE")
    assert not calls
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM family_reader_suggestion_requests").fetchone()["n"]==0
    # A second session using the same family must not start another provider
    # request while the first is running.
    with ThreadPoolExecutor(max_workers=1) as pool:
        pending=pool.submit(a.post,route,json=payload)
        try:
            assert started.wait(10)
            assert sibling.post(route,json=payload).status_code==429
        finally:
            release.set()
        valid=pending.result(timeout=10)
    assert valid.status_code==200,valid.text
    assert valid.json()["suggestion"]==template and valid.json()["requires_review"] is True
    # Invalid output still costs one attempt, and cap is shared across sessions.
    assert sibling.post(route,json=payload).status_code==502
    assert a.post(route,json=payload).status_code==200
    assert sibling.post(route,json=payload).status_code==429
    assert len(calls)==3
    assert b.post(f"{ROOT}/library/readers/{b_row['id']}/suggestions",json=payload).status_code==200
    assert len(calls)==4
    assert a.get(ROOT+"/authoring-jobs").json()["jobs"]==[]
    assert not any(c.get("private") for c in a.get(ROOT+"/courses").json())
    # Ledger persists across app instances and stores only quota timestamps;
    # after the rolling window an attempt no longer consumes today's budget.
    with database.transaction() as db:
        rows=db.execute("SELECT * FROM family_reader_suggestion_requests ORDER BY requested_at").fetchall()
        assert len(rows)==4 and all(row["finished_at"] for row in rows)
        assert set(rows[0])=={"id","family_id","requested_at","lease_until","finished_at"}
        db.execute("UPDATE family_reader_suggestion_requests SET requested_at=now()-interval '25 hours' WHERE id=%s",(rows[0]["id"],))
    assert sibling.post(route,json=payload).status_code==200
    assert len(calls)==5


def test_hosted_suggestion_config_rejects_invalid_origin(monkeypatch):
    import private_reading
    import ai_draft
    monkeypatch.setenv("STUDY_PILOT_MODE","1")
    monkeypatch.setenv("STUDY_HOSTED_PRIVATE_SUGGESTIONS","1")
    monkeypatch.delenv("STUDY_LOCAL_TOKEN_PLAN_PROTOTYPE",raising=False)
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("https://model.example.com/v1","fixture","sk-app-fixture"))
    for origin in ("","http://pilot.example.com","https://127.0.0.1","https://localhost.",
                   "https://192.168.1.2","https://pilot.internal","https://pilot.example.com/path",
                   "https://user:secret@pilot.example.com","https://pilot.example.com?q=bad"):
        monkeypatch.setenv("STUDY_PUBLIC_ORIGIN",origin)
        assert private_reading.private_suggestion_config() is None
    monkeypatch.setenv("STUDY_PUBLIC_ORIGIN","https://pilot.example.com")
    assert private_reading.private_suggestion_config()[0]=="hosted"
