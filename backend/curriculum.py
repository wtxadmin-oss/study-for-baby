"""Course snapshot validation and public projection. Legacy versions are projected, never rewritten."""
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from typing_extensions import Annotated

Flow = Literal["single", "full", "picture"]
ActivityID = Literal["demo", "vision", "picture", "transfer", "done"]
Asset = Literal["soccer-ball", "playground-ball", "toy-truck", "car",
                "red-circle", "blue-circle", "red-square", "blue-square", "red-swatch"]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
OptionID = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
AudioAsset = Literal["this-is-a-ball-v1", "show-me-the-ball-v1", "which-one-is-a-ball-v1",
                     "this-is-red-v1", "show-me-red-v1", "which-one-is-red-v1"]
AUDIO_TEXT = {
    "this-is-a-ball-v1": "This is a ball.",
    "show-me-the-ball-v1": "Show me the ball.",
    "which-one-is-a-ball-v1": "Which one is a ball?",
    "this-is-red-v1": "This is red.",
    "show-me-red-v1": "Show me red.",
    "which-one-is-red-v1": "Which one is red?",
}
STEPS = {
    "single": ("vision", "picture"),
    "full": ("demo", "vision", "picture", "transfer"),
    "picture": ("demo", "picture", "transfer"),
}
TITLE = {"my-toys": "My Toys", "my-colors": "My Colors"}


class Option(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: OptionID
    label: Label
    asset_id: Asset


class Activity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: Label
    asset_id: Asset | None = None
    audio_asset_id: AudioAsset | None = None
    options: list[Option] = Field(default_factory=list, max_length=4)
    correct_option_id: OptionID | None = None

    @model_validator(mode="after")
    def matching_audio(self):
        if self.audio_asset_id and AUDIO_TEXT[self.audio_asset_id] != self.prompt:
            raise ValueError("Audio must match the exact approved prompt.")
        return self


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Label
    flow: Flow
    timeout_seconds: int = Field(ge=1, le=60)
    activities: dict[ActivityID, Activity]

    @model_validator(mode="after")
    def validate_templates(self):
        if set(self.activities) != set(STEPS[self.flow]):
            raise ValueError("Activities must match the selected template.")
        for phase, activity in self.activities.items():
            ids = {option.id for option in activity.options}
            if phase in {"picture", "transfer"}:
                if len(ids) < 2 or len(ids) != len(activity.options) or activity.correct_option_id not in ids:
                    raise ValueError("A choice activity requires distinct options and a valid answer.")
            elif activity.options or activity.correct_option_id:
                raise ValueError("Only picture activities accept answer options.")
            if phase == "demo" and not activity.asset_id:
                raise ValueError("Demo requires a visual asset.")
        return self


def option(id, label, asset):
    return {"id": id, "label": label, "asset_id": asset}


def legacy_draft(row):
    prompt = row["prompt"]
    audio = "show-me-the-ball-v1" if prompt == AUDIO_TEXT["show-me-the-ball-v1"] else None
    activities = {
        "vision": {"prompt": prompt, "audio_asset_id": audio},
        "picture": {"prompt": prompt, "audio_asset_id": audio, "correct_option_id": "ball", "options": [
            option("ball", "球", "soccer-ball"), option("other", "汽车", "car")]},
    }
    if row["flow"] == "full":
        activities.update({
            "demo": {"prompt": "This is a ball.", "asset_id": "soccer-ball", "audio_asset_id": "this-is-a-ball-v1"},
            "transfer": {"prompt": "Which one is a ball?", "audio_asset_id": "which-one-is-a-ball-v1",
                         "correct_option_id": "ball", "options": [
                option("other", "蓝色玩具卡车", "toy-truck"),
                option("ball", "红色游戏球", "playground-ball")]},
        })
    return Draft(title=TITLE["my-toys"], flow=row["flow"], timeout_seconds=row["timeout_seconds"],
                 activities=activities)


def colors_draft():
    return Draft(title=TITLE["my-colors"], flow="picture", timeout_seconds=8, activities={
        "demo": {"prompt": "This is red.", "asset_id": "red-swatch", "audio_asset_id": "this-is-red-v1"},
        "picture": {"prompt": "Show me red.", "audio_asset_id": "show-me-red-v1",
                    "correct_option_id": "red", "options": [
            option("red", "红色圆形", "red-circle"), option("blue", "蓝色圆形", "blue-circle")]},
        "transfer": {"prompt": "Which one is red?", "audio_asset_id": "which-one-is-red-v1",
                     "correct_option_id": "red", "options": [
            option("blue", "蓝色方形", "blue-square"), option("red", "红色方形", "red-square")]},
    })


def definition(row):
    return Draft.model_validate(row["definition"]) if row.get("definition") else legacy_draft(row)


def public_course(row, draft):
    return {key: row[key] for key in ("course_id", "version", "step_id", "prompt", "timeout_seconds", "flow")} | {
        "title": draft.title, "customized": bool(row.get("definition")),
    }


def activity_view(draft, phase):
    if phase == "done":
        return {"id": "done", "prompt": None, "options": []}
    a = draft.activities[phase]
    return {"id": phase, **a.model_dump(mode="json", exclude={"correct_option_id"})}


def validate_course_template(course_id, draft):
    if course_id not in TITLE:
        raise HTTPException(404, "Unknown course.")
    if (course_id == "my-colors") != (draft.flow == "picture"):
        raise HTTPException(422, "The requested template does not belong to this course.")
