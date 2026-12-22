"""Study for Baby API with immutable course revisions and durable PostgreSQL sessions."""
import hmac
import os
import secrets
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from curriculum import validate_course_template
from domain import Attempt, Publish
from store import COURSE_ID, PostgreSQL
from studio import (CourseID, PreviewRequest, PublishSnapshot, Rehearse, make_receipt,
                    read_receipt, simulate)


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    course_id: CourseID = COURSE_ID


def cookie_name(sid):
    return "sfb_classroom_" + str(sid).replace("-", "")


def classroom_path(sid):
    return f"/api/classrooms/{sid}"


def create_app(store=None):
    database = store if store is not None else PostgreSQL()
    app = FastAPI(title="Study for Baby")

    @app.middleware("http")
    async def no_cache(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(psycopg.Error)
    def database_error(_request, _error):
        return JSONResponse(status_code=503, content={"detail": "Classroom database unavailable."})

    def require_editor(x_editor_key: str | None = Header(default=None)):
        expected = os.getenv("STUDY_EDITOR_KEY", "")
        if len(expected) < 24:
            raise HTTPException(503, "Studio is disabled until an editor key is configured.")
        if not x_editor_key or not hmac.compare_digest(expected.encode(), x_editor_key.encode()):
            raise HTTPException(401, "Invalid editor key.")
        return expected

    @app.get("/api/health")
    def health():
        database.health()
        return {"status": "ok"}

    @app.get("/api/courses")
    def courses():
        return database.catalog()

    @app.post("/api/classrooms", status_code=201)
    def start(request: Request, response: Response, body: Start | None = None):
        token = secrets.token_urlsafe(32)
        room = database.start(body.course_id if body else COURSE_ID, token)
        sid = room["session_id"]
        response.set_cookie(cookie_name(sid), token, path=classroom_path(sid), max_age=86400,
                            httponly=True, samesite="lax",
                            secure=request.url.scheme == "https" or os.getenv("STUDY_SECURE_COOKIE") == "1")
        return room

    @app.get("/api/classrooms/{sid}")
    def get_classroom(sid: UUID, request: Request):
        return database.restore(sid, request.cookies.get(cookie_name(sid)))

    @app.post("/api/classrooms/{sid}/events")
    def apply(sid: UUID, event: Attempt, request: Request):
        return database.submit(sid, event, request.cookies.get(cookie_name(sid)))

    @app.get("/api/studio/course", dependencies=[Depends(require_editor)])
    def active_course():
        return database.health()

    @app.post("/api/studio/course/publish", dependencies=[Depends(require_editor)])
    def publish(body: Publish):
        return database.publish(body.expected_version, body.prompt, body.flow)

    @app.get("/api/studio/templates", dependencies=[Depends(require_editor)])
    def templates():
        return database.templates()

    @app.post("/api/studio/preview")
    def preview(body: PreviewRequest, key: str = Depends(require_editor)):
        validate_course_template(body.course_id, body.draft)
        database.require_revision(body.course_id, body.expected_version)
        return {"preview_token": make_receipt(key, body), "room": simulate(body, [])}

    @app.post("/api/studio/rehearse")
    def rehearsal(body: Rehearse, key: str = Depends(require_editor)):
        return simulate(read_receipt(key, body.preview_token), body.history)

    @app.post("/api/studio/publish")
    def publish_snapshot(body: PublishSnapshot, key: str = Depends(require_editor)):
        snapshot = read_receipt(key, body.preview_token)
        return database.publish_snapshot(snapshot.course_id, snapshot.expected_version, snapshot.draft)

    return app


app = create_app()
