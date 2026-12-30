"""One private unfinished visual lesson per immutable owned media asset.

This is editable input, not evidence, approval, model consent or a job.
Frame identity is checked against the original on save; the guardian must
preview it again before preparing a classroom.
"""
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from paired_drafts import Digest, Text
from family_media_analysis import MAX_SECONDS


class VisualReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: Text
    question: Text
    correct: Text
    alternate: Text


class SceneDraftItem(VisualReview):
    at_ms: int | None = Field(ge=0, lt=MAX_SECONDS * 1000, strict=True)
    frame_sha: Digest | None

    @model_validator(mode="after")
    def binding(self):
        if self.frame_sha is not None and self.at_ms is None:
            raise ValueError("A frame requires its original time.")
        if self.frame_sha is None and any((self.description, self.question, self.correct, self.alternate)):
            raise ValueError("Review text requires a selected frame.")
        return self


class ImageDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["image"]
    reviews: list[VisualReview] = Field(min_length=2, max_length=4)


class SceneDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["scene"]
    scenes: list[SceneDraftItem] = Field(min_length=2, max_length=4)


class SaveVisualDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_sha256: Digest
    expected_revision: int = Field(ge=0, le=2147483646, strict=True)
    draft: Annotated[ImageDraft | SceneDraft, Field(discriminator="kind")]


def owned(db, fid, asset_id, *, lock=False):
    row = db.execute(
        "SELECT id,mime,size FROM family_media WHERE id=%s AND family_id=%s"
        + (" FOR UPDATE" if lock else " FOR KEY SHARE"), (asset_id, fid),
    ).fetchone()
    if not row:
        raise HTTPException(404, "Family media not found.")
    mime = row["mime"]
    if mime in {"image/png", "image/jpeg", "image/webp"}:
        return row, "image"
    if mime.startswith("video/"):
        return row, "scene"
    raise HTTPException(422, "Choose an owned image or video.")


def read_saved(db, asset_id):
    return db.execute(
        """SELECT source_sha256,kind,revision,draft,updated_at
           FROM family_visual_drafts WHERE asset_id=%s""", (asset_id,),
    ).fetchone()


def receipt(asset_id, digest, kind, saved):
    if saved and (saved["source_sha256"] != digest or saved["kind"] != kind):
        raise HTTPException(409, "Draft refers to another original revision.")
    return {"asset_id": asset_id, "kind": kind, "source_sha256": digest,
            "revision": saved["revision"] if saved else 0,
            "draft": saved["draft"] if saved else None,
            "updated_at": saved["updated_at"] if saved else None}


def verify_bindings(path, mime, digest, draft):
    from family_scenes import decode_frame, original_image
    if isinstance(draft, ImageDraft):
        original_image(path, mime, digest)
        return
    # One local decode per distinct selected locator; duplicate selections may
    # be unfinished drafts, but the existing authoring endpoint rejects them.
    pairs = {(item.at_ms, item.frame_sha) for item in draft.scenes if item.frame_sha is not None}
    for at_ms, frame_sha in sorted(pairs):
        decode_frame(path, mime, at_ms, frame_sha)


def install_visual_drafts(router, database, guardian):
    from family_media import checked_media

    @router.get("/library/media/{asset_id}/visual-draft")
    def load(asset_id: UUID, fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            row, kind = owned(db, fid, asset_id)
            _, digest = checked_media(fid, row)
            return receipt(asset_id, digest, kind, read_saved(db, asset_id))

    @router.put("/library/media/{asset_id}/visual-draft")
    def save(asset_id: UUID, body: SaveVisualDraft, fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            # Serialize writes for the same original, including initial save.
            row, kind = owned(db, fid, asset_id, lock=True)
            path, digest = checked_media(fid, row, body.source_sha256)
            if body.draft.kind != kind:
                raise HTTPException(422, "Draft type does not match the original.")
            saved = read_saved(db, asset_id)
            current = receipt(asset_id, digest, kind, saved)
            revision = current["revision"]
            payload = body.draft.model_dump(mode="json")
            if saved and saved["draft"] == payload and body.expected_revision in (revision, revision-1):
                return current
            if body.expected_revision != revision or revision >= 2147483646:
                raise HTTPException(409, "Draft changed in another session. Read the latest draft.")
            verify_bindings(path, row["mime"], digest, body.draft)
            checked_media(fid, row, digest)
            saved = db.execute(
                """INSERT INTO family_visual_drafts(asset_id,source_sha256,kind,revision,draft)
                   VALUES (%s,%s,%s,%s,%s)
                   ON CONFLICT(asset_id) DO UPDATE SET revision=EXCLUDED.revision,
                       draft=EXCLUDED.draft,updated_at=CURRENT_TIMESTAMP
                   RETURNING source_sha256,kind,revision,draft,updated_at""",
                (asset_id,digest,kind,revision+1,Jsonb(payload)),
            ).fetchone()
            return receipt(asset_id,digest,kind,saved)
