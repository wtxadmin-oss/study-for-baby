from uuid import uuid4
from fastapi.testclient import TestClient
from main import create_app
from test_main import database,HEADERS

def test_course_bound_competency_persists_evidence(database):
    c=TestClient(create_app(database))
    entries=c.get("/api/studio/knowledge/entries",headers=HEADERS).json()["entries"]
    target=next(x for x in entries if x["kind"]=="competency")
    wrong=next(x for x in entries if x["kind"]=="word")
    source=next(x for x in c.get("/api/studio/templates",headers=HEADERS).json() if x["course_id"]=="my-colors")
    draft=source["draft"]
    def preview(slug,ref):
        draft["workflow"]=[{**draft["activities"]["picture"],"id":"w-competency","kind":"picture","competency_id":ref}]
        return c.post("/api/studio/preview",headers=HEADERS,json={"course_id":slug,"expected_version":0,"draft":draft}).json()["preview_token"]
    assert c.post("/api/studio/publish",headers=HEADERS,json={"preview_token":preview("qa-invalid-target",wrong["id"])}).status_code==422
    slug="qa-bound-target"
    assert c.post("/api/studio/publish",headers=HEADERS,json={"preview_token":preview(slug,target["id"])}).status_code==200
    key=c.post("/api/studio/families",headers=HEADERS).json()["key"]
    assert c.post("/api/family/login",json={"key":key}).status_code==200
    learner=c.post("/api/family/learners",json={"label":"Synthetic","consent":True}).json()["id"]
    room=c.post("/api/family/learners/"+learner+"/classrooms",json={"course_id":slug}).json()
    assert "competency_id" not in room["activity"]
    sid=room["session_id"]
    event={"event_id":str(uuid4()),"activity_id":"w-competency","kind":"picture","choice":"red"}
    for _ in range(2):
        assert c.post("/api/classrooms/"+sid+"/events",json=event).json()["phase"]=="done"
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM classroom_events WHERE competency_id=%s",(target["id"],)).fetchone()["n"]==1
    progress=c.get("/api/family/learners/"+learner+"/progress")
    assert progress.status_code==200
    assert target["id"] in str(progress.json())
