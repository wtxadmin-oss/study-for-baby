"""Private offline transcript drafts. Signed source proof is request-only."""
import re
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Path
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from caption_drafts import CaptionDraft, CueIndex
from family_caption import MAX_LESSON_CUES
from family_media_analysis import MAX_SECONDS
from family_transcript import MAX_ASR_SECONDS, MAX_ASR_TOTAL_MS, MAX_ASR_WINDOWS, MAX_RECEIPT, configuration, read_receipt
from paired_drafts import Digest

MAX_DRAFTS = 24


def selection_key(windows):
    return "_".join(f"{w['start_ms']}-{w['end_ms']}" for w in windows) if windows else "full"


def parse_selection(selection):
    if selection=="full":
        return
    if not re.fullmatch(r"[0-9]{1,7}-[0-9]{1,7}(?:_[0-9]{1,7}-[0-9]{1,7}){0,2}",selection):
        raise HTTPException(422,"Invalid original audio selection.")
    windows=[dict(zip(("start_ms","end_ms"),map(int,part.split("-")))) for part in selection.split("_")]
    if (len(windows)>MAX_ASR_WINDOWS or selection_key(windows)!=selection or
            any(not 100<=w["end_ms"]-w["start_ms"]<=MAX_ASR_SECONDS*1000 or w["end_ms"]>MAX_SECONDS*1000
                or i and windows[i-1]["end_ms"]>w["start_ms"] for i,w in enumerate(windows))
            or sum(w["end_ms"]-w["start_ms"] for w in windows)>MAX_ASR_TOTAL_MS):
        raise HTTPException(422,"Invalid bounded original audio windows.")


def signed_selection(draft):
    return selection_key(draft.get("selected_windows") or ([draft["selected_window"]] if "selected_window" in draft else []))


class DraftCorrection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cue_index: CueIndex
    text: str = Field(strict=True,max_length=600)


class TranscriptDraft(CaptionDraft):
    corrections: list[DraftCorrection] = Field(max_length=MAX_LESSON_CUES)

    @model_validator(mode="after")
    def correction_indexes(self):
        indexes=[c.cue_index for c in self.corrections]
        if len(set(indexes))!=len(indexes) or not set(indexes)<=self.indexes():
            raise ValueError("Only selected transcript cues can be edited.")
        return self


class SaveTranscriptDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_sha256: Digest
    track_sha: Digest
    proof: str = Field(min_length=20,max_length=MAX_RECEIPT,pattern=r"^[A-Za-z0-9_-]+$")
    expected_revision: int = Field(strict=True,ge=0,le=2147483646)
    draft: TranscriptDraft


def owned(db,fid,asset_id,lock=False):
    row=db.execute("SELECT id,mime,size FROM family_media WHERE id=%s AND family_id=%s"
                   + (" FOR UPDATE" if lock else " FOR KEY SHARE"),(asset_id,fid)).fetchone()
    if not row:
        raise HTTPException(404,"Family media not found.")
    if not row["mime"].startswith(("audio/","video/")):
        raise HTTPException(422,"Choose owned original audio or video.")
    return row


def saved_draft(db,asset_id,track,selection):
    return db.execute("""SELECT source_sha256,track_sha,revision,draft,updated_at
        FROM family_transcript_drafts WHERE asset_id=%s AND track=%s AND selection=%s""",
        (asset_id,track,selection)).fetchone()


def receipt(asset_id,track,selection,digest,saved):
    if saved and saved["source_sha256"]!=digest:
        raise HTTPException(409,"Draft refers to another original revision.")
    return {"asset_id":asset_id,"track":track,"selection":selection,"source_sha256":digest,
            "track_sha":saved["track_sha"] if saved else None,"revision":saved["revision"] if saved else 0,
            "draft":saved["draft"] if saved else None,"updated_at":saved["updated_at"] if saved else None}


def verify_proof(body,fid,asset_id,digest,track,selection):
    config=configuration()
    if not config:
        raise HTTPException(503,"Local speech transcription is not enabled.")
    signed=read_receipt(body.proof,config[2],fid,asset_id)
    original=signed["draft"]
    if (signed["media_sha"]!=digest or original["track_sha"]!=body.track_sha
            or original["track"]["index"]!=track or signed_selection(original)!=selection
            or original["engine"]["executable_sha"]!=config[0][1] or original["engine"]["model_sha"]!=config[1][1]):
        raise HTTPException(409,"Original audio, selected windows or model revision changed.")
    if original["transcript_status"]!="draft" or not body.draft.indexes()<={c["index"] for c in original["cues"]}:
        raise HTTPException(422,"Choose existing original speech cues.")


def install_transcript_drafts(router,database,guardian):
    from family_media import checked_media

    @router.get("/library/media/{asset_id}/transcript-drafts")
    def list_drafts(asset_id:UUID,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            _,digest=checked_media(fid,row)
            drafts=db.execute("""SELECT track,selection,source_sha256,revision,updated_at
                FROM family_transcript_drafts WHERE asset_id=%s ORDER BY updated_at DESC""",(asset_id,)).fetchall()
            if any(d["source_sha256"]!=digest for d in drafts):
                raise HTTPException(409,"Original audio revision changed.")
            return {"drafts":[{k:v for k,v in d.items() if k!="source_sha256"} for d in drafts]}

    @router.get("/library/media/{asset_id}/transcript-drafts/{track}/{selection}")
    def load(asset_id:UUID,track:Annotated[int,Path(ge=0,le=7)],selection:Annotated[str,Path(max_length=64)],
             fid:UUID=Depends(guardian)):
        parse_selection(selection)
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            _,digest=checked_media(fid,row)
            return receipt(asset_id,track,selection,digest,saved_draft(db,asset_id,track,selection))

    @router.put("/library/media/{asset_id}/transcript-drafts/{track}/{selection}")
    def save(asset_id:UUID,track:Annotated[int,Path(ge=0,le=7)],selection:Annotated[str,Path(max_length=64)],
             body:SaveTranscriptDraft,fid:UUID=Depends(guardian)):
        parse_selection(selection)
        with database.transaction() as db:
            row=owned(db,fid,asset_id,lock=True)
            _,digest=checked_media(fid,row,body.source_sha256)
            saved=saved_draft(db,asset_id,track,selection)
            current=receipt(asset_id,track,selection,digest,saved)
            revision=current["revision"]
            payload=body.draft.model_dump(mode="json")
            if saved and saved["track_sha"]!=body.track_sha:
                raise HTTPException(409,"Draft refers to another original speech revision.")
            verify_proof(body,fid,asset_id,digest,track,selection)
            if saved and saved["draft"]==payload and body.expected_revision in (revision,revision-1):
                return current
            if body.expected_revision!=revision or revision>=2147483646:
                raise HTTPException(409,"Draft changed in another session.")
            if not saved and db.execute("SELECT count(*) AS n FROM family_transcript_drafts WHERE asset_id=%s",(asset_id,)).fetchone()["n"]>=MAX_DRAFTS:
                raise HTTPException(422,"Original audio draft limit reached.")
            saved=db.execute("""INSERT INTO family_transcript_drafts
                (asset_id,track,selection,source_sha256,track_sha,revision,draft)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(asset_id,track,selection) DO UPDATE SET revision=EXCLUDED.revision,
                    draft=EXCLUDED.draft,updated_at=CURRENT_TIMESTAMP
                RETURNING source_sha256,track_sha,revision,draft,updated_at""",
                (asset_id,track,selection,digest,body.track_sha,revision+1,Jsonb(payload))).fetchone()
            return receipt(asset_id,track,selection,digest,saved)
