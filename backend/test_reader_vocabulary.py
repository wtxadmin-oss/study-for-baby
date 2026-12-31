"""Original pupil vocabulary is reviewed, versioned, and visible only on its page."""
from copy import deepcopy
from uuid import uuid4

from psycopg.types.json import Jsonb

from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from test_family_library import guardian_client
from test_main import database
from test_private_reading import private_env
from test_workbook_companion import fixture
from test_private_reading_multi import event

ROOT="/api/family"


def test_reviewed_vocabulary_is_exact_page_private_unscored_and_immutable(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a,b=guardian_client(database),guardian_client(database)
    pair,brief,pupil,_,_,_=fixture(a)
    notes=[{"page":1,"phrase":"school","explanation":"A place where children learn."},
           {"page":2,"phrase":"table","explanation":"A piece of furniture."}]
    brief["reader_vocabulary"]=notes
    url=ROOT+"/paired-reader-authoring-jobs"
    for bad in ([{**notes[0],"phrase":"chool"}],[{**notes[0],"page":2}],
                [{**notes[0],"phrase":"table"}],[{**notes[0],"explanation":"<a> Click"}],
                [{**notes[0],"explanation":"https://example.invalid"}],
                [{**notes[0],"explanation":"  "}],[notes[0],{**notes[0],"phrase":"SCHOOL"}],
                notes[::-1], [notes[0]]*5,[{**notes[0],"page":3}]):
        assert a.post(url,json={**brief,"reader_vocabulary":bad}).status_code==422,bad
    assert b.post(url,json=brief).status_code==404
    assert a.get(ROOT+"/authoring-jobs").json()["jobs"]==[]
    draft_url=ROOT+"/library/unit-sources/"+pair["id"]+"/draft"
    packet={"objective":brief["objective"],"checks":[brief["understanding"]],
        "exercises":[{k:v for k,v in brief["workbook"].items() if k!="confirm_reviewed"}],
        "reader_vocabulary":[{"page":1,"phrase":"","explanation":""},notes[1]]}
    body={"manifest_digest":pair["digest"],"expected_revision":0,"draft":packet}
    saved=a.put(draft_url,json=body)
    assert saved.status_code==200,saved.text
    assert saved.json()["draft"]["reader_vocabulary"]==packet["reader_vocabulary"]
    assert a.put(draft_url,json=body).json()==saved.json()
    assert b.get(draft_url).status_code==404
    job_result=a.post(url,json=brief)
    assert job_result.status_code==202,job_result.text
    assert a.post(url,json=brief).json()==job_result.json()
    assert a.post(url,json={**brief,"reader_vocabulary":[notes[0]]}).status_code==409
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    assert job["request"]["source"]["reader_vocabulary"]==notes
    assert job["request"]["source"]["reader_sha"]==pupil["sha256"]
    result=prepare_family(job["request"])
    forged=deepcopy(result)
    forged["source"]["reader_vocabulary"][1]["explanation"]="Different explanation"
    queue.succeed(job,forged,[])
    approval=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    assert a.post(approval).status_code==409
    with database.transaction() as db:
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(result),job["id"]))
    approved=a.post(approval)
    assert approved.status_code==200,approved.text
    learner=a.post(ROOT+"/learners",json={"label":"Synthetic vocabulary","consent":True}).json()["id"]
    room=a.post(ROOT+"/learners/"+learner+"/classrooms",json={"course_id":approved.json()["course_id"]}).json()
    base="/api/classrooms/"+room["session_id"]
    def current(note):
        return [{k:v for k,v in note.items() if k!="page"}]
    assert room["activity"]["reader_vocabulary"]==current(notes[0])
    assert notes[1]["explanation"] not in str(room)
    assert b.get(base).status_code==404
    assert a.get(base).json()==room and room["evidence"]==[]
    # Changing an editor draft does not rewrite the published room.
    changed=deepcopy(packet);changed["reader_vocabulary"]=[{**notes[0],"explanation":"New draft only"}]
    assert a.put(draft_url,json={**body,"expected_revision":1,"draft":changed}).status_code==200
    assert a.get(base).json()==room
    room=event(a,room,"continue")
    assert room["activity"]["reader_vocabulary"]==current(notes[1])
    assert notes[0]["explanation"] not in str(room)
    assert [e["result"] for e in room["evidence"]]==["reading_viewed"]
    room=event(a,room,"continue")
    assert "reader_vocabulary" not in room["activity"]
    room=event(a,room,"picture",choice="choice-a")
    assert room["phase"]=="w-workbook" and "reader_vocabulary" not in room["activity"]
    room=event(a,room,"workbook_attempt")
    assert room["phase"]=="done"
    assert [e["result"] for e in room["evidence"]]==["reading_viewed","reading_viewed","comprehension_correct","workbook_attempted"]
