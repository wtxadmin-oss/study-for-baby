from fastapi.testclient import TestClient

from family import competency_memory

from main import create_app
from test_main import database,HEADERS


def test_guardian_isolation_and_delete(database):
    a=TestClient(create_app(database))
    b=TestClient(create_app(database))
    assert a.get("/api/family/learners").status_code==401
    for client in (a,b):
        r=client.post("/api/studio/families",headers=HEADERS)
        assert r.status_code==200
        assert client.post("/api/family/login",json={"key":r.json()["key"]}).status_code==200
    root="/api/family/learners"
    assert a.post(root,json={"label":"Synthetic","consent":False}).status_code==422
    child=a.post(root,json={"label":"Synthetic","consent":True}).json()
    assert child["media_consent"] is False
    path=root+"/"+child["id"]
    assert b.put(path+"/media-consent",json={"consent":True}).status_code==404
    assert a.put(path+"/media-consent",json={"consent":True}).json()["media_consent"]
    assert a.put(path+"/media-consent",json={"consent":False}).json()["media_consent"] is False
    assert b.get(root).json()["learners"]==[]
    assert b.get(path+"/progress").status_code==404
    assert b.post(path+"/classrooms",json={"course_id":"my-toys"}).status_code==404
    r=a.post(path+"/classrooms",json={"course_id":"my-toys"})
    assert r.status_code==201,r.text
    sid=r.json()["session_id"]
    assert a.get("/api/classrooms/"+sid).status_code==200
    with database.transaction() as db:
        db.execute("""INSERT INTO classroom_events(session_id,event_id,input,result,stage,competency_id)
                   VALUES (%s,gen_random_uuid(),'{}','physical_correct','vision',
                    '48ce3822-2790-4bf8-8612-0ca113540005')""",(sid,))
    memory=a.get(path+"/progress").json()["competencies"]
    assert len(memory)==1 and memory[0]["correct"]==1 and memory[0]["advisory"] is None
    assert b.get("/api/classrooms/"+sid).status_code==404
    with database.transaction() as db:
        db.execute("UPDATE classrooms SET phase='done' WHERE session_id=%s",(sid,))
    assert [x["delay_days"] for x in a.get(path+"/progress").json()["reviews"]]==[1,7]
    reviews=a.get(path+"/progress").json()["reviews"]
    assert len(reviews)==2
    review_path=path+"/reviews/"+reviews[0]["id"]
    assert a.post(review_path).status_code==409
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(reviews[0]["id"],))
    assert b.post(review_path).status_code==404
    retry=a.post(review_path)
    assert retry.status_code==201,retry.text
    assert retry.json()["course"]["version"]==r.json()["course"]["version"]
    assert a.post(review_path).status_code==409
    with database.transaction() as db:
        db.execute("UPDATE classrooms SET phase='done' WHERE session_id=%s",(retry.json()["session_id"],))
    after=a.get(path+"/progress").json()["reviews"]
    assert len(after)==2 and after[0]["status"]=="completed"
    assert a.request("DELETE",path,json={"confirm":False}).status_code==422
    assert a.request("DELETE",path,json={"confirm":True}).status_code==200
    assert a.get("/api/classrooms/"+sid).status_code==404

def test_competency_memory_groups_versions_by_stable_id_and_retake():
    from datetime import datetime,timezone
    base={"competency_id":"stable","term":"Listen","latest":datetime.now(timezone.utc),"review_days":None}
    rows=[dict(base,course_id="my-toys",result="listening_correct",count=1),
          dict(base,course_id="my-colors",result="listening_other",count=2),
          dict(base,course_id="my-colors",result="vision_uncertain",count=5),
          dict(base,course_id="my-toys",review_days=1,result="listening_correct",count=1)]
    result=competency_memory(rows)
    original=next(row for row in result if row["review_days"] is None)
    retake=next(row for row in result if row["review_days"]==1)
    assert original["courses"]==["my-colors","my-toys"]
    assert (original["correct"],original["incorrect"],original["unverified"],original["valid"])==(1,2,5,3)
    assert (retake["correct"],retake["valid"],retake["advisory"])==(1,1,None)
