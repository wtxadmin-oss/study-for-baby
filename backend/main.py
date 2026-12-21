"""S04 API with immutable course revisions and durable PostgreSQL sessions."""
import hmac
import os
from uuid import UUID

import psycopg
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

from domain import Attempt, Publish
from store import PostgreSQL


def create_app(store=None):
    database = store if store is not None else PostgreSQL()
    app = FastAPI(title="Study for Baby · S04")

    @app.exception_handler(psycopg.Error)
    def database_error(_request, _error):
        # Database connection details and driver errors never go to the browser.
        return JSONResponse(status_code=503, content={"detail": "Classroom database unavailable."})

    def require_editor(x_editor_key: str | None = Header(default=None)):
        expected = os.getenv("STUDY_EDITOR_KEY", "")
        if len(expected) < 24:
            raise HTTPException(503, "Studio is disabled until an editor key is configured.")
        if not x_editor_key or not hmac.compare_digest(expected.encode(), x_editor_key.encode()):
            raise HTTPException(401, "Invalid editor key.")

    @app.get("/api/health")
    def health():
        database.health()
        return {"status": "ok"}

    @app.post("/api/classrooms", status_code=201)
    def start():
        return database.start()

    @app.get("/api/classrooms/{sid}")
    def get_classroom(sid: UUID):
        return database.restore(sid)

    @app.post("/api/classrooms/{sid}/events")
    def apply(sid: UUID, event: Attempt):
        return database.submit(sid, event)

    @app.get("/api/studio/course", dependencies=[Depends(require_editor)])
    def active_course():
        return database.health()

    @app.post("/api/studio/course/publish", dependencies=[Depends(require_editor)])
    def publish(body: Publish):
        return database.publish(body.expected_version, body.prompt, body.flow)

    return app


app = create_app()
