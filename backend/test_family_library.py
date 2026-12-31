from fastapi.testclient import TestClient

import knowledge_web
import textbook_bibliography
from family_library import discover, safe_url
from main import create_app
from test_main import database, HEADERS


def guardian_client(database):
    c=TestClient(create_app(database))
    key=c.post("/api/studio/families",headers=HEADERS).json()["key"]
    assert c.post("/api/family/login",json={"key":key}).status_code==200
    return c


def test_catalog_and_web_modes(monkeypatch):
    monkeypatch.setattr(knowledge_web,"web_available",lambda:False)
    found,method=discover("我要去学powerup")
    assert method=="catalog" and len(found)==3
    assert any(item.study_topics for item in found)
    assert discover("PU Level 2")[0][0].level=="2"
    assert discover("Power Up 第二版 Level 1")[0][0].edition=="second"
    assert discover("Other textbook")==([],"unavailable")
    monkeypatch.setattr(knowledge_web,"web_available",lambda:True)
    monkeypatch.setattr(knowledge_web,"search_web",lambda *_args,**_kw:[
        {"title":"Power Up Level 1","url":"http://127.0.0.1/"},
        {"title":"Power Up Level 1","url":"https://www.cambridge.org/example#fragment"},
    ])
    found,method=discover("Power Up")
    assert method=="web" and found[-1].source_url=="https://www.cambridge.org/example"
    assert len(found)==4 and found[-1].study_topics==[]
    assert safe_url("https://x.internal/example") is None


def test_family_private_shelf_discovery_receipt_and_expiration(database,monkeypatch):
    monkeypatch.setattr(knowledge_web,"web_available",lambda:False)
    anonymous=TestClient(create_app(database))
    a=guardian_client(database)
    b=guardian_client(database)
    root="/api/family/library"
    assert anonymous.get(root).status_code==401
    assert a.get(root).json()=={"textbooks":[],"search_available":False}
    data=a.post(root+"/discover",json={"query":"我要去学powerup"}).json()
    item=data["candidates"][0]
    receipt={"receipt":item["receipt"]}
    assert a.get(root).json()["textbooks"]==[]
    assert b.post(root+"/textbooks",json=receipt).status_code==404
    assert a.post(root+"/textbooks",json={**receipt,"source_url":"https://not-from-receipt.org/"}).status_code==422
    saved=a.post(root+"/textbooks",json=receipt)
    assert saved.status_code==200,saved.text
    row=saved.json()
    assert row["source_url"]==item["source_url"] and row["study_topics"]==item["study_topics"]
    assert a.post(root+"/textbooks",json=receipt).json()["id"]==row["id"]
    assert len(a.get(root).json()["textbooks"])==1 and b.get(root).json()["textbooks"]==[]
    path=root+"/textbooks/"+row["id"]
    assert b.delete(path).status_code==404
    assert a.delete(path).json()=={"deleted":True}
    with database.transaction() as db:
        db.execute("UPDATE family_textbook_candidates SET expires_at=now()")
    assert a.post(root+"/textbooks",json=receipt).status_code==404


def test_live_bibliography_does_not_claim_unverified_edition(monkeypatch):
    monkeypatch.setattr(knowledge_web,"web_available",lambda:False)
    monkeypatch.setattr(textbook_bibliography,"available",lambda:True)
    monkeypatch.setattr(textbook_bibliography,"search",lambda *_:[
        {"title":"Power Up Level 1 Pupil's Book","url":"https://openlibrary.org/works/OL123W","publishers":["Cambridge University Press"]},
        {"title":"Power Up Level 2 Pupil's Book","url":"https://openlibrary.org/works/OL124W","publishers":["Cambridge"]},
        {"title":"Power Up Level 1","url":"https://openlibrary.org/works/OL125W","publishers":["Other"]}])
    found,method=discover("Power Up Level 1")
    assert method=="bibliography"
    assert [b.source_kind for b in found]==["publisher","publisher","web"]
    assert found[-1].edition=="未核实" and found[-1].study_topics==[]
    found,method=discover("Power Up original Level 1")
    assert method=="catalog" and len(found)==1


def test_exact_second_edition_official_pair(database,monkeypatch):
    monkeypatch.setattr(knowledge_web,"web_available",lambda:False)
    monkeypatch.setattr(textbook_bibliography,"available",lambda:False)
    a=guardian_client(database)
    root="/api/family/library"
    result=a.post(root+"/discover",json={"query":"Power Up 第二版 Level 1 Unit 1"}).json()
    candidate=result["candidates"][0]
    pair=candidate["publisher_resources"]
    assert [(r["role"],r["isbn"],r["access"]) for r in pair]==[
        ("pupil_book","9781009810029","login_required"),("activity_book","9781009810081","login_required")]
    assert pair[0]["demo_url"]!=pair[1]["demo_url"] and candidate["study_topics"]==[]
    saved=a.post(root+"/textbooks",json={"receipt":candidate["receipt"]}).json()
    assert saved["publisher_resources"]==pair
    assert a.get(root).json()["textbooks"][0]["publisher_resources"]==pair
    original=a.post(root+"/discover",json={"query":"Power Up 初版 Level 1 Unit 1"}).json()["candidates"][0]
    assert original["publisher_resources"]==[]

def test_explicit_local_https_family_cookies(database,monkeypatch):
    # The private offline ASR path cannot use public pilot mode, but the same
    # explicit HTTPS cookie setting must cover guardian and room credentials.
    monkeypatch.setenv("STUDY_SECURE_COOKIE","1")
    with TestClient(create_app(database),base_url="https://testserver") as client:
        base="/api/family"
        key=client.post("/api/studio/families",headers=HEADERS).json()["key"]
        login=client.post(base+"/login",json={"key":key})
        assert login.status_code==200
        assert "Secure" in login.headers["set-cookie"] and "HttpOnly" in login.headers["set-cookie"]
        assert client.get("http://testserver"+base+"/learners").status_code==401
        child=client.post(base+"/learners",json={"label":"Synthetic HTTPS learner","consent":True}).json()["id"]
        room=client.post(base+"/learners/"+child+"/classrooms",json={"course_id":"my-toys"})
        assert room.status_code==201,room.text
        assert "Secure" in room.headers["set-cookie"] and "HttpOnly" in room.headers["set-cookie"]
        sid=room.json()["session_id"]
        assert client.get("/api/classrooms/"+sid).status_code==200
        assert client.get("http://testserver/api/classrooms/"+sid).status_code==404
        renewed=client.post(base+"/learners/"+child+"/classrooms/"+sid+"/resume")
        assert renewed.status_code==200 and "Secure" in renewed.headers["set-cookie"]
        logout=client.delete(base+"/login")
        assert logout.status_code==200 and "Secure" in logout.headers["set-cookie"]
        assert client.get(base+"/learners").status_code==401
