"""Due-date and pinned evidence-based review selection; real PostgreSQL."""
from test_main import database,event,HEADERS
from test_family import guardian_learner
from review_policy import focus_for_original
from uuid import uuid4


def test_recommendation_prioritizes_latest_scored_misses_and_pins_guidance(database):
    a,learner=guardian_learner(database)
    b,other=guardian_learner(database)
    root="/api/family/learners/"+learner
    other_root="/api/family/learners/"+other

    def complete(path,client,choice):
        row=client.post(path+"/classrooms",json={"course_id":"my-toys"}).json()
        sid=row["session_id"]
        assert event(client,sid,"camera_unavailable").json()["phase"]=="picture"
        assert event(client,sid,"picture",choice=choice).json()["phase"]=="done"
        return row

    good=complete(root,a,"ball")
    missed=complete(root,a,"other")
    foreign=complete(other_root,b,"other")
    assert a.get(other_root+"/progress").status_code==404
    progress=a.get(root+"/progress").json()
    assert progress["next_review"]["action"]=="wait"
    assert a.post(root+"/reviews/"+progress["next_review"]["review_id"]).status_code==409
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now()-interval '2 hours' WHERE session_id=%s AND delay_days=1",(good["session_id"],))
        db.execute("UPDATE learner_reviews SET due_at=now()-interval '1 hour' WHERE session_id=%s AND delay_days=1",(missed["session_id"],))
        db.execute("UPDATE learner_reviews SET due_at=now()-interval '10 days' WHERE session_id=%s",(foreign["session_id"],))
        # Long-overdue task takes precedence over a newer mistake.
        db.execute("UPDATE learner_reviews SET due_at=now()-interval '8 days' WHERE session_id=%s AND delay_days=1",(good["session_id"],))
    progress=a.get(root+"/progress").json()
    recommended=progress["next_review"]
    assert recommended["reason"]=="long_overdue" and recommended["action"]=="start" and recommended["focus_count"]==0
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now()-interval '2 hours' WHERE session_id=%s AND delay_days=1",(good["session_id"],))
    next_review=a.get(root+"/progress").json()["next_review"]
    assert next_review["reason"]=="recent_missed" and next_review["focus_count"]==1
    assert next_review["review_id"]!=recommended["review_id"]
    assert b.post(other_root+"/reviews/"+next_review["review_id"]).status_code==404
    # Publish a newer release while original review pins the old version.
    current_version=missed["course"]["version"]
    update=a.post("/api/studio/course/publish",headers=HEADERS,
                  json={"expected_version":current_version,"prompt":"Where is the ball?"})
    assert update.status_code==200
    first=a.post(root+"/reviews/"+next_review["review_id"]).json()
    assert first["course"]["version"]==current_version
    assert first["review_guidance"]=={"focus_count":1,"current_focus":False,"scored_stages":1}
    sid=first["session_id"]
    assert a.get(root+"/progress").json()["next_review"]["action"]=="resume"
    shown=event(a,sid,"camera_unavailable").json()
    assert shown["review_guidance"]["current_focus"] is True
    assert shown["activity"]["options"]  # unchanged independent question; no answer disclosed
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now() WHERE session_id=%s AND delay_days=7",(missed["session_id"],))
        other_review=db.execute("SELECT id FROM learner_reviews WHERE session_id=%s AND delay_days=7",(missed["session_id"],)).fetchone()["id"]
    second=a.post(root+"/reviews/"+str(other_review)).json()
    assert second["review_guidance"]["focus_count"]==1
    second_sid=second["session_id"]
    event(a,second_sid,"camera_unavailable")
    assert event(a,second_sid,"picture",choice="ball").json()["phase"]=="done"
    # Guidance is pinned in the earlier still-started room, even though the
    # later retake now provides more recent correct evidence for this stage.
    assert a.get("/api/classrooms/"+sid).json()["review_guidance"]==shown["review_guidance"]
    with database.transaction() as db:
        focus=focus_for_original(db,learner,missed["session_id"])
        assert focus["missed_stages"]==[] and focus["scored_stages"]==1
        # Unverified-only sibling/other-session evidence cannot change this.
        assert focus_for_original(db,learner,foreign["session_id"])["scored_stages"]==0
        pinned=db.execute("SELECT focus_plan FROM learner_reviews WHERE id=%s",(next_review["review_id"],)).fetchone()["focus_plan"]
        assert pinned["missed_stages"]==["picture"]
    assert event(a,sid,"picture",choice="ball").json()["phase"]=="done"
    assert a.get(root+"/progress").json()["next_review"]["review_id"]==recommended["review_id"]


def test_review_focus_migration_preserves_prior_review(database):
    a,learner=guardian_learner(database)
    route="/api/family/learners/"+learner
    original=a.post(route+"/classrooms",json={"course_id":"my-toys"}).json()
    sid=original["session_id"]
    event(a,sid,"camera_unavailable")
    event(a,sid,"picture",choice="other")
    prior=a.get(route+"/progress").json()["reviews"]
    with database.transaction() as db:
        db.execute("ALTER TABLE learner_reviews DROP COLUMN focus_plan")
        db.execute("DELETE FROM study_schema_migrations WHERE filename='024_review_focus_plan.sql'")
    database.migrate()
    database.migrate()
    assert a.get(route+"/progress").json()["reviews"]==prior
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM learner_reviews WHERE focus_plan IS NOT NULL").fetchone()["n"]==0



def publish_plan_courses(database):
    from curriculum import colors_draft,Draft
    from knowledge_routes import Entry
    from knowledge_store import KnowledgeStore
    knowledge=KnowledgeStore(database)
    def target(term):
        row=knowledge.propose(Entry(kind="competency",term=term,meaning="Synthetic reviewed target"))
        knowledge.review(row["id"],"approved")
        return row["id"]
    first,second,third=target("Color recognition"),target("Shape recognition"),target("Object recognition")
    for slug,title,competency in (
            ("qa-plan-a","Color practice A",first),("qa-plan-b","Color practice B",first),
            ("qa-plan-c","Shape practice",second),("qa-plan-d","Object practice",third)):
        body=colors_draft().model_dump()
        body["title"]=title
        body["workflow"]=[{**body["activities"]["picture"],"id":"w-check","kind":"picture",
                           "competency_id":competency}]
        database.publish_snapshot(slug,0,Draft.model_validate(body))
    return first,second,third


def test_multi_course_plan_uses_actual_completed_review_and_does_not_change_schedule(database):
    a,learner=guardian_learner(database)
    foreign,foreign_learner=guardian_learner(database)
    path="/api/family/learners/"+learner
    other="/api/family/learners/"+foreign_learner
    publish_plan_courses(database)
    def finish(client,root,slug,value):
        room=client.post(root+"/classrooms",json={"course_id":slug}).json()
        sid=room["session_id"]
        response=client.post("/api/classrooms/"+sid+"/events",json={
            "event_id":str(uuid4()),"activity_id":"w-check","kind":"picture","choice":value})
        assert response.status_code==200 and response.json()["phase"]=="done",response.text
        return sid
    # More than 20 due tasks of the same exact course do not crowd out all
    # other courses. Distinct origins still retain their own evidence.
    same=[finish(a,path,"qa-plan-a","blue") for _ in range(11)]
    b=finish(a,path,"qa-plan-b","blue")
    c=finish(a,path,"qa-plan-c","blue")
    d=finish(a,path,"qa-plan-d","red")
    foreign_sid=finish(foreign,other,"qa-plan-d","blue")
    assert a.get(path+"/progress").json()["review_plan"]==[]
    foreign.get(other+"/progress")
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now()-interval '4 hours' WHERE session_id=ANY(%s::uuid[])",(same,))
        for sid,delay in ((b,3),(c,2),(d,1)):
            db.execute("UPDATE learner_reviews SET due_at=now()-make_interval(hours=>%s) WHERE session_id=%s AND delay_days=1",(delay,sid))
        db.execute("UPDATE learner_reviews SET due_at=now()-interval '30 days' WHERE session_id=%s",(foreign_sid,))
        before={str(row["id"]):row["due_at"] for row in db.execute(
            "SELECT id,due_at FROM learner_reviews WHERE learner_id=%s",(learner,)).fetchall()}
    def current():
        return a.get(path+"/progress").json()
    progress=current()
    plan=progress["review_plan"]
    assert [x["course_id"] for x in plan]==["qa-plan-a","qa-plan-c","qa-plan-b"]
    assert plan[0]==progress["next_review"] and plan[1]["competency_terms"]==["Shape recognition"]
    assert plan[0]["competency_terms"]==["Color recognition"] and plan[0]["focus_count"]==1
    assert all(x["action"]=="start" for x in plan)
    assert all("correct_option_id" not in x and "session_id" not in x for x in plan)
    assert foreign.get(path+"/progress").status_code==404
    selected=plan[0]
    started=a.post(path+"/reviews/"+selected["review_id"])
    assert started.status_code==201
    room=started.json()
    assert room["course"]["version"]==selected["version"]
    assert current()["review_plan"]==[] and current()["next_review"]["action"]=="resume"
    sid=room["session_id"]
    assert a.post("/api/classrooms/"+sid+"/events",json={
        "event_id":str(uuid4()),"activity_id":"w-check","kind":"picture","choice":"blue"}).json()["phase"]=="done"
    # Actual recent scored work is recognized even if the answer is wrong.
    # Prefer a different approved competency before another color example.
    progress=current()
    assert progress["next_review"]["course_id"]=="qa-plan-c"
    assert progress["next_review"]["reason"]=="varied_recent"
    assert selected["review_id"] not in [x["review_id"] for x in progress["review_plan"]]
    with database.transaction() as db:
        assert before=={str(row["id"]):row["due_at"] for row in db.execute(
            "SELECT id,due_at FROM learner_reviews WHERE learner_id=%s",(learner,)).fetchall()}
        # Real answer aged beyond 24h: the normal wrong-answer ordering returns.
        db.execute("UPDATE classroom_events SET created_at=now()-interval '25 hours' WHERE session_id=%s",(sid,))
    assert current()["next_review"]["course_id"]=="qa-plan-a"
    with database.transaction() as db:
        db.execute("UPDATE classroom_events SET created_at=now()-interval '1 hour' WHERE session_id=%s",(sid,))
        # Long overdue remains first even if that course was just reviewed.
        oldest=db.execute("SELECT id FROM learner_reviews WHERE session_id=%s AND retake_session_id IS NULL ORDER BY id LIMIT 1",(same[-1],)).fetchone()
        db.execute("UPDATE learner_reviews SET due_at=now()-interval '8 days' WHERE id=%s",(oldest["id"],))
    assert current()["next_review"]["review_id"]==str(oldest["id"])
    assert current()["next_review"]["reason"]=="long_overdue"
