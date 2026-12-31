"""Private paired-unit authoring drafts; explicit save with revision conflict.

A draft is incomplete input, not a validated PairedUnitBrief, source approval,
model consent, queued job or course. All reviewed flags are deliberately absent.
"""
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from curriculum import MAX_READER_CHECKS,MAX_UNIT_OBJECT_STEPS,MAX_PUPIL_ACTIVITY_STEPS
from family_unit_sources import _digest
from private_reading import ScanRegion
from reader_storage import MAX_PAGES
from unit_media import UnitMedia, MAX_COMPANIONS, pin_selection
from reader_vocabulary import DraftVocabulary, MAX_VOCABULARY, MAX_PER_PAGE
from unit_objects import UnitObject,draft_objects
from collections import Counter


Text = Annotated[str, StringConstraints(max_length=160, strict=True)]
Track = Annotated[str, StringConstraints(max_length=80, strict=True)]
Page = Annotated[int, Field(ge=1, le=MAX_PAGES, strict=True)]
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class DraftCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: Page
    question: Text
    correct: Text
    alternate: Text
    evidence: Text


class DraftAudio(BaseModel):
    model_config = ConfigDict(extra="forbid")
    track_label: Track
    media_id: UUID | None = None


class DraftPupilAudio(DraftAudio):
    page: Page


class DraftOriginalExercise(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: Page
    printed_page: int | None = Field(default=None, ge=1, le=9999, strict=True)
    label: Text
    hint: Text
    scan_region: ScanRegion | None = None


class DraftPupilExercise(DraftOriginalExercise):
    audio: DraftAudio | None = None


class DraftExercise(DraftOriginalExercise):
    audio: DraftAudio | None = None


class PairedDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    objective: Text
    checks: list[DraftCheck] = Field(min_length=1, max_length=MAX_READER_CHECKS)
    exercises: list[DraftExercise] = Field(min_length=1, max_length=12)
    pupil_exercises: list[DraftPupilExercise] = Field(default_factory=list,max_length=MAX_PUPIL_ACTIVITY_STEPS)
    pupil_audio: list[DraftPupilAudio] = Field(default_factory=list, max_length=MAX_PAGES)
    unit_media: list[UnitMedia] = Field(default_factory=list, max_length=MAX_COMPANIONS)
    reader_vocabulary: list[DraftVocabulary] = Field(default_factory=list, max_length=MAX_VOCABULARY)
    unit_objects: list[UnitObject] = Field(default_factory=list,max_length=MAX_UNIT_OBJECT_STEPS)


class SaveDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manifest_digest: Digest
    expected_revision: int = Field(ge=0, le=2147483646, strict=True)
    draft: PairedDraft


def owned_manifest(db, fid, manifest_id, *, lock=False):
    row = db.execute(
        "SELECT id,digest,manifest FROM family_unit_sources WHERE id=%s AND family_id=%s"
        + (" FOR UPDATE" if lock else ""), (manifest_id, fid)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Family unit source manifest not found.")
    if not row["manifest"].get("activity_book") or _digest(row["manifest"]) != row["digest"]:
        raise HTTPException(409, "Fixed paired source unavailable or changed.")
    return row


def validate_draft(db, fid, draft, manifest):
    pupil, workbook = manifest["pupil_book"], manifest["activity_book"]
    if (
        any(not pupil["first_page"] <= x.page <= pupil["last_page"] for x in (*draft.checks, *draft.pupil_audio, *draft.reader_vocabulary, *draft.pupil_exercises))
        or any(not workbook["first_page"] <= x.page <= workbook["last_page"] for x in draft.exercises)
        or len({x.page for x in draft.pupil_audio}) != len(draft.pupil_audio)
        or any(n>MAX_PER_PAGE for n in Counter(x.page for x in draft.reader_vocabulary).values())
    ):
        raise HTTPException(422, "Draft page outside reviewed source scope.")
    draft_objects(db,fid,pupil,draft.unit_objects)
    if draft.unit_media:
        pin_selection(db,fid,draft.unit_media,pupil["first_page"],pupil["last_page"])
    audio = [*draft.pupil_audio, *(x.audio for x in (*draft.exercises,*draft.pupil_exercises) if x.audio)]
    media_ids = {x.media_id for x in audio if x.media_id is not None}
    if media_ids:
        owned = db.execute(
            "SELECT id FROM family_media WHERE family_id=%s AND id=ANY(%s) AND mime IN ('audio/wav','audio/mpeg') FOR KEY SHARE",
            (fid, list(media_ids)),
        ).fetchall()
        if {x["id"] for x in owned} != media_ids:
            raise HTTPException(404, "Family audio not found.")


def read_saved(db, manifest_id):
    return db.execute(
        "SELECT manifest_digest,revision,draft,updated_at FROM family_unit_drafts WHERE manifest_id=%s",
        (manifest_id,),
    ).fetchone()


def response(manifest, saved):
    if saved and saved["manifest_digest"] != manifest["digest"]:
        raise HTTPException(409, "Draft refers to another source revision.")
    return {"manifest_id": manifest["id"], "manifest_digest": manifest["digest"],
            "revision": saved["revision"] if saved else 0,
            "draft": saved["draft"] if saved else None,
            "updated_at": saved["updated_at"] if saved else None}


def install_paired_drafts(router, database, guardian):
    @router.get("/library/unit-sources/{manifest_id}/draft")
    def read_draft(manifest_id: UUID, fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            manifest = owned_manifest(db, fid, manifest_id)
            return response(manifest, read_saved(db, manifest_id))

    @router.put("/library/unit-sources/{manifest_id}/draft")
    def save_draft(manifest_id: UUID, body: SaveDraft, fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            # Serialize writes per manifest, including the initially absent row.
            manifest = owned_manifest(db, fid, manifest_id, lock=True)
            if body.manifest_digest != manifest["digest"]:
                raise HTTPException(409, "Fixed source revision changed.")
            saved = read_saved(db, manifest_id)
            current = response(manifest, saved)
            revision = current["revision"]
            payload = body.draft.model_dump(mode="json",exclude={key for key in ("unit_media","reader_vocabulary","unit_objects","pupil_exercises") if not getattr(body.draft,key)})
            for item in payload.get("pupil_exercises",[]):
                if item.get("audio") is None:item.pop("audio",None)
            # Same-content save, including retry of a committed request whose
            # response was lost, is idempotent. Never overwrite newer content.
            if saved and saved["draft"] == payload and body.expected_revision in (revision, revision-1):
                if body.draft.unit_media or body.draft.unit_objects:
                    # A lost success response is not proof those bytes still exist.
                    pupil=manifest["manifest"]["pupil_book"]
                    if body.draft.unit_media:
                        pin_selection(db,fid,body.draft.unit_media,pupil["first_page"],pupil["last_page"])
                    draft_objects(db,fid,pupil,body.draft.unit_objects)
                return current
            if body.expected_revision != revision or revision >= 2147483646:
                raise HTTPException(409, "Draft changed in another session. Read the latest draft.")
            validate_draft(db, fid, body.draft, manifest["manifest"])
            saved = db.execute(
                """INSERT INTO family_unit_drafts(manifest_id,manifest_digest,revision,draft)
                   VALUES (%s,%s,%s,%s)
                   ON CONFLICT(manifest_id) DO UPDATE SET revision=EXCLUDED.revision,
                     draft=EXCLUDED.draft,updated_at=CURRENT_TIMESTAMP
                   RETURNING manifest_digest,revision,draft,updated_at""",
                (manifest_id, manifest["digest"], revision+1, Jsonb(payload)),
            ).fetchone()
            return response(manifest, saved)
