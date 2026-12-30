"""Private, fileless speaking-turn tests with actual browser codec fixtures."""
import base64
import os
import shutil
import subprocess
from threading import Event,Timer
import sys
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from curriculum import Draft,colors_draft
from main import create_app
from test_main import database,HEADERS
import local_classroom_speech as speech
import media_runtime

ORIGIN="http://127.0.0.1"


def publish_speaking(db):
    body=colors_draft().model_dump()
    body["workflow"]=[{"id":"w-speak","kind":"speaking","prompt":"Say: The book is on the table.","teacher_action":"listen"},
        {"id":"w-quiz","kind":"picture",**body["activities"]["picture"]}]
    return db.publish_snapshot("my-colors",0,Draft.model_validate(body))


def guardian(db):
    client=TestClient(create_app(db),base_url=ORIGIN,client=("127.0.0.1",50000))
    key=client.post("/api/studio/families",headers=HEADERS).json()["key"]
    assert client.post("/api/family/login",json={"key":key}).status_code==200
    learner=client.post("/api/family/learners",json={"label":"Synthetic local voice","consent":True}).json()
    return client,learner


def recording(mime="audio/webm",source="flite=text='The book is on the table.':voice=slt",duration=None):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required.")
    encoding={"audio/webm":["-c:a","libopus","-f","webm"],
              "audio/ogg":["-c:a","libopus","-f","ogg"],
              "audio/mp4":["-c:a","aac","-movflags","frag_keyframe+empty_moov","-f","mp4"]}[mime]
    command=["ffmpeg","-v","error","-f","lavfi","-i",source]
    if duration:command+=["-t",str(duration)]
    return subprocess.check_output(command+encoding+["pipe:1"],timeout=10)


def message(mime="audio/webm",data=b"fixture",activity="w-speak"):
    return {"kind":"speech","consent":True,"activity_id":activity,"mime":mime,
            "payload":base64.b64encode(data).decode()}


def test_fileless_real_codec_bounds_and_cancellation():
    for mime in ("audio/webm","audio/mp4","audio/ogg"):
        pcm=speech.decode(recording(mime),mime,Event())
        assert 4800<len(pcm)<speech.MAX_SAMPLES*2 and any(pcm)
    silence=speech.decode(recording(source="anullsrc=r=16000:cl=mono",duration=2),"audio/webm",Event())
    assert not any(silence)
    for mime,data in (("audio/mp4",recording()),("audio/webm",b"bad"),
                      ("audio/webm",recording(source="anullsrc=r=16000:cl=mono",duration=8)),
                      ("audio/webm",b"x"*(speech.MAX_BYTES+1))):
        with pytest.raises(speech.Unverified):
            speech.decode(data,mime,Event())
    video=subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i","color=s=32x32:r=5:d=1",
        "-f","lavfi","-i","anullsrc=r=16000:cl=mono","-shortest","-c:v","libvpx","-c:a","libopus","-f","webm","pipe:1"],timeout=10)
    with pytest.raises(speech.Unverified):
        speech.decode(video,"audio/webm",Event())
    cancel=Event();cancel.set()
    with pytest.raises(speech.Cancelled):
        speech.decode(recording(),"audio/webm",cancel)
    data=b"x"*176000
    assert speech._pipe([sys.executable,"-c","import sys,time;time.sleep(.3);print(len(sys.stdin.buffer.read()))"],
                        data,Event(),timeout=3,limit=20).strip()==b"176000"
    cancel=Event();timer=Timer(.2,cancel.set);timer.start()
    now=time.monotonic()
    try:
        with pytest.raises(speech.Cancelled):
            speech._pipe([sys.executable,"-c","import time;time.sleep(20)"],b"",cancel,timeout=25,limit=10)
        assert time.monotonic()-now<3
    finally:
        timer.cancel()
    assert speech.SLOT.acquire(blocking=False)
    try:
        assert speech.recognize("dGVzdA==","audio/webm",object())=={"status":"busy"}
    finally:
        speech.SLOT.release()


def test_guardian_local_route_is_independent_and_rechecks(database,monkeypatch):
    publish_speaking(database)
    a,child=guardian(database);b,_=guardian(database)
    root="/api/family/learners/"+child["id"]
    room=a.post(root+"/classrooms",json={"course_id":"my-colors"}).json()
    assert room["phase"]=="w-speak"
    url="/api/classrooms/"+room["session_id"]+"/media"
    headers={"Origin":ORIGIN}
    monkeypatch.setattr(media_runtime,"provider",lambda kind:("https://example.org","synthetic") if kind=="speech" else None)
    monkeypatch.setattr(media_runtime,"_request",lambda *args,**kw:pytest.fail("No external fallback"))
    monkeypatch.setattr(speech,"configured",lambda:object())
    assert not child["local_speech_consent"] and not child["media_consent"]
    assert b.put(root+"/local-speech-consent",json={"consent":True}).status_code==404
    assert a.put(root+"/local-speech-consent",json={"consent":"true"}).status_code==422
    assert a.put(root+"/media-consent",json={"consent":True}).json()["local_speech_consent"] is False
    assert a.get(url).json()=={"speech":True,"vision":False,"local_speech":False}
    with pytest.raises(WebSocketDisconnect):
        with a.websocket_connect("ws://127.0.0.1"+url+"/local-speech",headers=headers):pass
    assert a.put(root+"/media-consent",json={"consent":False}).status_code==200
    assert a.put(root+"/local-speech-consent",json={"consent":True}).json()["media_consent"] is False
    assert a.get(url).json()=={"speech":False,"vision":False,"local_speech":True}
    remote=TestClient(create_app(database),base_url=ORIGIN,client=("192.0.2.1",50000))
    remote.cookies.update(a.cookies)
    assert remote.get(url).json()["local_speech"] is False
    for client,h in ((b,headers),(a,{"Origin":"http://other.example"})):
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("ws://127.0.0.1"+url+"/local-speech",headers=h):pass
    calls=[]
    def recognized(*args):
        calls.append(args[1])
        return {"status":"draft","text":"Synthetic text"}
    monkeypatch.setattr(speech,"recognize",recognized)
    with a.websocket_connect("ws://127.0.0.1"+url+"/local-speech",headers=headers) as ws:
        ws.send_json(message(activity="stale"))
        assert ws.receive_json()=={"status":"unverified"}
    assert not calls
    with a.websocket_connect("ws://127.0.0.1"+url+"/local-speech",headers=headers) as ws:
        ws.send_json(message())
        assert ws.receive_json()=={"status":"draft","text":"Synthetic text"}
    assert calls==["audio/webm"]
    assert a.get(url.removesuffix("/media")).json()["evidence"]==[]
    started,stopped=Event(),Event()
    def blocked(_payload,_mime,_cfg,cancel):
        started.set()
        assert cancel.wait(4)
        stopped.set()
        return {"status":"draft","text":"Late canceled result"}
    monkeypatch.setattr(speech,"recognize",blocked)
    with a.websocket_connect("ws://127.0.0.1"+url+"/local-speech",headers=headers) as ws:
        ws.send_json(message())
        assert started.wait(3)
    assert stopped.wait(4)
    # Revoked during a provider-free inference: do not return late text.
    def revoked(*args):
        with database.transaction() as db:
            db.execute("UPDATE learners SET local_speech_consent=false WHERE id=%s",(child["id"],))
        return {"status":"draft","text":"Must not be delivered"}
    monkeypatch.setattr(speech,"recognize",revoked)
    with a.websocket_connect("ws://127.0.0.1"+url+"/local-speech",headers=headers) as ws:
        ws.send_json(message())
        assert ws.receive_json()=={"status":"unverified"}
    a.put(root+"/local-speech-consent",json={"consent":True})
    # Only explicit practice completion writes an ungraded event, with no text.
    result=a.post(url.removesuffix("/media")+"/events",json={"event_id":str(uuid4()),"activity_id":"w-speak","kind":"practice_done"}).json()
    assert result["phase"]=="w-quiz" and result["evidence"]==[{"stage":"w-speak","result":"speaking_practiced_unverified"}]
    with database.transaction() as db:
        rows=db.execute("SELECT input,result FROM classroom_events WHERE session_id=%s",(room["session_id"],)).fetchall()
        assert len(rows)==1 and "Synthetic" not in str(rows[0]["input"])
    assert a.get(url).json()["local_speech"] is False
    with pytest.raises(WebSocketDisconnect):
        with a.websocket_connect("ws://127.0.0.1"+url+"/local-speech",headers=headers):pass


@pytest.mark.skipif(os.getenv("SFB_REAL_LOCAL_ASR")!="1",reason="Explicit verified local ASR dependency required")
def test_real_private_turn_with_pinned_engine(database,monkeypatch):
    monkeypatch.setenv("STUDY_LOCAL_CLASSROOM_ASR","1")
    cfg=speech.configured()
    assert cfg
    before=set(cfg[1][0].parent.iterdir())
    publish_speaking(database)
    a,child=guardian(database)
    root="/api/family/learners/"+child["id"]
    room=a.post(root+"/classrooms",json={"course_id":"my-colors"}).json()
    url="/api/classrooms/"+room["session_id"]+"/media"
    headers={"Origin":ORIGIN}
    a.put(root+"/local-speech-consent",json={"consent":True})
    assert a.get(url).json()["local_speech"] is True
    monkeypatch.setattr(media_runtime,"_request",lambda *args,**kw:pytest.fail("No external service"))
    for mime in ("audio/webm","audio/mp4","audio/ogg"):
        with a.websocket_connect("ws://127.0.0.1"+url+"/local-speech",headers=headers) as ws:
            ws.send_json(message(mime,recording(mime)))
            result=ws.receive_json()
            assert result["status"]=="draft" and "book" in result["text"].lower(),result
    with a.websocket_connect("ws://127.0.0.1"+url+"/local-speech",headers=headers) as ws:
        ws.send_json(message(data=recording(source="anullsrc=r=16000:cl=mono",duration=2)))
        assert ws.receive_json()=={"status":"unverified"}
    assert set(cfg[1][0].parent.iterdir())==before
    assert a.get(url.removesuffix("/media")).json()["evidence"]==[]
    # Explicit local opt-in and public denial are separate from guardian permission.
    monkeypatch.delenv("STUDY_LOCAL_CLASSROOM_ASR")
    assert a.get(url).json()["local_speech"] is False
    monkeypatch.setenv("STUDY_LOCAL_CLASSROOM_ASR","1")
    monkeypatch.setenv("STUDY_PILOT_MODE","1")
    assert speech.configured() is None
    monkeypatch.delenv("STUDY_PILOT_MODE")
    monkeypatch.setenv("STUDY_PUBLIC_ORIGIN","https://public.example")
    assert speech.configured() is None


def test_source_coaching_only_ungraded_current_owned_stage(database,monkeypatch,tmp_path):
    from test_workbook_companion import fixture,ROOT
    from test_private_reading import private_env
    from authoring_queue import AuthoringQueue
    from family_authoring import prepare_family
    private_env(monkeypatch,tmp_path)
    a,child=guardian(database)
    other,_=guardian(database)
    _,brief,*_=fixture(a)
    assert a.post(ROOT+"/paired-reader-authoring-jobs",json=brief).status_code==202
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    queue.succeed(job,prepare_family(job["request"]),[])
    course=a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve").json()["course_id"]
    learner=ROOT+"/learners/"+child["id"]
    room=a.post(learner+"/classrooms",json={"course_id":course}).json()
    url="/api/classrooms/"+room["session_id"]
    ws_url="ws://127.0.0.1"+url+"/media/local-speech"
    headers={"Origin":ORIGIN}
    monkeypatch.setattr(speech,"configured",lambda:object())
    monkeypatch.setattr(media_runtime,"_request",lambda *args,**kwargs:pytest.fail("No external request"))
    calls=[]
    def recognized(*args):
        calls.append(args[1])
        return {"status":"draft","text":"Please wait."}
    monkeypatch.setattr(speech,"recognize",recognized)
    def turn(activity):
        with a.websocket_connect(ws_url,headers=headers) as ws:
            ws.send_json(message(activity=activity))
            return ws.receive_json()
    def advance(kind,choice=None):
        body={"activity_id":room["phase"],"event_id":str(uuid4()),"kind":kind}
        if choice:body["choice"]=choice
        r=a.post(url+"/events",json=body)
        assert r.status_code==200,r.text
        return r.json()
    assert room["activity"]["kind"]=="reading"
    assert not a.get(url+"/media").json()["local_speech"]
    with pytest.raises(WebSocketDisconnect):
        with a.websocket_connect(ws_url,headers=headers):pass
    assert a.put(learner+"/local-speech-consent",json={"consent":True}).status_code==200
    assert a.get(url+"/media").json()["local_speech"]
    with pytest.raises(WebSocketDisconnect):
        with other.websocket_connect(ws_url,headers=headers):pass
    assert turn("w-workbook")=={"status":"unverified"} and not calls
    for _ in range(2):
        assert turn(room["phase"])=={"status":"draft","text":"Please wait."}
        assert a.get(url).json()==room
        room=advance("continue")
    assert room["activity"]["kind"]=="comprehension"
    assert not a.get(url+"/media").json()["local_speech"]
    with pytest.raises(WebSocketDisconnect):
        with a.websocket_connect(ws_url,headers=headers):pass
    room=advance("picture","choice-a")
    assert room["activity"]["kind"]=="workbook"
    assert a.get(url+"/media").json()["local_speech"]
    assert turn(room["phase"])=={"status":"draft","text":"Please wait."}
    assert a.get(url).json()==room
    assert len(calls)==3
    assert a.put(learner+"/local-speech-consent",json={"consent":False}).status_code==200
    assert not a.get(url+"/media").json()["local_speech"]
    room=advance("workbook_attempt")
    assert room["phase"]=="done"
    assert [x["result"] for x in room["evidence"]]==[
        "reading_viewed","reading_viewed","comprehension_correct","workbook_attempted"]
    with database.transaction() as db:
        events=db.execute("SELECT input FROM classroom_events WHERE session_id=%s",(room["session_id"],)).fetchall()
    assert len(events)==4 and "Please wait" not in str(events)
