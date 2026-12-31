"""Opt-in HTTPS guardian-owned, paired-original selected-window speech drafts.

Not a public transcription API or a child microphone grant. The receipt is
bound to the active guardian session and a dedicated processing destination.
"""
from contextlib import contextmanager
import hmac
import os
import re
from urllib.parse import urlsplit

from fastapi import HTTPException
from pydantic import Field
from typing import Literal

from family_transcript import TranscribeRequest, pinned_engine_configuration
from family_media_analysis import MAX_SECONDS

FAMILY_ATTEMPTS = 36
PILOT_ATTEMPTS = 144
FAMILY_MS = 1800000
PILOT_MS = 7200000
BUDGET_LOCK = 0x534642535243
WORK_LOCK = 0x534642535244


class PrivateWindow(TranscribeRequest):
    start_ms: int = Field(ge=0, le=MAX_SECONDS*1000, strict=True)
    end_ms: int = Field(ge=0, le=MAX_SECONDS*1000, strict=True)
    target: Literal["private_server"]


def configuration(request):
    if (os.getenv("STUDY_PILOT_MODE") != "1" or os.getenv("STUDY_REQUIRE_REVIEW") != "1"
            or os.getenv("STUDY_PILOT_PRIVATE_SOURCE_ASR") != "1"):
        return None
    origin = os.getenv("STUDY_PUBLIC_ORIGIN", "")
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return None
    key = os.getenv("SFB_PRIVATE_SOURCE_ASR_EDGE_KEY", "")
    supplied = request.headers.getlist("x-sfb-private-source-asr-edge")
    origins = request.headers.getlist("origin")
    same_origin = origins in ([], [origin]) if request.method == "GET" else origins == [origin]
    if not (parsed.scheme == "https" and parsed.hostname
            and not (parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment)
            and origin == "https://" + request.url.netloc and request.url.scheme == "https"
            and same_origin and re.fullmatch(r"[A-Za-z0-9_-]{43,128}", key)
            and all(key != os.getenv(name, "") for name in ("SFB_PRIVATE_ASR_EDGE_KEY",
                "SFB_PRIVATE_OCR_EDGE_KEY", "STUDY_EDITOR_KEY", "STUDY_REVIEWER_KEY"))
            and len(supplied) == 1 and hmac.compare_digest(supplied[0].encode(), key.encode("ascii"))):
        return None
    from family import COOKIE
    token = request.cookies.get(COOKIE, "")
    if len(token) != 43:
        return None
    engine = pinned_engine_configuration()
    if not engine:
        return None
    # Domain separation from local/child receipts and all other guardian sessions.
    secret = hmac.new(key.encode("ascii"), b"sfb-private-source-asr-v1\0" + token.encode(), "sha256").hexdigest()
    return engine[0], engine[1], secret


def require(request):
    config = configuration(request)
    if not config:
        raise HTTPException(503, "Private original speech preparation is not enabled for this request.")
    return config


def check_current(request, guardian, fid, config):
    if guardian(request) != fid or configuration(request) != config:
        raise HTTPException(403, "Private original speech authorization changed; review again.")


def reserve(database, fid, duration_ms):
    # Count each expensive attempt (transcribe, exact preview, exact review).
    # Failed or busy calls still count, and no source/audio/text is retained.
    if type(duration_ms) is not int or not 100 <= duration_ms <= 90000:
        raise HTTPException(422, "Private original speech requires a bounded selected window.")
    with database.transaction() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (BUDGET_LOCK,))
        db.execute("DELETE FROM family_source_asr_attempts WHERE attempted_at<=now()-interval '24 hours'")
        counts = db.execute("""SELECT count(*) AS total, count(*) FILTER (WHERE family_id=%s) AS own,
            coalesce(sum(duration_ms),0) AS total_ms,
            coalesce(sum(duration_ms) FILTER (WHERE family_id=%s),0) AS own_ms
            FROM family_source_asr_attempts""", (fid, fid)).fetchone()
        if (counts["own"] >= FAMILY_ATTEMPTS or counts["total"] >= PILOT_ATTEMPTS
                or counts["own_ms"] + duration_ms > FAMILY_MS or counts["total_ms"] + duration_ms > PILOT_MS):
            raise HTTPException(429, "Private original speech daily processing limit reached. Try later.")
        db.execute("INSERT INTO family_source_asr_attempts(family_id,duration_ms) VALUES (%s,%s)", (fid, duration_ms))


@contextmanager
def work_slot(database):
    with database.transaction() as db:
        if not db.execute("SELECT pg_try_advisory_xact_lock(%s) AS acquired", (WORK_LOCK,)).fetchone()["acquired"]:
            raise HTTPException(429, "Another private source speech operation is in progress.")
        yield
