"""Editor-only structural branch audit using the production transition engine."""
from copy import deepcopy
import pytest
from pydantic import ValidationError

from curriculum import Draft
from studio_routes_audit import audit_routes
from test_main import client, database, HEADERS, preview_course, preview, classroom_count, snapshot_event


def test_route_audit_covers_real_state_machine_without_writing(client, database):
    template = preview_course(client, "my-colors")
    picture = deepcopy(template["draft"]["activities"]["picture"])
    listening = {**picture, "id": "w-listen", "kind": "listening",
                 "prompt": "Show me red.", "audio_asset_id": "show-me-red-v1",
                 "on_correct": "done", "on_other": "w-last", "on_skip": "done"}
    template["draft"]["workflow"] = [
        listening, {**picture, "id": "w-hidden", "kind": "picture"},
        {**picture, "id": "w-last", "kind": "picture"}]
    before = classroom_count(database)
    body = {"course_id": template["course_id"], "expected_version": template["version"], "draft": template["draft"]}
    assert client.post("/api/studio/preview", json=body).status_code in (401, 403)
    shot = preview(client, template)
    audit = shot["route_audit"]
    assert audit["start"] == "w-listen"
    assert audit["unreachable"] == ["w-hidden"] and not audit["issues"]
    assert audit["unscored_path"] == [{"stage": "w-listen", "result": "audio_unavailable", "target": "done"}]
    assert len(audit["edges"]) == 7
    assert all(set(edge) == {"stage", "result", "target"} for edge in audit["edges"])
    def check(history, stage, outcome, target):
        response = client.post("/api/studio/rehearse", headers=HEADERS,
            json={"preview_token": shot["preview_token"], "history": history})
        assert response.status_code == 200, response.text
        room = response.json()
        assert (room["result"], room["phase"]) == (outcome, target)
        assert {"stage": stage, "result": outcome, "target": target} in audit["edges"]
    audio = snapshot_event("w-listen", "audio_played")
    check([audio], "w-listen", "audio_completed", "w-listen-choice")
    check([snapshot_event("w-listen", "audio_fallback")], "w-listen", "audio_unavailable", "done")
    check([audio, snapshot_event("w-listen-choice", "audio_fallback")], "w-listen-choice", "audio_unavailable", "done")
    correct = listening["correct_option_id"]
    good = next(f"option-{i}" for i, opt in enumerate(listening["options"], 1) if opt["id"] == correct)
    bad = next(f"option-{i}" for i, opt in enumerate(listening["options"], 1) if opt["id"] != correct)
    check([audio, snapshot_event("w-listen-choice", "listening", choice=good)],
          "w-listen-choice", "listening_correct", "done")
    other = snapshot_event("w-listen-choice", "listening", choice=bad)
    check([audio, other], "w-listen-choice", "listening_other", "w-last")
    for choice, outcome in [(correct, "picture_correct"),
                            (next(opt["id"] for opt in picture["options"] if opt["id"] != correct), "picture_other")]:
        check([audio, other, snapshot_event("w-last", "picture", choice=choice)], "w-last", outcome, "done")
    assert classroom_count(database) == before
    assert all(not item["course_id"].startswith("family-") for item in client.get("/api/courses").json())


def test_legacy_and_derived_phase_collision(client):
    legacy = preview(client, preview_course(client, "my-toys"))["route_audit"]
    assert not legacy["issues"] and not legacy["unreachable"]
    assert legacy["unscored_path"]==[{"stage":"vision","result":"physical_correct","target":"done"}]
    assert {edge["result"] for edge in legacy["edges"] if edge["stage"] == "vision"} == {
        "physical_correct","other_object","vision_uncertain","camera_unavailable","timeout"}
    from test_course_order import branch_draft
    camera_path=audit_routes(Draft.model_validate(branch_draft()))["unscored_path"]
    assert camera_path==[{"stage":"w-camera","result":"physical_correct","target":"done"}]
    template = preview_course(client, "my-colors")["draft"]
    picture = template["activities"]["picture"]
    template["workflow"] = [
        {**picture,"id":"w-listen","kind":"listening","prompt":"Show me red.","audio_asset_id":"show-me-red-v1"},
        {**picture,"id":"w-listen-choice","kind":"picture"}]
    with pytest.raises(ValidationError):
        Draft.model_validate(template)
    template["workflow"][1]["id"] = "w-after"
    template["workflow"][0]["id"] = "w-" + "x" * 38
    with pytest.raises(ValidationError):
        Draft.model_validate(template)
    # Existing validation rejects these before preview. Audit also fails
    # closed if a caller constructs an ambiguous draft internally.
    template["workflow"][0]["id"] = "w-listen"
    validated = Draft.model_validate(template)
    invalid = validated.model_copy(update={"workflow": [
        validated.workflow[0], validated.workflow[1].model_copy(update={"id": "w-listen-choice"})]})
    audit = audit_routes(invalid)
    assert not audit["edges"] and audit["issues"] == [
        {"phase":"w-listen-choice","reason":"ambiguous_or_invalid_phase"}]
