"""Opt-in private pilot staff identities, independently issued by the DB operator."""
import hashlib
import hmac
import os
import re
import secrets
from uuid import uuid4

from fastapi import HTTPException

EDITOR_COOKIE="__Secure-sfb-named-editor"
REVIEWER_COOKIE="__Secure-sfb-named-reviewer"
COOKIE_BY_ROLE={"editor":EDITOR_COOKIE,"reviewer":REVIEWER_COOKIE}
PATH_BY_ROLE={"editor":"/api/studio","reviewer":"/api/reviewer"}
TOKEN=re.compile(r"[A-Za-z0-9_-]{43}\Z")


def enabled():
    return os.getenv("STUDY_PILOT_NAMED_STAFF")=="1"


def token_hash(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def valid_token(token):
    return isinstance(token,str) and TOKEN.fullmatch(token) is not None


def issue(database,role,alias):
    """Operator-only issuance. The key is returned exactly once; no HTTP issuance route."""
    alias=alias.strip()
    if role not in COOKIE_BY_ROLE or not 1<=len(alias)<=60 or any(not c.isprintable() for c in alias):
        raise ValueError("Use an editor/reviewer role and a printable, distinct staff alias.")
    secret=secrets.token_urlsafe(32)
    with database.transaction() as db:
        row=db.execute("""INSERT INTO staff_accounts(id,alias,role,credential_hash)
            VALUES (%s,%s,%s,%s) RETURNING id,alias,role,created_at""",
            (uuid4(),alias,role,token_hash(secret))).fetchone()
    return {**row,"credential":secret}


def list_accounts(database):
    with database.transaction() as db:
        return db.execute("""SELECT id,alias,role,created_at,revoked_at FROM staff_accounts
            ORDER BY created_at,id""").fetchall()


def revoke(database,staff_id):
    # Lock the account first, as session login and review mutations do.
    with database.transaction() as db:
        row=db.execute("""UPDATE staff_accounts SET revoked_at=COALESCE(revoked_at,now())
            WHERE id=%s RETURNING id,alias,role,revoked_at""",(staff_id,)).fetchone()
        if row:
            db.execute("DELETE FROM staff_sessions WHERE staff_id=%s",(staff_id,))
        return row


def login(database,role,credential):
    if not valid_token(credential):
        raise HTTPException(401,"Invalid staff credential.")
    token=secrets.token_urlsafe(32)
    with database.transaction() as db:
        actor=db.execute("""SELECT id,alias,role FROM staff_accounts
            WHERE credential_hash=%s AND role=%s AND revoked_at IS NULL FOR SHARE""",
            (token_hash(credential),role)).fetchone()
        if not actor:
            raise HTTPException(401,"Invalid staff credential.")
        db.execute("DELETE FROM staff_sessions WHERE expires_at<=now()")
        db.execute("""INSERT INTO staff_sessions(token_hash,staff_id,expires_at)
            VALUES (%s,%s,now()+interval '8 hours')""",(token_hash(token),actor["id"]))
    return actor,token


def session_in_transaction(db,role,token,*,lock=False):
    if not valid_token(token):
        return None
    # Acquire the account share lock first (same order as revocation), then
    # the session share lock. A concurrent logout before the second query
    # is observed and rejected; after it, the audit mutation linearizes first.
    hashed=token_hash(token)
    suffix=" FOR SHARE OF a" if lock else ""
    actor=db.execute("""SELECT a.id,a.alias,a.role FROM staff_sessions s
        JOIN staff_accounts a ON a.id=s.staff_id
        WHERE s.token_hash=%s AND s.expires_at>now() AND a.revoked_at IS NULL
          AND a.role=%s"""+suffix,(hashed,role)).fetchone()
    if actor and lock and not db.execute("""SELECT 1 FROM staff_sessions
        WHERE token_hash=%s AND staff_id=%s AND expires_at>now() FOR SHARE""",(hashed,actor["id"])).fetchone():
        return None
    return actor


def session(database,role,token):
    with database.transaction() as db:
        return session_in_transaction(db,role,token)


def require_locked(db,role,token,expected_id):
    actor=session_in_transaction(db,role,token,lock=True)
    if not actor or actor["id"]!=expected_id:
        raise HTTPException(401,"Staff session expired or revoked.")
    return actor["id"]


def logout(database,role,token):
    if not valid_token(token):
        return
    with database.transaction() as db:
        db.execute("""DELETE FROM staff_sessions s USING staff_accounts a
            WHERE s.staff_id=a.id AND a.role=%s AND s.token_hash=%s""",(role,token_hash(token)))


def exact_https(request,origin):
    return request.url.scheme=="https" and ("https://"+request.url.netloc)==origin


def require_https(request,origin):
    if not exact_https(request,origin):
        raise HTTPException(403,"Use the configured HTTPS site.")


def set_cookie(response,role,token):
    response.set_cookie(COOKIE_BY_ROLE[role],token,path=PATH_BY_ROLE[role],
        max_age=28800,secure=True,httponly=True,samesite="strict")


def clear_cookie(response,role):
    response.delete_cookie(COOKIE_BY_ROLE[role],path=PATH_BY_ROLE[role],
        secure=True,httponly=True,samesite="strict")


def preview_key(signing_secret,actor_id):
    # A receipt from one editor is never replayable by another role/account.
    return hmac.new(signing_secret.encode(),("named-staff-preview-v1:"+str(actor_id)).encode(),
        hashlib.sha256).hexdigest()
