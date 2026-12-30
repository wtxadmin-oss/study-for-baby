"""Private server ASR requires independent guardian grant, exact TLS edge and one-use ticket."""
import base64
from secrets import token_urlsafe
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from main import create_app,cookie_name
from test_main import database
from test_local_classroom_speech import publish_speaking
import local_classroom_speech as speech
import media_runtime

ORIGIN="https://pilot-asr.test"
EDITOR="synthetic-private-voice-editor-key-only"

def test_private_server_ticket_scope_and_revocation(database,monkeypatch):
    edge=token_urlsafe(32)
    for key,value in {
        "STUDY_PILOT_MODE":"1","STUDY_PUBLIC_ORIGIN":ORIGIN,"STUDY_EDITOR_KEY":EDITOR,
        "STUDY_PILOT_PRIVATE_LOCAL_ASR":"0","SFB_PRIVATE_ASR_EDGE_KEY":edge,
        "STUDY_MEDIA_SPEECH_URL":"https://example.invalid/speech","STUDY_MEDIA_SPEECH_KEY":"synthetic"
    }.items():monkeypatch.setenv(key,value)
    monkeypatch.setattr(speech,"private_configured",lambda:object())
    monkeypatch.setattr(media_runtime,"_request",lambda *args,**kwargs:pytest.fail("No external media"))
    calls=[]
    def asr(*args):
        calls.append("native")
        return {"status":"draft","text":"Momo, please wait."}
    monkeypatch.setattr(speech,"recognize",asr)
    publish_speaking(database)
    headers={"Origin":ORIGIN,"X-SFB-Private-ASR-Edge":edge}
    app=create_app(database)
    editor=TestClient(app,base_url=ORIGIN,headers=headers)
    assert editor.post("/api/studio/login",json={"key":EDITOR}).status_code==200
    def family():
        key=editor.post("/api/studio/families").json()["key"]
        client=TestClient(app,base_url=ORIGIN,headers=headers)
        assert client.post("/api/family/login",json={"key":key}).status_code==200
        learner=client.post("/api/family/learners",json={"label":"Synthetic private voice","consent":True}).json()
        return client,key,learner["id"]
    a,key,child=family()
    other,_,_=family()
    learner="/api/family/learners/"+child
    assert a.put(learner+"/local-speech-consent",json={"consent":True}).status_code==200
    room=a.post(learner+"/classrooms",json={"course_id":"my-colors"}).json()
    sid=room["session_id"];path="/api/classrooms/"+sid+"/media"
    ticket_path="/api/family/classrooms/"+sid+"/private-speech-ticket"
    consent_path=learner+"/private-speech-consent"
    def cap(client=a):
        return client.get(path).json()
    assert not cap()["local_speech"]
    assert a.put(consent_path,json={"consent":True}).status_code==403
    assert a.post(ticket_path,json={"activity_id":"w-speak"}).status_code==403
    monkeypatch.setenv("STUDY_PILOT_PRIVATE_LOCAL_ASR","1")
    assert not cap()["local_speech"],"own-computer consent must not promote"
    assert not a.get("/api/family/learners").json()["learners"][0]["private_speech_consent"]
    assert a.get("/api/family/learners").json()["private_speech_available"]
    assert a.put(consent_path,json={"consent":True},headers={"X-SFB-Private-ASR-Edge":"fake"}).status_code==403
    assert a.put(consent_path,json={"consent":True}).status_code==200
    assert a.put(learner+"/media-consent",json={"consent":True}).status_code==200
    assert cap()=={"speech":False,"vision":False,"local_speech":True,"local_speech_target":"private_server"}
    dashboard=editor.get("/api/studio/admin/status")
    assert dashboard.status_code==200 and dashboard.json()["providers"]["private_speech"]
    assert not dashboard.json()["providers"]["speech"] and edge not in dashboard.text
    assert not a.get(path,headers={"X-SFB-Private-ASR-Edge":"fake"}).json()["local_speech"]
    assert other.get(path).status_code==404
    assert other.post(ticket_path,json={"activity_id":"w-speak"}).status_code==403
    assert a.post(ticket_path,json={"activity_id":"w-quiz"}).status_code==403
    def mint():
        r=a.post(ticket_path,json={"activity_id":"w-speak"})
        assert r.status_code==200,r.status_code
        return r.json()["ticket"]
    def payload(ticket=None):
        return {"activity_id":"w-speak","kind":"speech","consent":True,"mime":"audio/webm",
                "payload":base64.b64encode(b"synthetic").decode(),**({"private_ticket":ticket} if ticket else {})}
    def ws_headers():
        return {**headers,"Cookie":cookie_name(sid)+"="+a.cookies.get(cookie_name(sid))}
    ws_url=ORIGIN.replace("https:","wss:")+path+"/local-speech"
    def turn(ticket=None):
        with a.websocket_connect(ws_url,headers=ws_headers()) as socket:
            socket.send_json(payload(ticket))
            return socket.receive_json()
    ticket=mint()
    assert turn()=={"status":"unverified"} and not calls
    assert turn(ticket)=={"status":"draft","text":"Momo, please wait."} and len(calls)==1
    assert turn(ticket)=={"status":"unverified"} and len(calls)==1
    stale=mint();fresh=mint()
    assert turn(stale)=={"status":"unverified"}
    assert turn(fresh)["status"]=="draft"
    with pytest.raises(WebSocketDisconnect):
        with a.websocket_connect(ws_url,headers={**ws_headers(),"Origin":"https://other.test"}):pass
    with pytest.raises(WebSocketDisconnect):
        with a.websocket_connect(ws_url,headers={**ws_headers(),"X-SFB-Private-ASR-Edge":"fake"}):pass
    with pytest.raises(WebSocketDisconnect):
        with a.websocket_connect(ORIGIN.replace("https:","wss:")+path+"/live",headers=ws_headers()):pass
    stale=mint()
    assert a.put(consent_path,json={"consent":False}).status_code==200
    assert not cap()["local_speech"]
    assert a.put(consent_path,json={"consent":True}).status_code==200
    assert turn(stale)=={"status":"unverified"}
    expired=mint()
    with database.transaction() as db:
        db.execute("UPDATE private_speech_tickets SET expires_at=now()-interval '1 second'")
    assert turn(expired)=={"status":"unverified"}
    stale=mint()
    assert a.delete("/api/family/login").status_code==200
    assert a.post(ticket_path,json={"activity_id":"w-speak"}).status_code==401
    assert turn(stale)=={"status":"unverified"}
    assert a.post("/api/family/login",json={"key":key}).status_code==200
    fresh=mint()
    def revoke_during(*args):
        with database.transaction() as db:
            db.execute("UPDATE learners SET private_speech_consent=false WHERE id=%s",(child,))
        return {"status":"draft","text":"Momo, please wait."}
    monkeypatch.setattr(speech,"recognize",revoke_during)
    assert turn(fresh)=={"status":"unverified"}
    assert a.get("/api/classrooms/"+sid).json()==room
    assert a.put(consent_path,json={"consent":True}).status_code==200
    explicit=a.post("/api/classrooms/"+sid+"/events",json={"event_id":str(uuid4()),"activity_id":"w-speak","kind":"practice_done"})
    assert explicit.status_code==200 and explicit.json()["phase"]=="w-quiz"
    assert a.post(ticket_path,json={"activity_id":"w-quiz"}).status_code==403
    monkeypatch.setenv("STUDY_PILOT_PRIVATE_LOCAL_ASR","0")
    assert not cap()["local_speech"]


def test_private_speech_migration_keeps_old_consent_separate(database,monkeypatch):
    from test_local_classroom_speech import guardian
    a,child=guardian(database)
    path="/api/family/learners/"+child["id"]
    assert a.put(path+"/local-speech-consent",json={"consent":True}).status_code==200
    with database.transaction() as db:
        db.execute("DROP TABLE private_speech_tickets")
        db.execute("ALTER TABLE learners DROP COLUMN private_speech_consent")
        db.execute("DELETE FROM study_schema_migrations WHERE filename='029_private_speech_ticket.sql'")
    database.migrate();database.migrate()
    row=a.get("/api/family/learners").json()["learners"][0]
    assert row["local_speech_consent"] is True and row["private_speech_consent"] is False
    assert a.put(path+"/private-speech-consent",json={"consent":True}).status_code==403
