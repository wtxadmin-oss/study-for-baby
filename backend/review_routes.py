"""Independent review of immutable preview snapshots and staged releases."""
import hmac
import os
import secrets
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from psycopg.types.json import Jsonb

from curriculum import Draft, validate_course_template
from domain import Attempt
from studio import PreviewToken, read_receipt, simulate
import staff_identity as staff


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


class ReviewerLogin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1,max_length=256)


def install_reviews(app,database,require_editor,*,named=False,origin=""):
    teacher=APIRouter(prefix="/api/studio/reviews",dependencies=[Depends(require_editor)])
    reviewer=APIRouter(prefix="/api/reviewer")

    def require_reviewer(request:Request,x_reviewer_key: str | None=Header(default=None)):
        if named:
            staff.require_https(request,origin)
            actor=staff.session(database,"reviewer",request.cookies.get(staff.REVIEWER_COOKIE))
            if not actor:
                raise HTTPException(401,"Sign in with an individual reviewer credential.")
            return actor
        expected=os.getenv("STUDY_REVIEWER_KEY","")
        if len(expected)<24:
            raise HTTPException(503,"Reviewer is not configured.")
        if not x_reviewer_key or not hmac.compare_digest(x_reviewer_key.encode(),expected.encode()):
            raise HTTPException(401,"Wrong reviewer key.")

    @reviewer.get("/session")
    def reviewer_session(request:Request):
        if not named:
            return {"named_staff":False,"authenticated":False}
        staff.require_https(request,origin)
        actor=staff.session(database,"reviewer",request.cookies.get(staff.REVIEWER_COOKIE))
        return {"named_staff":True,"authenticated":bool(actor),**({"actor":actor} if actor else {})}

    @reviewer.post("/login")
    def reviewer_login(body:ReviewerLogin,request:Request,response:Response):
        if not named:
            raise HTTPException(404,"Named staff mode is disabled.")
        staff.require_https(request,origin)
        actor,token=staff.login(database,"reviewer",body.key)
        staff.set_cookie(response,"reviewer",token)
        return {"authenticated":True,"actor":actor}

    @reviewer.delete("/login")
    def reviewer_logout(request:Request,response:Response):
        if not named:
            raise HTTPException(404,"Named staff mode is disabled.")
        staff.require_https(request,origin)
        staff.logout(database,"reviewer",request.cookies.get(staff.REVIEWER_COOKIE))
        staff.clear_cookie(response,"reviewer")
        return {"authenticated":False}

    @teacher.get("/status")
    def capability():
        configured=len(os.getenv("STUDY_REVIEWER_KEY",""))>=24
        if named:
            with database.transaction() as db:
                configured=bool(db.execute("SELECT 1 FROM staff_accounts WHERE role='reviewer' AND revoked_at IS NULL LIMIT 1").fetchone())
        return {"required":named or os.getenv("STUDY_REQUIRE_REVIEW")=="1","configured":configured}

    @teacher.post("",status_code=201)
    def submit(body:ReviewSubmit,request:Request,key: str=Depends(require_editor)):
        snapshot=read_receipt(key,body.preview_token)
        result=simulate(snapshot,body.history)
        if result["phase"]!="done":
            raise HTTPException(422,"Finish a rehearsal before requesting review.")
        validate_course_template(snapshot.course_id,snapshot.draft)
        with database.transaction() as db:
            actor_id=(staff.require_locked(db,"editor",request.cookies.get(staff.EDITOR_COOKIE),request.state.staff_actor["id"])
                if named else None)
            database._lock_course(db,snapshot.course_id)
            database._check_revision(database._active(db,snapshot.course_id),snapshot.expected_version)
            if snapshot.preparation_id:
                found=db.execute("SELECT 1 FROM knowledge_preparations WHERE id=%s AND course_id=%s",
                    (snapshot.preparation_id,snapshot.course_id)).fetchone()
                if not found: raise HTTPException(422,"Preparation does not belong to course.")
            return db.execute("""INSERT INTO course_reviews(id,course_id,base_version,draft,preparation_id,rehearsal,submitted_by_staff_id)
                VALUES (%s,%s,%s,%s,%s,%s,%s) RETURNING id,course_id,status,created_at""",
                (uuid4(),snapshot.course_id,snapshot.expected_version,Jsonb(snapshot.draft.model_dump(mode="json")),
                snapshot.preparation_id,Jsonb(result["evidence"]),actor_id)).fetchone()

    def list_reviews():
        with database.transaction() as db:
            return {"reviews":db.execute("""SELECT r.*,submitter.alias AS submitted_by_alias,decider.alias AS decided_by_alias,
                COALESCE((SELECT paused FROM active_courses WHERE course_id=r.course_id),false) AS course_paused,
                COALESCE((SELECT jsonb_agg(jsonb_strip_nulls(jsonb_build_object('channel',rel.channel,'version',rel.version,
                    'released_by_alias',releaser.alias)) ORDER BY rel.created_at)
                FROM course_review_releases rel LEFT JOIN staff_accounts releaser ON releaser.id=rel.released_by_staff_id
                WHERE rel.review_id=r.id),'[]'::jsonb) AS releases
                FROM course_reviews r LEFT JOIN staff_accounts submitter ON submitter.id=r.submitted_by_staff_id
                LEFT JOIN staff_accounts decider ON decider.id=r.decided_by_staff_id
                ORDER BY r.created_at DESC LIMIT 100""").fetchall()}

    @teacher.get("")
    def teacher_list():
        return list_reviews()

    @reviewer.get("/reviews",dependencies=[Depends(require_reviewer)])
    def queue():
        return list_reviews()

    @reviewer.post("/reviews/{review_id}/decision")
    def decide(review_id:UUID,body:Decision,request:Request,actor=Depends(require_reviewer)):
        if not body.note.strip():raise HTTPException(422,"Review note required.")
        with database.transaction() as db:
            actor_id=(staff.require_locked(db,"reviewer",request.cookies.get(staff.REVIEWER_COOKIE),actor["id"])
                if named else None)
            # Never attribute old shared-credential submissions, nor let legacy
            # credentials mutate a named review if this mode is later disabled.
            row=db.execute("""UPDATE course_reviews SET status=%s,review_note=%s,reviewed_at=now(),decided_by_staff_id=%s
                WHERE id=%s AND status='pending' AND
                    ((%s AND submitted_by_staff_id IS NOT NULL AND submitted_by_staff_id<>%s)
                     OR (NOT %s AND submitted_by_staff_id IS NULL))
                RETURNING id,status""",
                (body.status,body.note,actor_id,review_id,named,actor_id,named)).fetchone()
            if not row:raise HTTPException(409,"Review already decided or missing.")
            return row

    @reviewer.post("/reviews/{review_id}/release")
    def release(review_id:UUID,body:Channel,request:Request,actor=Depends(require_reviewer)):
        return database.release_review(review_id,body.channel,staff_id=actor["id"] if named else None,
            staff_token=request.cookies.get(staff.REVIEWER_COOKIE) if named else None)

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
