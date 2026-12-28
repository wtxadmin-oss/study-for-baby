import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from psycopg import sql

from domain import Attempt, decide
from main import create_app
from store import PostgreSQL

EDITOR_KEY = "a-test-only-key-not-a-real-secret"
HEADERS = {"X-Editor-Key": EDITOR_KEY}


@pytest.fixture
def database(monkeypatch):
    dsn = os.getenv("STUDY_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set STUDY_TEST_DATABASE_URL for PostgreSQL integration tests")
    monkeypatch.setenv("STUDY_EDITOR_KEY", EDITOR_KEY)
    schema = "s04_test_" + uuid4().hex
    with psycopg.connect(dsn) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    store = PostgreSQL(dsn, schema)
    try:
        store.migrate()
        yield store
    finally:
        with psycopg.connect(dsn) as db:
            # Only this test's freshly generated, private schema is removed.
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.fixture
def client(database):
    return TestClient(create_app(database))


def start(client):
    response = client.post("/api/classrooms")
    assert response.status_code == 201
    return response.json()


def event(client, sid, kind, **extra):
    return client.post(f"/api/classrooms/{sid}/events", json={
        "event_id": str(uuid4()), "step_id": "S04", "kind": kind, **extra,
    })


@pytest.mark.parametrize(("kind", "args", "outcome"), [
    ("vision", {"choice": "ball", "confidence": .83}, ("done", "physical_correct")),
    ("vision", {"choice": "ball", "confidence": .4}, ("picture", "vision_uncertain")),
    ("vision", {"choice": "other", "confidence": .8}, ("picture", "other_object")),
    ("camera_unavailable", {}, ("picture", "camera_unavailable")),
    ("timeout", {}, ("picture", "timeout")),
])
def test_rule_outcomes(kind, args, outcome):
    assert decide("vision", Attempt(event_id=uuid4(), step_id="S04", kind=kind, **args)) == outcome


def test_picture_not_physical_and_invalid_transition():
    assert decide("picture", Attempt(event_id=uuid4(), step_id="S04", kind="picture", choice="ball")) == ("done", "picture_correct")
    with pytest.raises(HTTPException) as exc:
        decide("done", Attempt(event_id=uuid4(), step_id="S04", kind="timeout"))
    assert exc.value.status_code == 409


def test_missing_database_fails_closed(monkeypatch):
    monkeypatch.delenv("STUDY_DATABASE_URL", raising=False)
    monkeypatch.delenv("PGDATABASE", raising=False)
    assert TestClient(create_app()).post("/api/classrooms").status_code == 503


def test_version_pin_and_restart(database, client):
    original = start(client)
    sid = original["session_id"]
    assert original["course"]["version"] == 1
    assert client.get("/api/studio/course").status_code == 401
    body = {"expected_version": 1, "prompt": "Can you show me the ball?"}
    assert client.post("/api/studio/course/publish", json=body, headers={"X-Editor-Key": "bad"}).status_code == 401
    published = client.post("/api/studio/course/publish", json=body, headers=HEADERS)
    assert published.status_code == 200
    assert published.json()["version"] == 2
    assert client.post("/api/studio/course/publish", json=body, headers=HEADERS).status_code == 409
    assert event(client, sid, "camera_unavailable").json()["phase"] == "picture"
    eid = str(uuid4())
    final = event(client, sid, "picture", choice="ball", event_id=eid).json()
    assert final["result"] == "picture_correct"
    reopened = TestClient(create_app(PostgreSQL(database.dsn, database.schema)))
    reopened.cookies.update(client.cookies)
    database.migrate()  # A repeat setup must not republish V1.
    assert reopened.get(f"/api/classrooms/{sid}").json() == final
    assert final["course"] == original["course"]
    assert start(reopened)["course"] == published.json()
    assert event(reopened, sid, "picture", choice="ball", event_id=eid).json() == final
    assert event(reopened, sid, "picture", choice="other", event_id=eid).status_code == 409
    active = reopened.get("/api/studio/course", headers=HEADERS).json()
    assert active == published.json()


def test_fallback_never_claims_physical_pass(client):
    for kind, args, result in [
        ("vision", {"choice": "ball", "confidence": .4}, "vision_uncertain"),
        ("vision", {"choice": "other", "confidence": .8}, "other_object"),
        ("camera_unavailable", {}, "camera_unavailable"),
        ("timeout", {}, "timeout"),
    ]:
        sid = start(client)["session_id"]
        first = event(client, sid, kind, **args).json()
        assert first["phase"] == "picture" and first["result"] == result
        final = event(client, sid, "picture", choice="ball").json()
        assert final["phase"] == "done" and final["result"] == "picture_correct"


def test_one_concurrent_transition(client, database):
    sid = start(client)["session_id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: event(client, sid, "vision", choice="ball", confidence=.9).status_code, [1, 2]))
    assert sorted(statuses) == [200, 409]
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS count FROM classroom_events").fetchone()["count"] == 1


def test_one_concurrent_publish(client):
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda prompt: client.post("/api/studio/course/publish",
            json={"prompt": prompt, "expected_version": 1}, headers=HEADERS).status_code,
            ["First new lesson.", "Second new lesson."]))
    assert sorted(statuses) == [200, 409]
    assert start(client)["course"]["version"] == 2


def test_validation_and_isolation(client):
    sid = start(client)["session_id"]
    assert event(client, sid, "picture", choice="ball").status_code == 409
    assert event(client, sid, "vision", choice="ball", confidence=1.5).status_code == 422
    assert event(client, sid, "vision", choice="ball", confidence=.8, image="raw").status_code == 422
    assert client.get(f"/api/classrooms/{uuid4()}").status_code == 404
    assert client.post("/api/studio/course/publish", json={"prompt": "   ", "expected_version": 1}, headers=HEADERS).status_code == 422


def activate_full(client):
    body = {"expected_version": 1, "prompt": "Show me the ball.", "flow": "full"}
    response = client.post("/api/studio/course/publish", headers=HEADERS, json=body)
    assert response.status_code == 200
    assert response.json()["version"] == 2 and response.json()["flow"] == "full"
    return response.json()


def test_full_lesson_evidence_and_restore(client, database):
    original = start(client)
    published = activate_full(client)
    room = start(client)
    sid = room["session_id"]
    assert room["course"] == published and room["phase"] == "demo"
    assert event(client, sid, "vision", choice="ball", confidence=.9).status_code == 409
    assert event(client, sid, "continue").json()["phase"] == "vision"
    assert event(client, sid, "timeout").json()["phase"] == "picture"
    assert event(client, sid, "picture", choice="ball").json()["phase"] == "transfer"
    assert event(client, sid, "picture", choice="ball").status_code == 409
    eid = str(uuid4())
    done = event(client, sid, "transfer", choice="ball", event_id=eid).json()
    assert done["phase"] == "done"
    assert done["evidence"] == [
        {"stage": "demo", "result": "demo_viewed"},
        {"stage": "vision", "result": "timeout"},
        {"stage": "picture", "result": "picture_correct"},
        {"stage": "transfer", "result": "transfer_correct"},
    ]
    reopened = TestClient(create_app(PostgreSQL(database.dsn, database.schema)))
    reopened.cookies.update(client.cookies)
    assert event(reopened, sid, "transfer", choice="ball", event_id=eid).json() == done
    assert reopened.get(f"/api/classrooms/{sid}").json() == done
    assert reopened.get(f"/api/classrooms/{original['session_id']}").json() == original


def test_full_lesson_uses_no_fallback_after_physical_match(client):
    activate_full(client)
    sid = start(client)["session_id"]
    assert event(client, sid, "continue").status_code == 200
    assert event(client, sid, "vision", choice="ball", confidence=.9).json()["phase"] == "transfer"
    assert event(client, sid, "transfer").status_code == 422
    result = event(client, sid, "transfer", choice="other").json()
    assert result["phase"] == "done"
    assert result["evidence"] == [
        {"stage": "demo", "result": "demo_viewed"},
        {"stage": "vision", "result": "physical_correct"},
        {"stage": "transfer", "result": "transfer_other"},
    ]


def test_upgrade_preserves_existing_rows_and_published_target(database):
    """Simulate the previous package, including a non-default active revision."""
    from pathlib import Path
    schema = "s04_old_" + uuid4().hex
    with psycopg.connect(database.dsn) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    old = PostgreSQL(database.dsn, schema)
    sid = uuid4()
    try:
        with old.transaction() as db:
            db.execute((Path(__file__).with_name("migrations") / "001_s04.sql").read_text(encoding="utf-8"))
            db.execute("INSERT INTO course_versions (course_id,version,step_id,prompt,timeout_seconds) VALUES ('my-toys',4,'S04','Old prompt',8)")
            db.execute("INSERT INTO active_courses VALUES ('my-toys',4)")
            db.execute("INSERT INTO classrooms (session_id,course_id,version,phase,result,expires_at) VALUES (%s,'my-toys',4,'done','picture_correct',CURRENT_TIMESTAMP + INTERVAL '1 day')", (sid,))
            db.execute("INSERT INTO classroom_events (session_id,event_id,input,result) VALUES (%s,%s,jsonb_build_object('kind','picture'),'picture_correct')", (sid, uuid4()))
        old.migrate()
        old.migrate()
        assert old.health()["version"] == 4 and old.health()["flow"] == "single"
        snapshot = old.restore(sid)
        assert snapshot["course"]["prompt"] == "Old prompt"
        assert snapshot["evidence"] == [{"stage": "picture", "result": "picture_correct"}]
    finally:
        with psycopg.connect(database.dsn) as db:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def preview_course(client, course_id):
    templates = client.get("/api/studio/templates", headers=HEADERS).json()
    return next(template for template in templates if template["course_id"] == course_id)


def preview(client, template):
    response = client.post("/api/studio/preview", headers=HEADERS, json={
        "course_id": template["course_id"], "expected_version": template["version"], "draft": template["draft"],
    })
    assert response.status_code == 200, response.text
    return response.json()


def publish_receipt(client, snapshot):
    return client.post("/api/studio/publish", headers=HEADERS, json={"preview_token": snapshot["preview_token"]})


def snapshot_event(phase, kind, **extra):
    return {"event_id": str(uuid4()), "activity_id": phase, "kind": kind, **extra}


def classroom_count(database):
    with database.transaction() as db:
        return (
            db.execute("SELECT count(*) AS n FROM classrooms").fetchone()["n"],
            db.execute("SELECT count(*) AS n FROM classroom_events").fetchone()["n"],
            db.execute("SELECT count(*) AS n FROM course_versions").fetchone()["n"],
        )


@pytest.mark.parametrize(("kind", "fields", "phase", "outcome"), [
    ("vision", {"choice": "ball", "confidence": .9}, "transfer", "physical_correct"),
    ("vision", {"choice": "other", "confidence": .9}, "picture", "other_object"),
    ("camera_unavailable", {}, "picture", "camera_unavailable"),
    ("timeout", {}, "picture", "timeout"),
])
def test_rehearsal_matches_published_without_writing(client, database, kind, fields, phase, outcome):
    activate_full(client)
    before = classroom_count(database)
    template = preview_course(client, "my-toys")
    snapshot = preview(client, template)
    token = snapshot["preview_token"]
    assert snapshot["room"]["phase"] == "demo"
    invalid = client.post("/api/studio/rehearse", headers=HEADERS,
                          json={"preview_token": token, "history": [snapshot_event("demo", "picture", choice="ball")]})
    assert invalid.status_code == 409
    rehearsal_events = [snapshot_event("demo", "continue"), snapshot_event("vision", kind, **fields)]
    synthetic = client.post("/api/studio/rehearse", headers=HEADERS,
                            json={"preview_token": token, "history": rehearsal_events})
    assert synthetic.status_code == 200
    assert (synthetic.json()["phase"], synthetic.json()["result"]) == (phase, outcome)
    assert classroom_count(database) == before
    assert publish_receipt(client, snapshot).json()["version"] == 3
    live = start(client)
    for payload in rehearsal_events:
        live = client.post(f"/api/classrooms/{live['session_id']}/events", json=payload).json()
    assert {k: v for k, v in live.items() if k != "session_id"} == {
        k: v for k, v in synthetic.json().items() if k != "session_id"
    }
    assert publish_receipt(client, snapshot).status_code == 409


def test_colors_own_snapshots_and_browser_access(client, database):
    toys_v2 = activate_full(client)
    original_toys = start(client)
    assert original_toys["course"] == toys_v2
    assert client.get("/api/studio/templates").status_code == 401
    assert client.post("/api/classrooms", json={"course_id": "my-colors"}).status_code == 404
    template = preview_course(client, "my-colors")
    assert template["version"] == 0
    initial = preview(client, template)
    assert publish_receipt(client, {"preview_token": initial["preview_token"] + "x"}).status_code == 409
    assert publish_receipt(client, initial).json()["version"] == 1
    old = client.post("/api/classrooms", json={"course_id": "my-colors"}).json()
    path = f"/api/classrooms/{old['session_id']}"
    assert "correct_option_id" not in old["activity"]
    outsider = TestClient(create_app(database))
    assert outsider.get(path).status_code == 404
    assert outsider.post(path + "/events", json=snapshot_event("demo", "continue")).status_code == 404
    assert client.post(path + "/events", json=snapshot_event("demo", "continue")).json()["phase"] == "picture"
    assert client.post(path + "/events", json=snapshot_event("picture", "picture", choice="invented")).status_code == 422

    updated = preview_course(client, "my-colors")
    picture = updated["draft"]["activities"]["picture"]
    picture.update(prompt="Show me blue.", correct_option_id="blue")
    invalid_audio = client.post("/api/studio/preview", headers=HEADERS, json={
        "course_id": updated["course_id"], "expected_version": updated["version"], "draft": updated["draft"],
    })
    assert invalid_audio.status_code == 422
    picture["audio_asset_id"] = None
    assert publish_receipt(client, preview(client, updated)).json()["version"] == 2
    reopened = TestClient(create_app(PostgreSQL(database.dsn, database.schema)))
    reopened.cookies.update(client.cookies)
    restored = reopened.get(path).json()
    assert restored["course"]["version"] == 1 and restored["activity"]["prompt"] == "Show me red."
    assert reopened.post(path + "/events", json=snapshot_event("picture", "picture", choice="red")).json()["result"] == "picture_correct"

    new = outsider.post("/api/classrooms", json={"course_id": "my-colors"}).json()
    new_path = f"/api/classrooms/{new['session_id']}/events"
    assert outsider.post(new_path, json=snapshot_event("demo", "continue")).json()["activity"]["prompt"] == "Show me blue."
    assert outsider.post(new_path, json=snapshot_event("picture", "picture", choice="red")).json()["result"] == "picture_other"
    assert outsider.post(new_path, json=snapshot_event("transfer", "transfer", choice="red")).json()["result"] == "transfer_correct"
    assert reopened.get(f"/api/classrooms/{original_toys['session_id']}").json() == original_toys
    assert start(outsider)["course"] == toys_v2


def cloned_listening_course(client, slug):
    template = preview_course(client, "my-colors")
    template.update(course_id=slug, version=0)
    draft = template["draft"]
    draft["title"] = "Listening: colors"
    draft["activities"]["listening"] = {
        **draft["activities"]["picture"],
        "prompt": "Show me red.",
        "audio_asset_id": "show-me-red-v1",
    }
    return template


def test_new_course_reserved_at_publication_and_listening_pinned(client, database):
    baseline = [dict(course) for course in client.get("/api/courses").json()]
    template = cloned_listening_course(client, "colors-listening")
    before = classroom_count(database)
    first = preview(client, template)
    competing = preview(client, template)
    assert first["room"]["phase"] == "listening"
    assert not first["room"]["activity"]["options"]
    assert first["room"]["activity"]["prompt"] is None and not first["room"]["course"]["prompt"]
    assert first["room"]["activity"]["audio_asset_id"] == "show-me-red-v1"
    assert client.get("/api/courses").json() == baseline
    assert client.post("/api/classrooms", json={"course_id": "colors-listening"}).status_code == 404
    token = first["preview_token"]
    faux = [snapshot_event("listening", "audio_played"), snapshot_event("listening_choice", "listening", choice="red")]
    sim = client.post("/api/studio/rehearse", headers=HEADERS, json={"preview_token": token, "history": faux}).json()
    assert sim["result"] == "listening_correct"
    assert classroom_count(database) == before

    assert publish_receipt(client, first).json()["version"] == 1
    assert publish_receipt(client, competing).status_code == 409
    indexed = preview_course(client, "colors-listening")
    assert indexed["version"] == 1
    assert preview_course(client, "my-colors")["version"] == 0
    assert {c["course_id"]: c["version"] for c in client.get("/api/courses").json()} == {
        **{c["course_id"]: c["version"] for c in baseline}, "colors-listening": 1,
    }
    old = client.post("/api/classrooms", json={"course_id": "colors-listening"}).json()
    path = f"/api/classrooms/{old['session_id']}"
    assert client.post(path+"/events", json=snapshot_event("listening", "listening", choice="red")).status_code == 409
    assert client.post(path+"/events", json=faux[0]).json()["phase"] == "listening_choice"
    choice = client.get(path).json()["activity"]
    assert choice["prompt"] is None and "correct_option_id" not in choice
    assert [opt["label"] for opt in choice["options"]] == ["第 1 张图", "第 2 张图"]

    indexed["draft"]["activities"]["listening"].update(
        prompt="Which one is red?", audio_asset_id="which-one-is-red-v1")
    assert publish_receipt(client, preview(client, indexed)).json()["version"] == 2
    reopened = TestClient(create_app(PostgreSQL(database.dsn, database.schema)))
    reopened.cookies.update(client.cookies)
    old_resumed = reopened.get(path).json()
    assert old_resumed["course"]["version"] == 1
    assert old_resumed["activity"]["audio_asset_id"] == "show-me-red-v1"
    observed = reopened.post(path+"/events", json=faux[1]).json()
    assert observed["result"] == "listening_correct" and observed["phase"] == "demo"
    assert observed["evidence"] == [
        {"stage":"listening","result":"audio_completed"}, {"stage":"listening_choice","result":"listening_correct"}
    ]
    recent = reopened.post("/api/classrooms", json={"course_id":"colors-listening"}).json()
    assert recent["course"]["version"] == 2
    assert recent["activity"]["audio_asset_id"] == "which-one-is-red-v1"
    skipped = reopened.post(f"/api/classrooms/{recent['session_id']}/events",
                            json=snapshot_event("listening","audio_fallback")).json()
    assert skipped["phase"] == "demo" and skipped["evidence"] == [{"stage":"listening","result":"audio_unavailable"}]


def test_listening_options_require_valid_matching_clip(client):
    draft = cloned_listening_course(client, "listen-colors")
    draft["draft"]["activities"]["listening"]["audio_asset_id"] = None
    request = {"course_id":draft["course_id"], "expected_version":0, "draft":draft["draft"]}
    assert client.post("/api/studio/preview",headers=HEADERS,json=request).status_code == 422
    listening = draft["draft"]["activities"]["listening"]
    listening["audio_asset_id"] = "show-me-red-v1"
    listening["options"][1]["asset_id"] = listening["options"][0]["asset_id"]
    assert client.post("/api/studio/preview",headers=HEADERS,json=request).status_code == 422


def test_published_camera_target_is_pinned_and_wrong_category_never_scores(client, database):
    template = preview_course(client, "my-colors")
    template.update(course_id="show-a-book", version=0)
    template["draft"]["workflow"] = [
        {"id":"w-camera","kind":"vision","prompt":"Show me a book.","target":"book"},
        {"id":"w-picture","kind":"picture",**template["draft"]["activities"]["picture"]},
    ]
    assert publish_receipt(client,preview(client,template)).status_code==200
    room=client.post("/api/classrooms",json={"course_id":"show-a-book"}).json()
    path=f"/api/classrooms/{room['session_id']}/events"
    assert room["activity"]["target"]=="book"
    before=classroom_count(database)
    for wrong in ("ball","bottle","pencil"):
        assert client.post(path,json=snapshot_event("w-camera","vision",choice=wrong,confidence=.99,source="local")).status_code==422
    assert client.post(path,json=snapshot_event("w-camera","vision",choice="book",confidence=.99,source="cloud")).status_code==422
    assert classroom_count(database)==before

    # Publish revision 2 and confirm the existing session remains book-scoped.
    template["version"]=1
    template["draft"]["workflow"][0].update(target="cup",prompt="Show me a cup.")
    assert publish_receipt(client,preview(client,template)).json()["version"]==2
    assert client.get(path.removesuffix("/events")).json()["activity"]["target"]=="book"
    event=snapshot_event("w-camera","vision",choice="book",confidence=.9,source="local")
    response=client.post(path,json=event)
    assert response.status_code==200 and response.json()["result"]=="physical_correct"
    assert client.post(path,json=event).json()==response.json()
    assert client.post("/api/classrooms",json={"course_id":"show-a-book"}).json()["activity"]["target"]=="cup"
