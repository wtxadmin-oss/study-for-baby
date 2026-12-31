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


def paired(a, *, scanned=False, listening=False):
    _,brief,_,workbook,_,body=fixture(a)
    lines=["Unit 1 Our new school","The book is on the table. 1 Circle the book. 2 Draw a chair. 3 Listen and point."]
    text_lines=["The book is on the table.","1 Circle the book.","2 Draw a chair.","3 Listen and point."]
    if listening:
        text_lines=["The book is on the table. Track 1.01.","1 Circle the book.","2 1.07 Listen and point.","3 1.08 Listen and draw."]
        lines[1]=" ".join(text_lines)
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
    if listening:
        second={**first,"label":"2 1.07 Listen and point.","hint":"Listen carefully.","audio":{"track_label":"1.07","media_id":None}}
        third={**first,"label":"3 1.08 Listen and draw.","hint":"Listen, then draw.","audio":{"track_label":"1.08","media_id":None}}
    brief.update(manifest_id=pair["id"],pupil_exercises=[first,second,third] if listening else [first,second])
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


def test_original_pupil_listening_distinct_track_and_source_evidence(database,monkeypatch,tmp_path):
    from hashlib import sha256
    from uuid import UUID
    from family_media import object_path
    from test_workbook_audio import wav_bytes
    private_env(monkeypatch,tmp_path)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    a,b=guardian_client(database),guardian_client(database)
    pair,brief,pupil,workbook,_=paired(a,listening=True)
    reading,exact,foreign=wav_bytes(400),wav_bytes(800),wav_bytes(1200)
    def upload(client,data):
        r=client.post(ROOT+"/library/media",files={"file":("same-name.wav",data,"audio/wav")})
        assert r.status_code==201,r.text
        return r.json()["id"]
    read_id,activity_id,foreign_id=upload(a,reading),upload(a,exact),upload(b,foreign)
    brief["pupil_audio"]=[{"page":2,"track_label":"1.01","media_id":read_id}]
    first,second,third=brief["pupil_exercises"]
    second["audio"]["media_id"]=foreign_id
    assert a.post(QUEUE,json=brief).status_code==404
    second["audio"]["media_id"]=activity_id
    for wrong in ("1.01","1.08","2","1.0","Track 1.07"):
        second["audio"]["track_label"]=wrong
        assert a.post(QUEUE,json=brief).status_code==422,wrong
    second["audio"]["track_label"]="1.07"
    bad=deepcopy(brief);del bad["pupil_exercises"][1]["audio"]
    assert a.post(QUEUE,json=bad).status_code==422
    draft=draft_from(brief)
    draft["pupil_exercises"]=[{k:v for k,v in e.items() if k!="confirm_reviewed"}|{"scan_region":None} for e in brief["pupil_exercises"]]
    save_url=ROOT+"/library/unit-sources/"+pair["id"]+"/draft"
    packet={"manifest_digest":pair["digest"],"expected_revision":0,"draft":draft}
    saved=a.put(save_url,json=packet)
    assert saved.status_code==200,saved.text
    assert saved.json()["draft"]["pupil_exercises"]==draft["pupil_exercises"]
    assert a.put(save_url,json=packet).json()==saved.json()
    bad=deepcopy(draft);bad["pupil_exercises"][1]["audio"]["media_id"]=foreign_id
    assert a.put(save_url,json={**packet,"expected_revision":1,"draft":bad}).status_code==404
    accepted=a.post(QUEUE,json=brief)
    assert accepted.status_code==202,accepted.text
    assert a.post(QUEUE,json=brief).json()==accepted.json()
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    source=job["request"]["source"]
    assert source["pupil_audio_pins"]["w-read-2"]["sha256"]==sha256(reading).hexdigest()
    assert source["pupil_activity_audio_pins"]=={"w-pupil-activity-2":{"track_label":"1.07","media_id":activity_id,
        "sha256":sha256(exact).hexdigest(),"mime":"audio/wav","size":len(exact)}}
    forged=deepcopy(job["request"]);forged["source"]["pupil_activity_audio_pins"]["w-pupil-activity-1"]=forged["source"]["pupil_activity_audio_pins"]["w-pupil-activity-2"]
    with pytest.raises(HTTPException):prepare_family(forged)
    queue.succeed(job,prepare_family(job["request"]),[])
    approve=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    leaf=object_path(owner,UUID(activity_id));leaf.write_bytes(foreign)
    assert a.post(approve).status_code==409
    leaf.write_bytes(exact)
    approved=a.post(approve)
    assert approved.status_code==200,approved.text
    course=approved.json()["course_id"]
    child=a.post(ROOT+"/learners",json={"label":"Synthetic pupil listening","consent":True}).json()["id"]
    path=ROOT+"/learners/"+child
    unit_path=path+"/unit-classrooms"
    selection={"manifest_id":pair["id"],"course_id":course,"version":approved.json()["version"]}
    def release_status():
        r=a.post(ROOT+"/library/discover",json={"query":"Power Up 第二版 Level 1 Unit 1"})
        assert r.status_code==200,r.text
        return next(c["status"] for u in r.json()["local_units"] if u["manifest_id"]==pair["id"] for c in u["courses"])
    assert release_status()=="available_partial"
    def start():
        r=a.post(path+"/classrooms",json={"course_id":course})
        assert r.status_code==201,r.text
        return r.json()
    def url(room):return "/api/classrooms/"+room["session_id"]
    def event(room,kind,*,expected=200,eid=None,choice=None):
        payload={"event_id":eid or str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        r=a.post(url(room)+"/events",json=payload)
        assert r.status_code==expected,r.text
        return r.json()
    def reach():
        room=event(start(),"continue")
        assert a.get(url(room)+"/pupil-audio/w-read-2").content==reading
        assert a.get(url(room)+"/pupil-activity-audio/w-pupil-activity-2").status_code==404
        room=event(room,"pupil_audio_played")
        room=event(room,"continue")
        event(room,"pupil_activity_audio_played",expected=409)
        return event(room,"pupil_activity_attempt")
    room=reach()
    assert room["phase"]=="w-pupil-activity-2"
    audio_url=url(room)+"/pupil-activity-audio/w-pupil-activity-2"
    assert room["activity"]["pupil_activity_audio"]=={"track_label":"1.07","available":True,"played":False}
    assert activity_id not in str(room) and read_id not in str(room)
    assert a.get(audio_url).content==exact and "no-store" in a.get(audio_url).headers["cache-control"]
    part=a.get(audio_url,headers={"Range":"bytes=0-43"})
    assert part.status_code==206 and part.content==exact[:44]
    assert b.get(audio_url).status_code==404
    assert a.get(url(room)+"/workbook-audio/w-pupil-activity-2").status_code==404
    assert a.get(url(room)+"/pupil-audio/w-read-2").status_code==404
    assert a.get(url(room)+"/pupil-activity-audio/w-pupil-activity-3").status_code==404
    event(room,"pupil_activity_attempt",expected=409)
    event(room,"pupil_activity_audio_played",choice="choice-a",expected=422)
    eid=str(uuid4());seen=event(room,"pupil_activity_audio_played",eid=eid)
    assert seen["phase"]==room["phase"] and seen["activity"]["pupil_activity_audio"]["played"]
    assert seen["evidence"][-1]=={"stage":room["phase"],"result":"pupil_activity_audio_completed"}
    assert classify("pupil_activity_audio_completed")=="observation"
    assert event(room,"pupil_activity_audio_played",eid=eid)==seen
    assert event(seen,"pupil_activity_audio_played")==seen
    assert a.get(url(seen)).json()==seen
    next_room=event(seen,"pupil_activity_attempt")
    assert next_room["phase"]=="w-pupil-activity-3"
    assert next_room["activity"]["pupil_activity_audio"]=={"track_label":"1.08","available":False,"played":False}
    event(next_room,"pupil_activity_audio_played",expected=409)
    next_room=event(next_room,"pupil_activity_skip")
    assert next_room["phase"]=="w-understanding"
    done=event(event(next_room,"picture",choice="choice-a"),"workbook_attempt")
    assert done["phase"]=="done"
    assert done["pupil_activity_progress"]=={"total":3,"index":None,"attempted":2,"unverified":1,"audio_played":1}
    metrics=a.get(path+"/classrooms").json()["rooms"][0]["unit_progress"]
    assert metrics["pupil_activities"]=={"total":3,"attempted":2,"unverified":1,"audio_played":1}
    assert metrics["reading"]["audio_played"]==1 and metrics["workbook"]["audio_played"]==0
    assert metrics["understanding"]["correct"]==1
    room=event(reach(),"pupil_activity_audio_played")
    leaf.write_bytes(foreign)
    try:
        assert a.get(url(room)+"/pupil-activity-audio/w-pupil-activity-2").status_code==409
        refreshed=a.get(url(room)).json()
        assert not refreshed["activity"]["pupil_activity_audio"]["available"] and not refreshed["activity"]["pupil_activity_audio"]["played"]
        event(refreshed,"pupil_activity_audio_played",expected=409)
        assert event(refreshed,"pupil_activity_attempt")["result"]=="pupil_activity_unavailable"
    finally:leaf.write_bytes(exact)
    # Named unit entry permits explicit recovery of a positively absent
    # track on an existing room, but forbids new starts and ambiguous tamper.
    fresh=a.post(ROOT+"/learners",json={"label":"Synthetic unit resume","consent":True}).json()["id"]
    unit_path=ROOT+"/learners/"+fresh+"/unit-classrooms"
    launched=a.post(unit_path,json=selection)
    assert launched.status_code==201,launched.text
    room=launched.json()
    sid=room["session_id"]
    def status():
        return next(r["status"] for r in a.get(unit_path,params={"manifest_id":pair["id"]}).json()["rooms"] if r["session_id"]==sid)
    assert status()=="available_partial"
    leaf.unlink()
    try:
        assert release_status()=="source_unavailable" and status()=="resume_audio_missing"
        sibling=a.post(ROOT+"/learners",json={"label":"Synthetic sibling","consent":True}).json()["id"]
        assert a.post(ROOT+"/learners/"+sibling+"/unit-classrooms",json=selection).status_code==409
        resumed=a.post(unit_path+"/"+sid+"/resume",json=selection)
        assert resumed.status_code==200,resumed.text
        assert resumed.json()["session_id"]==sid and resumed.json()["evidence"]==room["evidence"]
        leaf.write_bytes(foreign)
        assert status()=="source_unavailable" and a.post(unit_path+"/"+sid+"/resume",json=selection).status_code==409
    finally:leaf.write_bytes(exact)


def test_scanned_pupil_listening_requires_area_and_exact_reviewed_locator(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a=guardian_client(database)
    _,brief,_,_,_=paired(a,scanned=True,listening=True)
    item=brief["pupil_exercises"][1]
    brief["pupil_exercises"]=[item]
    assert a.post(QUEUE,json=brief).status_code==422
    item["scan_region"]={"left":100,"top":100,"right":900,"bottom":400}
    item["audio"]["track_label"]="1.01"
    assert a.post(QUEUE,json=brief).status_code==422
    item["audio"]["track_label"]="1.07"
    r=a.post(QUEUE,json=brief)
    assert r.status_code==202,r.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    assert result["source"]["pupil_exercises"][0]["audio"]["track_label"]=="1.07"
    assert not result["source"].get("pupil_activity_audio_pins")
