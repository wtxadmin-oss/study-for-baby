from fastapi.testclient import TestClient
from test_main import database,client,HEADERS
from main import create_app
from uuid import uuid4
from secrets import token_urlsafe
from store import _token_hash

REVIEWER={"X-Reviewer-Key":"synthetic-reviewer-key-00000000"}


def test_review_gate_staged_versions_and_private_invitation(database,monkeypatch):
    monkeypatch.setenv("STUDY_REVIEWER_KEY",REVIEWER["X-Reviewer-Key"])
    monkeypatch.setenv("STUDY_REQUIRE_REVIEW","1")
    c=TestClient(create_app(database))
    colors=next(x for x in c.get("/api/studio/templates",headers=HEADERS).json() if x["course_id"]=="my-colors")
    slug="qa-reviewed-color"
    preview=c.post("/api/studio/preview",headers=HEADERS,json={"course_id":slug,"expected_version":0,"draft":colors["draft"]}).json()
    token=preview["preview_token"]
    assert c.post("/api/studio/publish",headers=HEADERS,json={"preview_token":token}).status_code==409
    assert c.post("/api/studio/reviews",headers=HEADERS,json={"preview_token":token,"history":[]}).status_code==422
    history=[{"event_id":str(uuid4()),"activity_id":phase,"kind":kind,**choice}
             for phase,kind,choice in [("demo","continue",{}),("picture","picture",{"choice":"red"}),
                                      ("transfer","transfer",{"choice":"red"})]]
    submitted=c.post("/api/studio/reviews",headers=HEADERS,json={"preview_token":token,"history":history})
    assert submitted.status_code==201,submitted.text
    rid=submitted.json()["id"]
    path="/api/reviewer/reviews/"+rid
    assert c.get("/api/reviewer/reviews",headers=HEADERS).status_code==401
    assert c.post(path+"/decision",headers=REVIEWER,json={"status":"approved","note":"Checked"}).status_code==200
    assert c.post(path+"/release",headers=REVIEWER,json={"channel":"formal"}).status_code==409
    trial=c.post(path+"/release",headers=REVIEWER,json={"channel":"test"})
    assert trial.status_code==200,trial.text
    assert trial.json()["version"]==1
    assert not any(row["course_id"]==slug for row in c.get("/api/courses").json())
    assert c.post("/api/classrooms",json={"course_id":slug}).status_code==404
    invite=c.post("/api/studio/reviews/"+rid+"/invite",headers=HEADERS,json={"channel":"test"}).json()
    room=c.post("/api/classrooms",json={"course_id":slug,"invitation":invite["token"]}).json()
    assert room["course"]["version"]==1
    assert c.post(path+"/release",headers=REVIEWER,json={"channel":"gray"}).json()["version"]==2
    assert c.post(path+"/release",headers=REVIEWER,json={"channel":"formal"}).json()["version"]==3
    assert c.post(path+"/release",headers=REVIEWER,json={"channel":"formal"}).json()["version"]==3
    assert c.post("/api/classrooms",json={"course_id":slug}).json()["course"]["version"]==3
    assert c.get("/api/classrooms/"+room["session_id"]).json()["course"]["version"]==1
    # A formal course pause revokes pending invitations and blocks issuing new
    # invitations for every channel; it does not close an existing trial room.
    pending=c.post("/api/studio/reviews/"+rid+"/invite",headers=HEADERS,json={"channel":"gray"}).json()["token"]
    pause="/api/studio/releases/"+slug+"/pause"
    assert c.post(pause,headers=HEADERS,json={"expected_version":3,"paused":True}).status_code==200
    assert c.post("/api/classrooms",json={"course_id":slug,"invitation":pending}).status_code==403
    for channel in ("test","gray"):
        assert c.post("/api/studio/reviews/"+rid+"/invite",headers=HEADERS,json={"channel":channel}).status_code==404
    # A pre-upgrade server could already have minted a trial token while paused.
    # Treat it as unusable even if the stale database row still exists.
    old_code=token_urlsafe(32)
    with database.transaction() as db:
        db.execute("""INSERT INTO classroom_invitations(token_hash,course_id,expires_at,release_version)
            VALUES (%s,%s,CURRENT_TIMESTAMP+INTERVAL '1 hour',1)""",(_token_hash(old_code),slug))
    assert c.post("/api/classrooms",json={"course_id":slug,"invitation":old_code}).status_code==403
    assert c.get("/api/studio/reviews",headers=HEADERS).json()["reviews"][0]["course_paused"]
    assert c.get("/api/classrooms/"+room["session_id"]).json()["course"]["version"]==1
    assert c.post(pause,headers=HEADERS,json={"expected_version":3,"paused":False}).status_code==200
    assert not c.get("/api/studio/reviews",headers=HEADERS).json()["reviews"][0]["course_paused"]
    assert c.post("/api/classrooms",json={"course_id":slug,"invitation":old_code}).status_code==403
    assert c.post("/api/studio/reviews/"+rid+"/invite",headers=HEADERS,json={"channel":"test"}).status_code==200
