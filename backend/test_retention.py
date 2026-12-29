from datetime import datetime, timedelta, timezone
from uuid import uuid4
from test_main import database, HEADERS
from test_family import guardian_learner


def publish_choice(client):
    entries=client.get("/api/studio/knowledge/entries",headers=HEADERS).json()["entries"]
    target=next(x for x in entries if x["kind"]=="competency")
    draft=next(x["draft"] for x in client.get("/api/studio/templates",headers=HEADERS).json()
               if x["course_id"]=="my-colors")
    draft["workflow"]=[{**draft["activities"]["picture"],"id":"w-competency","kind":"picture","competency_id":target["id"]}]
    slug="qa-spaced-choice"
    preview=client.post("/api/studio/preview",headers=HEADERS,json={"course_id":slug,"expected_version":0,"draft":draft})
    assert preview.status_code==200,preview.text
    pub=client.post("/api/studio/publish",headers=HEADERS,json={"preview_token":preview.json()["preview_token"]})
    assert pub.status_code==200,pub.text
    return slug,target


def test_actual_intervals_same_item_not_planned_days_or_other_family(database):
    a,learner=guardian_learner(database)
    b,foreign=guardian_learner(database)
    course,target=publish_choice(a)
    base="/api/family/learners/"
    path=base+learner
    # Synthetic events occur around the boundary, avoiding dependence on local timezone.
    time0=datetime.now(timezone.utc).replace(microsecond=0)-timedelta(days=10)

    def answer(client,room,choice,when):
        sid=room["session_id"]
        body={"event_id":str(uuid4()),"activity_id":"w-competency","kind":"picture","choice":choice}
        response=client.post("/api/classrooms/"+sid+"/events",json=body)
        assert response.status_code==200,response.text
        expected=response.json()
        assert expected["phase"]=="done"
        # Exact retry never duplicates an answer.
        assert client.post("/api/classrooms/"+sid+"/events",json=body).json()==expected
        with database.transaction() as db:
            db.execute("UPDATE classroom_events SET created_at=%s WHERE session_id=%s",(when,sid))
        return sid

    def original(client,p,choice,when):
        room=client.post(p+"/classrooms",json={"course_id":course}).json()
        sid=answer(client,room,choice,when)
        reviews=client.get(p+"/progress").json()["reviews"]
        with database.transaction() as db:
            selected=db.execute("SELECT id,delay_days FROM learner_reviews WHERE session_id=%s ORDER BY delay_days",(sid,)).fetchall()
            db.execute("UPDATE learner_reviews SET due_at=now()-interval '1 hour' WHERE session_id=%s",(sid,))
        assert len(selected)==2
        return [str(r["id"]) for r in selected]

    def retake(client,p,rid,choice,when):
        result=client.post(p+"/reviews/"+rid)
        assert result.status_code==201,result.text
        return answer(client,result.json(),choice,when)

    first=original(a,path,"blue",time0)
    assert a.get(path+"/progress").json()["actual_review_intervals"]==[]
    # Both overdue day-one/day-seven slots completed within five minutes.
    retake(a,path,first[0],"red",time0+timedelta(days=8))
    retake(a,path,first[1],"blue",time0+timedelta(days=8,minutes=5))
    result=a.get(path+"/progress").json()["actual_review_intervals"]
    assert len(result)==1
    row=result[0]
    assert str(row["competency_id"])==target["id"]
    assert (row["spaced_correct"],row["spaced_incorrect"],row["short_correct"],row["short_incorrect"])==(1,0,0,1)
    assert (row["spaced_sessions"],row["review_sessions"],row["latest_seconds"],row["latest_correct"])==(1,2,300,False)
    # Independent original and foreign lineage must not influence interval.
    second=original(a,path,"red",time0+timedelta(days=1))
    retake(a,path,second[0],"blue",time0+timedelta(days=2)) # Exactly 24 h
    retake(a,path,second[1],"red",time0+timedelta(days=3,seconds=-1)) # 23:59:59
    other=original(b,base+foreign,"blue",time0)
    retake(b,base+foreign,other[0],"red",time0+timedelta(days=8))
    assert b.get(path+"/progress").status_code==404
    row=a.get(path+"/progress").json()["actual_review_intervals"][0]
    assert (row["spaced_correct"],row["spaced_incorrect"],row["short_correct"],row["short_incorrect"])==(1,1,1,1)
    assert (row["spaced_sessions"],row["review_sessions"],row["latest_seconds"])==(2,4,300)
    # Ineligible terminal or unbound evidence never supplies a new interval.
    third=original(a,path,"red",time0)
    pending=a.post(path+"/reviews/"+third[0]).json()
    assert a.get(path+"/progress").json()["actual_review_intervals"][0]==row
    sid=answer(a,pending,"red",time0+timedelta(days=4))
    with database.transaction() as db:
        db.execute("UPDATE classrooms SET result='caption_unverified' WHERE session_id=%s",(sid,))
    assert a.get(path+"/progress").json()["actual_review_intervals"][0]==row
