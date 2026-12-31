"""Guardian-owned learner history; no media or names are required."""
import hashlib
import os
import secrets
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, StrictBool, ConfigDict

from analytics import classify, scored_completion
from review_policy import recommended_reviews
from retention import same_item_review_intervals
from alternate_practice import alternatives
import private_speech
from unit_progress import attach_unit_progress

COOKIE = "sfb_guardian"
REVIEW_PAGE_SIZE = 20


def competency_memory(rows):
    grouped={}
    for row in rows:
        gid=(row["competency_id"],row["review_days"])
        item=grouped.setdefault(gid,{"competency_id":row["competency_id"],"term":row["term"],
            "review_days":row["review_days"],"latest":row["latest"],"correct":0,"incorrect":0,
            "unverified":0,"observation":0,"courses":set()})
        item[classify(row["result"])]+=row["count"]
        item["latest"]=max(item["latest"],row["latest"])
        item["courses"].add(row["course_id"])
    result=[]
    for item in grouped.values():
        evidence=item["correct"]+item["incorrect"]
        item["valid"]=evidence
        item["courses"]=sorted(item["courses"])
        item["advisory"]=(
            "practice" if evidence>=3 and item["incorrect"]>=2 else
            "check_observation" if item["unverified"]>=3 and item["unverified"]>evidence else
            "vary_examples" if evidence>=3 and item["correct"]>=3 else None
        )
        result.append(item)
    return sorted(result,key=lambda item:item["latest"],reverse=True)


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Login(BaseModel):
    key: str = Field(min_length=43, max_length=43)


class Learner(BaseModel):
    label: str = Field(min_length=1, max_length=50)
    consent: bool


class Course(BaseModel):
    course_id: str = Field(min_length=1, max_length=40)


class UnitCourseSelection(Course):
    model_config=ConfigDict(extra="forbid")
    manifest_id:UUID
    version:int=Field(ge=1,strict=True)


class AlternatePractice(Course):
    version: int = Field(ge=1)
    competency_id: UUID


class MediaConsent(BaseModel):
    consent: bool


class LocalSpeechConsent(BaseModel):
    model_config=ConfigDict(extra="forbid")
    consent:StrictBool


class PrivateSpeechTicket(BaseModel):
    model_config=ConfigDict(extra="forbid")
    activity_id:str=Field(min_length=1,max_length=100)


class Delete(BaseModel):
    confirm: bool


def install_family(app, database, require_editor, pilot):
    router = APIRouter(prefix="/api/family")
    secure_cookies = pilot or os.getenv("STUDY_SECURE_COOKIE") == "1"

    def guardian(request: Request):
        # Reject browser mutations initiated by another origin, including another
        # loopback port. Native clients without browser Origin remain supported.
        supplied_origin = request.headers.get("Origin")
        if request.method not in {"GET", "HEAD", "OPTIONS"} and supplied_origin is not None:
            expected_origin = request.url.scheme + "://" + request.url.netloc
            if not pilot and supplied_origin != expected_origin:
                raise HTTPException(403, "Use the same-origin guardian session.")
        token = request.cookies.get(COOKIE, "")
        if len(token) != 43:
            raise HTTPException(401, "Guardian login required.")
        with database.transaction() as db:
            row = db.execute("""SELECT family_id FROM family_sessions WHERE token_hash=%s
                AND expires_at>now()""", (digest(token),)).fetchone()
        if not row:
            raise HTTPException(401, "Guardian login expired.")
        return row["family_id"]

    @app.post("/api/studio/families", dependencies=[Depends(require_editor)])
    def provision():
        key = secrets.token_urlsafe(32)
        with database.transaction() as db:
            db.execute("INSERT INTO families(id,credential_hash) VALUES (%s,%s)", (uuid4(), digest(key)))
        return {"key": key}

    @router.post("/login")
    def login(body: Login, response: Response):
        token = secrets.token_urlsafe(32)
        with database.transaction() as db:
            row = db.execute("SELECT id FROM families WHERE credential_hash=%s", (digest(body.key),)).fetchone()
            if not row:
                raise HTTPException(401,"Invalid guardian key.")
            db.execute("DELETE FROM family_sessions WHERE expires_at<=now()")
            db.execute("INSERT INTO family_sessions VALUES (%s,%s,now()+interval '8 hours')",
                       (digest(token),row["id"]))
        response.set_cookie(COOKIE,token,path="/api/family",max_age=28800,httponly=True,secure=secure_cookies,samesite="strict")
        return {"authenticated":True}

    @router.delete("/login")
    def logout(request: Request,response: Response):
        token=request.cookies.get(COOKIE,"")
        if len(token)==43:
            with database.transaction() as db:
                db.execute("DELETE FROM family_sessions WHERE token_hash=%s",(digest(token),))
        response.delete_cookie(COOKIE,path="/api/family",secure=secure_cookies,httponly=True,samesite="strict")
        return {"authenticated":False}

    def owned(db, family_id, learner_id, *, lock=True):
        row=db.execute("SELECT id,label,consent_at,media_consent,local_speech_consent,private_speech_consent,choice_speech_consent,private_choice_speech_consent FROM learners WHERE family_id=%s AND id=%s"+(" FOR KEY SHARE" if lock else ""),
                       (family_id,learner_id)).fetchone()
        if not row:
            raise HTTPException(404,"Learner not found.")
        return row

    @router.get("/learners")
    def learners(request:Request,fid: UUID=Depends(guardian)):
        with database.transaction() as db:
            result={"learners":db.execute("SELECT id,label,consent_at,media_consent,local_speech_consent,private_speech_consent,choice_speech_consent,private_choice_speech_consent FROM learners WHERE family_id=%s ORDER BY label,id",
                                          (fid,)).fetchall()}
        if private_speech.enabled_for(request):
            result["private_speech_available"]=True
        return result

    @router.put("/learners/{learner_id}/private-speech-consent")
    def private_speech_consent(learner_id:UUID,body:LocalSpeechConsent,request:Request,fid:UUID=Depends(guardian)):
        if body.consent and not private_speech.enabled_for(request):
            raise HTTPException(403,"Private server speech is not enabled.")
        with database.transaction() as db:
            row=db.execute("""UPDATE learners SET private_speech_consent=%s, private_speech_generation=private_speech_generation+1 WHERE id=%s AND family_id=%s
                RETURNING id,label,consent_at,media_consent,local_speech_consent,private_speech_consent,choice_speech_consent,private_choice_speech_consent""",
                (body.consent,learner_id,fid)).fetchone()
            if not row:
                raise HTTPException(404,"Learner not found.")
            db.execute("""DELETE FROM private_speech_tickets t USING classrooms c
                WHERE c.session_id=t.session_id AND c.learner_id=%s""",(learner_id,))
            return row

    @router.post("/classrooms/{sid}/private-speech-ticket")
    def private_speech_ticket(sid:UUID,body:PrivateSpeechTicket,request:Request,fid:UUID=Depends(guardian)):
        if not private_speech.enabled_for(request):
            raise HTTPException(403,"Private server speech is not enabled.")
        return private_speech.issue_ticket(database,sid,body.activity_id,fid,request.cookies[COOKIE])

    @router.put("/learners/{learner_id}/private-choice-speech-consent")
    def private_choice_speech_consent(learner_id:UUID,body:LocalSpeechConsent,request:Request,fid:UUID=Depends(guardian)):
        if body.consent and not private_speech.enabled_for(request):
            raise HTTPException(403,"Private server speech is not enabled.")
        with database.transaction() as db:
            row=db.execute("""UPDATE learners SET private_choice_speech_consent=%s,
                private_choice_speech_generation=private_choice_speech_generation+1 WHERE id=%s AND family_id=%s
                RETURNING id,label,consent_at,media_consent,local_speech_consent,private_speech_consent,
                choice_speech_consent,private_choice_speech_consent""",(body.consent,learner_id,fid)).fetchone()
            if not row:
                raise HTTPException(404,"Learner not found.")
            db.execute("""DELETE FROM private_choice_speech_tickets t USING classrooms c
                WHERE c.session_id=t.session_id AND c.learner_id=%s""",(learner_id,))
            return row

    @router.post("/classrooms/{sid}/private-choice-speech-ticket")
    def private_choice_speech_ticket(sid:UUID,body:PrivateSpeechTicket,request:Request,fid:UUID=Depends(guardian)):
        if not private_speech.enabled_for(request):
            raise HTTPException(403,"Private server speech is not enabled.")
        return private_speech.issue_ticket(database,sid,body.activity_id,fid,request.cookies[COOKIE],choice=True)

    @router.post("/learners",status_code=201)
    def create(body:Learner,fid: UUID=Depends(guardian)):
        if not body.consent or not body.label.strip():
            raise HTTPException(422,"Guardian consent and an alias are required.")
        with database.transaction() as db:
            return db.execute("""INSERT INTO learners(id,family_id,label) VALUES (%s,%s,%s)
                           RETURNING id,label,consent_at,media_consent,local_speech_consent,private_speech_consent,choice_speech_consent,private_choice_speech_consent""",(uuid4(),fid,body.label.strip())).fetchone()

    def open_room(learner_id, course_id, response, fid, review_id=None, practice=None, unit_selection=None):
        from main import classroom_path,cookie_name
        token=secrets.token_urlsafe(32)
        room=database.start(course_id,token,learner_id=learner_id,family_id=fid,review_id=review_id,practice=practice,unit_selection=unit_selection)
        sid=room["session_id"]
        response.set_cookie(cookie_name(sid),token,path=classroom_path(sid),max_age=86400,
                            httponly=True,samesite="lax",secure=secure_cookies)
        return room

    @router.post("/learners/{learner_id}/classrooms",status_code=201)
    def start(learner_id:UUID,body:Course,response:Response,fid:UUID=Depends(guardian)):
        return open_room(learner_id,body.course_id,response,fid)

    @router.post("/learners/{learner_id}/unit-classrooms",status_code=201)
    def start_unit(learner_id:UUID,body:UnitCourseSelection,response:Response,fid:UUID=Depends(guardian)):
        return open_room(learner_id,body.course_id,response,fid,unit_selection=body)

    @router.get("/learners/{learner_id}/unit-classrooms")
    def unit_rooms(learner_id:UUID,manifest_id:UUID,fid:UUID=Depends(guardian)):
        from family_unit_sources import open_unit_rooms
        with database.transaction() as db:
            owned(db,fid,learner_id)
            return {"rooms":open_unit_rooms(db,fid,learner_id,manifest_id)}

    @router.post("/learners/{learner_id}/unit-classrooms/{sid}/resume")
    def resume_unit(learner_id:UUID,sid:UUID,body:UnitCourseSelection,response:Response,fid:UUID=Depends(guardian)):
        from main import classroom_path,cookie_name
        from family_unit_sources import check_unit_release
        token=secrets.token_urlsafe(32)
        with database.transaction() as db:
            owned(db,fid,learner_id)
            db.execute("SELECT id FROM learners WHERE id=%s FOR NO KEY UPDATE",(learner_id,))
            pick=db.execute("""SELECT v.* FROM classrooms c JOIN course_versions v USING(course_id,version)
                WHERE c.session_id=%s AND c.learner_id=%s AND c.course_id=%s AND c.version=%s
                AND c.phase<>'done' AND c.expires_at>now()
                AND NOT EXISTS(SELECT 1 FROM learner_reviews r WHERE r.retake_session_id=c.session_id)
                FOR UPDATE OF c""",(sid,learner_id,body.course_id,body.version)).fetchone()
            if not pick:
                raise HTTPException(404,"Unfinished unit classroom missing or expired.")
            check_unit_release(db,fid,body,pick,resume_existing=True)
            db.execute("UPDATE classrooms SET browser_token_hash=%s WHERE session_id=%s",(digest(token),sid))
            room=database._snapshot(db,sid,token)
        response.set_cookie(cookie_name(sid),token,path=classroom_path(sid),max_age=86400,
                            httponly=True,samesite="lax",secure=secure_cookies)
        return room

    @router.post("/learners/{learner_id}/alternate-practice",status_code=201)
    def start_alternate(learner_id:UUID,body:AlternatePractice,response:Response,fid:UUID=Depends(guardian)):
        return open_room(learner_id,body.course_id,response,fid,practice=body)

    @router.get("/learners/{learner_id}/classrooms")
    def recent_rooms(learner_id:UUID,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
            owned(db,fid,learner_id)
            rooms=db.execute(f"""SELECT c.session_id,c.course_id,c.version,c.phase,c.result,
                {scored_completion("c")} AS scored_completion,
                (SELECT count(*) FROM classroom_events e WHERE e.session_id=c.session_id AND e.result='workbook_attempted') AS workbook_attempted,
                (SELECT count(*) FROM classroom_events e WHERE e.session_id=c.session_id AND e.result='workbook_audio_completed') AS workbook_audio_played,
                (SELECT count(*) FROM classroom_events e WHERE e.session_id=c.session_id AND e.result='pupil_audio_completed') AS pupil_audio_played,
                (SELECT count(*) FROM classroom_events e WHERE e.session_id=c.session_id AND e.result='pupil_audio_unavailable') AS pupil_audio_unverified,
                (SELECT count(*) FROM classroom_events e WHERE e.session_id=c.session_id AND e.result='workbook_unavailable') AS workbook_unverified,
                coalesce(v.definition->>'title',v.course_id) AS title,c.started_at,
                c.expires_at>now() AS resumable,
                EXISTS(SELECT 1 FROM learner_reviews r WHERE r.retake_session_id=c.session_id) AS is_review
                FROM classrooms c JOIN course_versions v USING(course_id,version)
                WHERE c.learner_id=%s ORDER BY c.started_at DESC,c.session_id DESC LIMIT 20""",(learner_id,)).fetchall()
            attach_unit_progress(db,fid,learner_id,rooms)
            return {"rooms":rooms}

    @router.post("/learners/{learner_id}/classrooms/{sid}/resume")
    def resume_room(learner_id:UUID,sid:UUID,response:Response,unfinished:bool=False,
                    fid:UUID=Depends(guardian)):
        from main import classroom_path,cookie_name
        token=secrets.token_urlsafe(32)
        with database.transaction() as db:
            owned(db,fid,learner_id)
            row=db.execute("""UPDATE classrooms c SET browser_token_hash=%s WHERE session_id=%s
                AND learner_id=%s AND expires_at>now() AND (NOT %s OR (phase<>'done' AND
                NOT EXISTS(SELECT 1 FROM learner_reviews r WHERE r.retake_session_id=c.session_id)))
                RETURNING session_id""",(digest(token),sid,learner_id,unfinished)).fetchone()
            if not row:
                if unfinished:
                    raise HTTPException(409,"Unfinished ordinary classroom no longer available.")
                raise HTTPException(404,"Classroom missing or expired.")
            room=database._snapshot(db,sid,token)
        response.set_cookie(cookie_name(sid),token,path=classroom_path(sid),max_age=86400,
                            httponly=True,samesite="lax",secure=secure_cookies)
        return room

    @router.put("/learners/{learner_id}/media-consent")
    def media_consent(learner_id:UUID,body:MediaConsent,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=db.execute("""UPDATE learners SET media_consent=%s WHERE id=%s AND family_id=%s
                  RETURNING id,label,consent_at,media_consent,local_speech_consent,private_speech_consent,choice_speech_consent,private_choice_speech_consent""",(body.consent,learner_id,fid)).fetchone()
        if not row:
            raise HTTPException(404,"Learner not found.")
        return row

    @router.put("/learners/{learner_id}/local-speech-consent")
    def local_speech_consent(learner_id:UUID,body:LocalSpeechConsent,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=db.execute("""UPDATE learners SET local_speech_consent=%s, local_speech_generation=local_speech_generation+1 WHERE id=%s AND family_id=%s
                  RETURNING id,label,consent_at,media_consent,local_speech_consent,private_speech_consent,choice_speech_consent,private_choice_speech_consent""",(body.consent,learner_id,fid)).fetchone()
        if not row:
            raise HTTPException(404,"Learner not found.")
        return row

    @router.put("/learners/{learner_id}/choice-speech-consent")
    def choice_speech_consent(learner_id:UUID,body:LocalSpeechConsent,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=db.execute("""UPDATE learners SET choice_speech_consent=%s WHERE id=%s AND family_id=%s
                  RETURNING id,label,consent_at,media_consent,local_speech_consent,private_speech_consent,choice_speech_consent,private_choice_speech_consent""",
                  (body.consent,learner_id,fid)).fetchone()
        if not row:
            raise HTTPException(404,"Learner not found.")
        return row

    @router.post("/learners/{learner_id}/reviews/{review_id}",status_code=201)
    def retake(learner_id:UUID,review_id:UUID,response:Response,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            owned(db,fid,learner_id)
            row=db.execute("""SELECT c.course_id FROM learner_reviews r JOIN classrooms c ON c.session_id=r.session_id
                WHERE r.id=%s AND r.learner_id=%s""",(review_id,learner_id)).fetchone()
        if not row:
            raise HTTPException(404,"Review not found.")
        return open_room(learner_id,row["course_id"],response,fid,review_id)

    @router.post("/learners/{learner_id}/reviews/{review_id}/resume")
    def resume_review(learner_id:UUID,review_id:UUID,response:Response,fid:UUID=Depends(guardian)):
        """Renew only the existing unfinished retake, never create another room."""
        from main import classroom_path,cookie_name
        token=secrets.token_urlsafe(32)
        with database.transaction() as db:
            owned(db,fid,learner_id)
            # Lock via UPDATE: if another request completes the room first, its
            # new phase is checked before any token/expiry is changed.
            row=db.execute("""UPDATE classrooms retake SET browser_token_hash=%s,
                    expires_at=GREATEST(retake.expires_at,now()+interval '24 hours')
                FROM learner_reviews r JOIN classrooms original ON original.session_id=r.session_id
                WHERE r.id=%s AND r.learner_id=%s AND retake.session_id=r.retake_session_id
                    AND retake.learner_id=r.learner_id AND original.learner_id=r.learner_id
                    AND retake.course_id=original.course_id AND retake.version=original.version
                    AND retake.phase<>'done' RETURNING retake.session_id""",
                    (digest(token),review_id,learner_id)).fetchone()
            if not row:
                if not db.execute("SELECT 1 FROM learner_reviews WHERE id=%s AND learner_id=%s",
                                  (review_id,learner_id)).fetchone():
                    raise HTTPException(404,"Review not found.")
                raise HTTPException(409,"Only unfinished, started reviews can be continued.")
            sid=row["session_id"]
            room=database._snapshot(db,sid,token,require_browser_token=True)
        response.set_cookie(cookie_name(sid),token,path=classroom_path(sid),max_age=86400,
                            httponly=True,samesite="lax",secure=secure_cookies)
        return room

    def ensure_reviews(db,learner_id):
        db.execute(f"""INSERT INTO learner_reviews(id,learner_id,session_id,delay_days,due_at)
                SELECT gen_random_uuid(),c.learner_id,c.session_id,d.delay,
                    coalesce((SELECT max(e.created_at) FROM classroom_events e WHERE e.session_id=c.session_id), c.started_at)
                    + make_interval(days=>d.delay)
                FROM classrooms c CROSS JOIN (VALUES (1),(7)) d(delay)
                WHERE c.learner_id=%s AND {scored_completion('c')} AND NOT EXISTS
                    (SELECT 1 FROM learner_reviews r WHERE r.retake_session_id=c.session_id)
                ON CONFLICT(session_id,delay_days) DO NOTHING""",(learner_id,))

    def review_page(db,learner_id,completed=False,after=None):
        # Separate unresolved work from history, so completed rows cannot
        # consume the actionable page. Due dates plus UUIDs make a stable
        # keyset cursor even when one of those rows completes between requests.
        params=[learner_id]
        where="retake.phase='done'" if completed else (
            f"retake.phase IS DISTINCT FROM 'done' AND "
            f"(r.retake_session_id IS NOT NULL OR {scored_completion('c')})")
        direction="DESC" if completed else "ASC"
        if after is not None:
            cursor=db.execute("SELECT due_at,id FROM learner_reviews WHERE id=%s AND learner_id=%s",
                              (after,learner_id)).fetchone()
            if not cursor:
                raise HTTPException(404,"Review pagination cursor not found.")
            operator="<" if completed else ">"
            where+=f" AND (r.due_at,r.id) {operator} (%s,%s)"
            params.extend((cursor["due_at"],cursor["id"]))
        params.append(REVIEW_PAGE_SIZE+1)
        rows=db.execute(f"""SELECT r.id,c.course_id,c.version,r.delay_days,r.due_at,
                retake.started_at AS started_at,retake.result AS terminal_result,
                (SELECT count(*) FROM classroom_events e WHERE e.session_id=retake.session_id AND e.result='workbook_attempted') AS workbook_attempted,
                (SELECT count(*) FROM classroom_events e WHERE e.session_id=retake.session_id AND e.result='workbook_audio_completed') AS workbook_audio_played,
                (SELECT count(*) FROM classroom_events e WHERE e.session_id=retake.session_id AND e.result='pupil_audio_completed') AS pupil_audio_played,
                (SELECT count(*) FROM classroom_events e WHERE e.session_id=retake.session_id AND e.result='pupil_audio_unavailable') AS pupil_audio_unverified,
                (SELECT count(*) FROM classroom_events e WHERE e.session_id=retake.session_id AND e.result='workbook_unavailable') AS workbook_unverified,
                CASE WHEN retake.phase='done' THEN
                    (SELECT max(e.created_at) FROM classroom_events e WHERE e.session_id=retake.session_id)
                END AS ended_at,
                CASE WHEN {scored_completion('retake')} THEN
                    (SELECT max(e.created_at) FROM classroom_events e WHERE e.session_id=retake.session_id)
                END AS completed_at,
                r.due_at<=now() AS due,CASE WHEN {scored_completion('retake')} THEN 'completed'
                WHEN retake.phase='done' THEN 'ended_unverified'
                WHEN r.retake_session_id IS NOT NULL THEN 'started' ELSE 'pending' END AS status
                FROM learner_reviews r JOIN classrooms c ON c.session_id=r.session_id
                LEFT JOIN classrooms retake ON retake.session_id=r.retake_session_id
                WHERE r.learner_id=%s AND {where}
                ORDER BY r.due_at {direction},r.id {direction} LIMIT %s""",params).fetchall()
        page=rows[:REVIEW_PAGE_SIZE]
        return {"reviews":page,"next":page[-1]["id"] if len(rows)>REVIEW_PAGE_SIZE else None}

    @router.get("/learners/{learner_id}/reviews")
    def reviews(learner_id:UUID,completed:bool=False,after:UUID|None=None,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            owned(db,fid,learner_id)
            ensure_reviews(db,learner_id)
            return review_page(db,learner_id,completed,after)

    def today_action(db,learner_id,next_review):
        # The history list is limited to 20, but an older uncompleted course
        # remains resumable. Never treat a retake as an ordinary new lesson.
        if next_review and next_review["action"]=="resume":
            return {"kind":"review","review":next_review}
        room=db.execute("""SELECT c.session_id,c.course_id,c.version,
                coalesce(v.definition->>'title',v.course_id) AS title
                FROM classrooms c JOIN course_versions v USING(course_id,version)
                WHERE c.learner_id=%s AND c.phase<>'done' AND c.expires_at>now()
                AND NOT EXISTS(SELECT 1 FROM learner_reviews r WHERE r.retake_session_id=c.session_id)
                ORDER BY c.started_at DESC,c.session_id DESC LIMIT 1""",(learner_id,)).fetchone()
        if room:
            return {"kind":"resume_classroom","room":room}
        if next_review and next_review["action"]=="start":
            return {"kind":"review","review":next_review}
        return {"kind":"choose_course","planned_review":next_review}

    @router.get("/learners/{learner_id}/progress")
    def progress(learner_id:UUID,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            owned(db,fid,learner_id)
            ensure_reviews(db,learner_id)
        # Plan creation is idempotent; the recommendations and evidence below
        # must reflect one read snapshot, without concurrent INSERT conflicts.
        with database.transaction() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            owned(db,fid,learner_id,lock=False)
            results=db.execute("""SELECT c.course_id,c.version,e.stage,e.result,
                r.delay_days AS review_days,count(*) AS count FROM classroom_events e
                JOIN classrooms c USING(session_id) LEFT JOIN learner_reviews r ON r.retake_session_id=c.session_id
                WHERE c.learner_id=%s AND e.stage IS NOT NULL
                GROUP BY c.course_id,c.version,e.stage,e.result,r.delay_days
                ORDER BY c.course_id,c.version,r.delay_days,e.stage,e.result""",(learner_id,)).fetchall()
            active=review_page(db,learner_id)
            history=review_page(db,learner_id,completed=True)
            memory=db.execute("""SELECT e.competency_id,k.term,c.course_id,r.delay_days AS review_days,
                e.result,count(*) AS count,max(e.created_at) AS latest
                FROM classroom_events e JOIN classrooms c USING(session_id)
                JOIN knowledge_entries k ON k.id=e.competency_id AND k.kind='competency'
                LEFT JOIN learner_reviews r ON r.retake_session_id=c.session_id
                WHERE c.learner_id=%s GROUP BY e.competency_id,k.term,c.course_id,r.delay_days,e.result""",
                (learner_id,)).fetchall()
            next_review,review_plan=recommended_reviews(db,learner_id)
            return {"evidence":results,"reviews":active["reviews"],"reviews_next":active["next"],
                    "completed_reviews":history["reviews"],"completed_reviews_next":history["next"],
                    "competencies":competency_memory(memory),"actual_review_intervals":same_item_review_intervals(db,learner_id),
                    "next_review":next_review,"review_plan":review_plan,
                    "next_action":today_action(db,learner_id,next_review),
                    "alternate_practice":alternatives(db,learner_id)}

    @router.delete("/learners/{learner_id}")
    def delete(learner_id:UUID,body:Delete,fid:UUID=Depends(guardian)):
        if not body.confirm:
            raise HTTPException(422,"Explicit deletion confirmation is required.")
        with database.transaction() as db:
            row=db.execute("SELECT id FROM learners WHERE id=%s AND family_id=%s FOR UPDATE",(learner_id,fid)).fetchone()
            if not row:
                raise HTTPException(404,"Learner not found.")
            db.execute("SELECT session_id FROM classrooms WHERE learner_id=%s FOR UPDATE",(learner_id,))
            db.execute("""DELETE FROM classroom_events e USING classrooms c
                WHERE e.session_id=c.session_id AND c.learner_id=%s""",(learner_id,))
            db.execute("DELETE FROM classrooms WHERE learner_id=%s",(learner_id,))
            db.execute("DELETE FROM learners WHERE id=%s",(learner_id,))
        return {"deleted":True}

    from family_library import install_family_library
    install_family_library(router,database,guardian)
    from family_media import install_family_media
    install_family_media(router,database,guardian,pilot)
    from family_authoring import install_family_authoring
    install_family_authoring(router,database,guardian)
    app.include_router(router)
