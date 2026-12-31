"""A separate own-computer speech grant for explicit text-choice confirmation."""
import os
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from curriculum import Draft,colors_draft
from main import create_app
from test_main import database,HEADERS
from test_local_classroom_speech import guardian,message,recording,ORIGIN
import local_classroom_speech as speech
import media_runtime


def publish_choices(db):
    body=colors_draft().model_dump()
    options=[{"id":"book","label":"The book is on the table.","asset_id":"red-circle"},
             {"id":"ball","label":"The ball is on the chair.","asset_id":"blue-circle"}]
    body["workflow"]=[
        {"id":"w-understand","kind":"comprehension","prompt":"Where is the book?","options":options,"correct_option_id":"book"},
        {"id":"w-exercise","kind":"exercise","prompt":"Where is the ball?","options":options,"correct_option_id":"ball"}]
    return db.publish_snapshot("my-colors",0,Draft.model_validate(body))


def setup(database):
    publish_choices(database)
    a,child=guardian(database)
    root="/api/family/learners/"+child["id"]
    room=a.post(root+"/classrooms",json={"course_id":"my-colors"}).json()
    assert room["phase"]=="w-understand"
    return a,child,root,room,"/api/classrooms/"+room["session_id"]


def test_choice_speech_is_independent_and_rechecks(database,monkeypatch):
    a,child,root,room,url=setup(database)
    b,_=guardian(database)
    assert child["choice_speech_consent"] is False
    monkeypatch.setattr(speech,"configured",lambda:object())
    monkeypatch.setattr(media_runtime,"provider",lambda kind:("https://example.org","synthetic") if kind=="speech" else None)
    monkeypatch.setattr(media_runtime,"_request",lambda *args,**kw:pytest.fail("No external service"))
    for grant in ("local-speech-consent","media-consent"):
        assert a.put(root+"/"+grant,json={"consent":True}).is_success
    assert b.put(root+"/choice-speech-consent",json={"consent":True}).status_code==404
    assert a.put(root+"/choice-speech-consent",json={"consent":"true"}).status_code==422
    assert not a.get(url+"/media").json().get("choice_speech")
    def connect(client=a,path="/choice-speech",origin=ORIGIN):
        return client.websocket_connect("ws://127.0.0.1"+url+"/media"+path,headers={"Origin":origin})
    with pytest.raises(WebSocketDisconnect):
        with connect():pass
    assert a.put(root+"/choice-speech-consent",json={"consent":True}).json()["choice_speech_consent"]
    assert a.get(url+"/media").json()=={"speech":True,"vision":False,"local_speech":False,"choice_speech":True}
    remote=TestClient(create_app(database),base_url=ORIGIN,client=("192.0.2.1",50000))
    remote.cookies.update(a.cookies)
    assert not remote.get(url+"/media").json().get("choice_speech")
    for client,path,origin in [(a,"/local-speech",ORIGIN),(b,"/choice-speech",ORIGIN),(a,"/choice-speech","http://other.example"),(remote,"/choice-speech",ORIGIN)]:
        with pytest.raises(WebSocketDisconnect):
            with connect(client,path,origin):pass
    calls=[]
    def recognized(*args):
        calls.append(args[1]);return {"status":"draft","text":"The book is on the table."}
    monkeypatch.setattr(speech,"recognize",recognized)
    for payload in [message(activity="w-exercise"),{**message(activity="w-understand"),"private_ticket":"x"*43}]:
        with connect() as ws:
            ws.send_json(payload);assert ws.receive_json()=={"status":"unverified"}
    assert not calls
    with connect() as ws:
        ws.send_json(message(activity="w-understand"))
        assert ws.receive_json()=={"status":"draft","text":"The book is on the table."}
    assert calls==["audio/webm"]
    assert a.get(url).json()["evidence"]==[]
    def revoke(*args):
        with database.transaction() as db:
            db.execute("UPDATE learners SET choice_speech_consent=false WHERE id=%s",(child["id"],))
        return {"status":"draft","text":"Should not be delivered"}
    monkeypatch.setattr(speech,"recognize",revoke)
    with connect() as ws:
        ws.send_json(message(activity="w-understand"))
        assert ws.receive_json()=={"status":"unverified"}
    assert not a.get(url+"/media").json().get("choice_speech")
    a.put(root+"/choice-speech-consent",json={"consent":True})
    monkeypatch.setattr(media_runtime.private_speech,"enabled_for",lambda req:True)
    assert not a.get(url+"/media").json().get("choice_speech")
    with pytest.raises(WebSocketDisconnect):
        with connect():pass
    monkeypatch.setattr(media_runtime.private_speech,"enabled_for",lambda req:False)
    # A confirmed choice is the existing event; speech text is never evidence.
    result=a.post(url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-understand","kind":"picture","choice":"book"}).json()
    assert result["phase"]=="w-exercise" and result["evidence"]==[{"stage":"w-understand","result":"comprehension_correct"}]
    with connect() as ws:
        ws.send_json(message(activity="w-understand"))
        assert ws.receive_json()=={"status":"unverified"}
    result=a.post(url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-exercise","kind":"picture","choice":"book"}).json()
    assert result["phase"]=="done" and result["evidence"][-1]["result"]=="exercise_other"
    assert not a.get(url+"/media").json().get("choice_speech")
    with database.transaction() as db:
        events=db.execute("SELECT input,result FROM classroom_events WHERE session_id=%s",(room["session_id"],)).fetchall()
        assert len(events)==2 and all("The book" not in str(e["input"]) for e in events)


@pytest.mark.skipif(os.getenv("SFB_REAL_LOCAL_ASR")!="1",reason="Explicit verified offline ASR required")
def test_actual_local_choice_speech_never_advances(database,monkeypatch):
    a,child,root,room,url=setup(database)
    monkeypatch.setenv("STUDY_LOCAL_CLASSROOM_ASR","1")
    assert speech.configured()
    a.put(root+"/choice-speech-consent",json={"consent":True})
    assert a.get(url+"/media").json()["choice_speech"] is True
    with a.websocket_connect("ws://127.0.0.1"+url+"/media/choice-speech",headers={"Origin":ORIGIN}) as ws:
        ws.send_json(message(data=recording(),activity="w-understand"))
        result=ws.receive_json()
        assert result["status"]=="draft" and "book" in result["text"].lower(),result
    assert a.get(url).json()["evidence"]==[]


def test_choice_migration_does_not_inherit_earlier_consent(database):
    a,child=guardian(database)
    path="/api/family/learners/"+child["id"]
    assert a.put(path+"/local-speech-consent",json={"consent":True}).is_success
    assert a.put(path+"/media-consent",json={"consent":True}).is_success
    # Recreate the immediately preceding schema with existing real grants.
    with database.transaction() as db:
        db.execute("ALTER TABLE learners DROP COLUMN choice_speech_consent")
        db.execute("DELETE FROM study_schema_migrations WHERE filename='035_choice_speech_consent.sql'")
    database.migrate()
    database.migrate()
    row=a.get("/api/family/learners").json()["learners"][0]
    assert row["local_speech_consent"] and row["media_consent"]
    assert not row["choice_speech_consent"]
