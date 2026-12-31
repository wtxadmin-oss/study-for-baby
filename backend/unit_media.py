"""Optional guardian-selected visual companions, distinct from textbook originals."""
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_serializer, model_validator

from family_media import MAX_BYTES, checked_media
from reader_storage import MAX_PAGES
from family_media_analysis import MAX_SECONDS
from unit_voice import VoiceRef, MIMES as VOICE_MIMES, load_voice, validate_snapshot, verify_pcm

from curriculum import MAX_UNIT_MEDIA_STEPS as MAX_COMPANIONS
MIMES = {"image/jpeg", "image/png", "image/webp"} | VOICE_MIMES


class UnitScene(BaseModel):
    """A guardian-reviewed description bound to one locally decoded frame."""
    model_config = ConfigDict(extra="forbid")
    at_ms: int = Field(ge=0, lt=MAX_SECONDS * 1000, strict=True)
    frame_sha: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]

    @model_validator(mode="after")
    def plain_description(self):
        if any(ord(c)<32 or c in "<>" for c in self.description) or "://" in self.description:
            raise ValueError("Use a plain reviewed teaching description.")
        return self


class UnitCaptionCue(BaseModel):
    """A literal cue from a selected original text subtitle track."""
    model_config = ConfigDict(extra="forbid")
    index: int = Field(ge=0,lt=200,strict=True)
    start_ms: int = Field(ge=0,lt=MAX_SECONDS*1000,strict=True)
    end_ms: int = Field(gt=0,le=MAX_SECONDS*1000,strict=True)
    text: Annotated[str,StringConstraints(min_length=1,max_length=600,strict=True)]

    @model_validator(mode="after")
    def plain_cue(self):
        if (self.start_ms>=self.end_ms or not self.text.strip()
                or any(ord(c)<32 or c in "<>" for c in self.text) or "://" in self.text):
            raise ValueError("Choose a plain original subtitle cue with valid timing.")
        return self


class UnitCaptionSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    track: int = Field(ge=0,le=7,strict=True)
    track_sha: Annotated[str,StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    cues: list[UnitCaptionCue] = Field(min_length=1,max_length=3)

    @model_validator(mode="after")
    def ordered_cues(self):
        indexes=[c.index for c in self.cues]
        if indexes!=sorted(set(indexes)) or any(a.start_ms>b.start_ms for a,b in zip(self.cues,self.cues[1:])):
            raise ValueError("Choose distinct subtitle cues in original order.")
        return self


class UnitMedia(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: int = Field(ge=1, le=MAX_PAGES, strict=True)
    media_id: UUID
    sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]

    scenes: list[UnitScene] = Field(default_factory=list, max_length=3)
    captions: UnitCaptionSelection | None = None
    transcript: VoiceRef | None = None
    transcripts: list[VoiceRef] | None = Field(default=None,min_length=2,max_length=3)

    @model_validator(mode="after")
    def ordered_frames(self):
        times = [scene.at_ms for scene in self.scenes]
        if sum(bool(v) for v in (self.captions,self.scenes,self.transcript,self.transcripts))>1:
            raise ValueError("Choose only one reviewed teaching mode for a companion.")
        if times != sorted(set(times)) or len({s.frame_sha for s in self.scenes}) != len(times):
            raise ValueError("Choose distinct frames in chronological order.")
        if self.transcripts and (len({ref.id for ref in self.transcripts})!=len(self.transcripts)
                                 or len({ref.digest for ref in self.transcripts})!=len(self.transcripts)):
            raise ValueError("Choose distinct reviewed original speech windows.")
        return self

    @model_serializer(mode="wrap")
    def legacy_shape(self, handler):
        data = handler(self)
        if not self.scenes:
            data.pop("scenes", None)
        if self.captions is None:
            data.pop("captions",None)
        if self.transcript is None:
            data.pop("transcript",None)
        if self.transcripts is None:
            data.pop("transcripts",None)
        return data


def voice_refs(item):
    return item.transcripts or ([item.transcript] if item.transcript else [])


def segment_id(page,segment=None):
    return f"w-unit-media-{page}" if segment is None else f"w-unit-media-{page}-{segment}"


def validate_voice_series(snapshots):
    if not 2<=len(snapshots)<=3:
        raise HTTPException(422,"Choose two or three reviewed original speech windows.")
    # track_sha covers each individual signed recognition draft, so it is
    # expected to differ between windows of the same immutable source track.
    windows=[s["window"] for s in snapshots]
    if (any(not isinstance(s.get("track_sha"),str) or len(s["track_sha"])!=64 for s in snapshots)
            or len({s["track"] for s in snapshots})!=1
            or any(a["end_ms"]>b["start_ms"] for a,b in zip(windows,windows[1:]))
            or sum(w["audio_ms"] for w in windows)>180000):
        raise HTTPException(422,"Original speech windows must be ordered, disjoint, on the same track and at most 180 seconds total.")


def media_kind(pin):
    return "audio" if pin.get("transcript") else pin["mime"].split("/")[0]


def checked_voice_snapshot(pin,owner):
    ref=VoiceRef.model_validate(pin["transcript"])
    return validate_snapshot(pin["transcript_snapshot"],owner,UUID(pin["media_id"]),pin["sha256"],ref.digest)


def verify_frames(path, mime: str, scenes: list[UnitScene]):
    from family_scenes import decode_frame
    for scene in scenes:
        decode_frame(path, mime, scene.at_ms, scene.frame_sha)


def verify_captions(path,mime,selection):
    from family_caption import extract_track
    if not mime.startswith("video/"):
        raise HTTPException(422,"Original subtitle teaching requires a video.")
    track=extract_track(path,mime,selection.track)
    if track["track_sha"]!=selection.track_sha:
        raise HTTPException(409,"Original subtitle track changed; review again.")
    actual={cue["index"]:cue for cue in track["cues"]}
    selected=[cue.model_dump(mode="json") for cue in selection.cues]
    if any(actual.get(cue["index"])!=cue for cue in selected):
        raise HTTPException(422,"Selected subtitle text or timing does not match the original track.")
    return selected


def verify_worker_teaching(source,pins):
    # Preparation also runs in a worker without an open database transaction.
    # The pin came from an owner-scoped row at enqueue; approval and classroom
    # recheck the row, immutable bytes and exact extracted track independently.
    owner=UUID(source["reader_owner"])
    for pin in pins.values():
        if pin.get("captions"):
            row={"id":UUID(pin["media_id"]),"mime":pin["mime"],"size":pin["size"]}
            path,_=checked_media(owner,row,pin["sha256"])
            verify_captions(path,row["mime"],UnitCaptionSelection.model_validate(pin["captions"]))
            checked_media(owner,row,pin["sha256"])
        if pin.get("transcript"):
            row={"id":UUID(pin["media_id"]),"mime":pin["mime"],"size":pin["size"]}
            path,_=checked_media(owner,row,pin["sha256"])
            verify_pcm(path,row["mime"],checked_voice_snapshot(pin,owner))
            checked_media(owner,row,pin["sha256"])


def validate_selection(items, first, last):
    pages = [a.page for a in items]
    if (sum(max(1,len(voice_refs(item))) for item in items)>MAX_COMPANIONS or pages != sorted(set(pages))
            or any(not first <= page <= last for page in pages)):
        raise HTTPException(422, "Choose up to four companion steps at distinct in-range pages in original order.")


def pin_selection(db, owner, items, first, last):
    validate_selection(items, first, last)
    pins = {}
    for item in items:
        row = db.execute("SELECT id,mime,size FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                         (item.media_id, owner)).fetchone()
        if not row:
            raise HTTPException(404, "Family companion not found.")
        if row["mime"] not in (VOICE_MIMES if voice_refs(item) else MIMES):
            raise HTTPException(422, "Choose a family image, video or reviewed speech companion.")
        path, _ = checked_media(owner, row, item.sha256)
        if item.scenes:
            verify_frames(path, row["mime"], item.scenes)
            checked_media(owner, row, item.sha256)
        if item.captions:
            verify_captions(path,row["mime"],item.captions)
            checked_media(owner,row,item.sha256)
        pin={**item.model_dump(mode="json"),"mime":row["mime"],"size":row["size"]}
        refs=voice_refs(item)
        if refs:
            snapshots=[load_voice(db,owner,item.media_id,item.sha256,ref) for ref in refs]
            if item.transcripts:
                validate_voice_series(snapshots)
                pin.pop("transcripts")
            for index,(ref,snapshot) in enumerate(zip(refs,snapshots),1):
                verify_pcm(path,row["mime"],snapshot)
                checked_media(owner,row,item.sha256)
                segment=index if item.transcripts else None
                pins[segment_id(item.page,segment)]={**pin,"transcript":ref.model_dump(mode="json"),
                    "transcript_snapshot":snapshot,**({"segment":segment} if segment is not None else {})}
        else:
            pins[segment_id(item.page)]=pin
    return pins


def bindings(source, items=None):
    pins = source.get("unit_media_pins", {})
    if not isinstance(pins, dict):
        raise HTTPException(422, "Invalid unit companion bindings.")
    validated = []
    grouped={}
    owner=UUID(source["reader_owner"]) if pins else None
    for step, pin in pins.items():
        required = {"page", "media_id", "sha256", "label", "mime", "size"}
        if not isinstance(pin, dict) or not required <= set(pin) <= required|{"scenes","captions","transcript","transcript_snapshot","segment"}:
            raise HTTPException(422, "Invalid unit companion binding.")
        item = UnitMedia.model_validate({k: v for k, v in pin.items() if k not in {"mime", "size","transcript_snapshot","segment"}})
        segment=pin.get("segment")
        if ("segment" in pin and (type(segment) is not int or not 1<=segment<=3 or not item.transcript)):
            raise HTTPException(422,"Invalid reviewed speech segment index.")
        if (step != segment_id(item.page,segment) or pin["mime"] not in (VOICE_MIMES if item.transcript else MIMES)
                or ("scenes" in pin and (not item.scenes or not pin["mime"].startswith("video/")))
                or ("captions" in pin and (not item.captions or not pin["mime"].startswith("video/")))
                or type(pin["size"]) is not int or not 0 < pin["size"] <= MAX_BYTES):
            raise HTTPException(422, "Invalid unit companion metadata.")
        if bool(item.transcript)!=("transcript_snapshot" in pin):
            raise HTTPException(422,"Invalid reviewed speech companion binding.")
        snapshot=checked_voice_snapshot(pin,owner) if item.transcript else None
        if segment is None:
            validated.append(item)
        else:
            grouped.setdefault(item.page,[]).append((segment,item,snapshot,pin))
    for page,parts in grouped.items():
        parts.sort(key=lambda part:part[0])
        if [p[0] for p in parts]!=list(range(1,len(parts)+1)) or not 2<=len(parts)<=3:
            raise HTTPException(422,"Missing or duplicate reviewed speech segments.")
        common=lambda p:(p[1].media_id,p[1].sha256,p[1].label,p[3]["mime"],p[3]["size"])
        if any(common(p)!=common(parts[0]) for p in parts):
            raise HTTPException(422,"Reviewed speech segments must share one original companion.")
        validate_voice_series([p[2] for p in parts])
        base=parts[0][1].model_dump(mode="json")
        base.pop("transcript")
        validated.append(UnitMedia.model_validate({**base,"transcripts":[p[1].transcript for p in parts]}))
    validated.sort(key=lambda item: item.page)
    validate_selection(validated, source["first_page"], source["last_page"])
    if len(pins)>MAX_COMPANIONS:
        raise HTTPException(422,"Too many companion steps.")
    if items is not None and validated != items:
        raise HTTPException(422, "Unit companion bindings do not match the reviewed selection.")
    return pins


def checked_companion(db, source, step_id, sha256, kind, prompt, *, verify_teaching=True):
    if source.get("source_kind")!="private-reader" or not source.get("workbook"):
        raise HTTPException(409, "Paired unit companion source unavailable.")
    pin = bindings(source).get(step_id)
    if (not pin or pin["sha256"] != sha256
            or media_kind(pin) != kind or prompt != pin["label"]):
        raise HTTPException(409, "Pinned unit companion does not match this activity.")
    owner = UUID(source["reader_owner"])
    row = db.execute("SELECT id,mime,size FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                     (UUID(pin["media_id"]), owner)).fetchone()
    if not row or row["mime"] != pin["mime"] or row["size"] != pin["size"]:
        raise HTTPException(409, "Pinned unit companion unavailable.")
    path, _ = checked_media(owner, row, pin["sha256"])
    if verify_teaching and pin.get("scenes"):
        verify_frames(path, row["mime"], [UnitScene.model_validate(scene) for scene in pin["scenes"]])
        checked_media(owner, row, pin["sha256"])
    if verify_teaching and pin.get("captions"):
        verify_captions(path,row["mime"],UnitCaptionSelection.model_validate(pin["captions"]))
        checked_media(owner,row,pin["sha256"])
    if pin.get("transcript"):
        snapshot=load_voice(db,owner,UUID(pin["media_id"]),pin["sha256"],VoiceRef.model_validate(pin["transcript"]))
        if snapshot!=pin["transcript_snapshot"]:
            raise HTTPException(409,"Reviewed speech companion revision changed.")
        if verify_teaching:
            verify_pcm(path,row["mime"],snapshot)
            checked_media(owner,row,pin["sha256"])
    return path, row["mime"]
