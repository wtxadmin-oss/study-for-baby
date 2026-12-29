"""Independent level/unit identity and guardian-owned exact-unit routing."""
from uuid import uuid4
import pytest

from fastapi import HTTPException
from family_library import textbook_query, discover
from test_main import database
from test_family_library import guardian_client
from test_private_reading import private_env,pdf_bytes
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from reader_storage import revision_path
import knowledge_web
import textbook_bibliography

ROOT="/api/family"


def make_pair(client,unit=2,edition="second",level="1",partial=False):
    title={1:"Our new school",2:"At home",5:"My toys"}[unit]
    def upload(label,lines):
        data=pdf_bytes(lines)
        result=client.post(ROOT+"/library/readers",data={"title":label,"rights":"true"},
                           files={"file":("synthetic.pdf",data,"application/pdf")})
        assert result.status_code==201,result.text
        return result.json(),data
    pupil,original=upload(f"Unit {unit} synthetic pupil",[f"Unit {unit} {title}","The book is on the table."])
    workbook,_=upload(f"Unit {unit} synthetic activity",[f"Unit {unit} {title}","2 Draw a chair."])
    def component(reader,role):
        return {"reader_id":reader["id"],"series":"Power Up","edition":edition,"level":level,
                "isbn":("9781009810029" if role=="pupil" else "9781009810081") if edition=="second" and level=="1" else None,
                "first_page":1,"last_page":2,"coverage":"partial" if partial else "guardian_reviewed_full",
                "confirm_reviewed":True}
    result=client.post(ROOT+"/library/unit-sources",json={"unit_number":unit,"unit_title":title,
        "pupil_book":component(pupil,"pupil"),"activity_book":component(workbook,"workbook") if not partial else None})
    assert result.status_code==201,result.text
    pair=result.json()
    brief={"request_id":str(uuid4()),"manifest_id":pair["id"],"objective":"Learn classroom objects.",
        "understanding":{"page":2,"question":"Where is the book?","correct":"On the table",
            "alternate":"Under the chair","evidence":"book is on the table"},
        "workbook":{"page":2,"printed_page":7,"label":"2 Draw a chair.","hint":"Think about its shape.","confirm_reviewed":True},
        "confirm_reviewed":True}
    return pair,brief,pupil,original


def publish(database,client,brief):
    r=client.post(ROOT+"/paired-reader-authoring-jobs",json=brief)
    assert r.status_code==202,r.text
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    queue.succeed(job,prepare_family(job["request"]),[])
    released=client.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve")
    assert released.status_code==200,released.text
    return released.json()


@pytest.mark.parametrize("raw,level,edition,unit",[
    ("Power Up Unit 2",None,None,2),
    ("Power Up 1 Unit 2","1",None,2),
    ("Power Up Level 1 Unit 5","1",None,5),
    ("我要让孩子学 Power Up 第二版 Level 1 第五单元","1","second",5),
    ("PU1 第2单元","1",None,2),
    ("PowerUp 第二版 级别1 Unit 2","1","second",2),
    ("Power Up 2nd edition Unit 3",None,"second",3),
    ("Power Up 1","1",None,None),
    ("Power Up 初版 Level 1 Unit 12","1","original",12),
    ("Power Up Level 1 第二十单元","1",None,20),
    ("Oxford Reading Tree Level 1+ Unit 2","1+",None,2),
])
def test_level_and_unit_independent(raw,level,edition,unit):
    result=textbook_query(raw)
    assert (result.level,result.edition,result.unit)==(level,edition,unit)
    if unit is not None:assert f"Unit {unit}" in result.query
    if level is None:assert "Level " not in result.query


@pytest.mark.parametrize("raw",["Power Up Unit 1 Unit 2","Power Up Level 1 Level 3","Power Up 1 Level 2",
    "Power Up Unit 100","Power Up Unit 0","Power Up Level 7","Power Up 初版 second edition Unit 1","Power Up 第三版 Unit 2"])
def test_invalid_or_conflicting_request_is_not_silently_rewritten(raw):
    with pytest.raises(HTTPException) as exc:textbook_query(raw)
    assert exc.value.status_code==422


def test_reference_units_not_relabelled_and_exact_scope_selected(database,monkeypatch):
    monkeypatch.setattr(knowledge_web,"web_available",lambda:False)
    monkeypatch.setattr(textbook_bibliography,"available",lambda:False)
    a=guardian_client(database)
    def search(text):
        r=a.post(ROOT+"/library/discover",json={"query":text})
        assert r.status_code==200,r.text
        return r.json()
    result=search("Power Up Level 1 Unit 5")
    assert result["requested"]=={"series":"Power Up","edition":None,"level":"1","unit":5}
    assert not result["local_units"]
    original,second=result["candidates"]
    assert original["unit_reference_status"]=="syllabus_only"
    assert len(original["study_topics"])==1 and original["study_topics"][0].startswith("Unit 5")
    assert second["unit_reference_status"]=="unverified" and not second["publisher_resources"] and not second["study_topics"]
    saved=a.post(ROOT+"/library/textbooks",json={"receipt":original["receipt"]}).json()
    assert [(o["index"],o["unit_number"]) for o in saved["unit_objectives"]]==[(0,1),(1,5)]
    result=search("Power Up 第二版 Level 1 Unit 1")
    assert result["candidates"][0]["unit_reference_status"]=="publisher_login_required"
    assert {r["unit"] for r in result["candidates"][0]["publisher_resources"]}=={1}
    for candidate in search("Power Up Unit 2")["candidates"]:
        assert not candidate["publisher_resources"] and candidate["requested_unit"]==2
    # The actual online query retains unit without confusing level.
    seen=[]
    monkeypatch.setattr(knowledge_web,"web_available",lambda:True)
    monkeypatch.setattr(knowledge_web,"search_web",lambda query,**kw:seen.append(query) or [])
    search("Power Up 1 Unit 2")
    assert seen==["Cambridge Power Up Level 1 Unit 2 official scope and sequence"]


def test_owned_manifest_and_exact_release_only(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    monkeypatch.setattr(knowledge_web,"web_available",lambda:True)
    monkeypatch.setattr(knowledge_web,"search_web",lambda *a,**kw:pytest.fail("Local exact unit should not use paid search."))
    monkeypatch.setattr(textbook_bibliography,"search",lambda *a,**kw:pytest.fail("Local exact unit should not fetch bibliography."))
    a,b=guardian_client(database),guardian_client(database)
    one,brief1,_,_=make_pair(a,unit=1)
    two,brief2,pupil,original=make_pair(a,unit=2)
    partial,_,_,_=make_pair(a,unit=2,edition="original",partial=True)
    foreign,foreign_brief,_,_=make_pair(b,unit=2)
    released1=publish(database,a,brief1)
    released2=publish(database,a,brief2)
    foreign_release=publish(database,b,foreign_brief)
    def search(q):
        r=a.post(ROOT+"/library/discover",json={"query":q})
        assert r.status_code==200,r.text
        return r.json()
    ambiguous=search("Power Up Unit 2")
    assert ambiguous["method"]=="local"
    assert {m["manifest_id"] for m in ambiguous["local_units"]}=={two["id"],partial["id"]}
    assert all(m["unit"]==2 for m in ambiguous["local_units"])
    exact=search("Power Up 第二版 Level 1 Unit 2")
    assert len(exact["local_units"])==1
    m=exact["local_units"][0]
    assert m["manifest_id"]==two["id"] and m["paired_available"] and m["coverage"]=="guardian_reviewed_full"
    assert [c["course_id"] for c in m["courses"]]==[released2["course_id"]]
    assert m["courses"][0]["status"]=="available"
    assert foreign["id"] not in str(exact) and foreign_release["course_id"] not in str(exact)
    assert released1["course_id"] not in str(exact)
    learner=a.post(ROOT+"/learners",json={"label":"Synthetic exact unit learner","consent":True}).json()["id"]
    other=b.post(ROOT+"/learners",json={"label":"Synthetic other learner","consent":True}).json()["id"]
    def start(client,lid,manifest,release,expected):
        r=client.post(ROOT+"/learners/"+lid+"/unit-classrooms",json={"manifest_id":manifest,
            "course_id":release["course_id"],"version":release["version"]})
        assert r.status_code==expected,r.text
        return r.json()
    start(b,other,two["id"],released2,404)
    start(a,learner,one["id"],released2,409)
    start(a,learner,two["id"],{**released2,"version":999},409)
    start(a,other,two["id"],released2,404)
    room=start(a,learner,two["id"],released2,201)
    assert room["course"]["course_id"]==released2["course_id"] and room["course"]["version"]==released2["version"]
    url="/api/classrooms/"+room["session_id"]
    with database.transaction() as db:
        fid=db.execute("SELECT family_id FROM family_readers WHERE id=%s",(pupil["id"],)).fetchone()["family_id"]
        assert db.execute("SELECT count(*) AS n FROM classrooms").fetchone()["n"]==1
    path=revision_path(pupil["sha256"],fid)
    path.unlink()
    try:
        missing=search("Power Up 第二版 Level 1 Unit 2")["local_units"][0]
        assert not missing["paired_available"] and missing["courses"][0]["status"]=="source_unavailable"
        start(a,learner,two["id"],released2,409)
        assert a.get(url).json()["course"]["course_id"]==released2["course_id"]
        assert a.get(url+"/reader-page/1").status_code==409
    finally:path.write_bytes(original)
    assert a.get(url).json()["course"]["version"]==released2["version"]
    calls=[]
    monkeypatch.setattr(knowledge_web,"search_web",lambda query,**kw:calls.append(query) or [])
    monkeypatch.setattr(textbook_bibliography,"available",lambda:False)
    explicit=a.post(ROOT+"/library/discover",json={"query":"Power Up 第二版 Level 1 Unit 2","include_web":True})
    assert explicit.status_code==200 and calls==["Cambridge Power Up second edition Level 1 Unit 2 official scope and sequence"]
    assert explicit.json()["local_units"][0]["manifest_id"]==two["id"]


def test_unit_route_checks_original_audio_pin_and_partial_label(database,monkeypatch,tmp_path):
    from test_workbook_audio import make_audio_pair,wav_bytes
    from family_media import object_path
    from uuid import UUID
    private_env(monkeypatch,tmp_path)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    monkeypatch.setattr(knowledge_web,"web_available",lambda:False)
    monkeypatch.setattr(textbook_bibliography,"available",lambda:False)
    a=guardian_client(database)
    brief=make_audio_pair(a)
    data=wav_bytes(1000)
    upload=a.post(ROOT+"/library/media",files={"file":("original.wav",data,"audio/wav")}).json()
    brief["workbook_exercises"][0]["audio"]["media_id"]=upload["id"]
    release=publish(database,a,brief)
    learner=a.post(ROOT+"/learners",json={"label":"Synthetic audio unit","consent":True}).json()["id"]
    def status():
        response=a.post(ROOT+"/library/discover",json={"query":"Power Up 第二版 Level 1 Unit 1"})
        assert response.status_code==200,response.text
        return response.json()["local_units"][0]["courses"][0]["status"]
    body={"manifest_id":brief["manifest_id"],**release}
    endpoint=ROOT+"/learners/"+learner+"/unit-classrooms"
    assert status()=="available_partial" # second required recording explicitly not provided
    assert a.post(endpoint,json=body).status_code==201
    with database.transaction() as db:
        fid=db.execute("SELECT family_id FROM family_media WHERE id=%s",(upload["id"],)).fetchone()["family_id"]
    path=object_path(fid,UUID(upload["id"]))
    path.write_bytes(wav_bytes(2000)) # same size, different bytes
    try:
        assert status()=="source_unavailable"
        assert a.post(endpoint,json=body).status_code==409
    finally:path.write_bytes(data)
    assert status()=="available_partial"


def test_exact_saved_drafts_and_owned_focus(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    monkeypatch.setattr(knowledge_web,"web_available",lambda:True)
    monkeypatch.setattr(knowledge_web,"search_web",lambda *a,**kw:pytest.fail("Local search must not call provider."))
    a,b=guardian_client(database),guardian_client(database)
    manifest,brief,_,_=make_pair(a)
    other,foreign,_,_=make_pair(b)
    one,wrong,_,_=make_pair(a,unit=1)
    for c,data in ((a,brief),(b,foreign),(a,wrong)):
        assert c.post(ROOT+"/paired-reader-authoring-jobs",json=data).status_code==202
    def drafts():
        result=a.post(ROOT+"/library/discover",json={"query":"Power Up 第二版 Level 1 Unit 2"}).json()
        assert result["method"]=="local" and len(result["local_units"])==1
        return result["local_units"][0]["drafts"]
    assert [(j["id"],j["status"],j["source_status"]) for j in drafts()]==[(brief["request_id"],"queued","available")]
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    # Only the relevant queued draft is claimed here; unrelated jobs remain queued.
    assert str(job["id"])==brief["request_id"]
    queue.succeed(job,prepare_family(job["request"]),[])
    assert drafts()[0]["status"]=="succeeded"
    # Even an older focused job is present and first, but foreign focus is not exposed.
    with database.transaction() as db:
        db.execute("""INSERT INTO authoring_jobs(id,request,status,family_id,created_at)
            SELECT gen_random_uuid(),request,'failed',family_id,now()+interval '1 day'
            FROM authoring_jobs CROSS JOIN generate_series(1,51) WHERE id=%s""",(wrong["request_id"],))
    items=a.get(ROOT+"/authoring-jobs",params={"focus":brief["request_id"]}).json()["jobs"]
    assert len(items)==50 and items[0]["id"]==brief["request_id"] and not items[0]["course_id"]
    assert foreign["request_id"] not in str(a.get(ROOT+"/authoring-jobs",params={"focus":foreign["request_id"]}).json())
    assert b.get(ROOT+"/authoring-jobs/"+brief["request_id"]).status_code==404
    assert a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve").status_code==200
    assert drafts()==[]


def test_unit_room_resume_exact_version_and_no_duplicate(database,monkeypatch,tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    private_env(monkeypatch,tmp_path)
    monkeypatch.setattr(knowledge_web,"web_available",lambda:False)
    monkeypatch.setattr(textbook_bibliography,"available",lambda:False)
    a,b=guardian_client(database),guardian_client(database)
    manifest,brief,pupil,original=make_pair(a)
    wrong,wrong_brief,_,_=make_pair(a,unit=1)
    release=publish(database,a,brief)
    different=publish(database,a,wrong_brief)
    learner=a.post(ROOT+"/learners",json={"label":"Synthetic first learner","consent":True}).json()["id"]
    sibling=a.post(ROOT+"/learners",json={"label":"Synthetic second learner","consent":True}).json()["id"]
    foreign=b.post(ROOT+"/learners",json={"label":"Synthetic other family","consent":True}).json()["id"]
    base=ROOT+"/learners/"
    endpoint=base+learner+"/unit-classrooms"
    selection={"manifest_id":manifest["id"],**release}
    def rooms(client,lid,mid=manifest["id"]):
        return client.get(base+lid+"/unit-classrooms",params={"manifest_id":mid})
    assert rooms(a,learner).json()=={"rooms":[]}
    assert rooms(b,foreign).status_code==404 and rooms(b,learner).status_code==404
    # Two starts racing are serialized: only one ordinary room is created.
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures=[pool.submit(a.post,endpoint,json=selection) for _ in range(2)]
        results=[f.result() for f in futures]
    assert sorted(r.status_code for r in results)==[201,409]
    room=next(r.json() for r in results if r.status_code==201)
    sid=room["session_id"];url="/api/classrooms/"+sid
    response=a.post(url+"/events",json={"event_id":str(uuid4()),"step_id":"S04","activity_id":room["phase"],"kind":"continue"})
    assert response.status_code==200,response.text
    saved=response.json()
    assert saved["phase"]!=room["phase"] and len(saved["evidence"])==1
    listing=rooms(a,learner).json()["rooms"]
    assert len(listing)==1 and listing[0]["session_id"]==sid and listing[0]["phase"]==saved["phase"]
    assert rooms(a,sibling).json()=={"rooms":[]} and rooms(a,learner,wrong["id"]).json()=={"rooms":[]}
    resume=endpoint+"/"+sid+"/resume"
    assert a.post(resume,json={**selection,"version":999}).status_code==404
    assert a.post(resume,json={**selection,"manifest_id":wrong["id"]}).status_code==409
    assert a.post(base+sibling+"/unit-classrooms/"+sid+"/resume",json=selection).status_code==404
    assert b.post(base+foreign+"/unit-classrooms/"+sid+"/resume",json=selection).status_code==404
    with database.transaction() as db:
        before=db.execute("SELECT browser_token_hash FROM classrooms WHERE session_id=%s",(sid,)).fetchone()["browser_token_hash"]
        fid=db.execute("SELECT family_id FROM learners WHERE id=%s",(learner,)).fetchone()["family_id"]
    path=revision_path(pupil["sha256"],fid)
    path.unlink()
    try:
        assert rooms(a,learner).json()["rooms"][0]["status"]=="source_unavailable"
        assert a.post(resume,json=selection).status_code==409
    finally:path.write_bytes(original)
    resumed=a.post(resume,json=selection)
    assert resumed.status_code==200,resumed.text
    assert resumed.json()==saved
    with database.transaction() as db:
        assert db.execute("SELECT browser_token_hash FROM classrooms WHERE session_id=%s",(sid,)).fetchone()["browser_token_hash"]!=before
        assert db.execute("SELECT count(*) AS n FROM classrooms").fetchone()["n"]==1
        db.execute("UPDATE classrooms SET expires_at=now()-interval '1 minute' WHERE session_id=%s",(sid,))
    assert rooms(a,learner).json()=={"rooms":[]}
    assert a.post(resume,json=selection).status_code==404
    newer=a.post(endpoint,json=selection)
    assert newer.status_code==201 and newer.json()["session_id"]!=sid
    with database.transaction() as db:
        db.execute("UPDATE classrooms SET phase='done' WHERE session_id=%s",(newer.json()["session_id"],))
    assert rooms(a,learner).json()=={"rooms":[]}
    assert a.post(endpoint+"/"+newer.json()["session_id"]+"/resume",json=selection).status_code==404
    # A scheduled review retake is separate from regular unit continuation.
    retake=a.post(endpoint,json=selection).json()["session_id"]
    with database.transaction() as db:
        db.execute("""INSERT INTO learner_reviews(id,learner_id,session_id,delay_days,due_at,retake_session_id)
            VALUES (%s,%s,%s,1,now(),%s)""",(uuid4(),learner,newer.json()["session_id"],retake))
    assert rooms(a,learner).json()=={"rooms":[]}
    assert a.post(endpoint+"/"+retake+"/resume",json=selection).status_code==404
    assert a.post(endpoint,json=selection).status_code==201
