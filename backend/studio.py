"""Short-lived, immutable preview receipts and a read-only rehearsal."""
import base64
import binascii
import hmac
import json
import time
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from curriculum import Draft, activity_view, public_course, start_phase, workflow_feedback
from domain import Attempt, transition

def public_course_id(value: str) -> str:
    if value.startswith("family-"):
        raise ValueError("Family course IDs are reserved for guardian-owned courses.")
    return value


CourseID = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=40), AfterValidator(public_course_id)]
PreviewToken = Annotated[str, StringConstraints(min_length=1, max_length=64000)]


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: CourseID
    expected_version: int = Field(ge=0)
    draft: Draft
    preparation_id: UUID | None = None


class PublishSnapshot(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_token: PreviewToken


class Rehearse(PublishSnapshot):
    history: list[Attempt] = Field(default_factory=list, max_length=40)


def make_receipt(key, preview):
    body = json.dumps({"expires": int(time.time()) + 1800, "preview": preview.model_dump(mode="json")},
                      separators=(",", ":"), ensure_ascii=False).encode()
    packed = base64.urlsafe_b64encode(body)
    signature = hmac.digest(key.encode(), b"study-preview-v1:" + packed, "sha256").hex()
    return f"{packed.decode()}.{signature}"


def read_receipt(key, receipt):
    try:
        packed, signature = receipt.split(".")
        expected = hmac.digest(key.encode(), b"study-preview-v1:" + packed.encode("ascii"), "sha256").hex()
        if not hmac.compare_digest(expected, signature):
            raise ValueError("Invalid signature")
        data = json.loads(base64.b64decode(packed, altchars=b"-_", validate=True))
        if data["expires"] <= time.time():
            raise ValueError("Expired")
        return PreviewRequest.model_validate(data["preview"])
    except (ValueError, KeyError, TypeError, binascii.Error) as exc:
        raise HTTPException(409, "Preview is invalid or expired. Preview the draft again.") from exc


def simulate(preview, history):
    draft = preview.draft
    phase = start_phase(draft)
    evidence = []
    ids = set()
    result = None
    for event in history:
        if event.event_id in ids:
            raise HTTPException(409, "A rehearsal event was repeated.")
        ids.add(event.event_id)
        stage = phase
        phase, result = transition(draft, phase, event)
        evidence.append({"stage": stage, "result": result})
    row = {"course_id": preview.course_id, "version": preview.expected_version + 1, "step_id": "S04",
           "prompt": draft.activities.get("vision", draft.activities["picture"]).prompt,
           "timeout_seconds": draft.timeout_seconds, "flow": draft.flow, "definition": True}
    return {"session_id": "rehearsal", "course": public_course(row, draft, phase), "phase": phase,
            "result": result, "feedback": workflow_feedback(draft, evidence[-1]["stage"] if evidence else None, result), "evidence": evidence, "activity": activity_view(draft, phase)}
