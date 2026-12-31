from uuid import uuid4

import pytest
from pydantic import ValidationError

from curriculum import Draft, colors_draft, start_phase
from domain import Attempt, transition


def event(activity, kind, choice=None):
    return Attempt(event_id=uuid4(), activity_id=activity, kind=kind, choice=choice)


def test_custom_order_changes_actual_transition():
    body = colors_draft().model_dump()
    body["order"] = ["picture", "demo"]
    del body["activities"]["transfer"]
    draft = Draft.model_validate(body)
    assert start_phase(draft) == "picture"
    assert transition(draft, "picture", event("picture", "picture", "red")) == ("demo", "picture_correct")
    assert transition(draft, "demo", event("demo", "continue")) == ("done", "demo_viewed")


@pytest.mark.parametrize("order", [["demo"], ["picture", "picture"], ["picture", "demo"]])
def test_order_must_include_picture_and_cover_exact_activity_set(order):
    body = colors_draft().model_dump()
    body["order"] = order
    with pytest.raises(ValidationError):
        Draft.model_validate(body)

def test_workflow_repeats_types_with_unique_steps_and_unverified_speech():
    body = colors_draft().model_dump()
    body["workflow"] = [
        {"id":"w-first","kind":"demo","prompt":"First", "asset_id":"red-circle"},
        {"id":"w-second","kind":"demo","prompt":"Second", "asset_id":"blue-square"},
        {"id":"w-speak","kind":"speaking","prompt":"Say red"},
        {"id":"w-quiz","kind":"picture", **body["activities"]["picture"]},
    ]
    draft=Draft.model_validate(body)
    assert start_phase(draft)=="w-first"
    assert transition(draft,"w-first",event("w-first","continue")) == ("w-second","demo_viewed")
    assert transition(draft,"w-second",event("w-second","continue")) == ("w-speak","demo_viewed")
    assert transition(draft,"w-speak",event("w-speak","practice_done")) == ("w-quiz","speaking_practiced_unverified")
    assert transition(draft,"w-speak",event("w-speak","practice_skip")) == ("w-quiz","speaking_skipped")
    assert transition(draft,"w-quiz",event("w-quiz","picture","red")) == ("done","picture_correct")
    from fastapi import HTTPException
    from curriculum import activity_view
    assert "correct_option_id" not in activity_view(draft,"w-quiz")
    with pytest.raises(HTTPException):
        transition(draft,"w-second",event("w-first","continue"))
    body["workflow"][1]["id"]="w-first"
    with pytest.raises(ValidationError):
        Draft.model_validate(body)



def branch_draft():
    body=colors_draft().model_dump()
    body["workflow"] = [
      {"id":"w-camera","kind":"vision","prompt":"Show me a ball.","target":"ball",
       "on_correct":"done","on_skip":"w-quiz","feedback_correct":"You found it!",
       "feedback_skip":"Let us try a picture."},
      {"id":"w-demo","kind":"demo","prompt":"Look here.","asset_id":"soccer-ball"},
      {"id":"w-quiz","kind":"picture",**body["activities"]["picture"]},
    ]
    return body


def test_vision_forward_branch_and_post_result_feedback():
    from curriculum import activity_view, workflow_feedback
    draft=Draft.model_validate(branch_draft())
    setup=activity_view(draft,"w-camera")
    assert setup["target"]=="ball" and "on_correct" not in setup and "feedback_correct" not in setup
    ball=Attempt(event_id=uuid4(),activity_id="w-camera",kind="vision",choice="ball",confidence=.8)
    assert transition(draft,"w-camera",ball)==("done","physical_correct")
    assert transition(draft,"w-camera",event("w-camera","camera_unavailable"))==("w-quiz","camera_unavailable")
    assert transition(draft,"w-camera",ball.model_copy(update={"confidence":.4}))==("w-quiz","vision_uncertain")
    assert workflow_feedback(draft,"w-camera","physical_correct")=="You found it!"
    assert workflow_feedback(draft,"w-camera","camera_unavailable")=="Let us try a picture."


@pytest.mark.parametrize("target",["w-camera","w-unknown"])
def test_backward_and_unknown_branches_rejected(target):
    body=branch_draft()
    body["workflow"][-1]["on_correct"]=target
    with pytest.raises(ValidationError):
        Draft.model_validate(body)



def test_private_audio_binding_and_competency_not_in_learner_view():
    from curriculum import activity_view, referenced_audio_prompts, referenced_private_assets
    body=branch_draft()
    asset="asset-"+"a"*64
    competency=uuid4()
    body["workflow"][1]["audio_asset_id"]=asset
    body["workflow"][1]["competency_id"]=str(competency)
    draft=Draft.model_validate(body)
    assert referenced_audio_prompts(draft)=={(asset,"Look here.")}
    assert referenced_private_assets(draft)=={asset}
    assert draft.workflow[1].competency_id==competency
    view=activity_view(draft,"w-demo")
    assert view["audio_asset_id"]==asset and "competency_id" not in view


def test_custom_audio_is_rejected_for_scored_listening():
    body=colors_draft().model_dump()
    body["activities"]["listening"]={**body["activities"]["picture"],"audio_asset_id":"asset-"+"b"*64}
    with pytest.raises(ValidationError,match="Scored listening"):
        Draft.model_validate(body)



def test_repeatable_listening_uses_neutral_choices_and_distinct_playback_state():
    from curriculum import activity_view, public_course, workflow_feedback
    body=colors_draft().model_dump()
    picture=body["activities"]["picture"]
    body["workflow"]=[
      {"id":"w-listen-one","kind":"listening",**picture,"feedback_completed":"Do not show before answer"},
      {"id":"w-listen-two","kind":"listening",**picture},
    ]
    draft=Draft.model_validate(body)
    assert start_phase(draft)=="w-listen-one"
    state={"course_id":"red","version":1,"step_id":"S04","prompt":"Show me red.",
           "timeout_seconds":8,"flow":"picture","definition":True}
    assert public_course(state,draft,"w-listen-one")["prompt"]==""
    assert public_course(state,draft,"w-listen-one-choice")["prompt"]==""
    assert activity_view(draft,"w-listen-one")["options"]==[]
    assert activity_view(draft,"w-listen-one")["prompt"] is None
    assert workflow_feedback(draft,"w-listen-one","audio_completed") is None
    assert transition(draft,"w-listen-one",event("w-listen-one","audio_played"))==("w-listen-one-choice","audio_completed")
    options=activity_view(draft,"w-listen-one-choice")["options"]
    assert [option["id"] for option in options]==["option-1","option-2"]
    assert transition(draft,"w-listen-one-choice",event("w-listen-one-choice","listening","option-1"))==("w-listen-two","listening_correct")
    assert transition(draft,"w-listen-two",event("w-listen-two","audio_fallback"))==("done","audio_unavailable")
    body["workflow"][1]["id"]="w-listen-one-choice"
    with pytest.raises(ValidationError,match="reserved"):
        Draft.model_validate(body)

@pytest.mark.parametrize("target",["book","cup","bottle","teddy-bear"])
def test_local_vision_is_scoped_to_exact_approved_target(target):
    from curriculum import activity_view
    from fastapi import HTTPException
    body=branch_draft()
    body["workflow"][0].update(target=target,prompt=f"Show me {target}.",on_other="w-demo")
    draft=Draft.model_validate(body)
    assert activity_view(draft,"w-camera")["target"]==target
    attempt=Attempt(event_id=uuid4(),activity_id="w-camera",kind="vision",choice=target,
                    confidence=.9,source="local")
    assert transition(draft,"w-camera",attempt)==("done","physical_correct")
    assert transition(draft,"w-camera",attempt.model_copy(update={"confidence":.64}))==("w-quiz","vision_uncertain")
    assert transition(draft,"w-camera",attempt.model_copy(update={"choice":"other","confidence":.75}))==("w-quiz","vision_uncertain")
    assert transition(draft,"w-camera",attempt.model_copy(update={"choice":"other","confidence":.9}))==("w-demo","other_object")
    assert transition(draft,"w-camera",event("w-camera","timeout"))==("w-quiz","timeout")
    for wrong in ("ball", "apple", "not-approved"):
        with pytest.raises(HTTPException) as exc:
            transition(draft,"w-camera",attempt.model_copy(update={"choice":wrong}))
        assert exc.value.status_code==422
    with pytest.raises(HTTPException) as exc:
        transition(draft,"w-camera",attempt.model_copy(update={"source":"cloud"}))
    assert exc.value.status_code==422


@pytest.mark.parametrize("target",["pencil","apple","banana","orange","bowl"])
def test_unsupported_vision_target_cannot_publish(target):
    body=branch_draft()
    body["workflow"][0]["target"]=target
    with pytest.raises(ValidationError):
        Draft.model_validate(body)
