"""Source-anchored paired object practice: real PDF/DB, no actual child."""
from copy import deepcopy
from uuid import uuid4
import pytest
from psycopg.types.json import Jsonb
from fastapi import HTTPException

from analytics import classify
from authoring_queue import AuthoringQueue
from curriculum import Draft,contains_object
from family import COOKIE,digest
from family_authoring import prepare_family
from reader_storage import revision_path
from test_family_library import guardian_client
from test_main import database
from test_paired_drafts import draft_from
from test_private_reading import private_env,pdf_bytes
from test_private_reading_multi import event
from test_workbook_companion import fixture,ROOT
from unit_progress import summarize_unit
import media_runtime


def object_pair(a,target="cup"):
    _,brief,_,_,_,body=fixture(a)
    data=pdf_bytes([f"Unit 1 Our new school. {'An' if target=='apple' else 'A'} {target} and a football.","The book is on the table. A ball. Pineapple."])
    uploaded=a.post(ROOT+"/library/readers",data={"title":"Synthetic object pupil","rights":"true"},
                    files={"file":("object-pupil.pdf",data,"application/pdf")})
    assert uploaded.status_code==201,uploaded.text
    pupil=uploaded.json()
    body["pupil_book"]={**body["pupil_book"],"reader_id":pupil["id"]}
    created=a.post(ROOT+"/library/unit-sources",json=body);assert created.status_code==201,created.text
    pair=created.json()
    brief.update(manifest_id=pair["id"],unit_objects=[{"page":1,"target":target},{"page":2,"target":"ball"}])
    return pair,brief,pupil,data


def test_object_words_are_exact_and_whole():
    assert contains_object("A CUP and a teddy  bear.","cup")
    assert contains_object("A CUP and a teddy  bear.","teddy-bear")
    assert not contains_object("football", "ball")
    assert not contains_object("notebook", "book")
    assert not contains_object("cups","cup")
    assert not contains_object("teddy bears","teddy-bear")
    assert contains_object("An APPLE.", "apple")
    for text in ("pineapple","apples","apple_juice","苹果apple","apple汁"):
        assert not contains_object(text,"apple")


@pytest.mark.parametrize("target",["cup","apple"])
def test_unit_object_original_scope_observation_and_skip(database,monkeypatch,tmp_path,target):
    private_env(monkeypatch,tmp_path)
    a,b=guardian_client(database),guardian_client(database)
    pair,brief,pupil,pdf=object_pair(a,target)
    route=ROOT+"/paired-reader-authoring-jobs"
    draft_url=ROOT+"/library/unit-sources/"+pair["id"]+"/draft"
    draft={"manifest_digest":pair["digest"],"expected_revision":0,
        "draft":{**draft_from(brief),"unit_objects":brief["unit_objects"]}}
    for invalid in [[{"page":1,"target":"ball"}], [{"page":1,"target":"book"}],
        [{"page":3,"target":target}],[{"page":1,"target":target},{"page":1,"target":target}],
        list(reversed(brief["unit_objects"])),[{"page":1,"target":"chair"}],[{"page":2,"target":"apple"}],[{"page":1,"target":"banana"}],
        [{"page":1,"target":target,"prompt":"Injected"}]]:
        assert a.post(route,json={**brief,"unit_objects":invalid}).status_code==422,invalid
        assert a.put(draft_url,json={**draft,"draft":{**draft["draft"],"unit_objects":invalid}}).status_code==422,invalid
    assert b.put(draft_url,json=draft).status_code==404
    saved=a.put(draft_url,json=draft)
    assert saved.status_code==200,saved.text
    assert saved.json()["draft"]["unit_objects"]==brief["unit_objects"] and "confirm_reviewed" not in saved.text
    assert a.put(draft_url,json=draft).json()==saved.json()==a.get(draft_url).json()
    queued=a.post(route,json=brief);assert queued.status_code==202,queued.text
    assert a.post(route,json=brief).json()==queued.json()
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    assert result["source"]["unit_objects"]==brief["unit_objects"]
    assert [s["id"] for s in result["draft"]["workflow"]]==[
        "w-read-1","w-unit-object-1","w-read-2","w-understanding","w-unit-object-2","w-workbook"]
    for step in result["draft"]["workflow"]:
        if not step["id"].startswith("w-unit-object-"):continue
        assert step["competency_id"] is None and step["options"]==[] and step["correct_option_id"] is None
    frozen=deepcopy(job["request"])
    frozen["source"]["unit_objects"][0]["target"]="ball"
    with pytest.raises(HTTPException):prepare_family(frozen)
    for change in ("before_read","before_check","wrong_word","score"):
        bad=deepcopy(result["draft"]);steps=bad["workflow"]
        if change=="before_read":steps[0],steps[1]=steps[1],steps[0]
        elif change=="before_check":steps[3],steps[4]=steps[4],steps[3]
        elif change=="wrong_word":steps[1].update(target="ball",prompt="Show me the ball.")
        else:steps[1]["competency_id"]=str(uuid4())
        with pytest.raises(ValueError):Draft.model_validate(bad)
    forged=deepcopy(result);forged["source"]["unit_objects"][0]["target"]="ball"
    queue.succeed(job,forged,[])
    approve=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    assert a.post(approve).status_code==409
    with database.transaction() as db:
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(result),job["id"]))
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    approved=a.post(approve);assert approved.status_code==200,approved.text
    course=approved.json()["course_id"]
    child=a.post(ROOT+"/learners",json={"label":"Synthetic object learner","consent":True}).json()["id"]
    assert a.put(ROOT+"/learners/"+child+"/media-consent",json={"consent":True}).status_code==200
    calls=[]
    monkeypatch.setattr(media_runtime,"provider",lambda kind:("https://example.org","test") if kind=="vision" else None)
    monkeypatch.setattr(media_runtime,"_request",lambda *args,**kwargs:calls.append(args))
    room=a.post(ROOT+"/learners/"+child+"/classrooms",json={"course_id":course}).json()
    base="/api/classrooms/"+room["session_id"]
    room=event(a,room,"continue")
    assert room["phase"]=="w-unit-object-1" and room["activity"]["unit_object"]=={"page":1,"word":target}
    assert room["activity"]["prompt"]==f"Show me the {target}."
    assert b.get(base).status_code==404
    def post(**fields):
        return a.post(base+"/events",json={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":"vision",**fields})
    for fields in [{"choice":target,"confidence":.95,"source":"cloud"},
        {"choice":target,"confidence":.95},{"choice":"ball","confidence":.95,"source":"local"}]:
        assert post(**fields).status_code==422
    observed=post(choice=target,confidence=.82,source="local")
    assert observed.status_code==200,observed.text
    room=observed.json()
    assert room["phase"]=="w-read-2" and room["result"]=="unit_object_observed"
    assert classify(room["result"])=="observation"
    room=event(a,room,"continue");room=event(a,room,"picture",choice="choice-a")
    assert room["phase"]=="w-unit-object-2" and room["activity"]["unit_object"]=={"page":2,"word":"ball"}
    assert a.get(base+"/media").json()["vision"] is False
    assert calls==[]
    assert post(choice="ball",confidence=.9,source="cloud").status_code==422
    room=event(a,room,"vision",choice="ball",confidence=.5,source="local")
    assert room["phase"]=="w-workbook" and room["result"]=="unit_object_unverified"
    room=event(a,room,"workbook_attempt")
    assert room["phase"]=="done"
    results=[e["result"] for e in room["evidence"]]
    assert results==["reading_viewed","unit_object_observed","reading_viewed","comprehension_correct","unit_object_unverified","workbook_attempted"]
    reports=a.get(ROOT+"/learners/"+child+"/classrooms").json()["rooms"]
    report=reports[0]["unit_progress"]
    assert report["objects"]=={"total":2,"observed":1,"unverified":1}
    assert report["understanding"]["correct"]==1 and report["workbook"]["attempted"]==1
    # The original PDF goes missing/tampered after a room reached the step.
    retry=a.post(ROOT+"/learners/"+child+"/classrooms",json={"course_id":course}).json()
    retry=event(a,retry,"continue")
    actual=revision_path(pupil["sha256"],owner)
    actual.write_bytes(pdf[:-1]+bytes([pdf[-1]^1]))
    try:
        assert a.put(draft_url,json=draft).status_code==409
        retry=event(a,retry,"vision",choice=target,confidence=.99,source="local")
        assert retry["phase"]=="w-read-2" and retry["result"]=="unit_object_unverified"
    finally:
        actual.write_bytes(pdf)
    retry=event(a,retry,"continue");retry=event(a,retry,"picture",choice="choice-b")
    retry=event(a,retry,"camera_unavailable")
    assert retry["phase"]=="w-workbook" and retry["result"]=="unit_object_unverified"
    assert all(e["result"]!="unit_object_observed" for e in retry["evidence"])


def test_object_progress_is_distinct_and_conflicting_results_unverified():
    rows=[{"id":"w-unit-object-1","kind":"vision"},{"id":"w-unit-object-2","kind":"vision"}]
    events=[{"stage":"w-unit-object-1","result":"unit_object_observed"},
        {"stage":"w-unit-object-1","result":"unit_object_unverified"},
        {"stage":"w-unit-object-2","result":"physical_correct"}]
    assert summarize_unit(rows,events)["objects"]=={"total":2,"observed":0,"unverified":1}
