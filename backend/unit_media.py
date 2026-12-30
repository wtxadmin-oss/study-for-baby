"""Optional guardian-selected visual companions, distinct from textbook originals."""
from typing import Annotated
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from family_media import MAX_BYTES, checked_media
from reader_storage import MAX_PAGES

from curriculum import MAX_UNIT_MEDIA_STEPS as MAX_COMPANIONS
MIMES = {"image/jpeg", "image/png", "image/webp", "video/mp4", "video/webm"}


class UnitMedia(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: int = Field(ge=1, le=MAX_PAGES, strict=True)
    media_id: UUID
    sha256: Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
    label: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


def validate_selection(items, first, last):
    pages = [a.page for a in items]
    if (len(pages) > MAX_COMPANIONS or pages != sorted(set(pages))
            or any(not first <= page <= last for page in pages)):
        raise HTTPException(422, "Choose up to four distinct in-range companion pages in original order.")


def pin_selection(db, owner, items, first, last):
    validate_selection(items, first, last)
    pins = {}
    for item in items:
        row = db.execute("SELECT id,mime,size FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                         (item.media_id, owner)).fetchone()
        if not row:
            raise HTTPException(404, "Family companion not found.")
        if row["mime"] not in MIMES:
            raise HTTPException(422, "Choose a family image or video for this companion.")
        checked_media(owner, row, item.sha256)
        pins[f"w-unit-media-{item.page}"] = {
            **item.model_dump(mode="json"), "mime": row["mime"], "size": row["size"]}
    return pins


def bindings(source, items=None):
    pins = source.get("unit_media_pins", {})
    if not isinstance(pins, dict):
        raise HTTPException(422, "Invalid unit companion bindings.")
    validated = []
    for step, pin in pins.items():
        if not isinstance(pin, dict) or set(pin) != {"page", "media_id", "sha256", "label", "mime", "size"}:
            raise HTTPException(422, "Invalid unit companion binding.")
        item = UnitMedia.model_validate({k: v for k, v in pin.items() if k not in {"mime", "size"}})
        if (step != f"w-unit-media-{item.page}" or pin["mime"] not in MIMES
                or type(pin["size"]) is not int or not 0 < pin["size"] <= MAX_BYTES):
            raise HTTPException(422, "Invalid unit companion metadata.")
        validated.append(item)
    validated.sort(key=lambda item: item.page)
    validate_selection(validated, source["first_page"], source["last_page"])
    if items is not None and validated != items:
        raise HTTPException(422, "Unit companion bindings do not match the reviewed selection.")
    return pins


def checked_companion(db, source, step_id, sha256, kind, prompt):
    if source.get("source_kind")!="private-reader" or not source.get("workbook"):
        raise HTTPException(409, "Paired unit companion source unavailable.")
    pin = bindings(source).get(step_id)
    if (not pin or pin["sha256"] != sha256
            or pin["mime"].split("/")[0] != kind or prompt != pin["label"]):
        raise HTTPException(409, "Pinned unit companion does not match this activity.")
    owner = UUID(source["reader_owner"])
    row = db.execute("SELECT id,mime,size FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                     (UUID(pin["media_id"]), owner)).fetchone()
    if not row or row["mime"] != pin["mime"] or row["size"] != pin["size"]:
        raise HTTPException(409, "Pinned unit companion unavailable.")
    path, _ = checked_media(owner, row, pin["sha256"])
    return path, row["mime"]
