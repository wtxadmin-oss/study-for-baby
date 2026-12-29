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
