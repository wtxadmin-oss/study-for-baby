from copy import deepcopy

from uuid import UUID

import pytest
from fastapi import HTTPException

import lesson_authoring as author


def test_plan_curated_assets_and_bad_response(monkeypatch):
    brief=author.Brief(age=5,level="starter",duration=3,goals=["Recognise Ball"],interactions=["picture"])
    monkeypatch.setattr(author.ai_draft,"_configuration",lambda:("unused","fixture","unused"))
    def fixture(config,payload):
        return {"title":"Ball practice","steps":[
            {"kind":stage,"prompt":"Find the ball.","seconds":60,"feedback":"Try a different picture.",
             "asset_ids":assets,"knowledge_ids":[]} for stage,assets in payload["assets"].items() if stage in {"demo","picture","transfer"}],
            "review_suggestions":["Try a different ball tomorrow."]}
    monkeypatch.setattr(author,"request_plan",fixture)
    competency="f2f14d45-3ab5-44eb-a895-0c40a520122e"
    word="44d7e0e5-5bf8-4039-ae13-1c8289e838ba"
    def select_refs(config,payload):
        plan=fixture(config,payload)
        plan["steps"][0]["knowledge_ids"]=[competency]
        plan["steps"][1]["knowledge_ids"]=[competency,word]
        plan["steps"][2]["knowledge_ids"]=[word]
        return plan
    monkeypatch.setattr(author,"request_plan",select_refs)
    draft,plan=author.generate("ball-lesson","Learn ball",brief,
        {"approved":[{"id":competency,"kind":"competency"},{"id":word,"kind":"word"}]})
    assert [step.competency_id for step in draft.workflow]==[None,UUID(competency),None]
    assert draft.activities["picture"].correct_option_id=="ball"
    assert sum(step.seconds for step in plan.steps)==180
    assert [step.kind for step in draft.workflow]==['demo','picture','picture']
    def bad(config,payload):
        candidate=deepcopy(fixture(config,payload))
        candidate["steps"][0]["asset_ids"]=["unapproved"]
        return candidate
    monkeypatch.setattr(author,"request_plan",bad)
    with pytest.raises(HTTPException) as exc:
        author.generate("ball-lesson","Learn ball",brief,{"approved":[]})
    assert exc.value.status_code==502
