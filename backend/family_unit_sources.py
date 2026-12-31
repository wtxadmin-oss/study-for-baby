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


# Discovery only matches an explicitly identified series. Unknown metadata is
# never filled from a different unit or an arbitrary title match.
def _identity(component):
    series=normalized(component["series"])
    if series in {"power up","cambridge power up","cambridge powerup","powerup","pu"}:
        series="Power Up"
    edition=normalized(component["edition"])
    if edition in {"second","second edition","2nd","2nd edition","第二版"}:
        edition="second"
    elif edition in {"original","first","first edition","1st","1st edition","初版","第一版"}:
        edition="original"
    level=normalized(component["level"])
    if level.startswith("level "):
        level=level.removeprefix("level ")
    return {"series":series,"edition":edition,"level":level}


def _release_status(db,fid,row,source,availability,audio_cache=None,*,resume_existing=False):
    manifest=row["manifest"]
    pupil,workbook=manifest["pupil_book"],manifest.get("activity_book")
    if (source.get("source_kind")!="private-reader" or source.get("reader_owner")!=str(fid)
            or source.get("manifest_id")!=str(row["id"]) or source.get("manifest_digest")!=row["digest"]
            or source.get("reader_sha")!=pupil["sha256"]
            or (source.get("first_page"),source.get("last_page"))!=(pupil["first_page"],pupil["last_page"])
            or not workbook or not source.get("workbook")):
        return "source_mismatch"
    component=source["workbook"]
    if (component.get("sha256"),component.get("first_page"),component.get("last_page"))!=(
            workbook["sha256"],workbook["first_page"],workbook["last_page"]):
        return "source_mismatch"
    if not availability["paired_available"]:
        return "source_unavailable"
    try:
        from private_reading import workbook_bindings,validate_workbook_audio_pins,checked_workbook_audio,checked_pupil_exercises
        pupil_exercises=[]
        if source.get("pupil_exercises") or source.get("pupil_activity_audio_pins"):
            from reader_storage import inspect_pdf,read_revision
            _,data=read_revision(pupil["sha256"],fid)
            pupil_exercises=checked_pupil_exercises(source,inspect_pdf(data))
        bindings=workbook_bindings(source)
        validate_workbook_audio_pins(source,bindings)
        from family_media import PinnedMediaAbsent
        missing_audio=False
        lost_audio=False
        from private_reading import checked_pupil_activity_audio
        for step,exercise in pupil_exercises:
            if not exercise.audio:continue
            if exercise.audio.media_id is None:missing_audio=True
            else:
                try:checked_pupil_activity_audio(db,source,step,exercise)
                except PinnedMediaAbsent:
                    if not resume_existing:raise
                    lost_audio=True
        for step,exercise in bindings:
            if not exercise.audio:
                continue
            if exercise.audio.media_id is None:
                missing_audio=True
                continue
            pin=source["workbook_audio_pins"][step]
            key=(pin["media_id"],pin["sha256"],pin["size"],pin["mime"])
            if audio_cache is None or key not in audio_cache:
                try:
                    checked_workbook_audio(db,source,step,exercise)
                except PinnedMediaAbsent:
                    if not resume_existing:raise
                    from private_reading import check_missing_workbook_locator
                    check_missing_workbook_locator(source,exercise)
                    lost_audio=True
                else:
                    if audio_cache is not None:audio_cache.add(key)
        from private_reading import pupil_audio_bindings,checked_pupil_audio,validate_track_pins
        pupil_bindings=pupil_audio_bindings(source)
        validate_track_pins(source,"pupil_audio_pins",pupil_bindings)
        for step,audio in pupil_bindings:
            if audio.media_id is None:missing_audio=True
            else:
                try:checked_pupil_audio(db,source,step,audio)
                except PinnedMediaAbsent:
                    if not resume_existing:raise
                    lost_audio=True
        if lost_audio:return "resume_audio_missing"
        return "available_partial" if missing_audio or manifest["coverage"]!="guardian_reviewed_full" else "available"
    except (HTTPException,KeyError,ValueError,TypeError):
        return "source_unavailable"


def match_family_units(database,fid,requested):
    # At most 12 exact manifests and 5 released lessons per manifest are
    # checked in a search; full shelf history remains reachable separately.
    with database.transaction() as db:
        rows=db.execute(f"""SELECT {COLUMNS} FROM family_unit_sources WHERE family_id=%s
            AND manifest->>'unit_number'=%s ORDER BY created_at DESC,id LIMIT %s""",
            (fid,str(requested["unit"]),LIMIT)).fetchall()
        matches=[]
        for row in rows:
            identity=_identity(row["manifest"]["pupil_book"])
            if any(requested.get(field) is not None and identity[field]!=requested[field]
                   for field in ("series","edition","level")):
                continue
            matches.append((row,identity))
        summaries=[]
        cache=set()
        for row,identity in matches[:12]:
            state=_availability(row,fid)
            manifest=row["manifest"]
            releases=db.execute("""SELECT f.course_id,f.version,f.source_snapshot,
                COALESCE(v.definition->>'title',f.course_id) AS title
                FROM family_courses f JOIN course_versions v USING(course_id,version)
                WHERE f.family_id=%s AND v.release_channel='family'
                AND f.source_snapshot->>'manifest_id'=%s
                ORDER BY v.published_at DESC,f.course_id LIMIT 5""",(fid,str(row["id"]))).fetchall()
            courses=[{"course_id":r["course_id"],"version":r["version"],"title":r["title"],
                       "status":_release_status(db,fid,row,r["source_snapshot"],state,cache)}
                      for r in releases]
            drafts=db.execute("""SELECT j.id,j.status,j.attempt,j.request->'source' AS source,
                COALESCE(j.result->'draft'->>'title',j.request->'source'->>'title') AS title
                FROM authoring_jobs j WHERE j.family_id=%s AND j.request->>'target'='private-reading'
                AND j.request->'source'->>'manifest_id'=%s AND j.request->'source'->>'manifest_digest'=%s
                AND NOT EXISTS(SELECT 1 FROM family_courses f WHERE f.job_id=j.id)
                ORDER BY j.created_at DESC,j.id LIMIT 5""",(fid,str(row["id"]),row["digest"])).fetchall()
            jobs=[{"id":r["id"],"status":r["status"],"attempt":r["attempt"],"title":r["title"],
                   "source_status":_release_status(db,fid,row,r["source"],state,cache)} for r in drafts]
            summaries.append({"manifest_id":str(row["id"]),**identity,"unit":manifest["unit_number"],
                "unit_title":manifest["unit_title"],"coverage":manifest["coverage"],
                "availability":state["availability"],"paired_available":state["paired_available"],
                "courses":courses,"drafts":jobs})
    return summaries



def open_unit_rooms(db,fid,learner_id,manifest_id):
    """Explicit ordinary unfinished rooms, not review retakes or other learners."""
    manifest=db.execute(f"SELECT {COLUMNS} FROM family_unit_sources WHERE id=%s AND family_id=%s",
                         (manifest_id,fid)).fetchone()
    if not manifest:
        raise HTTPException(404,"Family unit not found.")
    state=_availability(manifest,fid)
    rows=db.execute("""SELECT c.session_id,c.course_id,c.version,c.phase,c.started_at,
        coalesce(v.definition->>'title',c.course_id) AS title,f.source_snapshot
        FROM classrooms c JOIN family_courses f USING(course_id,version)
        JOIN course_versions v USING(course_id,version)
        WHERE c.learner_id=%s AND f.family_id=%s AND v.release_channel='family'
        AND f.source_snapshot->>'manifest_id'=%s AND f.source_snapshot->>'manifest_digest'=%s
        AND c.phase<>'done' AND c.expires_at>now()
        AND NOT EXISTS(SELECT 1 FROM learner_reviews r WHERE r.retake_session_id=c.session_id)
        ORDER BY c.started_at DESC,c.session_id LIMIT 50""",
        (learner_id,fid,str(manifest_id),manifest["digest"])).fetchall()
    cache=set()
    return [{**{k:v for k,v in r.items() if k!="source_snapshot"},
             "status":_release_status(db,fid,manifest,r["source_snapshot"],state,cache,resume_existing=True)} for r in rows]


def active_unit_room(db,learner_id,course_id,version):
    return db.execute("""SELECT c.session_id FROM classrooms c
        WHERE c.learner_id=%s AND c.course_id=%s AND c.version=%s AND c.phase<>'done'
        AND c.expires_at>now()
        AND NOT EXISTS(SELECT 1 FROM learner_reviews r WHERE r.retake_session_id=c.session_id)
        LIMIT 1""",(learner_id,course_id,version)).fetchone()

def check_unit_release(db,fid,selection,pick,*,resume_existing=False):
    # Called inside classroom creation's transaction, before the INSERT;
    # a stale search result or a different family/version cannot start.
    if pick["course_id"]!=selection.course_id or pick["version"]!=selection.version or pick["release_channel"]!="family":
        raise HTTPException(409,"The selected family unit version changed; search again.")
    manifest=db.execute(f"SELECT {COLUMNS} FROM family_unit_sources WHERE id=%s AND family_id=%s FOR SHARE",
                        (selection.manifest_id,fid)).fetchone()
    row=db.execute("""SELECT source_snapshot FROM family_courses WHERE family_id=%s AND course_id=%s
        AND version=%s FOR SHARE""",(fid,selection.course_id,selection.version)).fetchone()
    if not manifest or not row:
        raise HTTPException(404,"Selected family unit not found.")
    state=_availability(manifest,fid)
    permitted={"available","available_partial"}
    if resume_existing:permitted.add("resume_audio_missing")
    if _release_status(db,fid,manifest,row["source_snapshot"],state,resume_existing=resume_existing) not in permitted:
        raise HTTPException(409,"Selected original unit source changed or is unavailable.")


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
