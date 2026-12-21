"""S04 preview API. Session storage is intentionally process-local."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI(title="Study for Baby · S04")
COURSE = json.loads(Path(__file__).with_name("course.json").read_text(encoding="utf-8"))
sessions = {}
lock = Lock()


class Attempt(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID
    step_id: Literal["S04"]
    kind: Literal["vision", "picture", "camera_unavailable", "timeout"]
    choice: Literal["ball", "other"] | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.post("/api/classrooms", status_code=201)
def start():
    sid = uuid4()
    with lock:
        now = datetime.now(timezone.utc)
        for key, record in list(sessions.items()):
            if record["expires_at"] <= now:
                del sessions[key]
        if len(sessions) >= 200:
            raise HTTPException(503, "Demo classroom capacity reached.")
        sessions[sid] = {
            "course": dict(COURSE), "phase": "vision", "last_result": None, "events": {},
            "expires_at": now + timedelta(hours=1),
        }
        return snapshot(sid, sessions[sid])


def get_session(sid):
    record = sessions.get(sid)
    if record is None or record["expires_at"] <= datetime.now(timezone.utc):
        raise HTTPException(404, "Classroom expired or missing.")
    return record


def snapshot(sid, record):
    return {
        "session_id": str(sid), "course": record["course"],
        "phase": record["phase"], "result": record["last_result"],
    }


@app.get("/api/classrooms/{sid}")
def get_classroom(sid: UUID):
    with lock:
        return snapshot(sid, get_session(sid))


@app.post("/api/classrooms/{sid}/events")
def apply(sid: UUID, event: Attempt):
    with lock:
        record = get_session(sid)
        previous = record["events"].get(event.event_id)
        if previous:
            if previous[0] != event:
                raise HTTPException(409, "Event ID already used with a different payload.")
            # Return current state so a replay cannot rewind a newer transition.
            return snapshot(sid, record)
        phase = record["phase"]
        if phase == "done" or (event.kind == "picture") != (phase == "picture"):
            raise HTTPException(409, "Event does not match the active classroom phase.")
        if event.kind == "vision":
            if event.confidence is None or event.choice is None:
                raise HTTPException(422, "Vision requires confidence and category.")
            if event.confidence < .65:
                result, phase = "vision_uncertain", "picture"
            elif event.choice == "ball":
                result, phase = "physical_correct", "done"
            else:
                result, phase = "other_object", "picture"
        elif event.kind == "picture":
            if event.choice is None:
                raise HTTPException(422, "Picture requires a choice.")
            result, phase = ("picture_correct" if event.choice == "ball" else "picture_other"), "done"
        else:
            result, phase = event.kind, "picture"
        record.update(phase=phase, last_result=result)
        record["events"][event.event_id] = (event,)
        return snapshot(sid, record)
