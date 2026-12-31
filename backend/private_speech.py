"""Explicit private HTTPS pilot, separate guardian consent + one-use speech ticket.

The app is behind a private reverse proxy which overwrites the edge credential.
The child room cookie and the guardian's path-scoped session are both required.
"""
from hashlib import sha256
import hmac
import os
import re
import secrets
from urllib.parse import urlsplit

from fastapi import HTTPException
from curriculum import definition,activity_view
import local_classroom_speech as speech


def digest(value):
    return sha256(value.encode("utf-8")).hexdigest()


def requested():
    return os.getenv("STUDY_PILOT_MODE")=="1" and os.getenv("STUDY_PILOT_PRIVATE_LOCAL_ASR")=="1"


def edge_allowed(request):
    if not requested():
        return False
    origin=os.getenv("STUDY_PUBLIC_ORIGIN","")
    try:
        parsed=urlsplit(origin)
    except ValueError:
        return False
    key=os.getenv("SFB_PRIVATE_ASR_EDGE_KEY","")
    supplied=request.headers.getlist("x-sfb-private-asr-edge")
    return bool(parsed.scheme=="https" and parsed.hostname and
        not (parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment) and
        origin=="https://"+request.url.netloc and request.url.scheme in {"https","wss"} and
        re.fullmatch(r"[A-Za-z0-9_-]{43,128}",key) and key!=os.getenv("SFB_PRIVATE_SOURCE_ASR_EDGE_KEY","") and len(supplied)==1 and
        hmac.compare_digest(supplied[0].encode("utf-8"),key.encode("ascii")))


def enabled_for(request):
    return edge_allowed(request) and bool(speech.private_configured())


def choice_activity(activity):
    options=activity.get("options") or []
    return (activity.get("kind") in {"comprehension","exercise"}
            and len(options)>=2 and len({o["id"] for o in options})==len(options)
            and all(o.get("label") and o["label"].strip() for o in options))


def ticket_scope(choice):
    # Internal boolean selected by the endpoint, never supplied by the client.
    return ("private_choice_speech_tickets","private_choice_speech_consent") if choice else (
        "private_speech_tickets","private_speech_consent")


def issue_ticket(database,sid,activity_id,fid,guardian_cookie,*,choice=False):
    """The guardian cookie is only sent under /api/family. Link its active
    session to the exact room cookie hash; do not widen either cookie path."""
    table,grant=ticket_scope(choice)
    guardian_hash=digest(guardian_cookie)
    token=secrets.token_urlsafe(32)
    with database.transaction() as db:
        row=db.execute(f"""SELECT c.browser_token_hash,v.* FROM classrooms c
            JOIN course_versions v USING(course_id,version)
            JOIN learners l ON l.id=c.learner_id JOIN family_sessions fs ON fs.family_id=l.family_id
            WHERE c.session_id=%s AND c.phase=%s AND c.expires_at>now()
              AND c.browser_token_hash IS NOT NULL AND fs.token_hash=%s AND fs.expires_at>now()
              AND l.family_id=%s AND l.consent_at IS NOT NULL AND l.{grant}
            FOR UPDATE OF c FOR SHARE OF l,fs""",(sid,activity_id,guardian_hash,fid)).fetchone()
        if not row:
            raise HTTPException(403,"Private speech requires an authorized current family classroom.")
        activity=activity_view(definition(row),activity_id)
        if choice:
            from family_caption import timed_checks
            source=database._family_source(db,row)
            missing=(activity_id in timed_checks(source) and not db.execute(
                "SELECT 1 FROM classroom_events WHERE session_id=%s AND stage='w-original-media' AND result='media_viewed'",
                (sid,)).fetchone())
            eligible=choice_activity(activity) and not missing
        else:
            eligible=activity.get("kind") in {"speaking","reading","workbook","pupil_activity"}
        if activity.get("id")!=activity_id or not eligible:
            raise HTTPException(403,"Private speech requires a current eligible activity.")
        db.execute(f"DELETE FROM {table} WHERE expires_at<=now()")
        db.execute(f"""INSERT INTO {table}(session_id,ticket_hash,guardian_session_hash,browser_token_hash,activity_id,expires_at)
            VALUES (%s,%s,%s,%s,%s,now()+interval '2 minutes')
            ON CONFLICT(session_id) DO UPDATE SET ticket_hash=EXCLUDED.ticket_hash,
            guardian_session_hash=EXCLUDED.guardian_session_hash,browser_token_hash=EXCLUDED.browser_token_hash,
            activity_id=EXCLUDED.activity_id,expires_at=EXCLUDED.expires_at""",
            (sid,digest(token),guardian_hash,row["browser_token_hash"],activity_id))
    return {"ticket":token}


def consume_ticket(database,sid,activity_id,token,browser_cookie,*,choice=False):
    if not token or not browser_cookie:
        return None
    table,grant=ticket_scope(choice)
    generation=",l.private_choice_speech_generation AS generation" if choice else ",l.private_speech_generation AS generation"
    with database.transaction() as db:
        row=db.execute(f"""DELETE FROM {table} t USING classrooms c,learners l,family_sessions fs
            WHERE t.session_id=%s AND t.ticket_hash=%s AND t.activity_id=%s AND t.expires_at>now()
            AND c.session_id=t.session_id AND c.phase=t.activity_id AND c.expires_at>now()
            AND t.browser_token_hash=%s AND c.browser_token_hash=t.browser_token_hash
            AND l.id=c.learner_id AND l.{grant} AND l.consent_at IS NOT NULL
            AND fs.token_hash=t.guardian_session_hash AND fs.family_id=l.family_id AND fs.expires_at>now()
            RETURNING t.guardian_session_hash{generation}""",
            (sid,digest(token),activity_id,digest(browser_cookie))).fetchone()
    return (row["guardian_session_hash"],row.get("generation")) if row else None


def still_authorized(database,sid,activity_id,authorization,browser_cookie,*,choice=False):
    if not authorization or not browser_cookie:
        return False
    guardian_hash,generation=authorization
    _,grant=ticket_scope(choice)
    revision=" AND l.private_choice_speech_generation=%s" if choice else " AND l.private_speech_generation=%s"
    params=(sid,activity_id,digest(browser_cookie),guardian_hash,generation)
    with database.transaction() as db:
        return db.execute(f"""SELECT 1 FROM classrooms c JOIN learners l ON l.id=c.learner_id
            JOIN family_sessions fs ON fs.family_id=l.family_id
            WHERE c.session_id=%s AND c.phase=%s AND c.expires_at>now() AND c.browser_token_hash=%s
              AND l.{grant} AND l.consent_at IS NOT NULL
              AND fs.token_hash=%s AND fs.expires_at>now(){revision}""",params).fetchone() is not None


def ungraded_revision(database,sid,activity_id,browser_cookie,mode):
    """Revision for the currently authorized room and phase, with no learner
    text, identity or media persisted or returned. Internal mode selects
    the grant; no client can select a different learner or grant."""
    if not browser_cookie or mode not in {"private_server","own_computer"}:
        return None
    grant,generation=("private_speech_consent","private_speech_generation") if mode=="private_server" else (
        "local_speech_consent","local_speech_generation")
    with database.transaction() as db:
        row=db.execute(f"""SELECT l.{generation} AS generation FROM classrooms c
            JOIN learners l ON l.id=c.learner_id
            WHERE c.session_id=%s AND c.phase=%s AND c.expires_at>now()
              AND c.browser_token_hash=%s AND l.consent_at IS NOT NULL AND l.{grant}""",
              (sid,activity_id,digest(browser_cookie))).fetchone()
    return str(row["generation"]) if row else None
