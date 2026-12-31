"""Immutable reviewed local transcription for a paired textbook unit.

Only signed ASR output can create a revision. Learners receive the selected
reviewed cues and identical bounded PCM, never the receipt or recognition audit.
"""
import time
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from family_caption import _canonical, MAX_CUES
from family_media import checked_media
from family_transcript import (MAX_RECEIPT, MAX_ASR_SECONDS, ReviewedCueText,
                               configuration, read_receipt, exact_segment, transcribe, issue_receipt, RECEIPT_SECONDS)
from family_media_analysis import MAX_SECONDS
from verified_wav import verified_wav_response

Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
CueIndex = Annotated[int, Field(strict=True, ge=0, lt=MAX_CUES)]
MIMES = {"audio/wav", "audio/mpeg", "video/mp4", "video/webm"}
MAX_REVISIONS = 24


class VoiceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    digest: Digest


class VoiceReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    receipt: str = Field(min_length=20,max_length=MAX_RECEIPT,pattern=r"^[A-Za-z0-9_-]+$")
    confirm_reviewed: Literal[True]
    indexes: list[CueIndex] = Field(min_length=1,max_length=3)
    corrections: list[ReviewedCueText] = Field(default_factory=list,max_length=3)

    @model_validator(mode="after")
    def reviewed_indexes(self):
        edits=[item.cue_index for item in self.corrections]
        if self.indexes!=sorted(set(self.indexes)) or len(set(edits))!=len(edits) or not set(edits)<=set(self.indexes):
            raise ValueError("Choose ordered, distinct original speech cues and correct only selected cues.")
        return self


def validate_snapshot(snapshot, owner, asset, sha, digest):
    try:
        window=snapshot["window"]
        cues=snapshot["cues"]
        indexes=[c["original"]["index"] for c in cues]
        if (_canonical(snapshot)!=digest or snapshot["owner"]!=str(owner) or snapshot["asset_id"]!=str(asset)
                or snapshot["source_sha256"]!=sha or not 0<=snapshot["track"]<=7
                or not 0<=window["start_ms"]<window["end_ms"]<=MAX_SECONDS*1000
                or not 100<=window["audio_ms"]==window["end_ms"]-window["start_ms"]<=MAX_ASR_SECONDS*1000
                or not 1<=len(cues)<=3 or indexes!=sorted(set(indexes))):
            raise ValueError("Invalid reviewed revision")
        for entry in cues:
            a,b=entry["original"],entry["reviewed"]
            if (not window["start_ms"]<=a["start_ms"]<a["end_ms"]<=window["end_ms"]
                    or {k:v for k,v in a.items() if k!="text"}!={k:v for k,v in b.items() if k!="text"}):
                raise ValueError("Invalid original cue")
            ReviewedCueText(cue_index=b["index"],text=b["text"])
    except (KeyError,TypeError,ValueError,IndexError) as exc:
        raise HTTPException(409,"Reviewed original speech revision unavailable.") from exc
    return snapshot


def reviewed_snapshot(body, fid, row, path, digest, config=None):
    config=config or configuration()
    if not config:
        raise HTTPException(503,"Local speech transcription is not enabled.")
    signed=read_receipt(body.receipt,config[2],fid,row["id"])
    draft=signed["draft"]
    if (signed["media_sha"]!=digest or draft["engine"]["executable_sha"]!=config[0][1]
            or draft["engine"]["model_sha"]!=config[1][1]):
        raise HTTPException(409,"Original audio or model revision changed; review again.")
    if draft["transcript_status"]!="draft" or "selected_window" not in draft:
        raise HTTPException(422,"Choose one explicitly bounded original audio window.")
    window={**draft["selected_window"],"audio_ms":draft["audio_ms"],"pcm_sha":draft["pcm_sha"]}
    original={c["index"]:c for c in draft["cues"]}
    corrections={c.cue_index:c.text for c in body.corrections}
    if not set(body.indexes)<=original.keys():
        raise HTTPException(422,"Choose existing original speech cues.")
    cues=[{"original":original[i],"reviewed":{**original[i],"text":corrections.get(i,original[i]["text"])}}
          for i in body.indexes]
    snapshot={"owner":str(fid),"asset_id":str(row["id"]),"source_sha256":digest,
              "track":draft["track"]["index"],"track_sha":draft["track_sha"],"engine":draft["engine"],
              "window":window,"cues":cues}
    validate_snapshot(snapshot,fid,row["id"],digest,_canonical(snapshot))
    exact_segment(path,row["mime"],snapshot["track"],window)
    checked_media(fid,row,digest)
    return snapshot


def load_voice(db,owner,asset,sha,ref):
    row=db.execute("""SELECT v.snapshot,v.digest,v.source_sha256 FROM family_unit_voice v
        JOIN family_media m ON m.id=v.asset_id WHERE v.id=%s AND v.asset_id=%s AND m.family_id=%s""",
        (ref.id,asset,owner)).fetchone()
    if not row or row["digest"]!=ref.digest or row["source_sha256"]!=sha:
        raise HTTPException(404,"Reviewed original speech revision not found.")
    return validate_snapshot(row["snapshot"],owner,asset,sha,ref.digest)


def verify_pcm(path,mime,snapshot):
    return exact_segment(path,mime,snapshot["track"],snapshot["window"])


def public_voice(snapshot):
    start=snapshot["window"]["start_ms"]
    return {"start_ms":start,"end_ms":snapshot["window"]["end_ms"],"track":snapshot["track"],
            "cues":[{**entry["reviewed"],"start_ms":entry["reviewed"]["start_ms"]-start,
                     "end_ms":entry["reviewed"]["end_ms"]-start} for entry in snapshot["cues"]]}


def install_unit_voice(router,database,guardian):
    def owned(db,fid,asset,lock=False):
        row=db.execute("SELECT id,mime,size FROM family_media WHERE id=%s AND family_id=%s"+
                       (" FOR UPDATE" if lock else " FOR KEY SHARE"),(asset,fid)).fetchone()
        if not row:
            raise HTTPException(404,"Family media not found.")
        if row["mime"] not in MIMES:
            raise HTTPException(422,"Choose original speech audio or video.")
        return row

    def save_revision(asset,body,response,fid,private=None):
        with database.transaction() as db:
            row=owned(db,fid,asset,True)
            path,sha=checked_media(fid,row)
            snapshot=reviewed_snapshot(body,fid,row,path,sha,private[0] if private else None)
            if private:
                private_asr.check_current(private[1],guardian,fid,private[0])
            digest=_canonical(snapshot)
            existing=db.execute("SELECT id FROM family_unit_voice WHERE asset_id=%s AND digest=%s",(asset,digest)).fetchone()
            if existing:
                ident=existing["id"]
            else:
                if db.execute("SELECT count(*) AS n FROM family_unit_voice WHERE asset_id=%s",(asset,)).fetchone()["n"]>=MAX_REVISIONS:
                    raise HTTPException(422,"Reviewed speech revision limit reached.")
                ident=uuid4()
                db.execute("INSERT INTO family_unit_voice(id,asset_id,source_sha256,digest,snapshot) VALUES (%s,%s,%s,%s,%s)",
                           (ident,asset,sha,digest,Jsonb(snapshot)))
        response.headers["Cache-Control"]="private, no-store"
        return {"id":ident,"digest":digest,"source_sha256":sha,**public_voice(snapshot)}

    @router.post("/library/media/{asset}/unit-voice",status_code=201)
    def create(asset:UUID,body:VoiceReview,response:Response,fid:UUID=Depends(guardian)):
        return save_revision(asset,body,response,fid)

    import private_source_asr as private_asr

    class PrivatePreview(BaseModel):
        model_config=ConfigDict(extra="forbid")
        receipt: str = Field(min_length=20,max_length=MAX_RECEIPT,pattern=r"^[A-Za-z0-9_-]+$")
        confirm: Literal[True]
        target: Literal["private_server"]

    class PrivateReview(VoiceReview):
        target: Literal["private_server"]

    @router.get("/library/private-unit-voice-capability")
    def private_capability(request:Request,response:Response,fid:UUID=Depends(guardian)):
        response.headers["Cache-Control"]="private, no-store"
        return {"available":private_asr.configuration(request) is not None,"target":"private_server",
                "max_seconds":MAX_ASR_SECONDS,"language":"en"}

    def original(asset,fid,expected=None):
        with database.transaction() as db:
            row=owned(db,fid,asset)
            path,sha=checked_media(fid,row,expected)
        return row,path,sha

    def current_original(asset,fid,sha,request,config):
        private_asr.check_current(request,guardian,fid,config)
        original(asset,fid,sha)

    def signed_window(receipt,config,fid,asset):
        signed=read_receipt(receipt,config[2],fid,asset)
        draft=signed["draft"]
        if (draft["engine"]["executable_sha"]!=config[0][1] or draft["engine"]["model_sha"]!=config[1][1]):
            raise HTTPException(409,"Original speech model revision changed; review again.")
        if draft["transcript_status"]!="draft" or "selected_window" not in draft:
            raise HTTPException(422,"Choose one explicitly bounded original audio window.")
        window={**draft["selected_window"],"audio_ms":draft["audio_ms"],"pcm_sha":draft["pcm_sha"]}
        return signed,draft,window

    @router.post("/library/media/{asset}/private-unit-voice-transcribe")
    def private_transcribe(asset:UUID,body:private_asr.PrivateWindow,request:Request,response:Response,
                           fid:UUID=Depends(guardian)):
        config=private_asr.require(request)
        row,path,sha=original(asset,fid)
        private_asr.reserve(database,fid,body.end_ms-body.start_ms)
        with private_asr.work_slot(database):
            # Keep the original's database lock while native code reads it.
            with database.transaction() as db:
                row=owned(db,fid,asset)
                path,sha=checked_media(fid,row,sha)
                draft=transcribe(path,row["mime"],body.track,config,(body.start_ms,body.end_ms))
                checked_media(fid,row,sha)
            current_original(asset,fid,sha,request,config)
        receipt=None
        if draft["transcript_status"]=="draft":
            receipt=issue_receipt({"family_id":str(fid),"media_id":str(asset),"media_sha":sha,
                "expires_at":int(time.time())+RECEIPT_SECONDS,"draft":draft},config[2])
        response.headers["Cache-Control"]="private, no-store"
        return {**draft,"media_sha":sha,"receipt":receipt,"target":"private_server"}

    @router.post("/library/media/{asset}/private-unit-voice-segment")
    def private_segment(asset:UUID,body:PrivatePreview,request:Request,fid:UUID=Depends(guardian)):
        config=private_asr.require(request)
        signed,draft,window=signed_window(body.receipt,config,fid,asset)
        _,_,sha=original(asset,fid,signed["media_sha"])
        private_asr.reserve(database,fid,window["end_ms"]-window["start_ms"])
        with private_asr.work_slot(database):
            with database.transaction() as db:
                row=owned(db,fid,asset)
                path,_=checked_media(fid,row,sha)
                data=exact_segment(path,row["mime"],draft["track"]["index"],window)
                checked_media(fid,row,sha)
            current_original(asset,fid,sha,request,config)
        return Response(data,media_type="audio/wav",headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})

    @router.post("/library/media/{asset}/private-unit-voice-review",status_code=201)
    def private_review(asset:UUID,body:PrivateReview,request:Request,response:Response,fid:UUID=Depends(guardian)):
        config=private_asr.require(request)
        signed,_,window=signed_window(body.receipt,config,fid,asset)
        original(asset,fid,signed["media_sha"])
        private_asr.reserve(database,fid,window["end_ms"]-window["start_ms"])
        with private_asr.work_slot(database):
            return save_revision(asset,body,response,fid,private=(config,request))

    @router.get("/library/media/{asset}/unit-voice")
    def list_voice(asset:UUID,response:Response,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset)
            _,sha=checked_media(fid,row)
            records=db.execute("SELECT id,digest,snapshot FROM family_unit_voice WHERE asset_id=%s AND source_sha256=%s ORDER BY id",
                               (asset,sha)).fetchall()
            result=[{"id":r["id"],"digest":r["digest"],"source_sha256":sha,
                     **public_voice(validate_snapshot(r["snapshot"],fid,asset,sha,r["digest"]))} for r in records]
        response.headers["Cache-Control"]="private, no-store"
        return {"revisions":result}

    @router.get("/library/media/{asset}/unit-voice/{ident}/audio")
    def preview(asset:UUID,ident:UUID,digest:Digest,request:Request,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset)
            path,sha=checked_media(fid,row)
            snapshot=load_voice(db,fid,asset,sha,VoiceRef(id=ident,digest=digest))
            data=verify_pcm(path,row["mime"],snapshot)
            checked_media(fid,row,sha)
        return verified_wav_response(request,data)
