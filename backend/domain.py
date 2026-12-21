from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated


class Attempt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    step_id: Literal["S04"]
    kind: Literal["vision", "picture", "camera_unavailable", "timeout", "continue", "transfer"]
    choice: Literal["ball", "other"] | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


class Publish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    flow: Literal["single", "full"] | None = None
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


def decide(phase, event: Attempt, flow="single"):
    if phase == "demo" and flow == "full":
        if event.kind != "continue":
            raise HTTPException(409, "The demonstration is still active.")
        if event.choice is not None or event.confidence is not None:
            raise HTTPException(422, "The demonstration does not accept a scored response.")
        return "vision", "demo_viewed"
    if phase == "transfer" and flow == "full":
        if event.kind != "transfer":
            raise HTTPException(409, "The new picture activity is active.")
        if event.choice is None or event.confidence is not None:
            raise HTTPException(422, "The new picture activity requires a choice.")
        return "done", "transfer_correct" if event.choice == "ball" else "transfer_other"
    if event.kind in {"continue", "transfer"}:
        raise HTTPException(409, "Event does not match the active classroom phase.")
    next_phase, result = _decide_single(phase, event)
    if flow == "full" and next_phase == "done":
        return "transfer", result
    return next_phase, result


def _decide_single(phase, event: Attempt):
    if phase == "done" or (event.kind == "picture") != (phase == "picture"):
        raise HTTPException(409, "Event does not match the active classroom phase.")
    if event.kind == "vision":
        if event.confidence is None or event.choice is None:
            raise HTTPException(422, "Vision requires confidence and category.")
        if event.confidence < .65:
            return "picture", "vision_uncertain"
        if event.choice == "ball":
            return "done", "physical_correct"
        return "picture", "other_object"
    if event.kind == "picture":
        if event.choice is None:
            raise HTTPException(422, "Picture requires a choice.")
        return "done", "picture_correct" if event.choice == "ball" else "picture_other"
    return "picture", event.kind
