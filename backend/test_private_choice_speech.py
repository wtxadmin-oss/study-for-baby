"""Purpose-bound private-server choice ASR; no existing grant can authorize it."""
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from main import create_app,cookie_name
from test_main import database
from test_choice_speech import publish_choices
from test_local_classroom_speech import message
from test_private_speech import ORIGIN,EDITOR
import local_classroom_speech as speech
import media_runtime
from private_speech import digest


def test_private_choice_ticket_scope_and_revocation(database,monkeypatch):
    edge=token_urlsafe(32)
    for k,v in {"STUDY_PILOT_MODE":"1","STUDY_PUBLIC_ORIGIN":ORIGIN,"STUDY_EDITOR_KEY":EDITOR,
        "STUDY_PILOT_PRIVATE_LOCAL_ASR":"0","SFB_PRIVATE_ASR_EDGE_KEY":edge,
        "STUDY_MEDIA_SPEECH_URL":"https://example.invalid/speech","STUDY_MEDIA_SPEECH_KEY":"synthetic"}.items():
        monkeypatch.setenv(k,v)
    monkeypatch.setattr(speech,"private_configured",lambda:object())
    monkeypatch.setattr(media_runtime,"_request",lambda *a,**kw:pytest.fail("No external media"))
    publish_choices(database)
    headers={"Origin":ORIGIN,"X-SFB-Private-ASR-Edge":edge}
    app=create_app(database)
    editor=TestClient(app,base_url=ORIGIN,headers=headers)
    assert editor.post("/api/studio/login",json={"key":EDITOR}).is_success

    def family():
        key=editor.post("/api/studio/families").json()["key"]
        a=TestClient(app,base_url=ORIGIN,headers=headers)
        assert a.post("/api/family/login",json={"key":key}).is_success
        child=a.post("/api/family/learners",json={"label":"Synthetic private choice","consent":True}).json()
        learner="/api/family/learners/"+child["id"]
        room=a.post(learner+"/classrooms",json={"course_id":"my-colors"}).json()
        return a,key,child,learner,room

    a,key,child,learner,room=family()
    other,_,_,_,_=family()
    sid=room["session_id"];url="/api/classrooms/"+sid;media=url+"/media"
    grant=learner+"/private-choice-speech-consent"
    ticket="/api/family/classrooms/"+sid+"/private-choice-speech-ticket"
    old_ticket=ticket.replace("private-choice-speech","private-speech")
    assert child["private_choice_speech_consent"] is False
    assert a.put(grant,json={"consent":True}).status_code==403
    monkeypatch.setenv("STUDY_PILOT_PRIVATE_LOCAL_ASR","1")
    for name in ("private-speech-consent","choice-speech-consent","local-speech-consent","media-consent"):
        assert a.put(learner+"/"+name,json={"consent":True}).is_success
    assert not a.get(media).json().get("choice_speech")
    assert a.post(ticket,json={"activity_id":"w-understand"}).status_code==403
    assert other.put(grant,json={"consent":True}).status_code==404
    assert a.put(grant,json={"consent":"true"}).status_code==422
    assert a.put(grant,json={"consent":True},headers={"X-SFB-Private-ASR-Edge":"fake"}).status_code==403
    assert a.put(grant,json={"consent":True}).json()["private_choice_speech_consent"]
    assert a.get(media).json()=={"speech":False,"vision":False,"local_speech":False,
                                "choice_speech":True,"choice_speech_target":"private_server"}
    assert not a.get(media,headers={"X-SFB-Private-ASR-Edge":"fake"}).json().get("choice_speech")
    assert other.get(media).status_code==404
    assert other.post(ticket,json={"activity_id":"w-understand"}).status_code==403
    assert a.post(old_ticket,json={"activity_id":"w-understand"}).status_code==403
    assert a.post(ticket,json={"activity_id":"w-exercise"}).status_code==403

    def mint(activity="w-understand"):
        r=a.post(ticket,json={"activity_id":activity})
        assert r.status_code==200,r.status_code
        return r.json()["ticket"]

    def wshead(**extra):
        return {**headers,"Cookie":cookie_name(sid)+"="+a.cookies.get(cookie_name(sid)),**extra}
    ws_url=ORIGIN.replace("https:","wss:")+media+"/choice-speech"
    calls=[]
    def recognized(*args):
        calls.append("native")
        return {"status":"draft","text":"The book is on the table."}
    monkeypatch.setattr(speech,"recognize",recognized)
    def turn(token=None,activity="w-understand"):
        with a.websocket_connect(ws_url,headers=wshead()) as ws:
            ws.send_json({**message(activity=activity),**({"private_ticket":token} if token else {})})
            return ws.receive_json()
    for invalid in ({"Origin":"https://other.invalid"},{"X-SFB-Private-ASR-Edge":"fake"},{"Cookie":cookie_name(sid)+"=bad"}):
        with pytest.raises(WebSocketDisconnect):
            with a.websocket_connect(ws_url,headers=wshead(**invalid)):pass
    with pytest.raises(WebSocketDisconnect):
        with a.websocket_connect(ws_url.replace("choice-speech","local-speech"),headers=wshead()):pass
    token=mint()
    # Even an exact matching legacy-purpose ticket row cannot authorize choice.
    wrong=token_urlsafe(32)
    with database.transaction() as db:
        db.execute("""INSERT INTO private_speech_tickets(session_id,ticket_hash,guardian_session_hash,browser_token_hash,activity_id,expires_at)
            SELECT session_id,%s,guardian_session_hash,browser_token_hash,activity_id,expires_at
            FROM private_choice_speech_tickets WHERE session_id=%s""",(digest(wrong),sid))
    assert turn(wrong)=={"status":"unverified"}
    assert turn()=={"status":"unverified"}
    assert turn(token,"w-exercise")=={"status":"unverified"}
    assert calls==[]
    assert turn(token)["status"]=="draft" and calls==["native"]
    assert turn(token)=={"status":"unverified"}
    assert a.get(url).json()==room
    stale=mint();fresh=mint()
    assert turn(stale)=={"status":"unverified"}
    assert turn(fresh)["status"]=="draft"
    expired=mint()
    with database.transaction() as db:
        db.execute("UPDATE private_choice_speech_tickets SET expires_at=now()-interval '1 second'")
    assert turn(expired)=={"status":"unverified"}
    stale=mint()
    assert a.put(grant,json={"consent":False}).is_success
    assert not a.get(media).json().get("choice_speech")
    assert a.put(grant,json={"consent":True}).is_success
    assert turn(stale)=={"status":"unverified"}
    stale=mint()
    assert a.delete("/api/family/login").is_success
    assert a.post(ticket,json={"activity_id":"w-understand"}).status_code==401
    assert turn(stale)=={"status":"unverified"}
    assert a.post("/api/family/login",json={"key":key}).is_success
    token=mint()
    def revoke_and_regrant(*args):
        # A revoke/regrant during inference must not release an old transcript.
        assert a.put(grant,json={"consent":False}).is_success
        assert a.put(grant,json={"consent":True}).is_success
        return {"status":"draft","text":"Must not be delivered"}
    monkeypatch.setattr(speech,"recognize",revoke_and_regrant)
    assert turn(token)=={"status":"unverified"}
    assert a.get(url).json()==room
    monkeypatch.setattr(speech,"recognize",recognized)
    stale=mint()
    result=a.post(url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-understand","kind":"picture","choice":"book"})
    assert result.is_success and result.json()["phase"]=="w-exercise"
    assert turn(stale)=={"status":"unverified"}
    assert turn(mint("w-exercise"),"w-exercise")["status"]=="draft"
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM classroom_events WHERE session_id=%s",(sid,)).fetchone()["n"]==1
    monkeypatch.setenv("STUDY_PILOT_PRIVATE_LOCAL_ASR","0")
    assert not a.get(media).json().get("choice_speech")
    assert a.put(grant,json={"consent":False}).is_success


def test_migration_separate_from_existing_grants(database):
    from test_local_classroom_speech import guardian
    a,child=guardian(database)
    path="/api/family/learners/"+child["id"]
    with database.transaction() as db:
        db.execute("UPDATE learners SET private_speech_consent=true,choice_speech_consent=true WHERE id=%s",(child["id"],))
        db.execute("DROP TABLE private_choice_speech_tickets")
        db.execute("ALTER TABLE learners DROP COLUMN private_choice_speech_consent, DROP COLUMN private_choice_speech_generation")
        db.execute("DELETE FROM study_schema_migrations WHERE filename='036_private_choice_speech.sql'")
    database.migrate();database.migrate()
    row=a.get("/api/family/learners").json()["learners"][0]
    assert row["private_speech_consent"] and row["choice_speech_consent"] and not row["private_choice_speech_consent"]
