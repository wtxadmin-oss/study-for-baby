from fastapi.testclient import TestClient
from test_main import database,client,HEADERS
from main import create_app
from uuid import uuid4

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
