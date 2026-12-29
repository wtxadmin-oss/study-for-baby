"""Separate pupil-book recording, private exact page and recording evidence."""
from uuid import UUID,uuid4
from test_main import database
from test_private_reading import private_env,pdf_bytes
from test_family_library import guardian_client
from test_workbook_companion import fixture,ROOT
from test_workbook_audio import wav_bytes
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from family import COOKIE,digest
from family_media import object_path
from analytics import classify


def pupil_pair(a):
    _,brief,_,_,_,body=fixture(a)
    pupil=a.post(ROOT+"/library/readers",data={"title":"Synthetic pupil","rights":"true"},
        files={"file":("pupil.pdf",pdf_bytes(["Unit 1 Our new school. Track P1.","The book is on the table. Track P2."]),"application/pdf")}).json()
    body["pupil_book"]={**body["pupil_book"],"reader_id":pupil["id"]}
    res=a.post(ROOT+"/library/unit-sources",json=body)
    assert res.status_code==201,res.text
    brief["manifest_id"]=res.json()["id"]
    brief["pupil_audio"]=[{"page":1,"track_label":"Track P1","media_id":None},
                          {"page":2,"track_label":"Track P2","media_id":None}]
    return brief


def test_pupil_audio_pinned_page_and_missing_track_preserve_reading(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    a,b=guardian_client(database),guardian_client(database)
    brief=pupil_pair(a)
    data,changed=wav_bytes(1000),wav_bytes(2000)
    def upload(c,content):
        return c.post(ROOT+"/library/media",files={"file":("same.wav",content,"audio/wav")}).json()["id"]
    exact,foreign=upload(a,data),upload(b,data)
    track=brief["pupil_audio"][0]
    url=ROOT+"/paired-reader-authoring-jobs"
    track["media_id"]=foreign
    assert a.post(url,json=brief).status_code==404
    track["media_id"]=exact
    track["track_label"]="Track P2"
    assert a.post(url,json=brief).status_code==422
    track["track_label"]="Track P1"
    assert a.post(url,json={**brief,"pupil_audio":[track,track]}).status_code==422
    assert a.post(url,json={**brief,"pupil_audio":[{**track,"page":3}]}).status_code==422
    r=a.post(url,json=brief)
    assert r.status_code==202,r.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    assert job["request"]["source"]["pupil_audio_pins"]["w-read-1"]["media_id"]==exact
    queue.succeed(job,prepare_family(job["request"]),[])
    approve=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    path=object_path(owner,UUID(exact));path.write_bytes(changed)
    assert a.post(approve).status_code==409
    path.write_bytes(data)
    r=a.post(approve);assert r.status_code==200,r.text
    learner=a.post(ROOT+"/learners",json={"label":"Synthetic pupil","consent":True}).json()["id"]
    selection={"manifest_id":brief["manifest_id"],"course_id":r.json()["course_id"],"version":r.json()["version"]}
    def source_status():
        response=a.post(ROOT+"/library/discover",json={"query":"Power Up 第二版 Level 1 Unit 1"})
        assert response.status_code==200,response.text
        return response.json()["local_units"][0]["courses"][0]["status"]
    assert source_status()=="available_partial"
    endpoint=ROOT+"/learners/"+learner+"/unit-classrooms"
    launched=a.post(endpoint,json=selection)
    assert launched.status_code==201,launched.text
    room=launched.json()
    base="/api/classrooms/"+room["session_id"]
    def event(room,kind,code=200,choice=None):
        payload={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        r=a.post(base+"/events",json=payload);assert r.status_code==code,r.text
        return r.json()
    assert room["activity"]["pupil_audio"]=={"track_label":"Track P1","available":True,"played":False,"skipped":False}
    assert exact not in str(room)
    assert a.get(base+"/pupil-audio/w-read-1").content==data
    assert b.get(base+"/pupil-audio/w-read-1").status_code==404
    assert a.get(base+"/pupil-audio/w-read-2").status_code==404
    assert a.get(base+"/workbook-audio/w-read-1").status_code==404
    event(room,"continue",409)
    played=event(room,"pupil_audio_played")
    assert played["phase"]=="w-read-1" and played["activity"]["pupil_audio"]["played"]
    assert event(played,"pupil_audio_played")==played
    assert classify("pupil_audio_completed")=="observation"
    assert classify("pupil_audio_unavailable")=="unverified"
    path.write_bytes(changed)
    try:
        assert source_status()=="source_unavailable"
        assert a.post(endpoint,json=selection).status_code==409
        assert a.get(base+"/pupil-audio/w-read-1").status_code==409
        assert not a.get(base).json()["activity"]["pupil_audio"]["played"]
        event(played,"continue",409)
        skipped=event(played,"pupil_audio_skip")
        assert event(skipped,"pupil_audio_skip")==skipped
    finally:path.write_bytes(data)
    two=event(skipped,"continue")
    assert two["phase"]=="w-read-2" and not two["activity"]["pupil_audio"]["available"]
    event(two,"pupil_audio_played",409)
    event(two,"continue",409)
    question=event(event(two,"pupil_audio_skip"),"continue")
    assert question["phase"]=="w-understanding"
    workbook=event(question,"picture",choice="choice-a")
    assert workbook["phase"]=="w-workbook" and "pupil_audio" not in workbook["activity"]
    done=event(workbook,"workbook_attempt")
    history=a.get(ROOT+"/learners/"+learner+"/classrooms").json()["rooms"][0]
    assert history["pupil_audio_played"]==1 and history["pupil_audio_unverified"]==2
    assert history["workbook_audio_played"]==0
    assert [e["result"] for e in done["evidence"]]==[
        "pupil_audio_completed","pupil_audio_unavailable","reading_viewed","pupil_audio_unavailable",
        "reading_viewed","comprehension_correct","workbook_attempted"]
