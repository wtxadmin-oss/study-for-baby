"""Independent guardian pilot original-window processing (never child capture)."""
from concurrent.futures import ThreadPoolExecutor
from secrets import token_urlsafe
import os
import hmac
import time
from uuid import UUID

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from family import COOKIE,digest
import family_transcript as asr
import private_source_asr as private
import unit_voice
from main import create_app
from test_main import database
from test_private_reading import private_env
from test_private_reader_ocr import owner_id
from test_transcript_windows import original_windows

ORIGIN="https://private-source.test"
ROOT="/api/family/library"
EDITOR="synthetic-source-editor-key-only-longer-than-32"


def pilot(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    edge=token_urlsafe(32)
    for k,v in {"STUDY_PILOT_MODE":"1","STUDY_REQUIRE_REVIEW":"1","STUDY_PUBLIC_ORIGIN":ORIGIN,
        "STUDY_EDITOR_KEY":EDITOR,"STUDY_PILOT_PRIVATE_SOURCE_ASR":"0","SFB_PRIVATE_SOURCE_ASR_EDGE_KEY":edge,
        "STUDY_PILOT_PRIVATE_LOCAL_ASR":"0","STUDY_PILOT_PRIVATE_READER_OCR":"0",
        "STUDY_FAMILY_MEDIA_STORAGE":str(tmp_path/"media")}.items():
        monkeypatch.setenv(k,v)
    app=create_app(database)
    headers={"Origin":ORIGIN,"X-SFB-Private-Source-ASR-Edge":edge}
    editor=TestClient(app,base_url=ORIGIN,headers=headers)
    assert editor.post("/api/studio/login",json={"key":EDITOR}).status_code==200
    def family():
        key=editor.post("/api/studio/families").json()["key"]
        client=TestClient(app,base_url=ORIGIN,headers=headers)
        assert client.post("/api/family/login",json={"key":key}).status_code==200
        return client,key
    a,key=family();b,_=family()
    return a,b,key,edge,app


def upload(client,tmp_path):
    wav=original_windows(tmp_path)
    r=client.post(ROOT+"/media",files={"file":("original.wav",wav.read_bytes(),"audio/wav")})
    assert r.status_code==201,r.text
    return ROOT+"/media/"+r.json()["id"]


@pytest.mark.skipif(os.getenv("SFB_REAL_WINDOW_ASR")!="1",reason="Verified offline model required.")
def test_private_src_real_policy_receipt_and_revision(database,monkeypatch,tmp_path):
    a,b,key,edge,app=pilot(database,monkeypatch,tmp_path)
    route=upload(a,tmp_path);cap=ROOT+"/private-unit-voice-capability"
    trans=route+"/private-unit-voice-transcribe";segment=route+"/private-unit-voice-segment";review=route+"/private-unit-voice-review"
    body={"confirm":True,"target":"private_server","track":0,"start_ms":0,"end_ms":5000}
    assert not a.get(cap).json()["available"]
    assert a.post(trans,json=body).status_code==503
    monkeypatch.setenv("STUDY_PILOT_PRIVATE_SOURCE_ASR","1")
    assert a.get(cap).json()=={"available":True,"target":"private_server","max_seconds":90,"language":"en"}
    assert a.get(cap).headers["permissions-policy"]=="camera=(self), microphone=()"
    assert not a.get(ROOT+"/transcription-capability").json()["available"]
    assert not a.get(cap,headers={"X-SFB-Private-Source-ASR-Edge":"fake"}).json()["available"]
    assert not a.get(cap,headers={"Origin":"https://other.test"}).json()["available"]
    assert not a.get(cap,headers=[("Origin",ORIGIN),("X-SFB-Private-Source-ASR-Edge",edge),
        ("X-SFB-Private-Source-ASR-Edge",edge)]).json()["available"]
    assert a.post(trans,json=body,headers={"Origin":"https://other.test"}).status_code==403
    for invalid in ({k:v for k,v in body.items() if k!="target"}, {**body,"target":"own_computer"},
                    {**body,"confirm":False},{**body,"end_ms":95000},
                    {k:v for k,v in body.items() if k!="start_ms"}):
        assert a.post(trans,json=invalid).status_code==422
    assert b.post(trans,json=body).status_code==404
    direct=TestClient(app,base_url="http://private-source.test",headers={"Origin":ORIGIN,"X-SFB-Private-Source-ASR-Edge":edge})
    direct.cookies.set(COOKIE,a.cookies.get(COOKIE))
    assert not direct.get(cap).json()["available"]
    assert direct.post(trans,json=body).status_code==503
    monkeypatch.setenv("SFB_PRIVATE_ASR_EDGE_KEY",edge)
    assert not a.get(cap).json()["available"]
    monkeypatch.delenv("SFB_PRIVATE_ASR_EDGE_KEY")
    assert a.post(route+"/transcriptions",json={k:v for k,v in body.items() if k!="target"}).status_code==503
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM family_source_asr_attempts").fetchone()["n"]==0
    with private.work_slot(database):
        assert a.post(trans,json=body).status_code==429
    resp=a.post(trans,json=body);assert resp.status_code==200,resp.text
    d=resp.json();assert d["target"]=="private_server" and "ball" in " ".join(c["text"].lower() for c in d["cues"])
    receipt=d["receipt"];preview={"receipt":receipt,"confirm":True,"target":"private_server"}
    save={"receipt":receipt,"confirm_reviewed":True,"indexes":[d["cues"][0]["index"]],"target":"private_server"}
    # New guardian session for the same family cannot redeem an unreviewed receipt.
    other=TestClient(app,base_url=ORIGIN,headers={"Origin":ORIGIN,"X-SFB-Private-Source-ASR-Edge":edge})
    assert other.post("/api/family/login",json={"key":key}).status_code==200
    assert other.post(segment,json=preview).status_code==404
    assert b.post(review,json=save).status_code==404
    assert a.post(route+"/unit-voice",json={k:v for k,v in save.items() if k!="target"}).status_code==503
    assert a.post(route+"/transcription-segment",json={"receipt":receipt,"index":0,"confirm":True}).status_code==503
    # The same session can never redeem expired or non-private receipts.
    secret=hmac.new(edge.encode(),b"sfb-private-source-asr-v1\0"+a.cookies.get(COOKIE).encode(),"sha256").hexdigest()
    owner=owner_id(database,a);asset=UUID(route.rsplit("/",1)[-1])
    signed=asr.read_receipt(receipt,secret,owner,asset)
    expired=asr.issue_receipt({**signed,"expires_at":int(time.time())-10},secret)
    assert a.post(segment,json={**preview,"receipt":expired}).status_code==409
    local=asr.issue_receipt(signed,asr.pinned_engine_configuration()[2])
    assert a.post(review,json={**save,"receipt":local}).status_code==404
    # Purpose-bound private token is unavailable to standalone authoring.
    cfg=asr.pinned_engine_configuration()
    with pytest.raises(HTTPException):
        asr.read_receipt(receipt,cfg[2],owner_id(database,a),UUID(route.rsplit("/",1)[-1]))
    r=a.post(segment,json=preview);assert r.status_code==200 and r.content.startswith(b"RIFF")
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM family_unit_voice").fetchone()["n"]==0
    r2=a.post(review,json=save);assert r2.status_code==201,r2.text
    pinned=r2.json();assert "receipt" not in pinned
    assert a.get(route+"/unit-voice/"+pinned["id"]+"/audio?digest="+pinned["digest"]).content==r.content
    # Turning the processing service off does not destroy a confirmed revision.
    monkeypatch.setenv("STUDY_PILOT_PRIVATE_SOURCE_ASR","0")
    assert a.post(segment,json=preview).status_code==503
    assert a.get(route+"/unit-voice").json()["revisions"]==[pinned]
    with database.transaction() as db:
        rows=db.execute("SELECT duration_ms FROM family_source_asr_attempts ORDER BY id").fetchall()
        assert rows==[{"duration_ms":5000}]*4


def test_private_src_budget_serialized(database,monkeypatch,tmp_path):
    a,b,_,_,_=pilot(database,monkeypatch,tmp_path)
    fa,fb=owner_id(database,a),owner_id(database,b)
    monkeypatch.setattr(private,"FAMILY_ATTEMPTS",3)
    monkeypatch.setattr(private,"PILOT_ATTEMPTS",4)
    monkeypatch.setattr(private,"FAMILY_MS",2000)
    monkeypatch.setattr(private,"PILOT_MS",3000)
    def take(fid):
        try:private.reserve(database,fid,1000);return 200
        except HTTPException as e:return e.status_code
    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(take,[fa]*4))==[200,200,429,429]
    assert take(fb)==200 and take(fb)==429
    with database.transaction() as db:
        db.execute("UPDATE family_source_asr_attempts SET attempted_at=now()-interval '25 hours' WHERE family_id=%s",(fa,))
    assert take(fa)==200


@pytest.mark.skipif(os.getenv("SFB_REAL_WINDOW_ASR")!="1",reason="Verified offline model required.")
def test_private_src_late_result_revoked(database,monkeypatch,tmp_path):
    a,_,_,_,_=pilot(database,monkeypatch,tmp_path)
    route=upload(a,tmp_path)
    monkeypatch.setenv("STUDY_PILOT_PRIVATE_SOURCE_ASR","1")
    def revoke(*args):
        with database.transaction() as db:
            db.execute("DELETE FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),))
        return {"transcript_status":"draft","cues":[{"text":"Must not reach revoked session"}]}
    monkeypatch.setattr(unit_voice,"transcribe",revoke)
    r=a.post(route+"/private-unit-voice-transcribe",json={"confirm":True,"target":"private_server","track":0,"start_ms":0,"end_ms":5000})
    assert r.status_code==401 and "Must not reach" not in r.text
