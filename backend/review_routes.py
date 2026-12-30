"""Independent review of immutable preview snapshots and staged releases."""
import hmac
import os
import secrets
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from curriculum import Draft, validate_course_template
from domain import Attempt
from studio import PreviewToken, read_receipt, simulate


class ReviewSubmit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_token: PreviewToken
    history: list[Attempt] = Field(max_length=40)


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["approved","rejected"]
    note: str = Field(min_length=1,max_length=500)


class Channel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: Literal["test","gray","formal"]


def install_reviews(app,database,require_editor):
    teacher=APIRouter(prefix="/api/studio/reviews",dependencies=[Depends(require_editor)])
    reviewer=APIRouter(prefix="/api/reviewer")

    def require_reviewer(x_reviewer_key: str | None=Header(default=None)):
        expected=os.getenv("STUDY_REVIEWER_KEY","")
        if len(expected)<24:
            raise HTTPException(503,"Reviewer is not configured.")
        if not x_reviewer_key or not hmac.compare_digest(x_reviewer_key.encode(),expected.encode()):
            raise HTTPException(401,"Wrong reviewer key.")

    @teacher.get("/status")
    def capability():
        return {"required":os.getenv("STUDY_REQUIRE_REVIEW")=="1","configured":len(os.getenv("STUDY_REVIEWER_KEY",""))>=24}

    @teacher.post("",status_code=201)
    def submit(body:ReviewSubmit,key: str=Depends(require_editor)):
        snapshot=read_receipt(key,body.preview_token)
        result=simulate(snapshot,body.history)
        if result["phase"]!="done":
            raise HTTPException(422,"Finish a rehearsal before requesting review.")
        validate_course_template(snapshot.course_id,snapshot.draft)
        with database.transaction() as db:
            database._lock_course(db,snapshot.course_id)
            database._check_revision(database._active(db,snapshot.course_id),snapshot.expected_version)
            if snapshot.preparation_id:
                found=db.execute("SELECT 1 FROM knowledge_preparations WHERE id=%s AND course_id=%s",
                    (snapshot.preparation_id,snapshot.course_id)).fetchone()
                if not found: raise HTTPException(422,"Preparation does not belong to course.")
            return db.execute("""INSERT INTO course_reviews(id,course_id,base_version,draft,preparation_id,rehearsal)
                VALUES (%s,%s,%s,%s,%s,%s) RETURNING id,course_id,status,created_at""",
                (uuid4(),snapshot.course_id,snapshot.expected_version,Jsonb(snapshot.draft.model_dump(mode="json")),
                snapshot.preparation_id,Jsonb(result["evidence"]))).fetchone()

    def list_reviews():
        with database.transaction() as db:
            return {"reviews":db.execute("""SELECT r.*,
                COALESCE((SELECT paused FROM active_courses WHERE course_id=r.course_id),false) AS course_paused,
                COALESCE((SELECT jsonb_agg(jsonb_build_object('channel',channel,'version',version)
                ORDER BY created_at) FROM course_review_releases WHERE review_id=r.id),'[]'::jsonb) AS releases
                FROM course_reviews r ORDER BY created_at DESC LIMIT 100""").fetchall()}

    @teacher.get("")
    def teacher_list():
        return list_reviews()

    @reviewer.get("/reviews",dependencies=[Depends(require_reviewer)])
    def queue():
        return list_reviews()

    @reviewer.post("/reviews/{review_id}/decision",dependencies=[Depends(require_reviewer)])
    def decide(review_id:UUID,body:Decision):
        if not body.note.strip():raise HTTPException(422,"Review note required.")
        with database.transaction() as db:
            row=db.execute("""UPDATE course_reviews SET status=%s,review_note=%s,reviewed_at=now()
                WHERE id=%s AND status='pending' RETURNING id,status""",
                (body.status,body.note,review_id)).fetchone()
            if not row:raise HTTPException(409,"Review already decided or missing.")
            return row

    @reviewer.post("/reviews/{review_id}/release",dependencies=[Depends(require_reviewer)])
    def release(review_id:UUID,body:Channel):
        return database.release_review(review_id,body.channel)

    @teacher.post("/{review_id}/invite")
    def invite(review_id:UUID,body:Channel):
        if body.channel=="formal":
            raise HTTPException(422,"Use normal classroom entry for formal release.")
        with database.transaction() as db:
            release=db.execute("""SELECT course_id,version FROM course_review_releases WHERE review_id=%s AND channel=%s""",
                (review_id,body.channel)).fetchone()
            if not release:raise HTTPException(404,"Release this channel first.")
        return database.create_invitation(release["course_id"],secrets.token_urlsafe(32),release_version=release["version"])

    app.include_router(teacher)
    app.include_router(reviewer)
