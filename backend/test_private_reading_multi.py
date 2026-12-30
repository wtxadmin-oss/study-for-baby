"""Multiple reviewed checks remain bound to the original unit, not generic quizzes."""
from copy import deepcopy
from uuid import uuid4

import pytest
from authoring_queue import AuthoringQueue
from curriculum import Draft,MAX_PRIVATE_READER_STEPS
from family_authoring import prepare_family
from test_family_library import guardian_client
from test_main import database
from test_private_reading import private_env,pdf_bytes
from test_workbook_companion import fixture

ROOT="/api/family"


def first_check():
    return {"page":1,"question":"What room is this?","correct":"School","alternate":"Garden","evidence":"Our new school"}


def third_check():
    return {"page":2,"question":"What is on the table?","correct":"Book","alternate":"Pencil","evidence":"book is on the table"}


def event(a,room,kind,**fields):
    response=a.post("/api/classrooms/"+room["session_id"]+"/events",json={
        "event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind,**fields})
    assert response.status_code==200,response.text
    return response.json()


def test_multiple_paired_checks_are_independent_and_reviewed(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a,b=guardian_client(database),guardian_client(database)
    _,brief,pupil,workbook,_,_=fixture(a)
    single=brief.pop("understanding")
    checks=[first_check(),single,third_check()]
    brief["understanding_checks"]=checks
    root=ROOT+"/paired-reader-authoring-jobs"
    assert b.post(root,json=brief).status_code==404
    invalid=[
        [single,first_check()], [first_check(),{**single,"question":" WHAT   ROOM IS THIS? "}],
        [first_check(),{**single,"page":3}], [first_check(),{**single,"evidence":"not in original"}],
        [first_check()], [], [first_check()]*9,
    ]
    for values in invalid:
        response=a.post(root,json={**brief,"understanding_checks":values})
        assert response.status_code==422,response.text
    assert a.post(root,json={**brief,"understanding":single}).status_code==422
    assert a.post(root,json={k:v for k,v in brief.items() if k!="understanding_checks"}).status_code==422
    assert a.get(ROOT+"/authoring-jobs").json()["jobs"]==[]
    queued=a.post(root,json=brief)
    assert queued.status_code==202,queued.text
    assert a.post(root,json=brief).json()==queued.json()
    assert a.post(root,json={**brief,"understanding_checks":[first_check(),third_check()]}).status_code==409
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    assert job["request"]["unit"]["understanding_checks"]==checks
    assert "understanding" not in job["request"]["unit"]
    result=prepare_family(job["request"])
    steps=result["draft"]["workflow"]
    assert [s["id"] for s in steps]==["w-read-1","w-understanding-1","w-read-2",
        "w-understanding-2","w-understanding-3","w-workbook"]
    assert [s["review_source_step"] for s in steps if s["kind"]=="comprehension"]==[
        "w-read-1","w-read-2","w-read-2"]
    assert steps[3]["options"][1]["id"]=="choice-a"  # preserve independent, not all first choices
    assert not steps[-1]["options"] and steps[-1]["reader_sha"]==workbook["sha256"]
    forged=deepcopy(result["draft"])
    forged["workflow"][3]["review_source_step"]="w-read-1"
    with pytest.raises(ValueError,match="own original page"):
        Draft.model_validate(forged)
    forged=deepcopy(result)
    forged["draft"]["workflow"][3]["prompt"]="Another apparently plausible question?"
    queue.succeed(job,forged,[])
    approval=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    assert a.post(approval).status_code==409
    with database.transaction() as db:
        from psycopg.types.json import Jsonb
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(result),job["id"]))
    approved=a.post(approval)
    assert approved.status_code==200,approved.text
    learner=a.post(ROOT+"/learners",json={"label":"Three original checks","consent":True}).json()["id"]
    learner_root=ROOT+"/learners/"+learner
    room=a.post(learner_root+"/classrooms",json={"course_id":approved.json()["course_id"]}).json()
    sid=room["session_id"]; base="/api/classrooms/"+sid
    first_page=a.get(base+"/reader-page/1").content
    room=event(a,room,"continue")
    assert room["reading_check_progress"]=={"total":3,"index":1,"correct":0,"incorrect":0,"unverified":0}
    assert a.get(base+"/reader-review/w-understanding-2").status_code==404
    assert a.get(base+"/reader-page/2").status_code==404
    room=event(a,room,"picture",choice="choice-a")
    assert room["phase"]=="w-read-2" and room["source_review"]["question_id"]=="w-understanding-1"
    assert a.get(base+"/reader-review/w-understanding-1").content==first_page
    assert b.get(base+"/reader-review/w-understanding-1").status_code==404
    second_page=a.get(base+"/reader-page/2").content
    room=event(a,room,"continue")
    assert room["phase"]=="w-understanding-2"
    assert a.get(base+"/reader-review/w-understanding-1").status_code==404
    eid=str(uuid4())
    payload={"event_id":eid,"activity_id":room["phase"],"kind":"picture","choice":"choice-b"}
    response=a.post(base+"/events",json=payload)
    assert response.status_code==200,response.text
    room=response.json()
    assert room["phase"]=="w-understanding-3"
    assert room["reading_check_progress"]=={"total":3,"index":3,"correct":1,"incorrect":1,"unverified":0}
    assert a.get(base).json()==room
    assert a.post(base+"/events",json=payload).json()==room
    assert a.get(base+"/reader-review/w-understanding-2").content==second_page
    assert a.get(base+"/reader-review/w-understanding-3").status_code==404
    assert a.post(base+"/events",json={**payload,"event_id":str(uuid4())}).status_code==409
    room=event(a,room,"comprehension_skip")
    assert room["phase"]=="w-workbook"
    assert "source_review" not in room
    room=event(a,room,"workbook_attempt")
    assert room["phase"]=="done"
    assert room["reading_check_progress"]=={"total":3,"index":None,"correct":1,"incorrect":1,"unverified":1}
    assert room["workbook_progress"]["attempted"]==1
    def unit(sid):
        return next(x["unit_progress"] for x in a.get(learner_root+"/classrooms").json()["rooms"] if x["session_id"]==sid)
    assert unit(sid)["understanding"]=={"total":3,"correct":1,"incorrect":1,"unverified":1}
    assert len(a.get(learner_root+"/progress").json()["reviews"])==2
    with database.transaction() as db:
        db.execute("UPDATE classroom_events SET created_at=now()-interval '2 days' WHERE session_id=%s",(sid,))
        review=db.execute("SELECT id FROM learner_reviews WHERE session_id=%s AND delay_days=1",(sid,)).fetchone()["id"]
        db.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(review,))
    retake=a.post(learner_root+"/reviews/"+str(review))
    assert retake.status_code==201,retake.text
    again=retake.json()
    for kind,fields in [("continue",{}),("picture",{"choice":"choice-b"}),("continue",{}),
                        ("picture",{"choice":"choice-a"}),("picture",{"choice":"choice-a"}),("workbook_attempt",{})]:
        again=event(a,again,kind,**fields)
    assert again["phase"]=="done"
    observations=unit(again["session_id"])["review_comparisons"]
    assert [(x["stage"],x["original_correct"],x["current_correct"]) for x in observations]==[
        ("w-understanding-1",True,False),("w-understanding-2",False,True)]
    assert all(x["spaced"] and x["elapsed_seconds"]>=172800 for x in observations)
    assert unit(sid)["understanding"]["unverified"]==1


def test_plain_multi_checks_and_distinct_final_homework(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a=guardian_client(database)
    _,paired,pupil,_,_,_=fixture(a)
    single=paired["understanding"]
    brief={"request_id":str(uuid4()),"reader_id":pupil["id"],"title":"Original unit",
           "objective":"Read all the pages.","first_page":1,"last_page":2,
           "understanding_checks":[first_check(),single],
           "homework":third_check(),"confirm_reviewed":True}
    root=ROOT+"/reader-authoring-jobs"
    assert a.post(root,json={**brief,"homework":single}).status_code==422
    assert a.post(root,json={**brief,"first_page":2}).status_code==422
    assert a.post(root,json=brief).status_code==202
    queue=AuthoringQueue(database); job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    steps=result["draft"]["workflow"]
    assert [s["id"] for s in steps]==["w-read-1","w-understanding-1","w-read-2","w-understanding-2","w-homework"]
    assert steps[-1]["kind"]=="exercise" and steps[-1]["review_source_step"]=="w-read-2"
    queue.succeed(job,result,[])
    approved=a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve")
    assert approved.status_code==200,approved.text
    learner=a.post(ROOT+"/learners",json={"label":"Plain original","consent":True}).json()["id"]
    room=a.post(ROOT+"/learners/"+learner+"/classrooms",json={"course_id":approved.json()["course_id"]}).json()
    for kind,fields in [("continue",{}),("comprehension_skip",{}),("continue",{}),("picture",{"choice":"choice-a"}),
                        ("picture",{"choice":"choice-b"})]:
        room=event(a,room,kind,**fields)
    assert room["phase"]=="done"
    assert room["reading_check_progress"]=={"total":2,"index":None,"correct":1,"incorrect":0,"unverified":1}
    assert room["evidence"][-1]["result"]=="exercise_other"


def test_max_complete_unit_accepts_40_pages_8_checks_12_workbook_activities(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a=guardian_client(database)
    def upload(title,lines):
        response=a.post(ROOT+"/library/readers",data={"title":title,"rights":"true"},
            files={"file":("synthetic.pdf",pdf_bytes(lines),"application/pdf")})
        assert response.status_code==201,response.text
        return response.json()
    pupil=upload("Synthetic full pupil",["Unit 1 Our new school"]+[f"Example page {i}." for i in range(2,41)])
    workbook=upload("Synthetic full workbook",["Unit 1 Our new school 1 Draw item."]+
                    [f"{i} Draw item." for i in range(2,13)])
    def role(reader,last,isbn):
        return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                "first_page":1,"last_page":last,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
    pair=a.post(ROOT+"/library/unit-sources",json={"unit_number":1,"unit_title":"Our new school",
        "pupil_book":role(pupil,40,"9781009810029"),"activity_book":role(workbook,12,"9781009810081")})
    assert pair.status_code==201,pair.text
    checks=[{"page":i,"question":f"What example is on page {i}?","correct":str(i),"alternate":"Other","evidence":f"Example page {i}."}
            for i in range(5,41,5)]
    exercises=[{"page":i,"printed_page":i+5,"label":f"{i} Draw item.","hint":"Try on paper.","confirm_reviewed":True}
               for i in range(1,13)]
    brief={"request_id":str(uuid4()),"manifest_id":pair.json()["id"],"objective":"Read all forty pages.",
           "understanding_checks":checks,"workbook_exercises":exercises,"confirm_reviewed":True}
    queued=a.post(ROOT+"/paired-reader-authoring-jobs",json=brief)
    assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database); job=queue.claim(allow_model=False)
    result=prepare_family(job["request"]); steps=result["draft"]["workflow"]
    assert len(steps)==MAX_PRIVATE_READER_STEPS==60
    original_steps=steps
    assert [s["reader_page"] for s in steps if s["kind"]=="reading"]==list(range(1,41))
    assert [s["id"] for s in steps if s["kind"]=="comprehension"]==[f"w-understanding-{i}" for i in range(1,9)]
    assert [s["reader_page"] for s in steps[-12:]]==list(range(1,13))
    queue.succeed(job,result,[])
    approved=a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve")
    assert approved.status_code==200,approved.text
    # The existing sixty original/assessment stages retain their exact limit.
    # Optional companions occupy four additional slots, never replace them.
    from hashlib import sha256
    from test_family_image_lesson import original_fixture
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    data=original_fixture(tmp_path/"full-unit.png").read_bytes()
    upload=a.post(ROOT+"/library/media",files={"file":("full-unit.png",data,"image/png")})
    assert upload.status_code==201,upload.text
    companions=[{"page":page,"media_id":upload.json()["id"],"sha256":sha256(data).hexdigest(),"label":"Look at the shapes."}
        for page in (1,5,20,40)]
    mixed={**brief,"request_id":str(uuid4()),"unit_media":companions}
    assert a.post(ROOT+"/paired-reader-authoring-jobs",json={**mixed,
        "unit_media":[*companions,{**companions[-1],"page":39}]}).status_code==422
    queued=a.post(ROOT+"/paired-reader-authoring-jobs",json=mixed)
    assert queued.status_code==202,queued.text
    job=queue.claim(allow_model=False)
    result=prepare_family(job["request"]);steps=result["draft"]["workflow"]
    assert len(steps)==64
    assert [step["id"] for step in steps if step["kind"]=="media"]==[f"w-unit-media-{n}" for n in (1,5,20,40)]
    assert [step for step in steps if step["kind"]!="media"]==original_steps
    assert steps[-12:][0]["id"]=="w-workbook-1"
    queue.succeed(job,result,[])
    approval=a.post(ROOT+"/authoring-jobs/"+mixed["request_id"]+"/approve")
    assert approval.status_code==200,approval.text
