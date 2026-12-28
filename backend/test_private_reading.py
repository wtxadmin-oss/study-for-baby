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
        "homework":{"page":3,"question":"What does the child do?","correct":"Reads a book","alternate":"Runs outside","evidence":"child reads the book"}}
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
    for step in steps:
        response=a.post(f"/api/classrooms/{sid}/events",json={"event_id":str(uuid4()),"step_id":"S04",
            "activity_id":room["phase"],"kind":"continue" if step["kind"]=="reading" else "picture",
            **({} if step["kind"]=="reading" else {"choice":step["correct_option_id"]})})
        assert response.status_code==200,response.text
        room=response.json()
    assert room["phase"]=="done"
    assert [e["result"] for e in room["evidence"]]==["reading_viewed","reading_viewed","comprehension_correct","reading_viewed","exercise_correct"]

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
