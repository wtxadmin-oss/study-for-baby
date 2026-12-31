"""Individual credentials and irreversible review attribution (synthetic accounts)."""
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from main import create_app,STUDIO_COOKIE
from test_main import database,EDITOR_KEY
from test_course_reviews import REVIEWER
import staff_identity as staff

ORIGIN="https://staff.test"
HEADERS={"Origin":ORIGIN}
QUEUE="/api/reviewer/reviews"


def configure(monkeypatch,mode="1"):
    for key,value in {"STUDY_PILOT_MODE":"1","STUDY_PUBLIC_ORIGIN":ORIGIN,
                      "STUDY_REQUIRE_REVIEW":"1","STUDY_PILOT_NAMED_STAFF":mode,
                      "STUDY_REVIEWER_KEY":REVIEWER["X-Reviewer-Key"]}.items():
        monkeypatch.setenv(key,value)


def client(app):
    return TestClient(app,base_url=ORIGIN,headers=HEADERS)


def preview(c,slug):
    template=next(t for t in c.get("/api/studio/templates").json() if t["course_id"]=="my-colors")
    response=c.post("/api/studio/preview",json={"course_id":slug,"expected_version":0,"draft":template["draft"]})
    assert response.is_success,response.status_code
    return {"preview_token":response.json()["preview_token"],
            "history":[{"event_id":str(uuid4()),"activity_id":phase,"kind":kind,**choice}
             for phase,kind,choice in [("demo","continue",{}),("picture","picture",{"choice":"red"}),("transfer","transfer",{"choice":"red"})]]}


def test_named_roles_audit_preview_revoke_and_legacy_gate(database,monkeypatch):
    configure(monkeypatch,"0")
    legacy_app=create_app(database)
    legacy=client(legacy_app)
    assert legacy.post("/api/studio/login",json={"key":EDITOR_KEY}).is_success
    old=legacy.post("/api/studio/reviews",json=preview(legacy,"qa-legacy-staff")).json()["id"]
    pending=legacy.post("/api/studio/reviews",json=preview(legacy,"qa-legacy-pending")).json()["id"]
    assert legacy.post(QUEUE+"/"+old+"/decision",headers=REVIEWER,json={"status":"approved","note":"old review"}).is_success
    assert legacy.post(QUEUE+"/"+old+"/release",headers=REVIEWER,json={"channel":"test"}).is_success
    old_session=legacy.cookies.get(STUDIO_COOKIE)
    configure(monkeypatch)
    app=create_app(database)
    editor1=staff.issue(database,"editor","Teacher A")
    editor2=staff.issue(database,"editor","Teacher B")
    reviewer1=staff.issue(database,"reviewer","Reviewer A")
    reviewer2=staff.issue(database,"reviewer","Reviewer B")
    teacher,other,reviewer,other_reviewer,stranger=[client(app) for _ in range(5)]
    assert teacher.post("/api/studio/login",json={"key":EDITOR_KEY}).status_code==401
    teacher.cookies.set(STUDIO_COOKIE,old_session,path="/api/studio",domain="staff.test")
    assert teacher.get("/api/studio/templates").status_code==401
    assert teacher.post("/api/studio/login",json={"key":reviewer1["credential"]}).status_code==401
    assert reviewer.post("/api/reviewer/login",json={"key":editor1["credential"]}).status_code==401
    assert reviewer.post("/api/reviewer/login",json={"key":REVIEWER["X-Reviewer-Key"]}).status_code==401
    assert reviewer.get(QUEUE,headers=REVIEWER).status_code==401
    editor_login=teacher.post("/api/studio/login",json={"key":editor1["credential"]})
    assert editor_login.is_success and "Secure" in editor_login.headers["set-cookie"] and "HttpOnly" in editor_login.headers["set-cookie"]
    assert "Path=/api/studio" in editor_login.headers["set-cookie"] and "SameSite=strict" in editor_login.headers["set-cookie"]
    assert other.post("/api/studio/login",json={"key":editor2["credential"]}).is_success
    reviewer_login=reviewer.post("/api/reviewer/login",json={"key":reviewer1["credential"]})
    assert reviewer_login.is_success and "Path=/api/reviewer" in reviewer_login.headers["set-cookie"] and "Secure" in reviewer_login.headers["set-cookie"]
    assert other_reviewer.post("/api/reviewer/login",json={"key":reviewer2["credential"]}).is_success
    assert teacher.get("/api/studio/session").json()["actor"]["id"]==str(editor1["id"])
    assert reviewer.get("/api/reviewer/session").json()["actor"]["id"]==str(reviewer1["id"])
    assert teacher.get(QUEUE).status_code==401 and reviewer.get("/api/studio/templates").status_code==401
    assert reviewer.post("/api/studio/families").status_code==401
    assert stranger.get(QUEUE).status_code==401
    # Cookie path isolation is not the only boundary: a copied editor token
    # presented under the reviewer cookie name still cannot authorize review.
    stranger.cookies.set(staff.REVIEWER_COOKIE,teacher.cookies.get(staff.EDITOR_COOKIE),path="/api/reviewer",domain="staff.test")
    stranger.cookies.set(staff.EDITOR_COOKIE,reviewer.cookies.get(staff.REVIEWER_COOKIE),path="/api/studio",domain="staff.test")
    assert stranger.get(QUEUE).status_code==401
    assert stranger.get("/api/studio/templates").status_code==401
    # Insecure direct request, even with an exact Origin, not an authorized role session.
    insecure=TestClient(app,base_url="http://staff.test",headers=HEADERS)
    assert insecure.post("/api/studio/login",json={"key":editor1["credential"]}).status_code==403
    assert reviewer.post("/api/reviewer/login",headers={"Origin":"https://other.test"},json={"key":reviewer1["credential"]}).status_code==403
    body=preview(teacher,"qa-named-staff")
    assert other.post("/api/studio/rehearse",json=body).status_code==409
    assert other.post("/api/studio/reviews",json=body).status_code==409
    assert teacher.post("/api/studio/publish",json={"preview_token":body["preview_token"]}).status_code==409
    submitted=teacher.post("/api/studio/reviews",json=body)
    assert submitted.is_success,submitted.status_code
    rid=submitted.json()["id"];path=QUEUE+"/"+rid
    row=next(r for r in reviewer.get(QUEUE).json()["reviews"] if r["id"]==rid)
    assert row["submitted_by_alias"]=="Teacher A" and row["decided_by_staff_id"] is None
    assert reviewer.post(QUEUE+"/"+pending+"/decision",json={"status":"approved","note":"not attributed"}).status_code==409
    assert reviewer.post(QUEUE+"/"+old+"/release",json={"channel":"gray"}).status_code==409
    assert teacher.post(path+"/decision",json={"status":"approved","note":"not reviewer"}).status_code==401
    assert reviewer.post(path+"/decision",headers={"Origin":"https://other.test"},json={"status":"approved","note":"wrong origin"}).status_code==403
    assert reviewer.post(path+"/decision",json={"status":"approved","note":"checked"}).is_success
    assert reviewer.post(path+"/release",json={"channel":"formal"}).status_code==409
    assert reviewer.post(path+"/release",json={"channel":"test"}).json()["version"]==1
    assert other_reviewer.post(path+"/release",json={"channel":"test"}).json()["version"]==1
    # Retry does not overwrite the original publisher; a revoked reviewer cannot act.
    assert staff.revoke(database,reviewer1["id"])
    assert reviewer.get(QUEUE).status_code==401
    assert reviewer.post(path+"/release",json={"channel":"gray"}).status_code==401
    assert reviewer.post("/api/reviewer/login",json={"key":reviewer1["credential"]}).status_code==401
    assert other_reviewer.post(path+"/release",json={"channel":"gray"}).json()["version"]==2
    assert other_reviewer.post(path+"/release",json={"channel":"formal"}).json()["version"]==3
    row=next(r for r in teacher.get("/api/studio/reviews").json()["reviews"] if r["id"]==rid)
    assert row["submitted_by_alias"]=="Teacher A" and row["decided_by_alias"]=="Reviewer A"
    assert [r["released_by_alias"] for r in row["releases"]]==["Reviewer A","Reviewer B","Reviewer B"]
    assert all(a["credential"] not in str(row) for a in (editor1,editor2,reviewer1,reviewer2))
    listed=staff.list_accounts(database)
    assert len(listed)==4 and all("credential_hash" not in a and "credential" not in a for a in listed)
    with database.transaction() as db:
        stored=db.execute("SELECT credential_hash FROM staff_accounts WHERE id=%s",(editor1["id"],)).fetchone()
        assert stored["credential_hash"]==staff.token_hash(editor1["credential"])!=editor1["credential"]
        db.execute("UPDATE staff_sessions SET expires_at=now()-interval '1 second' WHERE staff_id=%s",(editor2["id"],))
    assert other.get("/api/studio/templates").status_code==401
    assert teacher.delete("/api/studio/login").is_success
    assert not teacher.get("/api/studio/session").json()["authenticated"]
    assert other_reviewer.delete("/api/reviewer/login").is_success
    assert other_reviewer.get(QUEUE).status_code==401
    assert other.post("/api/studio/login",json={"key":editor2["credential"]}).is_success
    pending_named=other.post("/api/studio/reviews",json=preview(other,"qa-named-pending")).json()["id"]
    configure(monkeypatch,"0")
    legacy=client(create_app(database))
    assert legacy.post(QUEUE+"/"+pending_named+"/decision",headers=REVIEWER,json={"status":"approved","note":"downgrade"}).status_code==409
    assert legacy.post(path+"/release",headers=REVIEWER,json={"channel":"test"}).status_code==409
    assert legacy.post(QUEUE+"/"+old+"/release",headers=REVIEWER,json={"channel":"gray"}).is_success


def test_named_revocation_between_route_gate_and_mutation(database,monkeypatch):
    configure(monkeypatch)
    editor=staff.issue(database,"editor","Author")
    reviewer=staff.issue(database,"reviewer","Reviewer")
    app=create_app(database);a,b=client(app),client(app)
    assert a.post("/api/studio/login",json={"key":editor["credential"]}).is_success
    assert b.post("/api/reviewer/login",json={"key":reviewer["credential"]}).is_success
    rid=a.post("/api/studio/reviews",json=preview(a,"qa-named-revoked")).json()["id"]
    original=staff.session
    def checked_then_revoked(d,role,token):
        actor=original(d,role,token)
        if role=="reviewer" and actor:
            staff.revoke(d,actor["id"])
        return actor
    monkeypatch.setattr(staff,"session",checked_then_revoked)
    assert b.post(QUEUE+"/"+rid+"/decision",json={"status":"approved","note":"late"}).status_code==401
    with database.transaction() as db:
        row=db.execute("SELECT status,decided_by_staff_id FROM course_reviews WHERE id=%s",(rid,)).fetchone()
        assert row=={"status":"pending","decided_by_staff_id":None}


def test_named_mode_requires_reviewed_https_pilot(database,monkeypatch):
    configure(monkeypatch)
    monkeypatch.setenv("STUDY_REQUIRE_REVIEW","0")
    with pytest.raises(RuntimeError):create_app(database)
    monkeypatch.setenv("STUDY_REQUIRE_REVIEW","1")
    monkeypatch.setenv("STUDY_PILOT_MODE","0")
    with pytest.raises(RuntimeError):create_app(database)


def test_legacy_review_rows_survive_named_migration(database,monkeypatch):
    configure(monkeypatch,"0")
    old=client(create_app(database))
    assert old.post("/api/studio/login",json={"key":EDITOR_KEY}).is_success
    rid=old.post("/api/studio/reviews",json=preview(old,"qa-pre-migration")).json()["id"]
    path=QUEUE+"/"+rid
    assert old.post(path+"/decision",headers=REVIEWER,json={"status":"approved","note":"legacy"}).is_success
    assert old.post(path+"/release",headers=REVIEWER,json={"channel":"test"}).is_success
    # Recreate the actual prior schema without touching the immutable legacy rows.
    with database.transaction() as db:
        db.execute("ALTER TABLE course_review_releases DROP COLUMN released_by_staff_id")
        db.execute("ALTER TABLE course_reviews DROP COLUMN submitted_by_staff_id, DROP COLUMN decided_by_staff_id")
        db.execute("DROP TABLE staff_sessions")
        db.execute("DROP TABLE staff_accounts")
        db.execute("DELETE FROM study_schema_migrations WHERE filename='037_named_staff.sql'")
    database.migrate();database.migrate()
    row=next(r for r in old.get("/api/studio/reviews").json()["reviews"] if r["id"]==rid)
    assert row["submitted_by_staff_id"] is None and row["decided_by_staff_id"] is None
    assert row["review_note"]=="legacy" and row["status"]=="approved"
    assert row["releases"]==[{"channel":"test","version":1}]
    assert old.post(path+"/release",headers=REVIEWER,json={"channel":"gray"}).is_success


def test_named_late_revocation_blocks_submission_and_release(database,monkeypatch):
    configure(monkeypatch)
    editor=staff.issue(database,"editor","Late author")
    first=staff.issue(database,"reviewer","First reviewer")
    second=staff.issue(database,"reviewer","Late publisher")
    app=create_app(database);a,b,c=client(app),client(app),client(app)
    assert a.post("/api/studio/login",json={"key":editor["credential"]}).is_success
    assert b.post("/api/reviewer/login",json={"key":first["credential"]}).is_success
    assert c.post("/api/reviewer/login",json={"key":second["credential"]}).is_success
    body=preview(a,"qa-late-author")
    rid=a.post("/api/studio/reviews",json=preview(a,"qa-late-publisher")).json()["id"]
    path=QUEUE+"/"+rid
    assert b.post(path+"/decision",json={"status":"approved","note":"checked"}).is_success
    original=staff.session
    def checked_then_revoked(d,role,token):
        actor=original(d,role,token)
        if actor and actor["id"] in {editor["id"],second["id"]}:
            staff.revoke(d,actor["id"])
        return actor
    monkeypatch.setattr(staff,"session",checked_then_revoked)
    assert a.post("/api/studio/reviews",json=body).status_code==401
    assert c.post(path+"/release",json={"channel":"test"}).status_code==401
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM course_reviews WHERE course_id='qa-late-author'").fetchone()["n"]==0
        assert db.execute("SELECT count(*) AS n FROM course_review_releases WHERE review_id=%s",(rid,)).fetchone()["n"]==0
