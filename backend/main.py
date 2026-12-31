"""Study for Baby API with immutable course revisions and durable PostgreSQL sessions."""
import hmac
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

import ai_draft
import staff_identity as staff
from curriculum import Draft, validate_course_template
from domain import Attempt, Publish
from store import COURSE_ID, PostgreSQL
from studio import (CourseID, PreviewRequest, PublishSnapshot, Rehearse, make_receipt,
                    read_receipt, simulate)
from studio_routes_audit import audit_routes


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: CourseID = COURSE_ID
    invitation: str | None = Field(default=None, min_length=40, max_length=80)
    opening_proof: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=256)


class Invite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: CourseID
    expected_version: int | None = Field(default=None,ge=1)


class SavedDraft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    revision: int = Field(ge=0)
    base_version: int = Field(ge=0)
    draft: Draft


class AiDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: CourseID
    objective: str = Field(min_length=1, max_length=300)


class PauseRelease(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    paused: bool


class RepublishRelease(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    source_version: int = Field(ge=1)


STUDIO_COOKIE = "__Secure-sfb-studio"
LOCAL_STUDIO_COOKIE = "sfb-local-studio"


def cookie_name(sid):
    return "sfb_classroom_" + str(sid).replace("-", "")


def classroom_path(sid):
    return f"/api/classrooms/{sid}"


def create_app(store=None):
    database = store if store is not None else PostgreSQL()
    pilot = os.getenv("STUDY_PILOT_MODE") == "1"
    origin = os.getenv("STUDY_PUBLIC_ORIGIN", "")
    named=staff.enabled()
    if named and (not pilot or os.getenv("STUDY_REQUIRE_REVIEW")!="1"):
        raise RuntimeError("Named staff require an HTTPS pilot with independent review enabled.")
    if pilot:
        parsed = urlsplit(origin)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.path or parsed.query or parsed.fragment or origin != f"https://{parsed.netloc}"):
            raise RuntimeError("Set STUDY_PUBLIC_ORIGIN to an HTTPS origin without a trailing slash.")
        if not os.getenv("STUDY_DATABASE_URL") and store is None:
            raise RuntimeError("Set STUDY_DATABASE_URL to an independent pilot database.")
        if len(os.getenv("STUDY_EDITOR_KEY", "")) < 32:
            raise RuntimeError("Set a randomly generated STUDY_EDITOR_KEY of at least 32 characters.")
    import private_speech
    app = FastAPI(title="Study for Baby", docs_url=None if pilot else "/docs",
                  redoc_url=None if pilot else "/redoc", openapi_url=None if pilot else "/openapi.json")

    @app.middleware("http")
    async def no_cache(request: Request, call_next):
        if (pilot and request.url.path.startswith("/api/") and request.method not in {"GET", "HEAD", "OPTIONS"}
                and request.headers.get("Origin") != origin):
            response = JSONResponse(status_code=403, content={"detail": "Use the configured HTTPS site."})
        else:
            response = await call_next(request)
        if pilot:
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["X-Frame-Options"] = "DENY"
            microphone=(private_speech.enabled_for(request) if private_speech.requested()
                        else bool(os.getenv("STUDY_MEDIA_SPEECH_URL")))
            response.headers["Permissions-Policy"] = "camera=(self), microphone=(self)" if microphone else "camera=(self), microphone=()"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(psycopg.Error)
    def database_error(_request, _error):
        return JSONResponse(status_code=503, content={"detail": "Classroom database unavailable."})

    def require_editor(request: Request, x_editor_key: str | None = Header(default=None)):
        expected = os.getenv("STUDY_EDITOR_KEY", "")
        if len(expected) < 24:
            raise HTTPException(503, "Studio is disabled until an editor key is configured.")
        if named:
            staff.require_https(request,origin)
            token=request.cookies.get(staff.EDITOR_COOKIE)
            actor=staff.session(database,"editor",token)
            if not actor:
                raise HTTPException(401,"Sign in with an individual editor credential.")
            request.state.staff_actor=actor
            return staff.preview_key(expected,actor["id"])
        cookie = STUDIO_COOKIE if pilot else LOCAL_STUDIO_COOKIE
        token = request.cookies.get(cookie)
        # The local loopback interface supports a persistent teacher session too.
        # Header credentials remain supported only for legacy local scripts and tests.
        if not pilot and x_editor_key and hmac.compare_digest(expected.encode(), x_editor_key.encode()):
            return expected
        if token and database.studio_authorized(token):
            if request.method not in {"GET","HEAD","OPTIONS"}:
                allowed_origin = origin if pilot else f"{request.url.scheme}://{request.url.netloc}"
                supplied_origin = request.headers.get("Origin")
                if supplied_origin != allowed_origin:
                    raise HTTPException(403, "Use the same-origin Studio session.")
            return expected
        raise HTTPException(401, "Sign in to Studio.")

    @app.get("/api/health")
    def health():
        database.health()
        return {"status": "ok"}

    @app.get("/api/courses")
    def courses():
        return database.catalog()

    @app.post("/api/classrooms", status_code=201)
    def start(request: Request, response: Response, body: Start | None = None):
        recoverable=bool(body and body.opening_proof)
        if recoverable and not body.invitation:
            raise HTTPException(422,"An opening proof requires a classroom invitation.")
        token=(database.invitation_browser_token(body.course_id,body.invitation,body.opening_proof)
               if recoverable else secrets.token_urlsafe(32))
        room = database.start(body.course_id if body else COURSE_ID, token,
                              body.invitation if body else None, require_invitation=pilot,
                              recover_invitation=recoverable)
        sid = room["session_id"]
        response.set_cookie(cookie_name(sid), token, path=classroom_path(sid), max_age=86400,
                            httponly=True, samesite="lax",
                            secure=pilot or request.url.scheme == "https" or os.getenv("STUDY_SECURE_COOKIE") == "1")
        return room

    @app.get("/api/classrooms/{sid}")
    def get_classroom(sid: UUID, request: Request):
        return database.restore(sid, request.cookies.get(cookie_name(sid)), require_browser_token=pilot)

    @app.post("/api/classrooms/{sid}/events")
    def apply(sid: UUID, event: Attempt, request: Request):
        return database.submit(sid, event, request.cookies.get(cookie_name(sid)), require_browser_token=pilot)

    @app.get("/api/studio/session")
    def studio_session(request: Request):
        if named:
            staff.require_https(request,origin)
            actor=staff.session(database,"editor",request.cookies.get(staff.EDITOR_COOKIE))
            return {"pilot":pilot,"named_staff":True,"authenticated":bool(actor),**({"actor":actor} if actor else {})}
        return {"pilot": pilot, "authenticated": database.studio_authorized(
                request.cookies.get(STUDIO_COOKIE if pilot else LOCAL_STUDIO_COOKIE))}

    @app.post("/api/studio/login")
    def studio_login(body: Login, response: Response, request: Request):
        expected = os.getenv("STUDY_EDITOR_KEY","")
        if len(expected)<24:
            raise HTTPException(503,"Studio is not configured.")
        allowed_origin=origin if pilot else f"{request.url.scheme}://{request.url.netloc}"
        if request.headers.get("Origin") not in (None,allowed_origin):
            raise HTTPException(403,"Use the same-origin Studio session.")
        if named:
            staff.require_https(request,origin)
            actor,token=staff.login(database,"editor",body.key)
            staff.set_cookie(response,"editor",token)
            return {"authenticated":True,"actor":actor}
        if not hmac.compare_digest(body.key.encode(), expected.encode()):
            raise HTTPException(401, "Invalid editor key.")
        token = secrets.token_urlsafe(32)
        database.studio_login(token)
        response.set_cookie(STUDIO_COOKIE if pilot else LOCAL_STUDIO_COOKIE, token, path="/api/studio", max_age=28800,
                            secure=pilot, httponly=True, samesite="strict")
        return {"authenticated": True}

    @app.delete("/api/studio/login")
    def studio_logout(request: Request, response: Response):
        if named:
            staff.require_https(request,origin)
            staff.logout(database,"editor",request.cookies.get(staff.EDITOR_COOKIE))
            staff.clear_cookie(response,"editor")
            return {"authenticated":False}
        cookie=STUDIO_COOKIE if pilot else LOCAL_STUDIO_COOKIE
        allowed_origin=origin if pilot else f"{request.url.scheme}://{request.url.netloc}"
        if request.cookies.get(cookie) and request.headers.get("Origin")!=allowed_origin:
            raise HTTPException(403,"Use the same-origin Studio session.")
        database.studio_logout(request.cookies.get(cookie))
        response.delete_cookie(cookie, path="/api/studio", secure=pilot, httponly=True, samesite="strict")
        return {"authenticated": False}

    @app.post("/api/studio/invitations", status_code=201, dependencies=[Depends(require_editor)])
    def invite(body: Invite):
        if not pilot:
            raise HTTPException(404, "Pilot invitations are disabled.")
        return database.create_invitation(body.course_id,secrets.token_urlsafe(32),expected_version=body.expected_version)

    @app.get("/api/studio/reports", dependencies=[Depends(require_editor)])
    def reports():
        return database.reports()

    @app.get("/api/studio/ai-drafts", dependencies=[Depends(require_editor)])
    def ai_capability():
        return {"enabled": pilot and ai_draft.available()}

    @app.post("/api/studio/ai-drafts", dependencies=[Depends(require_editor)])
    def generate_ai_draft(body: AiDraftRequest):
        if not pilot:
            raise HTTPException(404, "AI draft generation is not enabled for this environment.")
        objective = body.objective.strip()
        if not objective:
            raise HTTPException(422, "A teaching objective is required.")
        database.require_revision(body.course_id, 0)
        return {"draft": ai_draft.generate(body.course_id, objective)}

    @app.get("/api/studio/drafts/{course_id}", dependencies=[Depends(require_editor)])
    def get_draft(course_id: CourseID):
        return database.get_draft(course_id)

    @app.put("/api/studio/drafts/{course_id}", dependencies=[Depends(require_editor)])
    def save_draft(course_id: CourseID, body: SavedDraft):
        return database.save_draft(course_id, body.base_version, body.revision, body.draft.model_dump(mode="json"))

    @app.get("/api/studio/releases/{course_id}", dependencies=[Depends(require_editor)])
    def versions(course_id: CourseID):
        return {"versions": database.versions(course_id)}

    @app.post("/api/studio/releases/{course_id}/pause", dependencies=[Depends(require_editor)])
    def pause(course_id: CourseID, body: PauseRelease):
        return database.set_paused(course_id, body.expected_version, body.paused)

    @app.post("/api/studio/releases/{course_id}/republish", dependencies=[Depends(require_editor)])
    def republish(course_id: CourseID, body: RepublishRelease):
        if named or os.getenv("STUDY_REQUIRE_REVIEW")=="1":
            raise HTTPException(409,"Submit the rehearsed draft for independent review.")
        return database.republish(course_id, body.expected_version, body.source_version)

    @app.get("/api/studio/course", dependencies=[Depends(require_editor)])
    def active_course():
        return database.health()

    @app.post("/api/studio/course/publish", dependencies=[Depends(require_editor)])
    def publish(body: Publish):
        if named or os.getenv("STUDY_REQUIRE_REVIEW")=="1":
            raise HTTPException(409,"Submit the rehearsed draft for independent review.")
        return database.publish(body.expected_version, body.prompt, body.flow)

    @app.get("/api/studio/templates", dependencies=[Depends(require_editor)])
    def templates():
        return database.templates()

    @app.post("/api/studio/preview")
    def preview(body: PreviewRequest, key: str = Depends(require_editor)):
        validate_course_template(body.course_id, body.draft)
        database.require_revision(body.course_id, body.expected_version)
        return {"preview_token": make_receipt(key, body), "room": simulate(body, []),
                "route_audit": audit_routes(body.draft)}

    @app.post("/api/studio/rehearse")
    def rehearsal(body: Rehearse, key: str = Depends(require_editor)):
        return simulate(read_receipt(key, body.preview_token), body.history)

    @app.post("/api/studio/publish")
    def publish_snapshot(body: PublishSnapshot, key: str = Depends(require_editor)):
        if named or os.getenv("STUDY_REQUIRE_REVIEW")=="1":
            raise HTTPException(409,"Submit the rehearsed draft for independent review.")
        snapshot = read_receipt(key, body.preview_token)
        return database.publish_snapshot(snapshot.course_id, snapshot.expected_version, snapshot.draft, snapshot.preparation_id)

    from knowledge_routes import install_knowledge
    install_knowledge(app,database,require_editor)

    from family import install_family
    install_family(app,database,require_editor,pilot)
    from family_narration import install_family_narration
    install_family_narration(app,database,cookie_name)
    from open_reading import install_open_reader
    install_open_reader(app,database,cookie_name)
    from family_media import install_classroom_media
    install_classroom_media(app,database,cookie_name)
    from review_routes import install_reviews
    install_reviews(app,database,require_editor,named=named,origin=origin)
    from assets import install_assets
    install_assets(app,database,require_editor,cookie_name)
    from media_runtime import install_media
    def guardian_media_allowed(sid,request,kind):
        with database.transaction() as db:
            return db.execute("""SELECT 1 FROM classrooms c JOIN learners l ON c.learner_id=l.id
                WHERE c.session_id=%s AND (CASE WHEN %s='private_speech' THEN l.private_speech_consent
                    WHEN %s='local_speech' THEN l.local_speech_consent
                    WHEN %s='choice_speech' THEN l.choice_speech_consent
                    WHEN %s='private_choice_speech' THEN l.private_choice_speech_consent ELSE l.media_consent END)
                AND l.consent_at IS NOT NULL AND c.expires_at>now()""",(sid,kind,kind,kind,kind)).fetchone() is not None
    install_media(app,database,cookie_name,guardian_media_allowed)
    from teacher_dialogue import install_dialogue
    install_dialogue(app,database,cookie_name,guardian_media_allowed)

    from analytics import install_analytics
    install_analytics(app,database,require_editor)

    from admin_status import install_admin_status
    install_admin_status(app,database,require_editor,pilot)

    static_path = os.getenv("STUDY_WEB_ROOT")
    if static_path:
        root = Path(static_path)
        if not (root / "index.html").is_file():
            raise RuntimeError("STUDY_WEB_ROOT must point to a built React frontend.")
        app.mount("/", StaticFiles(directory=root, html=True), name="frontend")
    return app


app = create_app()
