"""Family-owned unit source manifests. No downloads or publisher claims."""
from hashlib import sha256
import json
import re
import unicodedata
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, StrictBool, model_validator

from reader_storage import MAX_PAGES, inspect_pdf, page_text, read_revision

Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ISBN = Annotated[str, StringConstraints(pattern=r"^[0-9]{13}$")]
CAMBRIDGE = {"pupil_book": "9781009810029", "activity_book": "9781009810081"}
LIMIT = 100
COLUMNS = "id,digest,manifest,created_at"


def normalized(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", text).casefold()))


class Component(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reader_id: UUID
    series: Short
    edition: Short
    level: Short
    isbn: ISBN | None = None
    first_page: int = Field(ge=1, le=MAX_PAGES)
    last_page: int = Field(ge=1, le=MAX_PAGES)
    printed_first_page: int | None = Field(default=None, ge=1, le=9999)
    coverage: Literal["partial", "guardian_reviewed_full"]
    confirm_reviewed: StrictBool

    @model_validator(mode="after")
    def review(self):
        if not self.confirm_reviewed or self.last_page < self.first_page:
            raise ValueError("Review this component and its actual pages.")
        if self.isbn and sum(int(digit) * (1 if i % 2 == 0 else 3)
                             for i, digit in enumerate(self.isbn)) % 10:
            raise ValueError("Invalid ISBN-13 checksum.")
        return self

    def identity(self):
        return tuple(normalized(part) for part in (self.series, self.edition, self.level))


class UnitSources(BaseModel):
    model_config = ConfigDict(extra="forbid")
    unit_number: int = Field(ge=1, le=99)
    unit_title: Short
    pupil_book: Component
    activity_book: Component | None = None

    @model_validator(mode="after")
    def pair(self):
        reading, workbook = self.pupil_book, self.activity_book
        if not normalized(self.unit_title) or len(normalized(self.unit_title)) < 3:
            raise ValueError("Use an actual printed unit title.")
        if workbook and (reading.reader_id == workbook.reader_id or reading.identity() != workbook.identity()
                         or (reading.isbn and reading.isbn == workbook.isbn)):
            raise ValueError("Use distinct components from the same series, edition and level.")
        # For the known Power Up second-edition Level 1 pair, check the
        # role-specific ISBN, independently of the page heading.
        for role, component in (("pupil_book", reading), ("activity_book", workbook)):
            if component is None:
                continue
            series, edition, level = component.identity()
            known = series in {"power up", "cambridge power up"} and edition in {"second", "second edition", "2nd", "2nd edition", "第二版"} and level in {"1", "level 1"}
            # A known component number is never accepted under another role or edition.
            if (known or component.isbn in CAMBRIDGE.values()) and (
                    not known or component.isbn != CAMBRIDGE[role]):
                raise ValueError("ISBN does not match the selected Power Up component.")
        return self


def _component(db, fid, component, role, unit):
    row = db.execute("""SELECT id,title,sha256,size,page_count FROM family_readers
        WHERE id=%s AND family_id=%s FOR KEY SHARE""", (component.reader_id, fid)).fetchone()
    if not row:
        raise HTTPException(404, "Family reader not found.")
    if component.last_page > row["page_count"]:
        raise HTTPException(422, "Selected component range exceeds the PDF.")
    _, data = read_revision(row["sha256"], fid)
    reader = inspect_pdf(data)
    if component.last_page > len(reader.pages):
        raise HTTPException(409, "Component page count changed.")
    # Require the actual selected opening page to show unit number + title
    # in order. A bibliographic ISBN, filename or user-entered title alone
    # cannot satisfy this gate. Guardian still checks it is a real unit
    # opening, not a contents page, and attests the extent of coverage.
    heading = normalized(page_text(reader, component.first_page))
    expected = normalized(unit.unit_title)
    if not re.search(r"(?<!\w)(?:unit )?" + str(unit.unit_number) + r" " +
                     re.escape(expected) + r"(?!\w)", heading):
        raise HTTPException(422, "The selected opening page does not contain the reviewed unit number and title.")
    return {**component.model_dump(mode="json"), "role": role,
            "title": row["title"], "sha256": row["sha256"],
            "page_count": row["page_count"], "heading_check": "matched_selected_pdf_page",
            "identity_check": "guardian_attested_not_publisher_verified"}


def _digest(manifest):
    return sha256(json.dumps(manifest, sort_keys=True, ensure_ascii=False,
                            separators=(",", ":")).encode()).hexdigest()


def _availability(row, fid):
    manifest = row["manifest"]
    status = {}
    for role in ("pupil_book", "activity_book"):
        source = manifest.get(role)
        if not source:
            status[role] = "not_provided"
            continue
        try:
            read_revision(source["sha256"], fid)
            status[role] = "available"
        except HTTPException as exc:
            if exc.status_code not in (409, 503):
                raise
            status[role] = "unavailable"
    return {**row, "availability": status,
            "paired_available": all(value == "available" for value in status.values())}


def install_unit_sources(router, database, guardian):
    @router.get("/library/unit-sources")
    def listing(fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            rows = db.execute(f"""SELECT {COLUMNS} FROM family_unit_sources WHERE family_id=%s
                ORDER BY created_at DESC,id LIMIT %s""", (fid, LIMIT)).fetchall()
        # Only the chosen manifest's files are rehashed on demand.
        return {"items": rows}

    @router.get("/library/unit-sources/{manifest_id}")
    def detail(manifest_id: UUID, fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            row = db.execute(f"SELECT {COLUMNS} FROM family_unit_sources WHERE id=%s AND family_id=%s",
                             (manifest_id, fid)).fetchone()
        if not row:
            raise HTTPException(404, "Family unit source manifest not found.")
        return _availability(row, fid)

    @router.post("/library/unit-sources", status_code=201)
    def save(body: UnitSources, fid: UUID = Depends(guardian)):
        with database.transaction() as db:
            db.execute("SELECT id FROM families WHERE id=%s FOR UPDATE", (fid,)).fetchone()
            reading = _component(db, fid, body.pupil_book, "pupil_book", body)
            workbook = (_component(db, fid, body.activity_book, "activity_book", body)
                        if body.activity_book else None)
            if workbook and reading["sha256"] == workbook["sha256"]:
                raise HTTPException(422, "A reader cannot also be its own distinct workbook.")
            manifest = {"unit_number": body.unit_number, "unit_title": body.unit_title,
                        "pupil_book": reading, "activity_book": workbook,
                        "workbook_evidence": "matched_opening_page" if workbook else "not_provided",
                        "coverage": ("guardian_reviewed_full" if workbook and all(
                            c["coverage"] == "guardian_reviewed_full" for c in (reading, workbook)) else "incomplete_or_partial"),
                        "original_exercises_verified": False}
            digest = _digest(manifest)
            row = db.execute(f"SELECT {COLUMNS} FROM family_unit_sources WHERE family_id=%s AND digest=%s",
                             (fid, digest)).fetchone()
            if not row:
                if db.execute("SELECT count(*) AS n FROM family_unit_sources WHERE family_id=%s",
                              (fid,)).fetchone()["n"] >= LIMIT:
                    raise HTTPException(429, "Family unit source manifest limit reached.")
                row = db.execute(f"""INSERT INTO family_unit_sources(id,family_id,digest,manifest)
                    VALUES (%s,%s,%s,%s) RETURNING {COLUMNS}""",
                                 (uuid4(), fid, digest, Jsonb(manifest))).fetchone()
            return _availability(row, fid)
