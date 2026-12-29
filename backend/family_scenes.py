"""Family-reviewed video frames, never inferred visual descriptions.

The guardian previews exact locally decoded JPEG bytes, then supplies the
description and choices. Only the seek locator and digest are persisted; a
classroom must reproduce the same frame from the original owned revision.
"""
from hashlib import sha256
from base64 import b64encode
from typing import Literal
from uuid import UUID

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from authoring_queue import AuthoringQueue
from family_caption import Digest, Short, Question, contains_phrase, _canonical
from family_media_analysis import PreviewRequest, preview, MAX_SECONDS


class ImagePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal[True]


class FrameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal[True]
    at_ms: int = Field(strict=True, ge=0, lt=MAX_SECONDS * 1000)


class ImageReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: Short
    question: Short
    correct: Short
    alternate: Short

    @model_validator(mode="after")
    def reviewed(self):
        Question(cue_index=0,question=self.question,correct=self.correct,alternate=self.alternate)
        if (any(ord(c)<32 or c in "<>" for c in self.description) or "://" in self.description
                or not contains_phrase(self.description,self.correct)
                or contains_phrase(self.description,self.alternate)):
            raise ValueError("Use an explicitly reviewed description containing the correct option, not the alternate.")
        return self


class Scene(ImageReview):
    at_ms: int = Field(strict=True, ge=0, lt=MAX_SECONDS * 1000)
    frame_sha: Digest


class ImageBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    media_sha: Digest
    understanding: list[ImageReview] = Field(min_length=1,max_length=3)
    homework: ImageReview
    confirm_reviewed: Literal[True]

    @model_validator(mode="after")
    def distinct(self):
        reviewed=[*self.understanding,self.homework]
        if len({s.question.casefold() for s in reviewed})!=len(reviewed):
            raise ValueError("Use distinct reviewed questions.")
        return self


class SceneBrief(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: UUID
    media_sha: Digest
    understanding: list[Scene] = Field(min_length=1,max_length=3)
    homework: Scene
    confirm_reviewed: Literal[True]

    @model_validator(mode="after")
    def distinct(self):
        all_scenes=[*self.understanding,self.homework]
        if (len({s.at_ms for s in all_scenes})!=len(all_scenes)
                or len({s.frame_sha for s in all_scenes})!=len(all_scenes)
                or len({s.question.casefold() for s in all_scenes})!=len(all_scenes)):
            raise ValueError("Choose different reviewed frames and questions.")
        return self


def decode_frame(path,mime,at_ms,expected=None):
    if not mime.startswith("video/"):
        raise HTTPException(422,"Choose an owned video.")
    data,kind=preview(path,mime,PreviewRequest(confirm=True,kind="frame",start_seconds=at_ms/1000))
    if kind!="image/jpeg":
        raise HTTPException(422,"No video frame decoded.")
    digest=sha256(data).hexdigest()
    if expected is not None and expected!=digest:
        raise HTTPException(409,"The reviewed frame cannot be reproduced. Review the source again.")
    return data,digest


def original_image(path,mime,expected):
    """Return the exact uploaded bytes, never a replacement or derivative."""
    from assets import inspect_material
    if mime not in {"image/png","image/jpeg","image/webp"}:
        raise HTTPException(422,"Choose an owned still image.")
    try:
        with path.open("rb") as stream:
            data=stream.read(5*1024*1024+1)
    except OSError as exc:
        raise HTTPException(409,"Original family image unavailable.") from exc
    if sha256(data).hexdigest()!=expected or inspect_material(data)!=("image",mime):
        raise HTTPException(409,"Original family image changed.")
    return data


def checked_visual(path,mime,source):
    checks=source["scene_checks"]
    recipe=source.get("scene_recipe")
    if not 2<=len(checks)<=4:
        raise HTTPException(409,"Invalid reviewed visual source.")
    if recipe=="original-image-v1":
        original_image(path,mime,source["media_sha"])
        if any(item["cue"]["frame_sha"]!=source["media_sha"] or
               item["cue"]["start_ms"]!=0 or item["cue"]["end_ms"]!=0 for item in checks.values()):
            raise HTTPException(409,"Reviewed image binding changed.")
    elif recipe=="ffmpeg-preview-jpeg-v1":
        for item in checks.values():
            cue=item["cue"]
            decode_frame(path,mime,cue["start_ms"],cue["frame_sha"])
    else:
        raise HTTPException(409,"Unknown reviewed visual source.")


def scene_source_available(db,source):
    """Revalidate original bytes AND all selected frames before observation.
    A busy local decoder is retryable; unavailable or changed media is not
    recorded as a viewed scene. This still cannot establish human attention.
    """
    from family_media import checked_media
    try:
        owner=UUID(source["media_owner"])
        row=db.execute("SELECT * FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                       (UUID(source["media_id"]),owner)).fetchone()
        if not row or row["mime"]!=source["mime"] or row["size"]!=source["size"]:
            return False
        path,digest=checked_media(owner,row,source["media_sha"])
        checked_visual(path,row["mime"],source)
        checked_media(owner,row,digest)
        return True
    except HTTPException as exc:
        if exc.status_code==429:
            raise
        return False
    except (KeyError,ValueError,TypeError):
        return False


def install_family_scenes(router,database,guardian):
    from family_media import checked_media
    from family_authoring import media_snapshot
    queue=AuthoringQueue(database)

    def owned(db,fid,asset_id):
        row=db.execute("SELECT * FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",(asset_id,fid)).fetchone()
        if not row:raise HTTPException(404,"Family media not found.")
        return row

    @router.post("/library/media/{asset_id}/scene-preview")
    def frame(asset_id:UUID,body:FrameRequest,response:Response,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            path,digest=checked_media(fid,row)
            data,frame_sha=decode_frame(path,row["mime"],body.at_ms)
            checked_media(fid,row,digest)
        response.headers["Cache-Control"]="private, no-store"
        return {"at_ms":body.at_ms,"frame_sha":frame_sha,"media_sha":digest,
                "jpeg_base64":b64encode(data).decode("ascii"),"kind":"local_frame_preview"}

    @router.post("/library/media/{asset_id}/scene-authoring-jobs",status_code=202)
    def enqueue(asset_id:UUID,brief:SceneBrief,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            path,digest=checked_media(fid,row,brief.media_sha)
            checks={}
            ordered=[*sorted(brief.understanding,key=lambda s:s.at_ms),brief.homework]
            for i,scene in enumerate(ordered):
                decode_frame(path,row["mime"],scene.at_ms,scene.frame_sha)
                step="w-caption-homework" if i==len(ordered)-1 else ("w-caption-check" if i==0 else f"w-caption-check-{i}")
                q=Question(cue_index=i,question=scene.question,correct=scene.correct,alternate=scene.alternate)
                checks[step]={"question":q.model_dump(mode="json"),
                    "cue":{"index":i,"start_ms":scene.at_ms,"end_ms":scene.at_ms,
                           "text":scene.description,"frame_sha":scene.frame_sha},
                    "review_status":"guardian_reviewed_scene"}
            checked_media(fid,row,digest)
            source=media_snapshot(row)
            source.update(media_sha=digest,media_owner=str(fid),scene_checks=checks,
                          scene_recipe="ffmpeg-preview-jpeg-v1",topic="Guardian-reviewed video frames",
                          summary="Selected original video frames and guardian-reviewed descriptions; no machine vision or speech inference.")
            source["sha256"]=_canonical({k:v for k,v in source.items() if k!="sha256"})
        return queue.enqueue(brief.request_id,{"course_id":"family-"+brief.request_id.hex,
            "target":"scene-reading","source":source,"mode":"template"},fid)


    @router.post("/library/media/{asset_id}/image-preview")
    def image_preview(asset_id:UUID,body:ImagePreviewRequest,response:Response,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            path,digest=checked_media(fid,row)
            data=original_image(path,row["mime"],digest)
            checked_media(fid,row,digest)
        response.headers["Cache-Control"]="private, no-store"
        return {"media_sha":digest,"mime":row["mime"],"image_base64":b64encode(data).decode("ascii")}

    @router.post("/library/media/{asset_id}/image-authoring-jobs",status_code=202)
    def enqueue_image(asset_id:UUID,brief:ImageBrief,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            path,digest=checked_media(fid,row,brief.media_sha)
            original_image(path,row["mime"],digest)
            checks={}
            ordered=[*brief.understanding,brief.homework]
            for i,review in enumerate(ordered):
                step="w-caption-homework" if i==len(ordered)-1 else ("w-caption-check" if i==0 else f"w-caption-check-{i}")
                q=Question(cue_index=i,question=review.question,correct=review.correct,alternate=review.alternate)
                checks[step]={"question":q.model_dump(mode="json"),
                    "cue":{"index":i,"start_ms":0,"end_ms":0,"text":review.description,"frame_sha":digest},
                    "review_status":"guardian_reviewed_image"}
            source=media_snapshot(row)
            source.update(media_sha=digest,media_owner=str(fid),scene_checks=checks,
                          scene_recipe="original-image-v1",topic="Guardian-reviewed original image",
                          summary="Original family image and guardian-reviewed descriptions; no machine vision.")
            checked_media(fid,row,digest)
            source["sha256"]=_canonical({k:v for k,v in source.items() if k!="sha256"})
        return queue.enqueue(brief.request_id,{"course_id":"family-"+brief.request_id.hex,
            "target":"image-reading","source":source,"mode":"template"},fid)
