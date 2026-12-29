from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient

from family import competency_memory,REVIEW_PAGE_SIZE

from main import create_app
from test_main import database,HEADERS,event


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
    after=a.get(path+"/progress").json()
    assert len(after["reviews"])==1
    assert after["completed_reviews"][0]["id"]==reviews[0]["id"]
    assert after["completed_reviews"][0]["status"]=="ended_unverified"
    assert after["completed_reviews"][0]["completed_at"] is None
    assert a.request("DELETE",path,json={"confirm":False}).status_code==422
    assert a.request("DELETE",path,json={"confirm":True}).status_code==200
    assert a.get("/api/classrooms/"+sid).status_code==404

def guardian_learner(database,label="Synthetic review"):
    client=TestClient(create_app(database))
    key=client.post("/api/studio/families",headers=HEADERS).json()["key"]
    assert client.post("/api/family/login",json={"key":key}).status_code==200
    learner=client.post("/api/family/learners",json={"label":label,"consent":True}).json()["id"]
    return client,learner


def finish_original(client,path):
    start=client.post(path+"/classrooms",json={"course_id":"my-toys"})
    assert start.status_code==201,start.text
    room=start.json()
    sid=room["session_id"]
    assert event(client,sid,"camera_unavailable").json()["phase"]=="picture"
    assert event(client,sid,"picture",choice="ball").json()["phase"]=="done"
    return room


def test_expired_review_continues_only_same_unfinished_room(database):
    from main import cookie_name
    a,learner=guardian_learner(database)
    b,other_learner=guardian_learner(database)
    root="/api/family/learners/"
    path=root+learner
    sibling=a.post("/api/family/learners",json={"label":"Synthetic sibling","consent":True}).json()["id"]
    original=finish_original(a,path)
    due=a.get(path+"/progress").json()["reviews"][0]
    review=path+"/reviews/"+due["id"]
    assert a.post(review+"/resume").status_code==409
    assert a.post(review).status_code==409
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now()-interval '1 hour' WHERE id=%s",(due["id"],))
    # Publish another release before the retake; it must use the original version.
    next_release=a.post("/api/studio/course/publish",headers=HEADERS,
                        json={"expected_version":original["course"]["version"],"prompt":"Where is the ball?"})
    assert next_release.status_code==200,next_release.text
    started=a.post(review)
    assert started.status_code==201,started.text
    room=started.json()
    sid=room["session_id"]
    assert room["course"]["version"]==original["course"]["version"]
    assert room["course"]["version"]!=next_release.json()["version"]
    before=event(a,sid,"camera_unavailable").json()
    assert before["phase"]=="picture" and len(before["evidence"])==1
    stale=TestClient(create_app(database))
    stale.cookies.update(a.cookies)
    old_token=stale.cookies.get(cookie_name(sid))
    ordinary=a.post(path+"/classrooms",json={"course_id":"my-toys"}).json()["session_id"]
    with database.transaction() as db:
        db.execute("UPDATE classrooms SET expires_at=now()-interval '1 hour' WHERE session_id IN (%s,%s)",
                   (sid,ordinary))
    assert a.get("/api/classrooms/"+sid).status_code==404
    assert a.post(path+"/classrooms/"+sid+"/resume").status_code==404
    assert a.post(path+"/classrooms/"+ordinary+"/resume").status_code==404
    assert a.post(review).status_code==409
    assert b.post(review+"/resume").status_code==404
    assert b.post(root+other_learner+"/reviews/"+due["id"]+"/resume").status_code==404
    assert a.post(root+sibling+"/reviews/"+due["id"]+"/resume").status_code==404
    assert a.get(path+"/progress").json()["reviews"][0]["status"]=="started"

    resumed=a.post(review+"/resume")
    assert resumed.status_code==200,resumed.text
    assert resumed.json()==before
    assert a.cookies.get(cookie_name(sid))!=old_token
    assert stale.get("/api/classrooms/"+sid).status_code==404
    assert a.get("/api/classrooms/"+sid).json()==before
    assert a.post(review).status_code==409

    # Concurrent requests can rotate the one browser token, but never create
    # another room or change the pinned phase/evidence.
    clients=[TestClient(create_app(database)),TestClient(create_app(database))]
    for client in clients:
        client.cookies.update(a.cookies)
    with ThreadPoolExecutor(max_workers=2) as pool:
        resumed_rows=list(pool.map(lambda client:client.post(review+"/resume"),clients))
    assert all(r.status_code==200 and r.json()==before for r in resumed_rows)
    winners=[c for c in clients if c.get("/api/classrooms/"+sid).status_code==200]
    assert len(winners)==1
    worker=winners[0]
    with database.transaction() as db:
        linked=db.execute("SELECT retake_session_id FROM learner_reviews WHERE id=%s",(due["id"],)).fetchone()
        assert str(linked["retake_session_id"])==sid
        assert db.execute("SELECT count(*) AS n FROM classrooms WHERE learner_id=%s",(learner,)).fetchone()["n"]==3
        assert db.execute("SELECT count(*) AS n FROM classroom_events WHERE session_id=%s",(sid,)).fetchone()["n"]==1
        assert db.execute("SELECT expires_at>now() AS live FROM classrooms WHERE session_id=%s",(sid,)).fetchone()["live"]
    finish_id=str(uuid4())
    final=event(worker,sid,"picture",choice="ball",event_id=finish_id).json()
    assert final["phase"]=="done" and len(final["evidence"])==2
    assert event(worker,sid,"picture",choice="ball",event_id=finish_id).json()==final
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM classroom_events WHERE session_id=%s",(sid,)).fetchone()["n"]==2
        db.execute("UPDATE classrooms SET expires_at=now()-interval '1 day' WHERE session_id=%s",(sid,))
        completed_token=db.execute("SELECT browser_token_hash FROM classrooms WHERE session_id=%s",(sid,)).fetchone()
    assert worker.post(review+"/resume").status_code==409
    assert worker.post(review).status_code==409
    progress=worker.get(path+"/progress").json()
    assert [r["id"] for r in progress["completed_reviews"]]==[due["id"]]
    assert len(progress["reviews"])==1 # No new review tasks from completed retake.
    with database.transaction() as db:
        assert db.execute("SELECT expires_at<=now() AS expired FROM classrooms WHERE session_id=%s",(sid,)).fetchone()["expired"]
        assert db.execute("SELECT browser_token_hash FROM classrooms WHERE session_id=%s",(sid,)).fetchone()==completed_token


def seed_completed_reviews(database,learner):
    # 50 historical originals, each with two completed retakes. Same due
    # timestamps exercise the UUID tiebreaker for stable history pagination.
    with database.transaction() as db:
        db.execute("""WITH originals AS (
             INSERT INTO classrooms(session_id,course_id,version,phase,expires_at,started_at,learner_id)
             SELECT gen_random_uuid(),'my-toys',1,'done',now()-interval '98 days',now()-interval '100 days',%s
             FROM generate_series(1,50) RETURNING session_id,learner_id
          ), planned AS MATERIALIZED (
             SELECT session_id AS original_id,learner_id,d.delay,gen_random_uuid() AS review_id,
                    gen_random_uuid() AS retake_id FROM originals CROSS JOIN (VALUES (1),(7)) d(delay)
          ), retakes AS (
             INSERT INTO classrooms(session_id,course_id,version,phase,expires_at,started_at,learner_id)
             SELECT retake_id,'my-toys',1,'done',now()-interval '90 days',now()-interval '99 days',learner_id
             FROM planned RETURNING session_id
          )
          INSERT INTO learner_reviews(id,learner_id,session_id,delay_days,due_at,retake_session_id)
          SELECT review_id,learner_id,original_id,delay,now()-interval '100 days',retake_id
          FROM planned JOIN retakes ON retakes.session_id=planned.retake_id""",(learner,))


def test_review_history_cannot_starve_due_tasks_and_both_lists_page(database):
    a,learner=guardian_learner(database)
    b,other=guardian_learner(database)
    root="/api/family/learners/"
    path=root+learner
    seed_completed_reviews(database,learner)
    original=finish_original(a,path)
    progress=a.get(path+"/progress").json()
    assert len(progress["reviews"])==2
    current=progress["reviews"][0]
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now()-interval '1 hour' WHERE id=%s",(current["id"],))
    progress=a.get(path+"/progress").json()
    assert progress["reviews"][0]["id"]==current["id"] and progress["reviews"][0]["due"]
    assert progress["reviews_next"] is None
    assert len(progress["completed_reviews"])==REVIEW_PAGE_SIZE
    assert all(r["status"]=="ended_unverified" and r["completed_at"] is None for r in progress["completed_reviews"])
    assert b.get(path+"/reviews").status_code==404
    assert b.get(root+other+"/reviews",params={"completed":True,"after":progress["completed_reviews_next"]}).status_code==404
    history=progress["completed_reviews"]
    cursor=progress["completed_reviews_next"]
    while cursor:
        page=a.get(path+"/reviews",params={"completed":True,"after":cursor}).json()
        history+=page["reviews"]
        cursor=page["next"]
    assert len(history)==100 and len({r["id"] for r in history})==100
    assert [r["id"] for r in history]==sorted((r["id"] for r in history),reverse=True)
    new_release=a.post("/api/studio/course/publish",headers=HEADERS,
                       json={"expected_version":original["course"]["version"],"prompt":"Where is the ball?"})
    assert new_release.status_code==200
    launch=a.post(path+"/reviews/"+current["id"])
    assert launch.status_code==201 and launch.json()["course"]["version"]==original["course"]["version"]
    # A long unresolved queue is independently pageable; old due work remains
    # first. Never drop overdue tasks just to show recent completed history.
    with database.transaction() as db:
        db.execute("""WITH seeded AS (
              INSERT INTO classrooms(session_id,course_id,version,phase,expires_at,started_at,learner_id)
              SELECT gen_random_uuid(),'my-toys',1,'done',now()-interval '38 days',now()-interval '40 days',%s
              FROM generate_series(1,30) RETURNING session_id,started_at)
              INSERT INTO classroom_events(session_id,event_id,input,result,stage,created_at)
              SELECT session_id,gen_random_uuid(),'{}','picture_other','picture',started_at FROM seeded""",(learner,))
    progress=a.get(path+"/progress").json()
    active=progress["reviews"]
    cursor=progress["reviews_next"]
    anchor_cursor=cursor
    assert len(active)==REVIEW_PAGE_SIZE and all(r["due"] for r in active)
    assert cursor is not None
    while cursor:
        page=a.get(path+"/reviews",params={"after":cursor}).json()
        active+=page["reviews"]
        cursor=page["next"]
    assert len(active)==62 and len({r["id"] for r in active})==62
    assert [(r["due_at"],r["id"]) for r in active]==sorted((r["due_at"],r["id"]) for r in active)
    assert len([r for r in active if r["due"]])==61
    assert next(r for r in active if r["id"]==current["id"])["status"]=="started"
    # The keyset still points past the same due-date/ID after its boundary
    # becomes completed; using positional OFFSET would skip the next row.
    anchor_room=a.post(path+"/reviews/"+anchor_cursor).json()["session_id"]
    assert event(a,anchor_room,"camera_unavailable").json()["phase"]=="picture"
    assert event(a,anchor_room,"picture",choice="ball").json()["phase"]=="done"
    next_page=a.get(path+"/reviews",params={"after":anchor_cursor}).json()["reviews"]
    assert [r["id"] for r in next_page]==[r["id"] for r in active[REVIEW_PAGE_SIZE:2*REVIEW_PAGE_SIZE]]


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


def test_overdue_review_slots_are_not_actual_attempt_days(database):
    from datetime import datetime, timedelta, timezone
    a,learner=guardian_learner(database)
    b,other=guardian_learner(database)
    root="/api/family/learners/"
    path=root+learner
    original=finish_original(a,path)
    # Replay the same original and both review slots on day eight. Timestamps
    # are synthetic; tasks still use their original 1/7 planned schedule.
    second=datetime.now(timezone.utc).replace(microsecond=0)-timedelta(minutes=1)
    first=second-timedelta(minutes=5)
    origin=first-timedelta(days=8)
    with database.transaction() as db:
        db.execute("UPDATE classroom_events SET created_at=%s WHERE session_id=%s",
                   (origin,original["session_id"]))
    before=a.get(path+"/progress").json()["reviews"]
    assert [row["delay_days"] for row in before]==[1,7]
    assert all(row["due"] and row["started_at"] is None and row["completed_at"] is None for row in before)
    for row,actual in zip(before,(first,second)):
        assert datetime.fromisoformat(row["due_at"])==origin+timedelta(days=row["delay_days"])
        retake=a.post(path+"/reviews/"+row["id"]).json()
        assert retake["course"]["version"]==original["course"]["version"]
        sid=retake["session_id"]
        assert event(a,sid,"camera_unavailable").json()["phase"]=="picture"
        assert event(a,sid,"picture",choice="ball").json()["phase"]=="done"
        with database.transaction() as db:
            db.execute("UPDATE classrooms SET started_at=%s WHERE session_id=%s",(actual-timedelta(minutes=2),sid))
            db.execute("UPDATE classroom_events SET created_at=%s WHERE session_id=%s",(actual,sid))
    progress=a.get(path+"/progress").json()
    assert progress["reviews"]==[]
    history=sorted(progress["completed_reviews"],key=lambda row:row["delay_days"])
    assert [row["id"] for row in history]==[row["id"] for row in before]
    for row,actual in zip(history,(first,second)):
        assert row["status"]=="completed" and row["version"]==original["course"]["version"]
        assert datetime.fromisoformat(row["completed_at"])==actual
        assert datetime.fromisoformat(row["started_at"])==actual-timedelta(minutes=2)
    assert history==sorted(a.get(path+"/reviews",params={"completed":True}).json()["reviews"],
                           key=lambda row:row["delay_days"])
    assert b.get(path+"/progress").status_code==404
    assert b.get(root+other+"/reviews",params={"completed":True}).json()["reviews"]==[]
