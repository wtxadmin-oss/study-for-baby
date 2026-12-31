"""Original pupil-book activities are not workbook homework or scored checks."""
from copy import deepcopy
from io import BytesIO
from pypdf import PdfWriter
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from analytics import classify
from authoring_queue import AuthoringQueue
from curriculum import Draft, validate_course_template
from family import COOKIE, digest
from family_authoring import prepare_family
from main import create_app
from reader_storage import revision_path
from test_family_library import guardian_client
from test_main import database
from test_private_reading import pdf_bytes, private_env
from test_reader_ocr import scan_pdf_bytes
from test_paired_drafts import draft_from
from test_workbook_companion import fixture
from test_workbook_candidates import workbook_pdf

ROOT="/api/family"
QUEUE=ROOT+"/paired-reader-authoring-jobs"


def paired(a, *, scanned=False):
    _,brief,_,workbook,_,body=fixture(a)
    lines=["Unit 1 Our new school","The book is on the table. 1 Circle the book. 2 Draw a chair. 3 Listen and point."]
    text_lines=["The book is on the table.","1 Circle the book.","2 Draw a chair.","3 Listen and point."]
    if scanned:
        writer=PdfWriter()
        writer.append(BytesIO(pdf_bytes([lines[0]])))
        writer.append(BytesIO(scan_pdf_bytes(["\n".join(text_lines)])))
        output=BytesIO();writer.write(output);raw=output.getvalue()
    else:
        raw=workbook_pdf([[lines[0]],text_lines])
    response=a.post(ROOT+"/library/readers",data={"title":"Synthetic pupil activities","rights":"true"},
                 files={"file":("pupil.pdf",raw,"application/pdf")})
    assert response.status_code==201,response.text
    pupil=response.json()
    if scanned:
        assert a.put(ROOT+"/library/readers/"+pupil["id"]+"/scan-text/2",json={"text":lines[1],"confirm":True}).status_code==200
    body["pupil_book"]["reader_id"]=pupil["id"]
    response=a.post(ROOT+"/library/unit-sources",json=body)
    assert response.status_code==201,response.text
    pair=response.json()
    first={"page":2,"printed_page":7,"label":"1 Circle the book.","hint":"Find the book first.","confirm_reviewed":True}
    second={**first,"label":"2 Draw a chair.","hint":"Draw a seat."}
    brief.update(manifest_id=pair["id"],pupil_exercises=[first,second])
    return pair,brief,pupil,workbook,raw


def test_pupil_activities_distinct_source_phase_progress_and_draft(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a,b=guardian_client(database),guardian_client(database)
    pair,brief,pupil,workbook,raw=paired(a)
    path=ROOT+"/library/unit-sources/"+pair["id"]+"/draft"
    first,second=brief["pupil_exercises"]
    preview=a.get(ROOT+"/library/unit-sources/"+pair["id"]+"/local-prep-preview",params={"manifest_digest":pair["digest"]})
    assert preview.status_code==200
    pupils=preview.json()["pupil_activities"]
    assert pupils["source_sha256"]==pupil["sha256"]
    assert [c["label"] for c in pupils["pages"][1]["candidates"]]==[first["label"],second["label"],"3 Listen and point."]
    assert pupils["pages"][1]["candidates"][-1]["audio_may_be_required"] is True
    assert b.get(ROOT+"/library/unit-sources/"+pair["id"]+"/local-prep-preview",params={"manifest_digest":pair["digest"]}).status_code==404
    draft=draft_from(brief)
    draft["pupil_exercises"]=[{k:v for k,v in e.items() if k!="confirm_reviewed"}|{"scan_region":None} for e in (first,second)]
    saved=a.put(path,json={"manifest_digest":pair["digest"],"expected_revision":0,"draft":draft})
    assert saved.status_code==200,saved.text
    assert saved.json()["draft"]==draft and a.get(path).json()==saved.json()
    assert b.get(path).status_code==404
    assert a.put(path,json={"manifest_digest":pair["digest"],"expected_revision":1,"draft":{**draft,
        "pupil_exercises":[{**draft["pupil_exercises"][0],"confirm_reviewed":True}]}}).status_code==422
    for items in ([second,first],[first,first],[{**first,"page":1}],[{**first,"label":"2 Draw a dog."}],
                  [{**first,"confirm_reviewed":False}],[{**first,"label":"3 Listen and point."}],
                  [{**first,"audio":{"track_label":"1.01"}}],[first]*13,
                  [{**first,"scan_region":{"left":10,"top":10,"right":90,"bottom":90}}]):
        assert a.post(QUEUE,json={**brief,"pupil_exercises":items}).status_code==422,items
    assert b.post(QUEUE,json=brief).status_code==404
    accepted=a.post(QUEUE,json=brief)
    assert accepted.status_code==202,accepted.text
    assert a.post(QUEUE,json=brief).json()==accepted.json()
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    steps=result["draft"]["workflow"]
    assert [s["id"] for s in steps]==["w-read-1","w-read-2","w-pupil-activity-1","w-pupil-activity-2","w-understanding","w-workbook"]
    assert all(s["reader_sha"]==pupil["sha256"] and s["reader_id"]=="family-pupil-activity" and s["kind"]=="pupil_activity"
               and s["options"]==[] and s["correct_option_id"] is None and s["competency_id"] is None for s in steps[2:4])
    assert steps[-1]["reader_sha"]==workbook["sha256"]
    forged=deepcopy(result["draft"])
    forged["workflow"][2]["reader_sha"]=workbook["sha256"]
    with pytest.raises(ValueError):Draft.model_validate(forged)
    forged=deepcopy(result["draft"])
    forged["workflow"][2],forged["workflow"][4]=forged["workflow"][4],forged["workflow"][2]
    with pytest.raises(ValueError):Draft.model_validate(forged)
    with pytest.raises(HTTPException):validate_course_template("public-course",Draft.model_validate(result["draft"]))
    queue.succeed(job,result,[])
    approved=a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve")
    assert approved.status_code==200,approved.text
    learner=a.post(ROOT+"/learners",json={"label":"Synthetic pupil","consent":True}).json()["id"]
    learner_path=ROOT+"/learners/"+learner
    room=a.post(learner_path+"/classrooms",json={"course_id":approved.json()["course_id"]}).json()
    base="/api/classrooms/"+room["session_id"]
    def submit(kind,choice=None,client=a,expected=200):
        nonlocal room
        payload={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice: payload["choice"]=choice
        r=client.post(base+"/events",json=payload)
        assert r.status_code==expected,r.text
        if expected==200:room=r.json()
        return payload
    assert a.get(base+"/pupil-activity-page/2").status_code==404
    submit("continue")
    image=a.get(base+"/reader-page/2")
    assert image.status_code==200 and image.content.startswith(b"\x89PNG")
    submit("continue")
    assert room["phase"]=="w-pupil-activity-1"
    assert room["workbook_progress"]["attempted"]==0 and room["pupil_activity_progress"]["index"]==1
    assert a.get(base+"/pupil-activity-page/2").content==image.content
    assert a.get(base+"/reader-page/2").status_code==404
    assert a.get(base+"/workbook-page/2").status_code==404
    assert a.get(base+"/pupil-activity-page/1").status_code==404
    assert b.get(base+"/pupil-activity-page/2").status_code==404
    assert a.get(base+"/narration/w-pupil-activity-1").status_code==404
    submit("picture","choice-a",expected=409)
    submit("workbook_attempt",expected=409)
    submit("pupil_activity_attempt","choice-a",expected=422)
    payload=submit("pupil_activity_attempt")
    assert a.post(base+"/events",json=payload).json()==room
    assert room["pupil_activity_progress"]=={"total":2,"index":2,"attempted":1,"unverified":0}
    # Browser/server restart and stale source after first observed activity.
    reopened=TestClient(create_app(database))
    reopened.cookies.update(a.cookies)
    assert reopened.get(base).json()==room
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    file=revision_path(pupil["sha256"],owner)
    file.unlink()
    assert reopened.get(base+"/pupil-activity-page/2").status_code==409
    submit("pupil_activity_attempt",client=reopened)
    assert room["result"]=="pupil_activity_unavailable"
    file.write_bytes(raw)
    assert room["phase"]=="w-understanding"
    submit("picture","choice-a")
    assert room["phase"]=="w-workbook"
    assert a.get(base+"/pupil-activity-page/2").status_code==404
    submit("workbook_attempt")
    assert room["phase"]=="done"
    assert [e["result"] for e in room["evidence"]]==["reading_viewed","reading_viewed","pupil_activity_attempted",
        "pupil_activity_unavailable","comprehension_correct","workbook_attempted"]
    assert classify("pupil_activity_attempted")=="observation"
    assert classify("pupil_activity_unavailable")=="unverified"
    recent=a.get(learner_path+"/classrooms").json()["rooms"][0]["unit_progress"]
    assert recent["pupil_activities"]=={"total":2,"attempted":1,"unverified":1}
    assert recent["workbook"]["attempted"]==1 and recent["understanding"]["correct"]==1
    assert len(a.get(learner_path+"/progress").json()["reviews"])==2


def test_scanned_pupil_activity_requires_reviewed_text_and_region(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a=guardian_client(database)
    _,brief,pupil,_,_=paired(a,scanned=True)
    first,second=brief["pupil_exercises"]
    region={"left":30,"top":100,"right":850,"bottom":230}
    assert a.post(QUEUE,json={**brief,"pupil_exercises":[first]}).status_code==422
    assert a.post(QUEUE,json={**brief,"pupil_exercises":[{**first,"scan_region":region},{**second,"scan_region":region}]}).status_code==422
    reviewed={**first,"scan_region":region}
    resp=a.post(QUEUE,json={**brief,"pupil_exercises":[reviewed]})
    assert resp.status_code==202,resp.text
    # Later transcription edit cannot modify the pinned source or region.
    assert a.put(ROOT+"/library/readers/"+pupil["id"]+"/scan-text/2",json={"text":"The book is on the table. Updated scan.","confirm":True}).status_code==200
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    assert result["source"]["pupil_exercises"][0]["scan_region"]==region
    assert "Circle the book" in result["source"]["scan_texts"]["2"]
    queue.succeed(job,result,[])
    approved=a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve")
    assert approved.status_code==200,approved.text
    learner=a.post(ROOT+"/learners",json={"label":"Synthetic scan learner","consent":True}).json()["id"]
    room=a.post(ROOT+"/learners/"+learner+"/classrooms",json={"course_id":approved.json()["course_id"]}).json()
    base="/api/classrooms/"+room["session_id"]
    for phase in ("w-read-1","w-read-2"):
        r=a.post(base+"/events",json={"event_id":str(uuid4()),"activity_id":phase,"kind":"continue"})
        assert r.status_code==200,r.text
        room=r.json()
    assert room["phase"]=="w-pupil-activity-1" and room["activity"]["workbook_region"]==region
    assert a.get(base+"/pupil-activity-page/2").status_code==200
    r=a.post(base+"/events",json={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":"pupil_activity_skip"})
    assert r.status_code==200 and r.json()["result"]=="pupil_activity_unavailable"


def test_full_unit_separate_capacity_of_printed_activities(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a=guardian_client(database)
    _,brief,_,_,_,body=fixture(a)
    def upload(title,pages):
        r=a.post(ROOT+"/library/readers",data={"title":title,"rights":"true"},
            files={"file":("synthetic.pdf",workbook_pdf(pages),"application/pdf")})
        assert r.status_code==201,r.text
        return r.json()
    pupil=upload("Synthetic complete original",[
        (["Unit 1 Our new school"] if page==1 else [f"Example page {page}."])+
        ([f"{page} Draw the book."] if page<=12 else []) for page in range(1,41)])
    workbook=upload("Synthetic homework",[
        (["Unit 1 Our new school"] if page==1 else [])+[f"{page} Circle the chair."] for page in range(1,13)])
    body["pupil_book"].update(reader_id=pupil["id"],last_page=40)
    body["activity_book"].update(reader_id=workbook["id"],last_page=12)
    pair=a.post(ROOT+"/library/unit-sources",json=body)
    assert pair.status_code==201,pair.text
    brief.pop("workbook")
    brief.pop("understanding")
    exercises=[{"page":page,"printed_page":page+5,"label":f"{page} Draw the book.",
                "hint":"Draw slowly.","confirm_reviewed":True} for page in range(1,13)]
    homework=[{**e,"label":f"{e['page']} Circle the chair."} for e in exercises]
    checks=[{"page":page,"question":f"What example is on page {page}?","correct":str(page),"alternate":"Other",
             "evidence":f"Example page {page}."} for page in range(5,41,5)]
    brief.update(manifest_id=pair.json()["id"],understanding_checks=checks,workbook_exercises=homework,pupil_exercises=exercises)
    assert a.post(QUEUE,json=brief).status_code==202
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    steps=result["draft"]["workflow"]
    assert len(steps)==72
    assert [s["reader_page"] for s in steps if s["kind"]=="reading"]==list(range(1,41))
    assert [s["reader_page"] for s in steps if s["kind"]=="pupil_activity"]==list(range(1,13))
    assert [s["kind"] for s in steps[-12:]]==["workbook"]*12
    queue.succeed(job,result,[])
    assert a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve").status_code==200
