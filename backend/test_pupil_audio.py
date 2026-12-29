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


def test_resume_only_with_positive_absent_leaf_and_valid_other_sources(database,monkeypatch,tmp_path):
    from copy import deepcopy
    from psycopg.types.json import Jsonb
    from reader_storage import revision_path
    private_env(monkeypatch,tmp_path)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    a,b=guardian_client(database),guardian_client(database)
    brief=pupil_pair(a)
    data=wav_bytes(1000);other_data=wav_bytes(2000)
    def upload(c,content):
        return c.post(ROOT+"/library/media",files={"file":("same.wav",content,"audio/wav")}).json()["id"]
    exact,other,foreign=upload(a,data),upload(a,other_data),upload(b,data)
    # Two pupil page recordings and an independent reviewed workbook audio.
    from test_workbook_companion import fixture
    _,_,_,_,_,body=fixture(a)
    manifest=a.get(ROOT+"/library/unit-sources/"+brief["manifest_id"]).json()["manifest"]
    body["pupil_book"]={key:manifest["pupil_book"][key] for key in body["pupil_book"]}
    body["activity_book"]["reader_id"]=a.post(ROOT+"/library/readers",
        data={"title":"Synthetic workbook audio","rights":"true"},
        files={"file":("workbook.pdf",pdf_bytes(["Unit 1 Our new school","2 Draw a chair. Track W2."]),"application/pdf")}).json()["id"]
    saved=a.post(ROOT+"/library/unit-sources",json=body)
    assert saved.status_code==201,saved.text
    brief["manifest_id"]=saved.json()["id"]
    brief["pupil_audio"][0]["media_id"]=exact
    brief["pupil_audio"][1]["media_id"]=other
    brief["workbook"]["audio"]={"track_label":"Track W2","media_id":other}
    queued=a.post(ROOT+"/paired-reader-authoring-jobs",json=brief)
    assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False);queue.succeed(job,prepare_family(job["request"]),[])
    published=a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve")
    assert published.status_code==200,published.text
    selection={"manifest_id":brief["manifest_id"],**published.json()}
    learner=a.post(ROOT+"/learners",json={"label":"Resume synthetic","consent":True}).json()["id"]
    sibling=a.post(ROOT+"/learners",json={"label":"Another synthetic learner","consent":True}).json()["id"]
    endpoint=ROOT+"/learners/"+learner+"/unit-classrooms"
    launched=a.post(endpoint,json=selection)
    assert launched.status_code==201,launched.text
    room=launched.json();sid=room["session_id"];base="/api/classrooms/"+sid;resume=endpoint+"/"+sid+"/resume"
    def event(kind,choice=None):
        current=a.get(base).json()
        payload={"event_id":str(uuid4()),"activity_id":current["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        response=a.post(base+"/events",json=payload)
        assert response.status_code==200,response.text
        return response.json()
    event("pupil_audio_played")
    before=event("continue")
    assert before["phase"]=="w-read-2"
    def status():
        return a.get(endpoint,params={"manifest_id":brief["manifest_id"]}).json()["rooms"][0]["status"]
    def release_status():
        r=a.post(ROOT+"/library/discover",json={"query":"Power Up 第二版 Level 1 Unit 1"})
        return next(c["status"] for u in r.json()["local_units"] if u["manifest_id"]==brief["manifest_id"] for c in u["courses"])
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM learners WHERE id=%s",(learner,)).fetchone()["family_id"]
        token=db.execute("SELECT browser_token_hash FROM classrooms WHERE session_id=%s",(sid,)).fetchone()["browser_token_hash"]
        source=db.execute("SELECT source_snapshot FROM family_courses WHERE course_id=%s",(selection["course_id"],)).fetchone()["source_snapshot"]
    path=object_path(owner,UUID(other));first=object_path(owner,UUID(exact));book=revision_path(source["reader_sha"],owner)
    original=book.read_bytes()
    assert status()=="available"
    path.unlink()
    try:
        assert status()=="resume_audio_missing" and release_status()=="source_unavailable"
        assert a.post(endpoint,json=selection).status_code==409
        assert a.post(ROOT+"/learners/"+sibling+"/unit-classrooms",json=selection).status_code==409
        # A bad remaining recording must not be hidden by the missing one.
        first.write_bytes(other_data)
        assert status()=="source_unavailable" and a.post(resume,json=selection).status_code==409
        first.write_bytes(data)
        # No degrading on dangling symlinks, malformed pins, foreign owner, or missing book.
        try:path.symlink_to(path.parent/"not-a-real-audio")
        except (OSError,NotImplementedError):
            # Windows may not grant the test process symlink creation rights.
            import os
            if os.name!="nt":raise
        else:
            assert status()=="source_unavailable" and a.post(resume,json=selection).status_code==409
            path.unlink()
            path.symlink_to(path)
            assert status()=="source_unavailable" and a.post(resume,json=selection).status_code==409
            path.unlink()
        def change_source(value):
            with database.transaction() as db:
                db.execute("UPDATE family_courses SET source_snapshot=%s WHERE course_id=%s",(Jsonb(value),selection["course_id"]))
        invalid=deepcopy(source);invalid["pupil_audio_pins"]["w-read-2"]["sha256"]="z"*64
        change_source(invalid)
        assert status()=="source_unavailable" and a.post(resume,json=selection).status_code==409
        invalid=deepcopy(source)
        invalid["pupil_audio"][1]["media_id"]=foreign
        invalid["pupil_audio_pins"]["w-read-2"]["media_id"]=foreign
        change_source(invalid)
        assert status()=="source_unavailable" and a.post(resume,json=selection).status_code==409
        change_source(source)
        book.unlink()
        assert status()=="source_unavailable" and a.post(resume,json=selection).status_code==409
        book.write_bytes(original)
        # Ambiguous missing whole storage/family directory is not a missing leaf.
        moved=path.parent.with_name(path.parent.name+"-moved");path.parent.rename(moved)
        try:assert status()=="source_unavailable" and a.post(resume,json=selection).status_code==409
        finally:moved.rename(path.parent)
        # Explicit same-room resume; token rotates, phase and evidence preserved.
        response=a.post(resume,json=selection)
        assert response.status_code==200,response.text
        resumed=response.json()
        assert resumed["session_id"]==sid and resumed["phase"]==before["phase"] and resumed["evidence"]==before["evidence"]
        assert not resumed["activity"]["pupil_audio"]["available"]
        with database.transaction() as db:
            assert db.execute("SELECT browser_token_hash FROM classrooms WHERE session_id=%s",(sid,)).fetchone()["browser_token_hash"]!=token
            assert db.execute("SELECT count(*) AS n FROM classrooms").fetchone()["n"]==1
        assert a.get(base+"/pupil-audio/w-read-2").status_code==409
        # Original bytes can be restored, no republishing. Same-name different data cannot.
        path.write_bytes(data)
        assert status()=="source_unavailable" and a.post(resume,json=selection).status_code==409
        path.write_bytes(other_data)
        assert status()=="available" and release_status()=="available"
        path.unlink()
        event("pupil_audio_skip");event("continue");event("picture","choice-a")
        assert a.get(base+"/workbook-audio/w-workbook").status_code==409
        done=event("workbook_skip")
        assert done["phase"]=="done"
        assert [e["result"] for e in done["evidence"]]==["pupil_audio_completed","reading_viewed","pupil_audio_unavailable","reading_viewed","comprehension_correct","workbook_unavailable"]
    finally:
        if path.is_symlink():path.unlink()
        path.write_bytes(other_data);first.write_bytes(data);book.write_bytes(original)
