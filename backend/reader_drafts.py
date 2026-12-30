"""Private unpaired PDF preparation drafts, scoped to an exact source and range.

Saving incomplete input never grants model consent, validates source evidence,
creates an authoring job, or changes a previously published course.
"""
from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from curriculum import MAX_READER_CHECKS
from paired_drafts import DraftCheck, Digest, Text


class ReaderDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Annotated[str, StringConstraints(max_length=100, strict=True)]
    objective: Text
    checks: list[DraftCheck] = Field(min_length=1, max_length=MAX_READER_CHECKS)
    homework: DraftCheck


class SaveReaderDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_sha256: Digest
    expected_revision: int = Field(ge=0, le=2147483646, strict=True)
    draft: ReaderDraft


def owned_reader(db, fid, reader_id, *, lock=False):
    row = db.execute(
        "SELECT id,sha256,page_count FROM family_readers WHERE id=%s AND family_id=%s"
        + (" FOR UPDATE" if lock else ""), (reader_id, fid)
    ).fetchone()
    if not row:
        raise HTTPException(404, "Family reader not found.")
    return row


def check_range(reader, first, last):
    if not 1 <= first <= last <= reader["page_count"]:
        raise HTTPException(422, "Draft range outside original reader.")


def read_saved(db, reader_id, first, last):
    return db.execute(
        """SELECT source_sha256,revision,draft,updated_at FROM family_reader_drafts
           WHERE reader_id=%s AND first_page=%s AND last_page=%s""",
        (reader_id, first, last),
    ).fetchone()


def response(reader, first, last, saved):
    if saved and saved["source_sha256"] != reader["sha256"]:
        raise HTTPException(409, "Draft refers to another source revision.")
    return {"reader_id": reader["id"], "source_sha256": reader["sha256"],
            "first_page": first, "last_page": last,
            "revision": saved["revision"] if saved else 0,
            "draft": saved["draft"] if saved else None,
            "updated_at": saved["updated_at"] if saved else None}


def install_reader_drafts(router, database, guardian):
    @router.get("/library/readers/{reader_id}/drafts")
    def list_drafts(reader_id: UUID, fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            reader = owned_reader(db, fid, reader_id)
            items = db.execute(
                """SELECT first_page,last_page,revision,draft->>'title' AS title,updated_at
                   FROM family_reader_drafts WHERE reader_id=%s AND source_sha256=%s
                   ORDER BY updated_at DESC,first_page,last_page""",
                (reader_id, reader["sha256"]),
            ).fetchall()
            return {"reader_id": reader_id, "source_sha256": reader["sha256"], "items": items}

    @router.get("/library/readers/{reader_id}/drafts/{first}/{last}")
    def read_draft(reader_id: UUID, first: int, last: int, fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            reader = owned_reader(db, fid, reader_id)
            check_range(reader, first, last)
            return response(reader, first, last, read_saved(db, reader_id, first, last))

    @router.put("/library/readers/{reader_id}/drafts/{first}/{last}")
    def save_draft(reader_id: UUID, first: int, last: int, body: SaveReaderDraft,
                   fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            # Serialize the initial insert and updates for this owned parent.
            reader = owned_reader(db, fid, reader_id, lock=True)
            check_range(reader, first, last)
            if body.source_sha256 != reader["sha256"]:
                raise HTTPException(409, "Fixed source revision changed.")
            saved = read_saved(db, reader_id, first, last)
            current = response(reader, first, last, saved)
            revision = current["revision"]
            payload = body.draft.model_dump(mode="json")
            if saved and saved["draft"] == payload and body.expected_revision in (revision, revision-1):
                return current
            if body.expected_revision != revision or revision >= 2147483646:
                raise HTTPException(409, "Draft changed in another session. Read the latest draft.")
            if any(not first <= check.page <= last for check in (*body.draft.checks, body.draft.homework)):
                raise HTTPException(422, "Draft question page outside selected range.")
            saved = db.execute(
                """INSERT INTO family_reader_drafts(reader_id,source_sha256,first_page,last_page,revision,draft)
                   VALUES (%s,%s,%s,%s,%s,%s)
                   ON CONFLICT(reader_id,first_page,last_page) DO UPDATE SET revision=EXCLUDED.revision,
                       draft=EXCLUDED.draft,updated_at=CURRENT_TIMESTAMP
                   RETURNING source_sha256,revision,draft,updated_at""",
                (reader_id, reader["sha256"], first, last, revision+1, Jsonb(payload)),
            ).fetchone()
            return response(reader, first, last, saved)
