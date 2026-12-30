from uuid import uuid4
from secrets import token_hex

import pytest
from fastapi.testclient import TestClient

from main import create_app
from test_main import EDITOR_KEY, database  # reuses the isolated PostgreSQL fixture

ORIGIN = "https://pilot.example.test"
ORIGIN_HEADER = {"Origin": ORIGIN}


@pytest.fixture
def pilot(database, monkeypatch):
    monkeypatch.setenv("STUDY_PILOT_MODE", "1")
    monkeypatch.setenv("STUDY_PUBLIC_ORIGIN", ORIGIN)
    return TestClient(create_app(database), base_url=ORIGIN, headers=ORIGIN_HEADER)


def login(pilot):
    response = pilot.post("/api/studio/login", json={"key": EDITOR_KEY})
    assert response.status_code == 200
    assert "HttpOnly" in response.headers["set-cookie"] and "Secure" in response.headers["set-cookie"]


def issue(pilot, course_id="my-toys"):
    response = pilot.post("/api/studio/invitations", json={"course_id": course_id})
    assert response.status_code == 201, response.text
    return response.json()["token"]


def test_pilot_requires_cookie_invitation_and_same_origin(pilot, database):
    assert pilot.get("/api/studio/reports", headers={"X-Editor-Key": EDITOR_KEY}).status_code == 401
    assert pilot.post("/api/studio/login", json={"key": EDITOR_KEY}, headers={"Origin": "https://other.test"}).status_code == 403
    assert pilot.post("/api/studio/login", json={"key": "bad"}).status_code == 401
    login(pilot)
    assert pilot.get("/api/studio/session").json() == {"pilot": True, "authenticated": True}
    assert pilot.post("/api/classrooms").status_code == 403
    code = issue(pilot)
    with database.transaction() as db:
        assert db.execute("SELECT token_hash FROM classroom_invitations").fetchone()["token_hash"] != code
    payload = {"course_id": "my-toys", "invitation": code}
    assert pilot.post("/api/classrooms", json={**payload, "course_id": "my-colors"}).status_code == 403
    opened = pilot.post("/api/classrooms", json=payload)
    assert opened.status_code == 201
    assert "Secure" in opened.headers["set-cookie"] and "HttpOnly" in opened.headers["set-cookie"]
    path = "/api/classrooms/" + opened.json()["session_id"]
    assert pilot.post("/api/classrooms", json=payload).status_code == 403
    other = TestClient(create_app(database), base_url=ORIGIN, headers=ORIGIN_HEADER)
    assert other.get(path).status_code == 404
    assert other.get("/api/studio/reports").status_code == 401
    assert pilot.get(path).status_code == 200
    assert pilot.get("/api/studio/reports").json()["sessions"][0]["id"] == opened.json()["session_id"]
    stolen = pilot.cookies.get("__Secure-sfb-studio")
    assert pilot.delete("/api/studio/login").status_code == 200
    assert other.get("/api/studio/reports", headers={"Cookie": f"__Secure-sfb-studio={stolen}"}).status_code == 401
    assert pilot.get(path).status_code == 200  # Teacher logout does not change classroom identity.
    with database.transaction() as db:  # Pilot rejects any pre-token legacy rows.
        db.execute("UPDATE classrooms SET browser_token_hash=NULL")
    assert other.get(path).status_code == 404


def test_pilot_expired_invitation_and_concurrent_redeem(pilot, database):
    from concurrent.futures import ThreadPoolExecutor

    login(pilot)
    code = issue(pilot)
    with database.transaction() as db:
        db.execute("UPDATE classroom_invitations SET expires_at=CURRENT_TIMESTAMP")
    assert pilot.post("/api/classrooms", json={"invitation": code}).status_code == 403
    code = issue(pilot)
    def open_once(_):
        with TestClient(create_app(database), base_url=ORIGIN, headers=ORIGIN_HEADER) as learner:
            return learner.post("/api/classrooms", json={"invitation": code}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(open_once, (0, 1))) == [201, 403]


def test_pilot_drafts_versions_and_pause(pilot, database):
    login(pilot)
    drafts = pilot.get("/api/studio/templates").json()
    color = next(x for x in drafts if x["course_id"] == "my-colors")
    route = "/api/studio/drafts/my-colors"
    assert pilot.get(route).json() is None
    body = {"draft": color["draft"], "base_version": 0, "revision": 0}
    saved = pilot.put(route, json=body).json()
    assert pilot.get(route).json() == saved
    assert saved["revision"] == 1
    assert pilot.put(route, json=body).status_code == 409
    assert not any(x["course_id"] == "my-colors" for x in pilot.get("/api/courses").json())
    preview = pilot.post("/api/studio/preview", json={
        "course_id": "my-colors", "draft": saved["draft"], "expected_version": 0,
    }).json()
    assert pilot.post("/api/studio/publish", json={"preview_token": preview["preview_token"]}).json()["version"] == 1
    assert pilot.put(route, json={**body, "revision": 1}).status_code == 409
    sid = pilot.post("/api/classrooms", json={"course_id": "my-colors",
                     "invitation": issue(pilot, "my-colors")}).json()["session_id"]
    candidate = issue(pilot, "my-colors")
    releases = "/api/studio/releases/my-colors"
    assert pilot.post(releases + "/pause", json={"expected_version": 1, "paused": True}).json()["paused"]
    assert pilot.post("/api/studio/invitations", json={"course_id": "my-colors"}).status_code == 404
    assert pilot.post("/api/classrooms", json={"course_id": "my-colors", "invitation": candidate}).status_code == 403
    assert pilot.get(f"/api/classrooms/{sid}").json()["course"]["version"] == 1
    assert pilot.post(releases + "/republish", json={"expected_version": 1, "source_version": 1}).json()["version"] == 2
    assert [v["version"] for v in pilot.get(releases).json()["versions"]] == [2, 1]
    assert pilot.post("/api/studio/invitations", json={"course_id":"my-colors"}).status_code==404
    assert pilot.post(releases+"/pause",json={"expected_version":2,"paused":False}).status_code==200
    assert pilot.post("/api/classrooms", json={"course_id": "my-colors",
                      "invitation": issue(pilot, "my-colors")}).json()["course"]["version"] == 2
    reopened = TestClient(create_app(database), base_url=ORIGIN, headers=ORIGIN_HEADER)
    reopened.cookies.update(pilot.cookies)
    assert reopened.get(f"/api/classrooms/{sid}").json()["course"]["version"] == 1


def test_pilot_retry_does_not_duplicate_events(pilot):
    login(pilot)
    sid = pilot.post("/api/classrooms", json={"invitation": issue(pilot)}).json()["session_id"]
    path = f"/api/classrooms/{sid}"
    payload = {"event_id": str(uuid4()), "step_id": "S04", "kind": "camera_unavailable"}
    assert pilot.get(path).json()["evidence"] == []  # No POST arrived.
    first = pilot.post(path + "/events", json=payload).json()
    retry = pilot.post(path + "/events", json=payload).json()
    assert first == retry and len(retry["evidence"]) == 1
    summary = pilot.get("/api/studio/reports").json()["sessions"][0]
    assert summary["evidence"] == [{"stage": "vision", "result": "camera_unavailable"}]


def test_optional_ai_copy_is_never_published(pilot, monkeypatch):
    import ai_draft

    login(pilot)
    path = "/api/studio/ai-drafts"
    body = {"course_id": "qa-assisted", "objective": "Practice red with a new shape."}
    assert pilot.get(path).json() == {"enabled": False}
    assert pilot.post(path, json=body).status_code == 503
    monkeypatch.setenv("STUDY_DRAFT_MODEL_URL", "https://synthetic.example.test/v1/chat/completions")
    monkeypatch.setenv("STUDY_DRAFT_MODEL_ID", "synthetic-model")
    monkeypatch.setenv("STUDY_DRAFT_MODEL_KEY", "test-only")
    calls = []
    copy = {"title": "Red shapes", "demo": "This is red.", "picture": "Pick the red circle.",
            "transfer": "Which square is red?"}
    def mock_completion(_config, objective):
        calls.append(objective)
        return copy
    monkeypatch.setattr(ai_draft, "_complete", mock_completion)
    assert pilot.get(path).json() == {"enabled": True}
    response = pilot.post(path, json=body)
    assert response.status_code == 200 and calls == [body["objective"]]
    draft = response.json()["draft"]
    assert draft["activities"]["picture"]["correct_option_id"] == "red"
    assert draft["activities"]["picture"]["audio_asset_id"] is None
    assert pilot.get("/api/studio/drafts/qa-assisted").json() is None
    assert not any(c["course_id"] == "qa-assisted" for c in pilot.get("/api/courses").json())
    copy["extra"] = "ignored is not allowed"
    assert pilot.post(path, json=body).status_code == 502

def test_invitation_opening_recovery_requires_exact_proof_and_immutable_room(pilot,database):
    from concurrent.futures import ThreadPoolExecutor
    login(pilot)
    code=issue(pilot)
    proof=token_hex(32)
    payload={"course_id":"my-toys","invitation":code,"opening_proof":proof}
    def open_once(_):
        with TestClient(create_app(database),base_url=ORIGIN,headers=ORIGIN_HEADER) as learner:
            response=learner.post("/api/classrooms",json=payload)
            assert response.status_code==201,response.status_code
            return response.json(),response.headers["set-cookie"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        a,b=pool.map(open_once,(0,1))
    assert a==b  # Both retries receive the same scoped cookie, not rotating credentials.
    room=a[0];sid=room["session_id"];path="/api/classrooms/"+sid
    other=TestClient(create_app(database),base_url=ORIGIN,headers=ORIGIN_HEADER)
    assert other.get(path).status_code==404
    for changes in ({"opening_proof":token_hex(32)},{"opening_proof":None},{"course_id":"my-colors"}):
        assert other.post("/api/classrooms",json={**payload,**changes}).status_code==403
    assert other.post("/api/classrooms",json={"opening_proof":proof}).status_code==422
    with database.transaction() as db:
        linked=db.execute("SELECT opened_session_id,opening_seed FROM classroom_invitations").fetchone()
        assert str(linked["opened_session_id"])==sid and linked["opening_seed"]!=proof
        assert db.execute("SELECT count(*) AS n FROM classrooms").fetchone()["n"]==1
    # Revoking unopened invitations doesn't disrupt the already-committed room.
    unused=issue(pilot)
    assert pilot.post("/api/studio/releases/my-toys/pause",json={"expected_version":1,"paused":True}).status_code==200
    assert other.post("/api/classrooms",json={**payload,"invitation":unused}).status_code==403
    recovered=other.post("/api/classrooms",json=payload)
    assert recovered.status_code==201 and recovered.json()==room
    assert other.get(path).status_code==200
    event={"event_id":str(uuid4()),"step_id":"S04","kind":"camera_unavailable"}
    progressed=other.post(path+"/events",json=event).json()
    assert other.post("/api/classrooms",json=payload).json()==progressed
    # The original room cookie outlives the bounded proof recovery window.
    with database.transaction() as db:
        db.execute("UPDATE classroom_invitations SET redeemed_at=CURRENT_TIMESTAMP-INTERVAL '16 minutes' WHERE opened_session_id=%s",(sid,))
    assert other.post("/api/classrooms",json=payload).status_code==403
    assert other.get(path).status_code==200


def test_invitation_opening_migration_keeps_legacy_unspent_and_spent_contract(pilot,database):
    login(pilot)
    spent=issue(pilot)
    legacy=pilot.post("/api/classrooms",json={"invitation":spent})
    assert legacy.status_code==201
    unused=issue(pilot)
    # Recreate the preceding schema inside this disposable fixture only.
    with database.transaction() as db:
        db.execute("ALTER TABLE classroom_invitations DROP COLUMN opened_session_id,DROP COLUMN opening_seed")
        db.execute("DELETE FROM study_schema_migrations WHERE filename='028_invitation_opening.sql'")
    database.migrate();database.migrate()
    with database.transaction() as db:
        rows=db.execute("SELECT opening_seed,opened_session_id FROM classroom_invitations").fetchall()
        assert len(rows)==2 and len({x["opening_seed"] for x in rows})==2
        assert all(x["opened_session_id"] is None for x in rows)
    assert pilot.get("/api/classrooms/"+legacy.json()["session_id"]).status_code==200
    proof=token_hex(32)
    assert pilot.post("/api/classrooms",json={"invitation":spent,"opening_proof":proof}).status_code==403
    payload={"invitation":unused,"opening_proof":proof}
    first=pilot.post("/api/classrooms",json=payload)
    assert first.status_code==201
    # Recovery remains possible briefly even when an invite expires immediately
    # after a legitimate redemption; opportunistic cleanup must not remove it.
    with database.transaction() as db:
        db.execute("UPDATE classroom_invitations SET expires_at=CURRENT_TIMESTAMP-INTERVAL '1 second' WHERE opened_session_id IS NOT NULL")
    issue(pilot)
    assert pilot.post("/api/classrooms",json=payload).json()==first.json()
    with database.transaction() as db:
        db.execute("UPDATE classrooms SET expires_at=CURRENT_TIMESTAMP-INTERVAL '1 second' WHERE session_id=%s",(first.json()["session_id"],))
    assert pilot.post("/api/classrooms",json=payload).status_code==403

def test_invitation_distinct_concurrent_openings_only_one_wins(pilot,database):
    from concurrent.futures import ThreadPoolExecutor
    login(pilot)
    code=issue(pilot)
    def open_once(proof):
        with TestClient(create_app(database),base_url=ORIGIN,headers=ORIGIN_HEADER) as learner:
            result=learner.post("/api/classrooms",json={"invitation":code,"opening_proof":proof})
            return result.status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(open_once,(token_hex(32),token_hex(32))))==[201,403]
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM classrooms").fetchone()["n"]==1

def test_formal_invite_pins_version_before_next_publication(pilot,database):
    login(pilot)
    created=pilot.post("/api/studio/invitations",json={"course_id":"my-toys","expected_version":1})
    assert created.status_code==201 and created.json()["version"]==1
    previous=created.json()["token"]
    releases="/api/studio/releases/my-toys"
    assert pilot.post(releases+"/republish",json={"expected_version":1,"source_version":1}).json()["version"]==2
    assert pilot.post("/api/studio/invitations",json={"course_id":"my-toys","expected_version":1}).status_code==409
    old=pilot.post("/api/classrooms",json={"invitation":previous,"opening_proof":token_hex(32)})
    assert old.status_code==201
    assert old.json()["course"]["version"]==1
    new=pilot.post("/api/classrooms",json={"invitation":issue(pilot)})
    assert new.json()["course"]["version"]==2
    assert pilot.get("/api/classrooms/"+old.json()["session_id"]).json()["course"]["version"]==1


def test_republish_preserves_explicit_pause(pilot,database):
    login(pilot)
    releases="/api/studio/releases/my-toys"
    assert pilot.post(releases+"/pause",json={"expected_version":1,"paused":True}).json()["paused"]
    assert pilot.post(releases+"/republish",json={"expected_version":1,"source_version":1}).json()["version"]==2
    assert not any(x["course_id"]=="my-toys" for x in pilot.get("/api/courses").json())
    assert pilot.post("/api/studio/invitations",json={"course_id":"my-toys"}).status_code==404
    assert pilot.post(releases+"/pause",json={"expected_version":2,"paused":False}).json()["paused"] is False
    newly_issued=issue(pilot)
    # An idempotent Resume retry cannot revoke a newly issued invitation.
    assert pilot.post(releases+"/pause",json={"expected_version":2,"paused":False}).status_code==200
    assert pilot.post("/api/classrooms",json={"invitation":newly_issued}).json()["course"]["version"]==2

def test_legacy_unpinned_invite_never_silently_opens_current_version(pilot,database):
    from store import _token_hash
    login(pilot)
    old=issue(pilot)
    with database.transaction() as db:
        db.execute("UPDATE classroom_invitations SET release_version=NULL WHERE token_hash=%s",(_token_hash(old),))
    assert pilot.post("/api/classrooms",json={"invitation":old,"opening_proof":token_hex(32)}).status_code==403
    assert pilot.post("/api/classrooms",json={"invitation":old}).status_code==403
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM classrooms").fetchone()["n"]==0

def test_committed_legacy_unpinned_opening_keeps_fixed_room(pilot,database):
    from store import _token_hash
    login(pilot)
    payload={"invitation":issue(pilot),"opening_proof":token_hex(32)}
    first=pilot.post("/api/classrooms",json=payload)
    assert first.status_code==201
    # Earlier releases used NULL at issuance, even for linked committed rooms.
    with database.transaction() as db:
        db.execute("UPDATE classroom_invitations SET release_version=NULL WHERE token_hash=%s",(_token_hash(payload["invitation"]),))
    assert pilot.post("/api/studio/releases/my-toys/republish",json={"expected_version":1,"source_version":1}).json()["version"]==2
    assert pilot.post("/api/studio/releases/my-toys/pause",json={"expected_version":2,"paused":True}).status_code==200
    again=pilot.post("/api/classrooms",json=payload)
    assert again.status_code==201 and again.json()==first.json()
    assert again.headers["set-cookie"]==first.headers["set-cookie"]
