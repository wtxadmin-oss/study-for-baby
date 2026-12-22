from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

from curriculum import ActivityID, Draft, LISTENING_PHASES, OptionID, legacy_draft


class Attempt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    step_id: Literal["S04"] | None = None
    activity_id: ActivityID | None = None
    kind: Literal["vision", "picture", "camera_unavailable", "timeout", "continue", "transfer",
                  "audio_played", "audio_fallback", "listening"]
    choice: OptionID | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)

    def stored_payload(self):
        return self.model_dump(mode="json", exclude={"activity_id"} if self.activity_id is None else set())


class Publish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    flow: Literal["single", "full"] | None = None
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


def decide(phase, event: Attempt, flow="single"):
    """Legacy adapter: same V1/V2 transitions, implemented by the common engine."""
    return transition(legacy_draft({"flow": flow, "prompt": "Show me the ball.", "timeout_seconds": 8}),
                      phase, event, allow_legacy=True)


def transition(draft: Draft, phase: ActivityID, event: Attempt, *, allow_legacy=False):
    if event.activity_id != phase and not (allow_legacy and event.activity_id is None and event.step_id == "S04"):
        raise HTTPException(409, "Event does not match the active classroom phase.")
    if phase in LISTENING_PHASES and "listening" in draft.activities:
        if event.kind == "audio_fallback":
            _no_answer(event)
            return "demo", "audio_unavailable"
        if phase == "listening" and event.kind == "audio_played":
            _no_answer(event)
            return "listening_choice", "audio_completed"
        if phase == "listening_choice" and event.kind == "listening":
            correct = _score_choice(draft.activities["listening"], event)
            return "demo", "listening_correct" if correct else "listening_other"
        raise HTTPException(409, "This listening activity requires playback before a choice.")
    if phase == "done" or phase not in draft.activities:
        raise HTTPException(409, "This activity has ended.")
    if phase == "demo" and event.kind == "continue":
        _no_answer(event)
        return ("picture" if draft.flow == "picture" else "vision"), "demo_viewed"
    if phase == "vision":
        if event.kind in {"camera_unavailable", "timeout"}:
            _no_answer(event)
            return "picture", event.kind
        if event.kind == "vision":
            if event.confidence is None or event.choice not in {"ball", "other"}:
                raise HTTPException(422, "Vision requires confidence and a recognized category.")
            if event.confidence < .65:
                return "picture", "vision_uncertain"
            if event.choice == "ball":
                return ("transfer" if draft.flow == "full" else "done"), "physical_correct"
            return "picture", "other_object"
    if phase in {"picture", "transfer"} and event.kind == phase:
        outcome = "correct" if _score_choice(draft.activities[phase], event) else "other"
        next_phase = "transfer" if phase == "picture" and draft.flow != "single" else "done"
        return next_phase, f"{phase}_{outcome}"
    raise HTTPException(409, "Event does not match the active classroom phase.")


def _no_answer(event):
    if event.choice is not None or event.confidence is not None:
        raise HTTPException(422, "This event does not accept a scored response.")

def _score_choice(activity, event):
    if event.confidence is not None or event.choice not in {option.id for option in activity.options}:
        raise HTTPException(422, "Choose an option from this activity.")
    return event.choice == activity.correct_option_id
