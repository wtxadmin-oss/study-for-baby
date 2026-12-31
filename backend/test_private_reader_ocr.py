"""Default-off, independently authorized guardian OCR over the private pilot edge."""
from concurrent.futures import ThreadPoolExecutor
from secrets import token_urlsafe
from typing import Any
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from main import create_app
import reader_ocr
from family import COOKIE,digest
from test_main import database
from test_reader_ocr import configure_real,scan_pdf_bytes
from test_private_reading import private_env,pdf_bytes

ORIGIN="https://private-ocr.test"
ROOT="/api/family/library/readers"
EDITOR="synthetic-ocr-editor-key-only-longer-than-32"


def pilot(monkeypatch):
    edge=token_urlsafe(32)
    for name,value in {"STUDY_PILOT_MODE":"1","STUDY_REQUIRE_REVIEW":"1","STUDY_PUBLIC_ORIGIN":ORIGIN,
        "STUDY_EDITOR_KEY":EDITOR,"STUDY_PILOT_PRIVATE_READER_OCR":"0","SFB_PRIVATE_OCR_EDGE_KEY":edge,
        "STUDY_PILOT_PRIVATE_LOCAL_ASR":"0","STUDY_LOCAL_READER_OCR":"0"}.items():
        monkeypatch.setenv(name,value)
    return edge


def families(database,edge):
    app=create_app(database)
    headers={"Origin":ORIGIN,"X-SFB-Private-OCR-Edge":edge}
    editor=TestClient(app,base_url=ORIGIN,headers=headers)
    assert editor.post("/api/studio/login",json={"key":EDITOR}).status_code==200
    def family():
        key=editor.post("/api/studio/families").json()["key"]
        client=TestClient(app,base_url=ORIGIN,headers=headers)
        assert client.post("/api/family/login",json={"key":key}).status_code==200
        return client
    return family(),family(),app


def owner_id(database,client):
    with database.transaction() as db:
        return db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",
                          (digest(client.cookies.get(COOKIE)),)).fetchone()["family_id"]


def upload(client,data):
    response=client.post(ROOT,files={"file":("synthetic.pdf",data,"application/pdf")},
                         data={"title":"Synthetic scan","rights":"true"})
    assert response.status_code==201,response.text
    return response.json()


def test_private_reader_ocr_native_policy(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path);configure_real(monkeypatch)
    edge=pilot(monkeypatch)
    a,b,app=families(database,edge)
    line="The book is on the table."
    row=upload(a,scan_pdf_bytes([line]))
    native=upload(a,pdf_bytes(["Native source text."]))
    path=ROOT+"/"+row["id"]+"/ocr/1"
    cap=ROOT+"/ocr-capability"
    body={"confirm":True,"target":"private_server"}
    assert reader_ocr.configuration() is None
    assert not a.get(cap).json()["available"]
    assert a.post(path,json=body).status_code==503
    monkeypatch.setenv("STUDY_PILOT_PRIVATE_READER_OCR","1")
    assert a.get(cap).json()=={"available":True,"target":"private_server","language":"eng","max_characters":1800}
    assert a.get(cap).headers["permissions-policy"]=="camera=(self), microphone=()"
    assert not a.get(cap,headers={"X-SFB-Private-OCR-Edge":"fake"}).json()["available"]
    assert not a.get(cap,headers={"Origin":"https://other.test"}).json()["available"]
    assert not a.get(cap,headers=[("Origin",ORIGIN),("X-SFB-Private-OCR-Edge",edge),("X-SFB-Private-OCR-Edge",edge)]).json()["available"]
    assert a.post(path,json=body,headers={"Origin":"https://other.test"}).status_code==403
    assert a.post(path,json=body,headers={"X-SFB-Private-OCR-Edge":"fake"}).status_code==503
    assert a.post(path,json={"confirm":False,"target":"private_server"}).status_code==403
    assert a.post(path,json={"confirm":True}).status_code==403
    assert a.post(path,json={"confirm":True,"target":"own_computer"}).status_code==403
    assert b.post(path,json=body).status_code==404
    assert a.post(path.replace("/ocr/1","/ocr/2"),json=body).status_code==404
    anonymous=TestClient(app,base_url=ORIGIN,headers={"Origin":ORIGIN,"X-SFB-Private-OCR-Edge":edge})
    assert anonymous.post(path,json=body).status_code==401
    direct=TestClient(app,base_url="http://private-ocr.test",headers={"Origin":ORIGIN,"X-SFB-Private-OCR-Edge":edge})
    direct.cookies.set(COOKIE,a.cookies.get(COOKIE))
    assert not direct.get(cap).json()["available"]
    assert direct.post(path,json=body).status_code==503
    monkeypatch.setenv("SFB_PRIVATE_ASR_EDGE_KEY",edge)
    assert not a.get(cap).json()["available"]
    monkeypatch.delenv("SFB_PRIVATE_ASR_EDGE_KEY")
    monkeypatch.setenv("STUDY_REQUIRE_REVIEW","0")
    assert not a.get(cap).json()["available"]
    monkeypatch.setenv("STUDY_REQUIRE_REVIEW","1")
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM family_reader_ocr_attempts").fetchone()["n"]==0
    # Separate DB connections cannot run concurrent native private OCR.
    with reader_ocr.private_work_slot(database):
        assert a.post(path,json=body).status_code==429
    r=a.post(path,json=body)
    assert r.status_code==200,r.text
    assert r.json()=={"text":line,"page":1,"source_sha256":row["sha256"],"requires_review":True,"target":"private_server"}
    text_path=ROOT+"/"+row["id"]+"/text/1"
    assert a.get(text_path).json()["origin"]=="scan_unreviewed"
    assert a.post(ROOT+"/"+native["id"]+"/ocr/1",json=body).status_code==422
    monkeypatch.setenv("STUDY_LOCAL_OCR_MODEL_SHA256","0"*64)
    assert a.post(path,json=body).status_code==503
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM family_reader_ocr_attempts").fetchone()["n"]==4
    monkeypatch.setenv("STUDY_PILOT_PRIVATE_READER_OCR","0")
    assert a.post(path,json=body).status_code==503
    # Manual reviewed text is independent of OCR capability and remains available.
    saved=a.put(ROOT+"/"+row["id"]+"/scan-text/1",json={"confirm":True,"text":line})
    assert saved.status_code==200
    assert a.get(text_path).json()=={"origin":"guardian_reviewed_scan","text":line}
    assert a.delete("/api/family/login").status_code==200
    assert a.post(path,json=body).status_code==401


def test_private_reader_ocr_quota_serialization_and_expiry(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    edge=pilot(monkeypatch)
    a,b,_=families(database,edge)
    fa,fb=owner_id(database,a),owner_id(database,b)
    monkeypatch.setattr(reader_ocr,"PRIVATE_FAMILY_LIMIT",2)
    monkeypatch.setattr(reader_ocr,"PRIVATE_PILOT_LIMIT",3)
    def reserve(fid):
        try:reader_ocr.reserve_private_attempt(database,fid);return 200
        except HTTPException as e:return e.status_code
    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(reserve,[fa]*4))==[200,200,429,429]
    assert reserve(fb)==200
    assert reserve(fb)==429
    with database.transaction() as db:
        db.execute("UPDATE family_reader_ocr_attempts SET attempted_at=now()-interval '25 hours' WHERE family_id=%s",(fa,))
    assert reserve(fa)==200
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM family_reader_ocr_attempts").fetchone()["n"]==2
        assert db.execute("SELECT count(*) AS n FROM family_reader_ocr_attempts WHERE family_id=%s",(fa,)).fetchone()["n"]==1


def test_private_reader_ocr_revocation_during_native_call(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path);configure_real(monkeypatch)
    edge=pilot(monkeypatch)
    live:dict[str,Any]={}
    def disable(*args):
        with database.transaction() as db:
            db.execute("DELETE FROM family_sessions WHERE token_hash=%s",(digest(live["token"]),))
        return "Draft must not reach stale guardian."
    monkeypatch.setattr(reader_ocr,"extract",disable)
    a,_,_=families(database,edge)
    live["token"]=a.cookies.get(COOKIE)
    row=upload(a,scan_pdf_bytes(["The book is on the table."]))
    monkeypatch.setenv("STUDY_PILOT_PRIVATE_READER_OCR","1")
    r=a.post(ROOT+"/"+row["id"]+"/ocr/1",json={"confirm":True,"target":"private_server"})
    assert r.status_code==401 and "Draft must not reach" not in r.text
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM family_reader_scan_texts").fetchone()["n"]==0
