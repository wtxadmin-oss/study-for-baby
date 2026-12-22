from uuid import uuid4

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
