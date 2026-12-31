"""Current-room ungraded conversation revisions never authorize a new scope."""
from secrets import token_urlsafe
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from test_main import database,HEADERS
from test_private_reading import private_env
from test_workbook_companion import fixture,ROOT
from test_local_classroom_speech import message
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from main import create_app,cookie_name
import local_classroom_speech as speech
import media_runtime

@pytest.mark.parametrize("mode",["own_computer","private_server"])
def test_conversation_consent_revision_current_page_and_inflight_revoke(database,monkeypatch,tmp_path,mode):
    private_env(monkeypatch,tmp_path)
    private=mode=="private_server"
    origin="https://conversation.test" if private else "http://127.0.0.1"
    editor="synthetic-conversation-editor-key-only"
    edge=token_urlsafe(32)
    if private:
        for key,value in {"STUDY_PILOT_MODE":"1","STUDY_PUBLIC_ORIGIN":origin,"STUDY_EDITOR_KEY":editor,
            "STUDY_PILOT_PRIVATE_LOCAL_ASR":"1","SFB_PRIVATE_ASR_EDGE_KEY":edge}.items():monkeypatch.setenv(key,value)
        monkeypatch.setattr(speech,"private_configured",lambda:object())
    else:monkeypatch.setattr(speech,"configured",lambda:object())
    monkeypatch.setattr(media_runtime,"_request",lambda *a,**kw:pytest.fail("No external request"))
    headers={"Origin":origin,**({"X-SFB-Private-ASR-Edge":edge} if private else {})}
    app=create_app(database)
    adm=TestClient(app,base_url=origin,headers=headers,client=("127.0.0.1",50000))
    if private:assert adm.post("/api/studio/login",json={"key":editor}).status_code==200
    def family():
        key=adm.post("/api/studio/families",headers={} if private else HEADERS).json()["key"]
        client=TestClient(app,base_url=origin,headers=headers,client=("127.0.0.1",50000))
        assert client.post(ROOT+"/login",json={"key":key}).status_code==200
        learner=client.post(ROOT+"/learners",json={"label":"Synthetic conversation learner","consent":True}).json()["id"]
        return client,learner,key
    a,child,key=family();other,_,_=family()
    peer=TestClient(app,base_url=origin,headers=headers,client=("127.0.0.1",50000))
    assert peer.post(ROOT+"/login",json={"key":key}).status_code==200
    _,brief,*_=fixture(a)
    r=a.post(ROOT+"/paired-reader-authoring-jobs",json=brief);assert r.status_code==202,r.text
    q=AuthoringQueue(database);job=q.claim(allow_model=False);q.succeed(job,prepare_family(job["request"]),[])
    course=a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve").json()["course_id"]
    learner=ROOT+"/learners/"+child
    room=a.post(learner+"/classrooms",json={"course_id":course}).json()
    sid=room["session_id"];base="/api/classrooms/"+sid;phase=room["phase"]
    cap=base+"/media/conversation"
    consent=learner+("/private-speech-consent" if private else "/local-speech-consent")
    def capability(p=phase,client=a):
        r=client.get(cap,params={"activity_id":p});assert r.status_code==200,r.text
        return r.json()
    assert capability()=={"available":False}
    assert other.get(cap,params={"activity_id":phase}).status_code==404
    assert a.put(consent,json={"consent":True}).status_code==200
    initial=capability()
    assert initial=={"available":True,"target":mode,"revision":"1"}
    assert capability("w-workbook")=={"available":False}
    calls=[]
    def recognize(*args):
        calls.append("asr")
        return {"status":"draft","text":"Synthetic child phrase"}
    monkeypatch.setattr(speech,"recognize",recognize)
    def turn(revision,p=phase,*,expect_ticket=True):
        payload={**message(activity=p),"conversation_revision":revision}
        if private and expect_ticket:
            result=a.post(ROOT+"/classrooms/"+sid+"/private-speech-ticket",json={"activity_id":p})
            assert result.status_code==200,result.text
            payload["private_ticket"]=result.json()["ticket"]
        h={**headers,"Cookie":cookie_name(sid)+"="+a.cookies.get(cookie_name(sid))}
        url=origin.replace("http","ws")+base+"/media/local-speech"
        with a.websocket_connect(url,headers=h) as socket:
            socket.send_json(payload);return socket.receive_json()
    assert turn("0")=={"status":"unverified"} and not calls
    assert turn(initial["revision"])=={"status":"draft","text":"Synthetic child phrase"}
    assert a.get(base).json()==room
    # Revoke and reauthorize on the actual guardian endpoint during recognition.
    def revoke_regrant(*args):
        assert peer.put(consent,json={"consent":False}).status_code==200
        assert peer.put(consent,json={"consent":True}).status_code==200
        calls.append("revoked")
        return {"status":"draft","text":"must never reach browser"}
    monkeypatch.setattr(speech,"recognize",revoke_regrant)
    assert turn(initial["revision"])=={"status":"unverified"}
    changed=capability();assert changed["revision"]=="3" and changed["target"]==mode
    monkeypatch.setattr(speech,"recognize",recognize)
    assert turn(initial["revision"])=={"status":"unverified"}
    assert turn(changed["revision"])["status"]=="draft"
    assert a.get(base).json()==room and calls==["asr","revoked","asr"]
    # The new capability does not authorize scored questions or later phases.
    def advance(current,kind,choice=None):
        payload={"activity_id":current["phase"],"event_id":str(uuid4()),"kind":kind}
        if choice:payload["choice"]=choice
        r=a.post(base+"/events",json=payload);assert r.status_code==200,r.text;return r.json()
    next_room=advance(room,"continue")
    assert capability()=={"available":False}
    assert capability(next_room["phase"])["available"]
    question=advance(next_room,"continue")
    assert capability(question["phase"])=={"available":False}
    workbook=advance(question,"picture","choice-a")
    assert capability(workbook["phase"])=={"available":False}
    assert turn(changed["revision"],workbook["phase"])=={"status":"unverified"}
    with database.transaction() as db:
        rows=db.execute("SELECT input,result FROM classroom_events WHERE session_id=%s",(sid,)).fetchall()
    assert len(rows)==3 and "Synthetic child phrase" not in str(rows)


def test_ungraded_revision_migration_preserves_prior_grants(database,monkeypatch):
    from test_local_classroom_speech import guardian
    a,child=guardian(database)
    learner=ROOT+"/learners/"+child["id"]
    assert a.put(learner+"/local-speech-consent",json={"consent":True}).status_code==200
    with database.transaction() as db:
        db.execute("ALTER TABLE learners DROP COLUMN local_speech_generation, DROP COLUMN private_speech_generation")
        db.execute("DELETE FROM study_schema_migrations WHERE filename='038_ungraded_speech_revision.sql'")
    database.migrate();database.migrate()
    with database.transaction() as db:
        row=db.execute("SELECT local_speech_consent,private_speech_consent,local_speech_generation,private_speech_generation FROM learners WHERE id=%s",(child["id"],)).fetchone()
    assert row=={"local_speech_consent":True,"private_speech_consent":False,"local_speech_generation":0,"private_speech_generation":0}
