"""Private unfinished caption input. No source cues, receipts or approvals."""
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Path
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field

from family_caption import MAX_CUES, MAX_EXTRA_CHECKS, MAX_LESSON_CUES, extract_track
from paired_drafts import Digest, Text

CueIndex = Annotated[int, Field(strict=True, ge=0, lt=MAX_CUES)]


class DraftQuestion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    cue_index: CueIndex | None
    question: Text
    correct: Text
    alternate: Text


class CaptionDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    understanding: DraftQuestion
    homework: DraftQuestion
    additional_checks: list[DraftQuestion] = Field(max_length=MAX_EXTRA_CHECKS)
    additional_teaching_cues: list[CueIndex] = Field(max_length=MAX_LESSON_CUES-2)

    def indexes(self):
        return {q.cue_index for q in [self.understanding, self.homework, *self.additional_checks]
                if q.cue_index is not None} | set(self.additional_teaching_cues)


class SaveCaptionDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_sha256: Digest
    track_sha: Digest
    expected_revision: int = Field(strict=True, ge=0, le=2147483646)
    draft: CaptionDraft


def owned(db, fid, asset_id, lock=False):
    row = db.execute(
        "SELECT id,mime,size FROM family_media WHERE id=%s AND family_id=%s"
        + (" FOR UPDATE" if lock else " FOR KEY SHARE"), (asset_id, fid),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Family media not found.")
    if not row["mime"].startswith("video/"):
        raise HTTPException(422, "Choose an owned video.")
    return row


def saved_draft(db, asset_id, track):
    return db.execute("""SELECT source_sha256,track_sha,revision,draft,updated_at
        FROM family_caption_drafts WHERE asset_id=%s AND track=%s""", (asset_id, track)).fetchone()


def receipt(asset_id, track, digest, saved):
    if saved and saved["source_sha256"] != digest:
        raise HTTPException(409, "Draft refers to another original revision.")
    return {"asset_id": asset_id, "track": track, "source_sha256": digest,
            "track_sha": saved["track_sha"] if saved else None,
            "revision": saved["revision"] if saved else 0,
            "draft": saved["draft"] if saved else None,
            "updated_at": saved["updated_at"] if saved else None}


def install_caption_drafts(router, database, guardian):
    from family_media import checked_media

    @router.get("/library/media/{asset_id}/caption-drafts/{track}")
    def load(asset_id: UUID, track: Annotated[int, Path(ge=0, le=7)], fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            row = owned(db, fid, asset_id)
            _, digest = checked_media(fid, row)
            return receipt(asset_id, track, digest, saved_draft(db, asset_id, track))

    @router.put("/library/media/{asset_id}/caption-drafts/{track}")
    def save(asset_id: UUID, track: Annotated[int, Path(ge=0, le=7)],
             body: SaveCaptionDraft, fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            row = owned(db, fid, asset_id, lock=True)
            path, digest = checked_media(fid, row, body.source_sha256)
            saved = saved_draft(db, asset_id, track)
            current = receipt(asset_id, track, digest, saved)
            revision = current["revision"]
            payload = body.draft.model_dump(mode="json")
            if saved and saved["track_sha"] != body.track_sha:
                raise HTTPException(409, "Draft refers to another caption revision.")
            if saved and saved["draft"] == payload and body.expected_revision in (revision, revision-1):
                return current
            if body.expected_revision != revision or revision >= 2147483646:
                raise HTTPException(409, "Draft changed in another session.")
            extracted = extract_track(path, row["mime"], track)
            checked_media(fid, row, digest)
            if extracted["track_sha"] != body.track_sha:
                raise HTTPException(409, "Caption revision changed.")
            if not body.draft.indexes() <= {cue["index"] for cue in extracted["cues"]}:
                raise HTTPException(422, "Select existing caption cues.")
            saved = db.execute("""INSERT INTO family_caption_drafts
                (asset_id,track,source_sha256,track_sha,revision,draft)
                VALUES (%s,%s,%s,%s,%s,%s)
                ON CONFLICT(asset_id,track) DO UPDATE SET revision=EXCLUDED.revision,
                    draft=EXCLUDED.draft,updated_at=CURRENT_TIMESTAMP
                RETURNING source_sha256,track_sha,revision,draft,updated_at""",
                (asset_id,track,digest,body.track_sha,revision+1,Jsonb(payload))).fetchone()
            return receipt(asset_id, track, digest, saved)
