"""Course snapshot validation and public projection. Legacy versions are projected, never rewritten."""
import re
from typing import Literal, get_args
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from typing_extensions import Annotated

Flow = Literal["single", "full", "picture"]
ActivityID = Literal["listening", "listening_choice", "demo", "vision", "picture", "transfer", "done"]
LISTENING_PHASES = {"listening", "listening_choice"}
BuiltinAsset = Literal["soccer-ball", "playground-ball", "toy-truck", "car", "school-book", "open-book", "pencil", "yellow-pencil",
                "letter-s","letter-a","letter-t","letter-p","letter-i","letter-n","letter-m","letter-d",
                "red-circle", "blue-circle", "red-square", "blue-square", "red-swatch"]
PrivateAsset = Annotated[str, StringConstraints(pattern=r"^asset-[a-f0-9]{64}$")]
Asset = BuiltinAsset | PrivateAsset
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
OptionID = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
BuiltinAudio = Literal["this-is-a-ball-v1", "show-me-the-ball-v1", "which-one-is-a-ball-v1",
                     "this-is-red-v1", "show-me-red-v1", "which-one-is-red-v1"]
AudioAsset = BuiltinAudio | PrivateAsset
AUDIO_TEXT = {
    "this-is-a-ball-v1": "This is a ball.",
    "show-me-the-ball-v1": "Show me the ball.",
    "which-one-is-a-ball-v1": "Which one is a ball?",
    "this-is-red-v1": "This is red.",
    "show-me-red-v1": "Show me red.",
    "which-one-is-red-v1": "Which one is red?",
}
BALL_ASSETS = {"soccer-ball", "playground-ball"}
RED_ASSETS = {"red-swatch", "red-circle", "red-square", "playground-ball"}
AUDIO_TARGETS = {clip: BALL_ASSETS if "ball" in clip else RED_ASSETS for clip in AUDIO_TEXT}

STEPS = {
    "single": ("vision", "picture"),
    "full": ("demo", "vision", "picture", "transfer"),
    "picture": ("demo", "picture", "transfer"),
}
TITLE = {"my-toys": "My Toys", "my-colors": "My Colors"}
MAX_READER_CHECKS = 8
MAX_PRIVATE_READER_STEPS = 40 + MAX_READER_CHECKS + 12
MAX_PUPIL_ACTIVITY_STEPS = 12
MAX_UNIT_MEDIA_STEPS = 4
MAX_UNIT_OBJECT_STEPS = 2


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
        if self.audio_asset_id in AUDIO_TEXT and AUDIO_TEXT[self.audio_asset_id] != self.prompt:
            raise ValueError("Audio must match the exact approved prompt.")
        return self


WorkflowID = Annotated[str, StringConstraints(pattern=r"^w-[a-z0-9][a-z0-9-]{0,37}$")]
# Slugs map only to labels known to the pinned local COCO detector.
VisionTarget = Literal["ball", "book", "cup", "bottle", "teddy-bear"]
# Extend only reviewed original-page practice, not general Studio vision or
# its legacy alternative-object allowlist.
UnitObjectTarget = VisionTarget | Literal["apple"]
GENERAL_VISION_TARGETS = frozenset(get_args(VisionTarget))
UNIT_OBJECT_PREFIX = "w-unit-object-"


def object_word(target):
    return target.replace("-"," ")


def object_prompt(target):
    return f"Show me the {object_word(target)}."


def contains_object(text,target):
    return bool(re.search(r"(?<!\w)"+re.escape(object_word(target))+r"(?!\w)"," ".join((text or "").split()).casefold()))


def unit_object_id(page):
    return f"{UNIT_OBJECT_PREFIX}{page}"


class WorkflowStep(Activity):
    id: WorkflowID
    kind: Literal["demo", "picture", "letter", "speaking", "vision", "listening", "reading", "comprehension", "exercise", "media", "workbook", "pupil_activity"]
    reader_id: Literal["i-like-to-read", "family-pdf", "family-workbook", "family-pupil-activity"] | None = None
    reader_page: int | None = Field(default=None,ge=1,le=40)
    reader_sha: str | None = Field(default=None,pattern=r"^[a-f0-9]{64}$")
    reader_text: str | None = Field(default=None,min_length=1,max_length=1800)
    workbook_hint: Label | None = None
    printed_page: int | None = Field(default=None,ge=1,le=9999)
    media_kind: Literal["image","audio","video"] | None = None
    media_sha: str | None = Field(default=None,pattern=r"^[a-f0-9]{64}$")
    review_source_step: WorkflowID | None = None
    teacher_note: Label | None = None
    target: UnitObjectTarget | None = None
    competency_id: UUID | None = None
    teacher_action: Literal["wave", "show", "listen", "celebrate"] | None = None
    on_correct: WorkflowID | Literal["done"] | None = None
    on_other: WorkflowID | Literal["done"] | None = None
    on_skip: WorkflowID | Literal["done"] | None = None
    feedback_correct: Label | None = None
    feedback_other: Label | None = None
    feedback_skip: Label | None = None
    feedback_completed: Label | None = None

    @model_validator(mode="after")
    def enforce_kind(self):
        if (self.kind == "vision") != (self.target is not None):
            raise ValueError("Only vision steps require a supported camera target.")
        if self.target is not None and self.target not in GENERAL_VISION_TARGETS and not self.id.startswith(UNIT_OBJECT_PREFIX):
            raise ValueError("Extended camera targets belong only to reviewed original-unit object practice.")
        if self.id.endswith("-choice") or (self.kind == "listening" and len(self.id) > 33):
            raise ValueError("The -choice suffix is reserved; listening IDs have a 33 character maximum.")
        if self.kind=="reading":
            if not (self.reader_id and self.reader_page and self.reader_sha):
                raise ValueError("Reading requires an immutable original page reference.")
            if self.reader_id=="i-like-to-read" and (not 2<=self.reader_page<=9 or self.reader_text is not None):
                raise ValueError("Invalid registered reader page.")
            if self.reader_id in {"family-workbook","family-pupil-activity"}:
                raise ValueError("Workbook is not a reading activity.")
            if self.reader_id=="family-pdf" and not self.reader_text:
                raise ValueError("Private reading requires verified local page text.")
        elif self.kind in {"workbook","pupil_activity"}:
            if (self.reader_id!=("family-workbook" if self.kind=="workbook" else "family-pupil-activity") or not self.reader_page or not self.reader_sha
                    or not self.workbook_hint or self.reader_text is not None or self.competency_id
                    or self.asset_id or self.audio_asset_id):
                raise ValueError("Workbook companion requires its own immutable page and reviewed hint, without scoring.")
        elif self.reader_id or self.reader_page or self.reader_sha or self.reader_text:
            raise ValueError("Only reading and workbook activities can reference an original page.")
        if self.kind not in {"workbook","pupil_activity"} and (self.workbook_hint or self.printed_page is not None):
            raise ValueError("Only workbook activities have workbook metadata.")
        if self.kind=="media":
            if not self.media_kind or not self.media_sha or self.asset_id or self.audio_asset_id or self.competency_id:
                raise ValueError("Family media requires an exact private source and no scored competency.")
        elif self.media_kind or self.media_sha:
            raise ValueError("Only media activities reference family media.")
        if self.review_source_step and self.kind not in {"comprehension","exercise"}:
            raise ValueError("Only original-reader questions can have a source review.")
        scored = self.kind in {"picture", "letter", "vision", "listening", "comprehension", "exercise"}
        if not scored and (self.on_correct or self.on_other or self.feedback_correct or self.feedback_other):
            raise ValueError("Only scored and recognition steps have correct/other outcomes.")
        if self.kind not in {"vision", "speaking", "listening"} and (self.on_skip or self.feedback_skip):
            raise ValueError("This activity cannot be skipped.")
        ids = [option.id for option in self.options]
        if self.kind in {"picture", "letter", "listening", "comprehension", "exercise"}:
            if len(ids) < 2 or len(set(ids)) != len(ids) or self.correct_option_id not in ids:
                raise ValueError("A scored step requires unique choices and a valid answer.")
        elif self.options or self.correct_option_id:
            raise ValueError("Demonstration and speaking steps have no scored choices.")
        if self.kind == "listening":
            targets = AUDIO_TARGETS.get(self.audio_asset_id)
            if (not targets or self.asset_id or len({option.asset_id for option in self.options}) != len(self.options)
                    or {option.id for option in self.options if option.asset_id in targets} != {self.correct_option_id}):
                raise ValueError("Listening requires a verified fixed clip and exactly one matching image.")
        if self.kind == "demo" and not self.asset_id:
            raise ValueError("Demo requires a visual asset.")
        return self


def validate_unit_object_workflow(workflow,private,workbooks,objects):
    if not private or not workbooks or len(objects)>MAX_UNIT_OBJECT_STEPS:
        raise ValueError("Optional object practice belongs only to a paired original unit.")
    current=None
    seen=set()
    for step in workflow:
        if step.kind=="reading":
            current=step
        elif step.id.startswith(UNIT_OBJECT_PREFIX):
            if (not current or step.kind!="vision" or not step.target
                    or step.id!=unit_object_id(current.reader_page) or step.id in seen
                    or step.prompt!=object_prompt(step.target) or not contains_object(current.reader_text,step.target)
                    or step.competency_id or step.asset_id or step.audio_asset_id):
                raise ValueError("Object practice requires the exact word on its current original page.")
            seen.add(step.id)
        elif current and step.kind=="comprehension" and unit_object_id(current.reader_page) in seen:
            raise ValueError("Object practice follows the understanding checks on its own page.")


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Label
    flow: Flow
    timeout_seconds: int = Field(ge=1, le=60)
    activities: dict[ActivityID, Activity]
    workflow: list[WorkflowStep] | None = Field(default=None, min_length=1, max_length=MAX_PRIVATE_READER_STEPS + MAX_UNIT_MEDIA_STEPS + MAX_UNIT_OBJECT_STEPS + MAX_PUPIL_ACTIVITY_STEPS)
    order: list[Literal["listening", "demo", "picture", "transfer"]] | None = Field(default=None, min_length=1, max_length=4)

    @model_validator(mode="after")
    def validate_templates(self):
        if self.workflow is not None:
            media=[s for s in self.workflow if s.kind=="media"]
            # Preserve the existing general workflow ceiling. Only a complete
            # contiguous private reading unit may exceed it.
            private=[s for s in self.workflow if s.reader_id=="family-pdf"]
            workbooks=[s for s in self.workflow if s.kind=="workbook"]
            objects=[s for s in self.workflow if s.id.startswith(UNIT_OBJECT_PREFIX)]
            pupils=[s for s in self.workflow if s.kind=="pupil_activity"]
            if pupils:
                if not workbooks or not private or len(pupils)>MAX_PUPIL_ACTIVITY_STEPS:
                    raise ValueError("Original pupil activities belong to a paired unit.")
                current=None
                seen=0
                interrupted=False
                for step in self.workflow:
                    if step.kind=="reading":
                        current=step
                        interrupted=False
                    elif step.kind=="pupil_activity":
                        seen+=1
                        if (not current or interrupted or step.id!=f"w-pupil-activity-{seen}"
                                or step.reader_page!=current.reader_page or step.reader_sha!=current.reader_sha):
                            raise ValueError("Original pupil activities must immediately follow their own reading page.")
                    else:
                        interrupted=True
            if objects:
                validate_unit_object_workflow(self.workflow,private,workbooks,objects)
            if media and not private and (len(media)!=1 or self.workflow[0]!=media[0] or any(s.kind=="reading" for s in self.workflow)):
                raise ValueError("Family media must be the single first observation before supplemental practice.")
            if private and media:
                page=None
                groups={}
                for step in self.workflow:
                    if step.kind=="reading":
                        page=step.reader_page
                    elif step.kind=="media":
                        prefix=f"w-unit-media-{page}"
                        if page is None or step.media_kind not in {"image","video","audio"} or not (
                            step.id==prefix or step.media_kind=="audio" and step.id in {f"{prefix}-{n}" for n in range(1,4)}):
                            raise ValueError("Companions must follow their original pupil page.")
                        groups.setdefault(page,[]).append(step)
                for page,group in groups.items():
                    prefix=f"w-unit-media-{page}"
                    if len(group)==1 and group[0].id==prefix:
                        continue
                    if (not 2<=len(group)<=3 or [s.id for s in group]!=[f"{prefix}-{n}" for n in range(1,len(group)+1)]
                            or len({(s.media_sha,s.prompt) for s in group})!=1):
                        raise ValueError("Reviewed companion audio segments must be sequential and share one original.")
                if not workbooks or len(media)>MAX_UNIT_MEDIA_STEPS:
                    raise ValueError("Up to four optional companions belong to a paired unit.")
            if workbooks and (not private or not 1<=len(workbooks)<=12
                              or self.workflow[-len(workbooks):]!=workbooks
                              or len({s.reader_sha for s in workbooks})!=1
                              or workbooks[0].reader_sha==private[0].reader_sha
                              or [s.reader_page for s in workbooks]!=sorted(s.reader_page for s in workbooks)
                              or len({(s.reader_page,s.prompt.casefold()) for s in workbooks})!=len(workbooks)):
                raise ValueError("Ordered distinct workbook activities must follow the private reading unit.")
            if private:
                pages=[s.reader_page for s in private]
                checks=[s for s in self.workflow if s.kind=="comprehension"]
                tail=workbooks or [s for s in self.workflow if s.kind=="exercise"]
                if ([s.reader_id for s in self.workflow if s.kind=="reading"]!=["family-pdf"]*len(private)
                        or len({s.reader_sha for s in private})!=1
                        or pages!=list(range(pages[0],pages[-1]+1))
                        or not 1<=len(checks)<=MAX_READER_CHECKS
                        or len(tail)!=(len(workbooks) or 1)
                        or self.workflow[-len(tail):]!=tail
                        or len(self.workflow)!=len(private)+len(checks)+len(tail)+len(media)+len(objects)+len(pupils)
                        or any(s.on_correct or s.on_other or s.on_skip for s in self.workflow)):
                    raise ValueError("Private reader must cover its complete ordered unit, reviewed understanding checks and final exercise sequence.")
                if len(checks)>1:
                    # All new multi-check questions are bound to the page just
                    # taught; older single-check releases remain readable.
                    previous_page=None
                    for step in self.workflow:
                        if step.kind=="reading":
                            previous_page=step.id
                        elif step.kind=="comprehension" and (not previous_page or step.review_source_step!=previous_page):
                            raise ValueError("Each understanding check must immediately follow its own original page.")
                    questions=checks+([] if workbooks else tail)
                    if len({" ".join(s.prompt.split()).casefold() for s in questions})!=len(questions):
                        raise ValueError("Private original reading questions must be distinct.")
            elif len(self.workflow)>16:
                raise ValueError("General workflows are limited to 16 steps.")
            ids = [step.id for step in self.workflow]
            if (self.flow != "picture" or len(ids) != len(set(ids))
                      or not any(step.kind in {"picture", "letter", "listening","comprehension","exercise"} for step in self.workflow)):
                raise ValueError("Workflow requires picture flow, unique steps and a scored activity.")
            for index,step in enumerate(self.workflow):
                if step.review_source_step and not any(
                        earlier.id==step.review_source_step and earlier.kind=="reading"
                        and earlier.reader_id=="family-pdf" for earlier in self.workflow[:index]):
                    raise ValueError("Question source must be an earlier private original reading page.")
                allowed={"done", *ids[index+1:]}
                if any(target is not None and target not in allowed for target in (step.on_correct,step.on_other,step.on_skip)):
                    raise ValueError("Branch targets must be later activities or done.")
        expected = set(STEPS[self.flow])
        if "listening" in self.activities and self.flow == "picture":
            expected.add("listening")
        if self.order is not None:
            if self.flow != "picture" or len(set(self.order)) != len(self.order) or "picture" not in self.order:
                raise ValueError("A custom picture workflow needs unique steps and a picture choice.")
            expected = set(self.order)
        if set(self.activities) != expected:
            raise ValueError("Activities must match the selected template.")
        for phase, activity in self.activities.items():
            ids = {option.id for option in activity.options}
            if phase in {"listening", "picture", "transfer"}:
                if len(ids) < 2 or len(ids) != len(activity.options) or activity.correct_option_id not in ids:
                    raise ValueError("A choice activity requires distinct options and a valid answer.")
            elif activity.options or activity.correct_option_id:
                raise ValueError("Only picture activities accept answer options.")
            if phase == "listening" and (
                    not activity.audio_asset_id or activity.asset_id or
                    len({item.asset_id for item in activity.options}) != len(activity.options)):
                raise ValueError("Listening needs a matching audio clip and visually distinct image choices.")
            if phase == "listening":
                if activity.audio_asset_id not in AUDIO_TARGETS:
                    raise ValueError("Scored listening uses only approved fixed clips with verified targets.")
                targets = AUDIO_TARGETS[activity.audio_asset_id]
                matching = {item.id for item in activity.options if item.asset_id in targets}
                if matching != {activity.correct_option_id}:
                    raise ValueError("The listening clip must identify exactly the marked image.")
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


def public_course(row, draft, phase=None):
    public = {key: row[key] for key in ("course_id", "version", "step_id", "prompt", "timeout_seconds", "flow")} | {
        "title": draft.title, "customized": bool(row.get("definition")),
    }
    if phase in LISTENING_PHASES or (draft.workflow and phase and any(
            step.kind=="listening" and phase in {step.id,step.id+"-choice"} for step in draft.workflow)):
        public["prompt"] = ""
    return public


def start_phase(draft):
    if draft.workflow:
        return draft.workflow[0].id
    if draft.order is not None:
        return draft.order[0]
    return "listening" if "listening" in draft.activities else STEPS[draft.flow][0]


def activity_view(draft, phase):
    if phase == "done":
        return {"id": "done", "prompt": None, "options": []}
    if draft.workflow:
        step = next(step for step in draft.workflow if step.id == phase or
                    (step.kind=="listening" and step.id+"-choice" == phase))
        if step.kind == "listening":
            choices=[{"id":f"option-{i}","asset_id":opt.asset_id,"label":f"第 {i} 张图"}
                     for i,opt in enumerate(step.options,1)] if phase.endswith("-choice") else []
            return {"id":phase,"kind":"listening","prompt":None,"options":choices,
                    "audio_asset_id":step.audio_asset_id,"teacher_action":step.teacher_action or "listen"}
        view=step.model_dump(mode="json", exclude={"correct_option_id","on_correct","on_other","on_skip",
            "feedback_correct","feedback_other","feedback_skip","feedback_completed","competency_id","review_source_step"}
            | ({"workbook_hint","printed_page"} if step.kind not in {"workbook","pupil_activity"} else set())
            | ({"teacher_note"} if step.review_source_step else set()))
        if step.id.startswith(UNIT_OBJECT_PREFIX):
            view["unit_object"]={"page":int(step.id.removeprefix(UNIT_OBJECT_PREFIX)),"word":object_word(step.target)}
        return view
    if phase in LISTENING_PHASES:
        activity = draft.activities["listening"]
        choices = [{"id": opt.id, "asset_id": opt.asset_id, "label": f"第 {i} 张图"}
                   for i, opt in enumerate(activity.options, 1)] if phase == "listening_choice" else []
        return {"id": phase, "prompt": None, "options": choices, "audio_asset_id": activity.audio_asset_id}
    a = draft.activities[phase]
    return {"id": phase, **a.model_dump(mode="json", exclude={"correct_option_id"})}


def validate_course_template(course_id, draft):
    # Only legacy My Toys owns a camera template. Any other valid ID can publish a picture snapshot.
    if any(step.kind in {"media","workbook","pupil_activity"} for step in draft.workflow or []) and not course_id.startswith("family-"):
        raise HTTPException(422,"Private media is restricted to a family course.")
    if (course_id != "my-toys") != (draft.flow == "picture"):
        raise HTTPException(422, "The requested template does not belong to this course.")


def referenced_private_assets(draft):
    """Return vetted-looking image IDs for the authorization layer to check."""
    activities = [*draft.activities.values(), *(draft.workflow or [])]
    ids = {item.asset_id for item in activities}
    ids.update(option.asset_id for item in activities for option in item.options)
    ids.update(asset for asset, _ in referenced_audio_prompts(draft))
    return {item for item in ids if item and item.startswith("asset-")}

def workflow_feedback(draft, step_id, result):
    if not draft.workflow or not step_id or not result or result in {"audio_completed","workbook_audio_completed","pupil_audio_completed","pupil_audio_unavailable"}:
        return None
    step=next((item for item in draft.workflow if item.id==step_id or (item.kind=="listening" and item.id+"-choice"==step_id)),None)
    if not step:
        return None
    if result.endswith("_correct"):
        return step.feedback_correct
    if result in {"speaking_skipped","audio_unavailable","vision_uncertain","camera_unavailable","timeout","unit_object_unverified"}:
        return step.feedback_skip
    if result.endswith("_other") or result == "other_object":
        return step.feedback_other
    return step.feedback_completed


def committed_source_review(draft, evidence):
    """Resolve only the latest committed question, never an arbitrary page."""
    if not draft.workflow or not evidence:
        return None
    last=evidence[-1]
    question=next((step for step in draft.workflow if step.id==last["stage"]),None)
    if (not question or not question.review_source_step
            or last["result"] not in {f"{question.kind}_correct",f"{question.kind}_other"}):
        return None
    source=next((step for step in draft.workflow if step.id==question.review_source_step),None)
    if (not source or source.reader_id!="family-pdf"
            or not any(e["stage"]==source.id and e["result"]=="reading_viewed" for e in evidence[:-1])):
        return None
    return {"question_id":question.id,"page":source.reader_page,
            "reader_sha":source.reader_sha,"reader_text":source.reader_text}


def referenced_audio_prompts(draft):
    """Return immutable private WAV bindings for validation during publication."""
    return {(item.audio_asset_id,item.prompt) for item in
            [*draft.activities.values(),*(draft.workflow or [])]
            if item.audio_asset_id and item.audio_asset_id.startswith("asset-")}
