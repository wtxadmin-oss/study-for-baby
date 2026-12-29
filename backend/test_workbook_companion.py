"""Real family queue, pinned pair and ungraded original activity; synthetic PDFs."""
from uuid import uuid4
from copy import deepcopy
from test_main import database
from test_private_reading import private_env,pdf_bytes
from test_family_library import guardian_client
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from reader_storage import revision_path
from family import COOKIE,digest
from analytics import classify

ROOT="/api/family"


def fixture(a):
    def upload(title,lines):
        data=pdf_bytes(lines)
        res=a.post(ROOT+"/library/readers",data={"title":title,"rights":"true"},
                   files={"file":("synthetic.pdf",data,"application/pdf")})
        assert res.status_code==201,res.text
        return res.json(),data
    pupil,pupil_data=upload("Synthetic pupil",["Unit 1 Our new school","The book is on the table."])
    workbook,workbook_data=upload("Synthetic workbook",["Unit 1 Our new school","2 Draw a chair."])
    def role(reader,isbn):
        return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                "first_page":1,"last_page":2,"printed_first_page":6,
                "coverage":"guardian_reviewed_full","confirm_reviewed":True}
    body={"unit_number":1,"unit_title":"Our new school","pupil_book":role(pupil,"9781009810029"),
          "activity_book":role(workbook,"9781009810081")}
    r=a.post(ROOT+"/library/unit-sources",json=body)
    assert r.status_code==201,r.text
    pair=r.json()
    brief={"request_id":str(uuid4()),"manifest_id":pair["id"],"objective":"Learn classroom objects.",
           "understanding":{"page":2,"question":"Where is the book?","correct":"On the table","alternate":"Under the chair","evidence":"book is on the table"},
           "workbook":{"page":2,"printed_page":7,"label":"2 Draw a chair.","hint":"Think about its four legs.","confirm_reviewed":True},
           "confirm_reviewed":True}
    return pair,brief,pupil,workbook,workbook_data,body


def test_original_workbook_companion_keeps_reading_evidence_and_pinned_revision(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a,b=guardian_client(database),guardian_client(database)
    pair,brief,pupil,workbook,workbook_bytes,body=fixture(a)
    url=ROOT+"/paired-reader-authoring-jobs"
    assert b.post(url,json=brief).status_code==404
    assert a.post(url,json={**brief,"workbook":{**brief["workbook"],"page":1}}).status_code==422
    assert a.post(url,json={**brief,"workbook":{**brief["workbook"],"label":"2 Draw a dog."}}).status_code==422
    assert a.post(url,json={**brief,"workbook":{**brief["workbook"],"confirm_reviewed":False}}).status_code==422
    partial=a.post(ROOT+"/library/unit-sources",json={**body,"activity_book":None}).json()
    assert a.post(url,json={**brief,"manifest_id":partial["id"]}).status_code==422
    queued=a.post(url,json=brief)
    assert queued.status_code==202,queued.text
    assert a.post(url,json=brief).json()==queued.json()
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    assert [s["kind"] for s in result["draft"]["workflow"]]==["reading","reading","comprehension","workbook"]
    last=result["draft"]["workflow"][-1]
    assert last["reader_sha"]==workbook["sha256"] and last["reader_id"]=="family-workbook" and last["reader_page"]==2
    assert last["options"]==[] and last["correct_option_id"] is None and last["competency_id"] is None
    assert last["workbook_hint"]==brief["workbook"]["hint"] and last["printed_page"]==7
    from curriculum import Draft,validate_course_template
    forged=deepcopy(result["draft"])
    forged["workflow"][-1]["reader_sha"]=pupil["sha256"]
    import pytest
    with pytest.raises(ValueError):
        Draft.model_validate(forged)
    queue.succeed(job,result,[])
    approve=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",
                         (digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    path=revision_path(workbook["sha256"],owner)
    path.unlink()
    assert a.post(approve).status_code==409
    path.write_bytes(workbook_bytes)
    approved=a.post(approve)
    assert approved.status_code==200,approved.text
    assert approved.json()==a.post(approve).json()
    course=approved.json()["course_id"]
    def start(label):
        learner=a.post(ROOT+"/learners",json={"label":label,"consent":True}).json()["id"]
        learner_path=ROOT+"/learners/"+learner
        r=a.post(learner_path+"/classrooms",json={"course_id":course})
        assert r.status_code==201,r.text
        return learner_path,r.json()
    def current(room):
        return "/api/classrooms/"+room["session_id"]
    def submit(room,kind,choice=None,event_id=None):
        body={"event_id":event_id or str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice is not None:
            body["choice"]=choice
        r=a.post(current(room)+"/events",json=body)
        assert r.status_code==200,r.text
        return r.json()
    def read_to_workbook(room,answer="choice-b"):
        room=submit(room,"continue")
        assert room["activity"]["reader_page"]==2
        page=a.get(current(room)+"/reader-page/2")
        assert page.status_code==200 and page.content.startswith(b"\x89PNG")
        assert a.get(current(room)+"/workbook-page/2").status_code==404
        room=submit(room,"continue")
        assert room["workbook_course"] and room["phase"]=="w-understanding"
        room=submit(room,"picture",answer) if answer else submit(room,"comprehension_skip")
        assert room["phase"]=="w-workbook"
        return room,page.content
    learner,room=start("Attempted workbook")
    room,pupil_page=read_to_workbook(room)
    base=current(room)
    display=a.get(base+"/workbook-page/2")
    assert display.status_code==200 and display.content!=pupil_page and "no-store" in display.headers["cache-control"]
    assert a.get(base+"/workbook-page/1").status_code==404
    assert a.get(base+"/reader-page/2").status_code==404
    assert b.get(base+"/workbook-page/2").status_code==404
    assert a.get(base+"/reader-review/w-understanding").content==pupil_page
    assert a.get(base).json()==room and room["activity"]["reader_sha"]==workbook["sha256"]
    assert a.get(base+"/narration/w-workbook").status_code==404
    assert a.post(base+"/events",json={"event_id":str(uuid4()),"activity_id":"w-workbook","kind":"picture","choice":"choice-a"}).status_code==409
    eid=str(uuid4())
    ended=submit(room,"workbook_attempt",event_id=eid)
    assert submit(room,"workbook_attempt",event_id=eid)==ended
    assert ended["phase"]=="done" and ended["evidence"][-1]["result"]=="workbook_attempted"
    assert classify("workbook_attempted")=="observation"
    progress=a.get(learner+"/progress").json()
    assert len(progress["reviews"])==2 and any(e["result"]=="comprehension_other" for e in progress["evidence"])
    assert not any(e["result"]=="exercise_correct" for e in progress["evidence"])
    assert a.get(base+"/workbook-page/2").status_code==404

    # A new revision cannot replace the exact old workbook, and only that
    # segment is unverified if old bytes are absent at commit.
    new=a.post(ROOT+"/library/readers",data={"title":"Replacement workbook","rights":"true"},
               files={"file":("new.pdf",pdf_bytes(["Unit 1 Our new school","2 Draw a table."]),"application/pdf")}).json()
    assert new["sha256"]!=workbook["sha256"]
    failed,room=start("Unavailable")
    room,_=read_to_workbook(room,"choice-a")
    path.unlink()
    assert a.get(current(room)+"/workbook-page/2").status_code==409
    ended=submit(room,"workbook_attempt") # stale browser must not report available
    assert ended["result"]=="workbook_unavailable"
    assert [e["result"] for e in ended["evidence"]][-2:]==["comprehension_correct","workbook_unavailable"]
    assert len(a.get(failed+"/progress").json()["reviews"])==2
    path.write_bytes(workbook_bytes)
    unscored,room=start("No reading score")
    room,_=read_to_workbook(room,None)
    ended=submit(room,"workbook_attempt")
    assert [e["result"] for e in ended["evidence"]][-2:]==["comprehension_unverified","workbook_attempted"]
    assert a.get(unscored+"/progress").json()["reviews"]==[]


def test_ordered_workbook_activities_have_independent_progress(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a=guardian_client(database)
    _,brief,pupil,_,_,body=fixture(a)
    contents=pdf_bytes(["Unit 1 Our new school","2 Draw a chair. 3 Count the pencils.",
                        "4 Color the book."])
    uploaded=a.post(ROOT+"/library/readers",data={"title":"Synthetic multi workbook","rights":"true"},
                    files={"file":("multi.pdf",contents,"application/pdf")}).json()
    body["activity_book"]={**body["activity_book"],"reader_id":uploaded["id"],"last_page":3}
    pair=a.post(ROOT+"/library/unit-sources",json=body).json()
    first=brief.pop("workbook")
    second={**first,"label":"3 Count the pencils.","hint":"Point to each pencil."}
    last={**first,"page":3,"printed_page":8,"label":"4 Color the book.","hint":"Pick a color."}
    exercises=[first,second,last]
    brief.update(manifest_id=pair["id"],workbook_exercises=exercises)
    url=ROOT+"/paired-reader-authoring-jobs"
    for invalid in ([second,first,last],[first,first,last],[first,last,second],
                    [first,{**second,"label":"Count the pencils."},second],
                    [first,{**last,"page":2}],[first]*13):
        assert a.post(url,json={**brief,"workbook_exercises":invalid}).status_code==422
    assert a.post(url,json={**brief,"workbook":first}).status_code==422
    queued=a.post(url,json=brief)
    assert queued.status_code==202,queued.text
    assert a.post(url,json=brief).json()==queued.json()
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    steps=result["draft"]["workflow"]
    assert [x["id"] for x in steps][-3:]==["w-workbook-1","w-workbook-2","w-workbook-3"]
    assert [x["reader_page"] for x in steps][-3:]==[2,2,3]
    assert all(x["correct_option_id"] is None and not x["options"] for x in steps[-3:])
    queue.succeed(job,result,[])
    approved=a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve")
    assert approved.status_code==200,approved.text
    learner=a.post(ROOT+"/learners",json={"label":"Synthetic multi","consent":True}).json()["id"]
    root=ROOT+"/learners/"+learner
    def start():
        r=a.post(root+"/classrooms",json={"course_id":approved.json()["course_id"]})
        assert r.status_code==201,r.text
        return r.json()
    def event(room,kind,choice=None,eid=None):
        body={"event_id":eid or str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice:body["choice"]=choice
        r=a.post("/api/classrooms/"+room["session_id"]+"/events",json=body)
        assert r.status_code==200,r.text
        return r.json()
    room=start()
    room=event(room,"continue")
    room=event(room,"continue")
    room=event(room,"picture","choice-a")
    assert room["phase"]=="w-workbook-1"
    assert room["workbook_progress"]=={"total":3,"index":1,"attempted":0,"unverified":0}
    base="/api/classrooms/"+room["session_id"]
    shared_page=a.get(base+"/workbook-page/2").content
    assert shared_page.startswith(b"\x89PNG") and a.get(base+"/workbook-page/3").status_code==404
    first_room=room
    eid=str(uuid4())
    room=event(room,"workbook_attempt",eid=eid)
    assert room["phase"]=="w-workbook-2" and room["activity"]["workbook_hint"]==second["hint"]
    assert a.get(base+"/workbook-page/2").content==shared_page
    assert a.get(base).json()==room
    assert event(first_room,"workbook_attempt",eid=eid)==room
    assert a.post(base+"/events",json={"event_id":str(uuid4()),"activity_id":"w-workbook-1","kind":"workbook_attempt"}).status_code==409
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",
                         (digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    path=revision_path(uploaded["sha256"],owner)
    path.unlink()
    assert a.get(base+"/workbook-page/2").status_code==409
    room=event(room,"workbook_attempt")
    assert room["phase"]=="w-workbook-3" and room["result"]=="workbook_unavailable"
    path.write_bytes(contents)
    assert a.get(base+"/workbook-page/2").status_code==404
    assert a.get(base+"/workbook-page/3").status_code==200
    room=event(room,"workbook_attempt")
    assert room["phase"]=="done"
    assert room["workbook_progress"]=={"total":3,"index":None,"attempted":2,"unverified":1}
    assert [e["result"] for e in room["evidence"]][-4:]==["comprehension_correct","workbook_attempted","workbook_unavailable","workbook_attempted"]
    original=a.get(root+"/classrooms").json()["rooms"][0]
    assert original["workbook_attempted"]==2 and original["workbook_unverified"]==1
    progress=a.get(root+"/progress").json()
    assert len(progress["reviews"])==2
    due=progress["reviews"][0]
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(due["id"],))
    retake=a.post(root+"/reviews/"+due["id"]).json()
    assert retake["course"]["version"]==room["course"]["version"]
    retake=event(retake,"continue");retake=event(retake,"continue")
    retake=event(retake,"comprehension_skip")
    retake=event(retake,"workbook_attempt");retake=event(retake,"workbook_skip");retake=event(retake,"workbook_attempt")
    assert retake["phase"]=="done"
    progress=a.get(root+"/progress").json()
    assert len(progress["reviews"])==1
    historical=progress["completed_reviews"][0]
    assert historical["id"]==due["id"] and historical["status"]=="ended_unverified"
    assert historical["workbook_attempted"]==2 and historical["workbook_unverified"]==1
