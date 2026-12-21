from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated


class Attempt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    step_id: Literal["S04"]
    kind: Literal["vision", "picture", "camera_unavailable", "timeout"]
    choice: Literal["ball", "other"] | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


class Publish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


def decide(phase, event: Attempt):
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
