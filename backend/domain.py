from typing import Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

from curriculum import ActivityID, Draft, LISTENING_PHASES, OptionID, WorkflowID, legacy_draft, UNIT_OBJECT_PREFIX


class Attempt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    step_id: Literal["S04"] | None = None
    activity_id: ActivityID | WorkflowID | None = None
    kind: Literal["vision", "picture", "camera_unavailable", "timeout", "continue", "transfer",
                  "audio_played", "audio_fallback", "listening", "practice_done", "practice_skip", "media_skip",
                  "workbook_attempt", "workbook_skip", "workbook_audio_played", "comprehension_skip", "pupil_audio_played", "pupil_audio_skip", "pupil_activity_attempt", "pupil_activity_skip", "pupil_activity_audio_played"]
    choice: OptionID | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    source: Literal["local","cloud"] | None = None

    def stored_payload(self):
        return self.model_dump(mode="json", exclude=({"activity_id"} if self.activity_id is None else set()) | ({"source"} if self.source is None else set()))


class Publish(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    flow: Literal["single", "full"] | None = None
    prompt: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


def decide(phase, event: Attempt, flow="single"):
    """Legacy adapter: same V1/V2 transitions, implemented by the common engine."""
    return transition(legacy_draft({"flow": flow, "prompt": "Show me the ball.", "timeout_seconds": 8}),
                      phase, event, allow_legacy=True)


def transition(draft: Draft, phase: ActivityID, event: Attempt, *, allow_legacy=False,
               caption_media_required=False, caption_source_missing=False, workbook_audio_required=False,pupil_audio_required=False,pupil_activity_audio_required=False):
    if event.activity_id != phase and not (allow_legacy and event.activity_id is None and event.step_id == "S04"):
        raise HTTPException(409, "Event does not match the active classroom phase.")
    if draft.workflow is not None:
        for index, step in enumerate(draft.workflow):
            if step.id == phase or (step.kind=="listening" and step.id+"-choice"==phase):
                branch = None
                if step.kind == "listening" and event.kind == "audio_played" and phase == step.id:
                    _no_answer(event)
                    return step.id+"-choice","audio_completed"
                if step.kind == "listening" and event.kind == "audio_fallback":
                    _no_answer(event)
                    result,branch="audio_unavailable",step.on_skip
                elif step.kind == "listening" and event.kind == "listening" and phase.endswith("-choice"):
                    ids={f"option-{i}":opt.id for i,opt in enumerate(step.options,1)}
                    if event.confidence is not None or event.choice not in ids:
                        raise HTTPException(422,"Choose an ordinal option from this listening activity.")
                    correct=ids[event.choice]==step.correct_option_id
                    result,branch=("listening_correct",step.on_correct) if correct else ("listening_other",step.on_other)
                elif step.kind == "demo" and event.kind == "continue":
                    _no_answer(event)
                    result = "demo_viewed"
                elif step.kind == "media" and event.kind in {"continue","media_skip"}:
                    _no_answer(event)
                    result="media_viewed" if event.kind=="continue" else "media_unavailable"
                    if caption_media_required and event.kind=="media_skip":
                        return "done",result
                elif caption_source_missing and step.kind in {"comprehension","exercise"}:
                    # A pre-upgrade room may already be at a question after
                    # skipping its source. Record no scored response, even
                    # when an old client submits a valid choice.
                    if event.kind=="picture":
                        _score_choice(step,event)
                    elif event.kind=="media_skip":
                        _no_answer(event)
                    else:
                        raise HTTPException(409,"This question has no verified source observation.")
                    return "done","caption_unverified"
                elif step.kind=="pupil_activity" and event.kind=="pupil_activity_audio_played" and pupil_activity_audio_required:
                    _no_answer(event)
                    return step.id,"pupil_activity_audio_completed"
                elif step.kind=="pupil_activity" and event.kind in {"pupil_activity_attempt","pupil_activity_skip"}:
                    _no_answer(event)
                    result="pupil_activity_attempted" if event.kind=="pupil_activity_attempt" else "pupil_activity_unavailable"
                elif step.kind=="workbook" and event.kind=="workbook_audio_played" and workbook_audio_required:
                    _no_answer(event)
                    return step.id,"workbook_audio_completed"
                elif step.kind=="workbook" and event.kind in {"workbook_attempt","workbook_skip"}:
                    _no_answer(event)
                    result="workbook_attempted" if event.kind=="workbook_attempt" else "workbook_unavailable"
                elif (step.kind=="comprehension" and event.kind=="comprehension_skip"
                      and (draft.workflow[-1].kind=="workbook" or (
                          any(s.reader_id=="family-pdf" for s in draft.workflow)
                          and sum(s.kind=="comprehension" for s in draft.workflow)>1))):
                    _no_answer(event)
                    result="comprehension_unverified"
                elif step.kind=="reading" and pupil_audio_required and event.kind in {"pupil_audio_played","pupil_audio_skip"}:
                    _no_answer(event)
                    return step.id,"pupil_audio_completed" if event.kind=="pupil_audio_played" else "pupil_audio_unavailable"
                elif step.kind == "reading" and event.kind == "continue":
                    _no_answer(event)
                    result="reading_viewed"
                elif step.kind in {"picture", "letter","comprehension","exercise"} and event.kind == "picture":
                    correct = _score_choice(step,event)
                    result = f"{step.kind}_{'correct' if correct else 'other'}"
                    branch = step.on_correct if correct else step.on_other
                elif step.kind == "speaking" and event.kind in {"practice_done", "practice_skip"}:
                    _no_answer(event)
                    result = "speaking_practiced_unverified" if event.kind == "practice_done" else "speaking_skipped"
                    branch = step.on_skip if event.kind=="practice_skip" else None
                elif step.id.startswith(UNIT_OBJECT_PREFIX) and event.kind in {"vision","camera_unavailable","timeout"}:
                    # Optional local visual observation, never an original
                    # understanding answer or cloud-media submission.
                    if event.kind=="vision":
                        if event.source!="local" or event.confidence is None or event.choice not in {step.target,"other"}:
                            raise HTTPException(422,"Unit object observation requires the supported local target.")
                        result="unit_object_observed" if event.choice==step.target and event.confidence>=.65 else "unit_object_unverified"
                    else:
                        _no_answer(event)
                        result="unit_object_unverified"
                elif step.kind == "vision" and event.kind in {"camera_unavailable","timeout"}:
                    _no_answer(event)
                    result,branch=event.kind,step.on_skip
                elif step.kind == "vision" and event.kind == "vision":
                    if event.confidence is None or event.choice not in {step.target,"other"}:
                        raise HTTPException(422,"Vision requires confidence and a supported category.")
                    # The optional cloud adapter still speaks the ball-only protocol.
                    if step.target != "ball" and event.source == "cloud":
                        raise HTTPException(422,"This target only supports local camera observations.")
                    minimum = .8 if step.target != "ball" and event.choice == "other" else .65
                    if event.confidence < minimum:
                        result,branch="vision_uncertain",step.on_skip
                    elif event.choice == step.target:
                        result,branch="physical_correct",step.on_correct
                    else:
                        result,branch="other_object",step.on_other
                else:
                    raise HTTPException(409, "Event does not match the workflow activity.")
                return branch or (draft.workflow[index+1].id if index+1<len(draft.workflow) else "done"), result
        raise HTTPException(409, "This activity has ended.")

    def after(stage, legacy_next):
        if draft.order is None:
            return legacy_next
        index = draft.order.index(stage) + 1
        return draft.order[index] if index < len(draft.order) else "done"

    if phase in LISTENING_PHASES and "listening" in draft.activities:
        if event.kind == "audio_fallback":
            _no_answer(event)
            return after("listening", "demo"), "audio_unavailable"
        if phase == "listening" and event.kind == "audio_played":
            _no_answer(event)
            return "listening_choice", "audio_completed"
        if phase == "listening_choice" and event.kind == "listening":
            correct = _score_choice(draft.activities["listening"], event)
            return after("listening", "demo"), "listening_correct" if correct else "listening_other"
        raise HTTPException(409, "This listening activity requires playback before a choice.")
    if phase == "done" or phase not in draft.activities:
        raise HTTPException(409, "This activity has ended.")
    if phase == "demo" and event.kind == "continue":
        _no_answer(event)
        return after("demo", "picture" if draft.flow == "picture" else "vision"), "demo_viewed"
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
        return after(phase, next_phase), f"{phase}_{outcome}"
    raise HTTPException(409, "Event does not match the active classroom phase.")


def _no_answer(event):
    if event.choice is not None or event.confidence is not None:
        raise HTTPException(422, "This event does not accept a scored response.")

def _score_choice(activity, event):
    if event.confidence is not None or event.choice not in {option.id for option in activity.options}:
        raise HTTPException(422, "Choose an option from this activity.")
    return event.choice == activity.correct_option_id
