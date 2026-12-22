from fastapi.testclient import TestClient
from analytics import summarize
from main import create_app
from test_main import database,HEADERS


def test_analytics_denominator_and_retakes():
    base={"course_id":"my-toys","version":1,"activity":"vision"}
    rows=[dict(base,retake=0,result="physical_correct",count=2),
          dict(base,retake=0,result="vision_uncertain",count=3),
          dict(base,retake=1,result="physical_correct",count=1)]
    first,retest=summarize(rows)
    assert (first["valid"],first["incorrect"],first["unverified"])==(2,0,3)
    assert retest["retake"]==1 and retest["valid"]==1


def test_analytics_requires_editor_and_counts_missing(database):
    c=TestClient(create_app(database))
    assert c.get("/api/studio/analytics").status_code==401
    r=c.post("/api/classrooms",json={"course_id":"my-toys"})
    assert r.status_code==201,r.text
    summary=c.get("/api/studio/analytics",headers=HEADERS)
    assert summary.status_code==200,summary.text
    assert summary.json()["trend"][0]["no_events"]==1
    assert summary.json()["evidence"]==[]
    assert c.get("/api/studio/analytics?days=91",headers=HEADERS).status_code==422
