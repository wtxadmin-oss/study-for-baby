from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi.testclient import TestClient
from main import app

client = TestClient(app)


def start():
    response = client.post("/api/classrooms")
    assert response.status_code == 201
    return response.json()["session_id"]


def event(sid, kind, **extra):
    return client.post(f"/api/classrooms/{sid}/events", json={
        "event_id": str(uuid4()), "step_id": "S04", "kind": kind, **extra,
    })


def test_camera_pass_and_restore():
    sid = start()
    assert event(sid, "vision", choice="ball", confidence=.83).json()["result"] == "physical_correct"
    saved = client.get(f"/api/classrooms/{sid}").json()
    assert saved["phase"] == "done"
    assert saved["course"]["version"] == 1


def test_fallback_is_not_a_physical_pass():
    for kind, args, result in [
        ("vision", {"choice": "ball", "confidence": .4}, "vision_uncertain"),
        ("vision", {"choice": "other", "confidence": .8}, "other_object"),
        ("camera_unavailable", {}, "camera_unavailable"),
        ("timeout", {}, "timeout"),
    ]:
        sid = start()
        first = event(sid, kind, **args).json()
        assert first["phase"] == "picture" and first["result"] == result
        final = event(sid, "picture", choice="ball").json()
        assert final["phase"] == "done" and final["result"] == "picture_correct"


def test_event_retry_and_conflict():
    sid = start()
    eid = str(uuid4())
    first = event(sid, "timeout", event_id=eid)
    assert first.status_code == 200
    assert event(sid, "picture", choice="ball").status_code == 200
    replay = event(sid, "timeout", event_id=eid)
    assert replay.json()["result"] == "picture_correct"
    assert event(sid, "camera_unavailable", event_id=eid).status_code == 409


def test_only_one_concurrent_transition():
    sid = start()
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: event(sid, "vision", choice="ball", confidence=.9).status_code, [1, 2]))
    assert sorted(statuses) == [200, 409]


def test_validation_and_isolation():
    sid = start()
    assert event(sid, "picture", choice="ball").status_code == 409
    assert event(sid, "vision", choice="ball", confidence=1.5).status_code == 422
    assert event(sid, "vision", choice="ball", confidence=.8, image="raw").status_code == 422
    assert client.get(f"/api/classrooms/{uuid4()}").status_code == 404
