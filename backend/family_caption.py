"""Explicit, local text-caption extraction and reviewed evidence-based lessons.

A caption is evidence of subtitle text, not an automatic transcript, visual
description, or guarantee of subtitle accuracy. Do not send it to providers.
"""
from hashlib import sha256
import json
import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from authoring_queue import AuthoringQueue
from curriculum import Draft, validate_course_template
from family_media_analysis import _acquire, _input, _probe, _run, SLOT

MAX_CUES = 200
MAX_CHARS = 18000
MAX_LESSON_CUES = 12
MAX_EXTRA_CHECKS = 6
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
Short = Annotated[str, StringConstraints(strip_whitespace=True,min_length=1,max_length=160)]
TIME = re.compile(r"(\d{2}):(\d{2}):(\d{2}),(\d{3})")


def time_ms(value: str) -> int:
    match=TIME.fullmatch(value)
    if match is None:
        raise ValueError("Invalid timestamp")
    h,m,s,ms=map(int,match.groups())
    if m>=60 or s>=60:
        raise ValueError("Invalid timestamp")
    return ((h*60+m)*60+s)*1000+ms


def _canonical(data) -> str:
    return sha256(json.dumps(data,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()).hexdigest()


def contains_phrase(text: str, phrase: str) -> bool:
    return bool(re.search(r"(?<!\w)"+re.escape(phrase)+r"(?!\w)",text,re.I))


def parse_srt(raw: bytes, duration_ms: int) -> list[dict]:
    try:
        blocks=re.split(r"\n\s*\n",raw.decode("utf-8-sig").replace("\r\n","\n").strip())
        if not 1<=len(blocks)<=MAX_CUES:
            raise ValueError("Too many or no subtitle cues")
        cues=[]
        chars=0
        for block in blocks:
            lines=block.splitlines()
            if len(lines)<3 or not lines[0].isdigit():
                raise ValueError("Invalid subtitle cue")
            start,end=(time_ms(v.strip()) for v in lines[1].split(" --> "))
            # FFmpeg SRT outputs plain text plus optional presentation tags.
            # Keep text literal (React escapes it); do not interpret tags or links.
            text=" ".join(" ".join(lines[2:]).split())
            chars+=len(text)
            if (not 0<=start<end<=duration_ms or not 1<=len(text)<=600
                    or chars>MAX_CHARS or any(ord(c)<32 for c in text)):
                raise ValueError("Invalid or oversized subtitle cue")
            if cues and start<cues[-1]["start_ms"]:
                raise ValueError("Unordered subtitle cue")
            cues.append({"index":len(cues),"start_ms":start,"end_ms":end,"text":text})
        return cues
    except (UnicodeError,ValueError) as exc:
        raise HTTPException(422,"Caption track is invalid, empty or exceeds the supported complete-track limit.") from exc


def suggest(cue: dict, source_label="caption") -> dict | None:
    """Conservative structural prompts only. No claim of semantic inference."""
    text=cue["text"]
    if not 1<=len(text)<=140 or any(c in text for c in "<>") or "://" in text:
        return None
    # Two narrow examples of explicit language patterns; other English
    # captions get a literal word-completion question, not an invented fact.
    match=re.fullmatch(r"This is an? (red|blue|green|yellow|black|white|pink|orange) ([A-Za-z]+)[.!]?",text,re.I)
    if match:
        color,obj=match.groups()
        return {"cue_index":cue["index"],"question":f"What color is the {obj} in the {source_label}?",
                "correct":color,"alternate":"red" if color.lower()!="red" else "blue"}
    match=re.fullmatch(r"(?:Now )?find (the [A-Za-z]+ [A-Za-z]+)[.!]?",text,re.I)
    if match:
        answer=match.group(1)
        return {"cue_index":cue["index"],"question":f"What does the {source_label} ask you to find?",
                "correct":answer,"alternate":"the yellow ball" if answer.lower()!="the yellow ball" else "the blue kite"}
    words=list(re.finditer(r"\b[A-Za-z]{3,}\b",text))
    if not words:
        return None
    word=words[-1]
    correct=word.group()
    alternate=next((value for value in ("book","ball","tree") if not contains_phrase(text,value)),None)
    if alternate is None:
        return None
    prompt=text[:word.start()]+"____"+text[word.end():]
    return {"cue_index":cue["index"],"question":"Complete: "+prompt,"correct":correct,"alternate":alternate}


def extract_track(path,mime,track) -> dict:
    _acquire()
    try:
        meta=_probe(path,mime)
        chosen=next((item for item in meta["caption_tracks"] if item["index"]==track and item["supported"]),None)
        if chosen is None:
            raise HTTPException(422,"Choose an existing supported text-caption track.")
        duration_ms=round(meta["duration_seconds"]*1000)
        raw=_run("ffmpeg",["-v","error","-nostdin","-max_alloc","67108864",*_input(path,mime),
            "-map",f"0:{chosen['index']}","-map_metadata","-1","-map_chapters","-1",
            "-vn","-an","-dn","-c:s","srt","-f","srt","pipe:1"])
        cues=parse_srt(raw,duration_ms)
        covered=0;last=0
        for cue in cues:
            start,end=cue["start_ms"],cue["end_ms"]
            covered+=max(0,end-max(start,last));last=max(last,end)
        return {"track":chosen,"track_sha":_canonical({"track":chosen,"cues":cues}),
                "duration_ms":duration_ms,"caption_covered_ms":covered,"cues":cues,
                "suggestions":[q for cue in cues if (q:=suggest(cue)) is not None],
                "coverage_kind":"caption_text_only","transcript_status":"not_generated"}
    finally:
        SLOT.release()


class TrackRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    confirm:Literal[True]
    track:int=Field(ge=0,le=7)


class Question(BaseModel):
    model_config=ConfigDict(extra="forbid")
    cue_index:int=Field(ge=0,lt=MAX_CUES)
    question:Short
    correct:Short
    alternate:Short

    @model_validator(mode="after")
    def valid(self):
        if (self.correct.casefold()==self.alternate.casefold()
                or any(any(ord(c)<32 or c in "<>" for c in value) or "://" in value
                       for value in (self.question,self.correct,self.alternate))):
            raise ValueError("Review distinct and plain-text choices.")
        return self


class TimedLessonBrief(BaseModel):
    """A bounded, ordered lesson built around explicitly reviewed source cues."""
    model_config=ConfigDict(extra="forbid")
    understanding:Question
    homework:Question
    additional_checks:list[Question]=Field(default_factory=list,max_length=MAX_EXTRA_CHECKS)
    additional_teaching_cues:list[Annotated[int,Field(strict=True,ge=0,lt=MAX_CUES)]]=Field(default_factory=list,max_length=MAX_LESSON_CUES-2)
    confirm_reviewed:Literal[True]

    def questions(self):
        return [("w-caption-check",self.understanding),
            *((f"w-caption-check-{i}",q) for i,q in enumerate(self.additional_checks,1)),
            ("w-caption-homework",self.homework)]

    def selected_indexes(self):
        return [q.cue_index for _,q in self.questions()]+self.additional_teaching_cues

    @model_validator(mode="after")
    def distinct(self):
        questions=[q for _,q in self.questions()]
        indexes=self.selected_indexes()
        if (len(indexes)>MAX_LESSON_CUES or len(set(indexes))!=len(indexes)
                or len({q.question.casefold() for q in questions})!=len(questions)):
            raise ValueError("Choose distinct reviewed cues and questions, at most 12 cues per lesson.")
        return self


class CaptionBrief(TimedLessonBrief):
    request_id:UUID
    media_sha:Digest
    track:int=Field(ge=0,le=7)
    track_sha:Digest


def reviewed_checks(brief,track):
    if brief.track_sha!=track["track_sha"]:
        raise HTTPException(409,"Caption revision changed; review again.")
    checks={}
    for step,question in brief.questions():
        if question.cue_index>=len(track["cues"]):
            raise HTTPException(422,"Choose a caption that exists.")
        cue=track["cues"][question.cue_index]
        if not contains_phrase(cue["text"],question.correct) or contains_phrase(cue["text"],question.alternate):
            raise HTTPException(422,"The correct choice must occur in the selected caption and the alternate must not.")
        checks[step]={"question":question.model_dump(mode="json"),"cue":cue,"review_status":"guardian_reviewed"}
    return checks


def reviewed_extra_teaching(brief,track):
    # Only timings and text from the selected source track/signed draft.
    cues={cue["index"]:cue for cue in track["cues"]}
    if not set(brief.additional_teaching_cues)<=cues.keys():
        raise HTTPException(422,"Choose an existing source cue for teaching.")
    return [cues[i] for i in brief.additional_teaching_cues]


def teaching_cues(source):
    checks=timed_checks(source)
    added=source.get("extra_teaching_cues",[])
    cues=[item["cue"] for item in checks.values()]+added
    if len(cues)>MAX_LESSON_CUES or len({cue["index"] for cue in cues})!=len(cues):
        raise HTTPException(422,"Invalid fixed teaching cues.")
    return sorted(cues,key=lambda cue:(cue["start_ms"],cue["index"]))


def timed_checks(source):
    if source and source.get("scene_recipe") in {"ffmpeg-preview-jpeg-v1","original-image-v1"}:
        return source.get("scene_checks",{})
    if source and source.get("transcript_track"):
        return source.get("transcript_checks",{})
    return source.get("caption_checks",{}) if source and source.get("caption_track") else {}


def prepare_caption(request):
    source=request["source"]
    transcript=request["target"]=="transcript-reading"
    visual=request["target"] in {"scene-reading","image-reading"}
    image=request["target"]=="image-reading"
    checks=timed_checks(source)
    opts=[{"id":"one","label":"A","asset_id":"school-book"},{"id":"two","label":"B","asset_id":"open-book"}]
    workflow=[{"id":"w-original-media","kind":"media","prompt":"Let's look at or listen to your material.",
               "media_kind":source["mime"].split("/")[0],"media_sha":source["media_sha"],"teacher_action":"show"}]
    extra_count=len(checks)-2
    if not 0<=extra_count<=MAX_EXTRA_CHECKS or set(checks)!={"w-caption-check","w-caption-homework",*(f"w-caption-check-{i}" for i in range(1,extra_count+1))}:
        raise HTTPException(422,"Invalid fixed timed questions.")
    teaching_cues(source)
    # Primary and additional comprehension checks follow the source timeline;
    # homework remains last. The old two-question workflow is unchanged.
    comprehension=sorted((s for s in checks if s!="w-caption-homework"),
        key=lambda step:(checks[step]["cue"]["start_ms"],checks[step]["cue"]["index"]))
    order=[*comprehension,"w-caption-homework"]
    for i,step in enumerate(order):
        kind="exercise" if step=="w-caption-homework" else "comprehension"
        question=Question.model_validate(checks[step]["question"])
        choices=[{"id":"choice-a","label":question.correct,"asset_id":"school-book"},
                 {"id":"choice-b","label":question.alternate,"asset_id":"open-book"}]
        if kind=="exercise" or i%2:choices.reverse()
        workflow.append({"id":step,"kind":kind,"prompt":question.question,"options":choices,
            "correct_option_id":"choice-a","teacher_action":"listen",
            "feedback_correct":"That's right!","feedback_other":"Let's look at the scene again." if visual else "Let's review the text again."})
    draft=Draft.model_validate({"title":"原图片共学 · 家长审核 + 补充练习" if image else "原视频画面共学 · 家长审核 + 补充练习" if visual else ("语音转写共学 · 多个原音选段 + 补充练习" if source.get("transcript_windows") else "语音转写共学 · 原素材选段 + 补充练习" if source.get("transcript_window") else "语音转写共学 · 原素材 + 补充练习") if transcript else "字幕共学 · 原素材 + 补充练习","flow":"picture","timeout_seconds":8,
        "activities":{"demo":{"prompt":"Let's learn together.","asset_id":"school-book"},
            "picture":{"prompt":"Read together.","options":opts,"correct_option_id":"one"},
            "transfer":{"prompt":"Read together.","options":opts[::-1],"correct_option_id":"one"}},
        "workflow":workflow})
    validate_course_template(request["course_id"],draft)
    # No drafting provider or narration preparation call; exact private text
    # stays in the family's local source snapshot and local-device speech.
    return {"draft":draft.model_dump(mode="json"),"source":source,"target":request["target"],
            "mode":"template","voice_ready":0,"voice_total":len(checks),"checks_kind":"guardian-reviewed original image; supplemental checks" if image else "guardian-reviewed video frames; supplemental checks" if visual else "reviewed local ASR draft; supplemental checks" if transcript else "reviewed caption text; supplemental checks"}


def install_family_captions(router,database,guardian):
    from family_media import checked_media
    from family_authoring import media_snapshot
    queue=AuthoringQueue(database)

    def owned(db,fid,asset_id):
        row=db.execute("SELECT * FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",(asset_id,fid)).fetchone()
        if not row:
            raise HTTPException(404,"Family media not found.")
        return row

    @router.post("/library/media/{asset_id}/captions")
    def captions(asset_id:UUID,body:TrackRequest,response:Response,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            path,digest=checked_media(fid,row)
            extracted=extract_track(path,row["mime"],body.track)
            checked_media(fid,row,digest)
        response.headers["Cache-Control"]="private, no-store"
        return {**extracted,"media_sha":digest}

    @router.post("/library/media/{asset_id}/caption-authoring-jobs",status_code=202)
    def enqueue(asset_id:UUID,brief:CaptionBrief,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            path,digest=checked_media(fid,row,brief.media_sha)
            track=extract_track(path,row["mime"],brief.track)
            checked_media(fid,row,digest)
            checks=reviewed_checks(brief,track)
            extra=reviewed_extra_teaching(brief,track)
            source=media_snapshot(row)
            source.update(media_sha=digest,media_owner=str(fid),caption_track=track["track"],
                caption_track_sha=track["track_sha"],caption_checks=checks,
                caption_covered_ms=track["caption_covered_ms"],duration_ms=track["duration_ms"],
                topic="Reviewed caption text practice",summary="Selected reviewed subtitle spans; no speech or visual interpretation.")
            if extra:source["extra_teaching_cues"]=extra
            source["sha256"]=_canonical({key:value for key,value in source.items() if key!="sha256"})
        return queue.enqueue(brief.request_id,{"course_id":"family-"+brief.request_id.hex,
            "target":"caption-reading","source":source,"mode":"template"},fid)
