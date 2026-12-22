from uuid import uuid4

import pytest
from fastapi import HTTPException

import ai_draft
from authoring_queue import AuthoringQueue
from test_main import database,client,HEADERS

BASE="/api/studio/knowledge/authoring-jobs"


def test_queue_fenced_retry_and_published_provenance(database):
    queue=AuthoringQueue(database)
    key=uuid4()
    brief={"course_id":"queue-course","objective":"Teach ball"}
    assert queue.enqueue(key,brief)["status"]=="queued"
    assert queue.enqueue(key,brief)["attempt"]==0
    with pytest.raises(HTTPException) as conflict:
        queue.enqueue(key,{**brief,"objective":"Teach red"})
    assert conflict.value.status_code==409
    attempt=queue.claim()
    assert queue.claim() is None
    queue.fail(attempt)
    assert queue.status(key)["status"]=="failed"
    assert queue.retry(key)["status"]=="queued"
    second=queue.claim()
    response={"draft":{"title":"Reviewed later"},"sources":[],"warning":None}
    queue.succeed(attempt,response,[])
    assert queue.status(key)["status"]=="running"
    queue.succeed(second,response,[])
    assert queue.status(key)["result"]["preparation_id"]==str(key)
    with database.transaction() as conn:
        assert conn.execute("SELECT count(*) AS n FROM knowledge_preparations WHERE id=%s",(key,)).fetchone()["n"]==1
        assert conn.execute("SELECT count(*) AS n FROM course_versions WHERE course_id=%s",(brief["course_id"],)).fetchone()["n"]==0


def test_authoring_job_routes(client,monkeypatch):
    body={"request_id":str(uuid4()),"objective":"Teach ball","course_id":"teach-ball-queue","mode":"local",
          "lesson":{"age":5,"level":"starter","duration":3,"goals":["Recognise ball"],"interactions":["picture"]}}
    monkeypatch.setattr(ai_draft,"available",lambda:False)
    assert client.post(BASE,json=body).status_code==401
    assert client.post(BASE,json=body,headers=HEADERS).status_code==503
    monkeypatch.setattr(ai_draft,"available",lambda:True)
    queued=client.post(BASE,json=body,headers=HEADERS)
    assert queued.status_code==202,queued.text
    assert client.post(BASE,json=body,headers=HEADERS).json()==queued.json()
    route=BASE+"/"+queued.json()["id"]
    assert client.get(route,headers=HEADERS).json()["status"]=="queued"
    assert client.post(route+"/retry",headers=HEADERS).status_code==409


def test_worker_actual_route_persists_repeatable_workflow(database,monkeypatch):
    import time
    from fastapi.testclient import TestClient
    from main import create_app
    import lesson_authoring
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("unused","fixture","unused"))
    def fake_plan(config,payload):
        stages=("demo","picture","speaking","transfer")
        return {"title":"A Ball lesson","steps":[
            {"kind":kind,"prompt":"Find the ball.","seconds":45,"feedback":"Try it.",
             "asset_ids":payload["assets"][kind],"knowledge_ids":[]} for kind in stages],
            "review_suggestions":["Try again tomorrow."]}
    monkeypatch.setattr(lesson_authoring,"request_plan",fake_plan)
    body={"request_id":str(uuid4()),"objective":"Teach ball","course_id":"worker-ball","mode":"local",
          "lesson":{"age":5,"level":"starter","duration":3,"goals":["Recognise ball"],"interactions":["picture","speaking"]}}
    with TestClient(create_app(database)) as browser:
        response=browser.post(BASE,json=body,headers=HEADERS)
        assert response.status_code==202,response.text
        route=BASE+"/"+response.json()["id"]
        for _ in range(60):
            row=browser.get(route,headers=HEADERS).json()
            if row["status"] in {"succeeded","failed"}:
                break
            time.sleep(.1)
        assert row["status"]=="succeeded",row
        workflow=row["result"]["draft"]["workflow"]
        assert [step["kind"] for step in workflow]==["demo","picture","speaking","picture"]
        assert len({step["id"] for step in workflow})==4
        assert len(row["result"]["lesson_plan"]["steps"])==4
        assert not any(course["course_id"]=="worker-ball" for course in browser.get("/api/courses").json())
