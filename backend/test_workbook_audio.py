"""Original workbook listening dependency using self-contained synthetic files."""
import io
import wave
import hashlib
from uuid import uuid4

from test_main import database
from test_private_reading import private_env,pdf_bytes
from test_family_library import guardian_client
from test_workbook_companion import fixture,ROOT
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from family import COOKIE,digest
from family_media import object_path
from analytics import classify


def wav_bytes(sample=1000,seconds=1):
    # Synthetic non-music PCM for tests of exact object bytes and playback.
    buf=io.BytesIO()
    with wave.open(buf,"wb") as wav:
        wav.setparams((1,2,16000,0,"NONE","not compressed"))
        wav.writeframes(int(sample).to_bytes(2,"little",signed=True)*16000*seconds)
    return buf.getvalue()


def make_audio_pair(a):
    _,brief,_,_,_,body=fixture(a)
    data=pdf_bytes(["Unit 1 Our new school","2 Listen and draw. Track 1.01. 3 Listen and color. Track 1.02. 4 Count pencils."])
    workbook=a.post(ROOT+"/library/readers",data={"title":"Synthetic listening workbook","rights":"true"},
        files={"file":("listening.pdf",data,"application/pdf")}).json()
    body["activity_book"]={**body["activity_book"],"reader_id":workbook["id"]}
    pair=a.post(ROOT+"/library/unit-sources",json=body).json()
    first=brief.pop("workbook")
    brief.update(manifest_id=pair["id"],workbook_exercises=[
        {**first,"label":"2 Listen and draw.","audio":{"track_label":"Track 1.01","media_id":None}},
        {**first,"label":"3 Listen and color.","audio":{"track_label":"Track 1.02","media_id":None}},
        {**first,"label":"4 Count pencils."}])
    return brief


def test_workbook_audio_exact_owned_pin_and_independent_ungraded_events(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    a,b=guardian_client(database),guardian_client(database)
    brief=make_audio_pair(a)
    media=ROOT+"/library/media"
    data,replacement=wav_bytes(1000),wav_bytes(2000)
    def upload(client,content):
        r=client.post(media,files={"file":("same-name.wav",content,"audio/wav")})
        assert r.status_code==201,r.text
        return r.json()["id"]
    exact,other,foreign=upload(a,data),upload(a,replacement),upload(b,data)
    exercises=brief["workbook_exercises"]
    request=ROOT+"/paired-reader-authoring-jobs"
    exercises[0]["audio"]["media_id"]=foreign
    assert a.post(request,json=brief).status_code==404
    exercises[0]["audio"]["media_id"]=exact
    exercises[0]["audio"]["track_label"]="Track 9.99"
    assert a.post(request,json=brief).status_code==422
    exercises[0]["audio"]["track_label"]="Track 1.01"
    exercises[0]["audio"]["sha256"]="f"*64 # cannot supply own hash
    assert a.post(request,json=brief).status_code==422
    del exercises[0]["audio"]["sha256"]
    queued=a.post(request,json=brief)
    assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    source=job["request"]["source"]
    assert source["workbook_audio_pins"]=={"w-workbook-1":{"track_label":"Track 1.01","media_id":exact,
        "sha256":hashlib.sha256(data).hexdigest(),"mime":"audio/wav","size":len(data)}}
    result=prepare_family(job["request"])
    queue.succeed(job,result,[])
    approve=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    with database.transaction() as db:
        fid=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    from uuid import UUID
    pinned=object_path(fid,UUID(exact))
    pinned.write_bytes(replacement)
    assert a.post(approve).status_code==409
    pinned.write_bytes(data)
    course=a.post(approve).json()["course_id"]
    learner=a.post(ROOT+"/learners",json={"label":"Synthetic listening","consent":True}).json()["id"]
    def start():
        r=a.post(ROOT+"/learners/"+learner+"/classrooms",json={"course_id":course})
        assert r.status_code==201,r.text
        return r.json()
    def base(room):
        return "/api/classrooms/"+room["session_id"]
    def event(room,kind,status=200,choice=None,eid=None,activity=None):
        payload={"event_id":eid or str(uuid4()),"activity_id":activity or room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        res=a.post(base(room)+"/events",json=payload)
        assert res.status_code==status,res.text
        return res.json()
    def reach_audio(room):
        assert a.get(base(room)+"/workbook-audio/w-workbook-1").status_code==404
        for kind,choice in (("continue",None),("continue",None),("picture","choice-a")):
            room=event(room,kind,choice=choice)
        assert room["phase"]=="w-workbook-1"
        return room
    room=reach_audio(start())
    url=base(room)+"/workbook-audio/w-workbook-1"
    assert room["activity"]["workbook_audio"]=={"track_label":"Track 1.01","available":True,"played":False}
    assert exact not in str(room) and other not in str(room)
    assert a.get(url).content==data and "no-store" in a.get(url).headers["cache-control"]
    assert b.get(url).status_code==404
    assert a.get(base(room)+"/workbook-audio/w-workbook-2").status_code==404
    assert a.get(base(room)+"/workbook-audio/"+other).status_code==404
    event(room,"workbook_attempt",409)
    eid=str(uuid4())
    seen=event(room,"workbook_audio_played",eid=eid)
    assert seen["phase"]=="w-workbook-1" and seen["activity"]["workbook_audio"]["played"]
    assert seen["evidence"][-1]=={"stage":"w-workbook-1","result":"workbook_audio_completed"}
    assert classify("workbook_audio_completed")=="observation"
    assert event(seen,"workbook_audio_played",eid=eid)==seen
    assert event(seen,"workbook_audio_played")==seen # replay is not another observation
    assert a.get(base(seen)).json()==seen
    # Another upload with the same name can't replace the pinned audio.
    assert upload(a,replacement)!=exact
    assert a.get(url).content==data
    two=event(seen,"workbook_attempt")
    assert two["activity"]["workbook_audio"]=={"track_label":"Track 1.02","available":False,"played":False}
    assert a.get(url).status_code==404
    event(two,"workbook_audio_played",409)
    event(two,"workbook_audio_played",409,activity="w-workbook-1")
    three=event(two,"workbook_skip")
    assert three["phase"]=="w-workbook-3" and "workbook_audio" not in three["activity"]
    event(three,"workbook_audio_played",409)
    done=event(three,"workbook_attempt")
    assert done["phase"]=="done" and [e["result"] for e in done["evidence"]][-5:]==[
        "comprehension_correct","workbook_audio_completed","workbook_attempted","workbook_unavailable","workbook_attempted"]
    assert done["workbook_progress"]["attempted"]==2 and done["workbook_progress"]["unverified"]==1
    history=a.get(ROOT+"/learners/"+learner+"/classrooms").json()["rooms"][0]
    assert history["workbook_audio_played"]==1 and history["workbook_attempted"]==2
    # A failed or replaced track can't turn an earlier playback report into
    # a second attempt with available original. Prior reading remains correct.
    corrupted=reach_audio(start())
    seen=event(corrupted,"workbook_audio_played")
    pinned.write_bytes(replacement)
    try:
        assert a.get(base(seen)+"/workbook-audio/w-workbook-1").status_code==409
        refreshed=a.get(base(seen)).json()
        assert not refreshed["activity"]["workbook_audio"]["available"]
        assert not refreshed["activity"]["workbook_audio"]["played"]
        event(refreshed,"workbook_audio_played",409)
        skipped=event(refreshed,"workbook_attempt")
        assert skipped["result"]=="workbook_unavailable" and skipped["phase"]=="w-workbook-2"
        assert any(e["result"]=="comprehension_correct" for e in skipped["evidence"])
    finally:
        pinned.write_bytes(data)
