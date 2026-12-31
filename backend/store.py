"""PostgreSQL is the source of truth; never silently fall back to RAM."""
import hashlib
import hmac
import json
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from fastapi import HTTPException
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from curriculum import (TITLE, activity_view, colors_draft, definition, public_course, start_phase,
                        validate_course_template, workflow_feedback, committed_source_review)
from domain import transition
from analytics import INCORRECT, scored_completion
from assets import validate_material_refs

COURSE = json.loads(Path(__file__).with_name("course.json").read_text(encoding="utf-8"))
COURSE_ID = COURSE["course_id"]


def _token_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class PostgreSQL:
    def __init__(self, dsn=None, schema="public"):
        self.dsn = dsn
        self.schema = schema

    @contextmanager
    def transaction(self):
        dsn = self.dsn if self.dsn is not None else os.getenv("STUDY_DATABASE_URL")
        if not dsn and not os.getenv("PGDATABASE"):
            raise HTTPException(503, "Classroom database has not been configured.")
        with psycopg.connect(dsn or "", row_factory=dict_row, connect_timeout=4) as db:
            db.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(self.schema)))
            yield db

    def migrate(self):
        migrations = sorted(Path(__file__).with_name("migrations").glob("[0-9]*.sql"))
        with self.transaction() as db:
            db.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema()), 41004)")
            db.execute("""CREATE TABLE IF NOT EXISTS study_schema_migrations (
                filename text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
            for migration in migrations:
                applied = db.execute("SELECT filename FROM study_schema_migrations WHERE filename=%s",
                                     (migration.name,)).fetchone()
                if not applied:
                    db.execute(migration.read_text(encoding="utf-8"))
                    db.execute("INSERT INTO study_schema_migrations (filename) VALUES (%s)", (migration.name,))
            db.execute("""INSERT INTO course_versions (course_id,version,step_id,prompt,timeout_seconds)
                       VALUES (%(course_id)s,%(version)s,%(step_id)s,%(prompt)s,%(timeout_seconds)s)
                       ON CONFLICT DO NOTHING""", COURSE)
            db.execute("INSERT INTO active_courses (course_id,version) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                       (COURSE_ID, COURSE["version"]))

    @staticmethod
    def _active(db, course_id):
        return db.execute("""SELECT v.* FROM active_courses a JOIN course_versions v USING (course_id,version)
                          WHERE a.course_id=%s""", (course_id,)).fetchone()

    @staticmethod
    def _lock_course(db, course_id):
        # Includes the unpublished case, where no active row exists to lock yet.
        db.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema()),hashtext(%s))", (course_id,))

    def health(self):
        with self.transaction() as db:
            course = self._active(db, COURSE_ID)
            if course is None:
                raise HTTPException(503, "No published course.")
            return public_course(course, definition(course))

    def catalog(self):
        with self.transaction() as db:
            rows = db.execute("""SELECT v.* FROM active_courses a JOIN course_versions v
                              USING (course_id,version) WHERE NOT a.paused ORDER BY course_id""").fetchall()
            return [{"course_id": row["course_id"], "version": row["version"], "title": definition(row).title}
                    for row in rows]

    def templates(self):
        with self.transaction() as db:
            active = db.execute("""SELECT v.*, a.paused FROM active_courses a JOIN course_versions v
                                USING (course_id,version) ORDER BY course_id""").fetchall()
            rows = {row["course_id"]: row for row in active}
            if COURSE_ID not in rows:
                raise HTTPException(503, "No published course.")
            result = []
            for course_id in dict.fromkeys((*TITLE, *rows)):
                row = rows.get(course_id)
                draft = definition(row) if row else colors_draft()
                result.append({"course_id": course_id, "title": draft.title,
                               "version": row["version"] if row else 0, "paused": row["paused"] if row else False,
                               "draft": draft.model_dump(mode="json")})
            return result

    def require_revision(self, course_id, expected_version):
        with self.transaction() as db:
            self._check_revision(self._active(db, course_id), expected_version)

    @staticmethod
    def _check_revision(current, expected_version):
        if (current["version"] if current else 0) != expected_version:
            raise HTTPException(409, "Course version changed. Reload before publishing.")

    @staticmethod
    def _next_version(db,course_id):
        return db.execute("SELECT COALESCE(MAX(version),0)+1 AS next FROM course_versions WHERE course_id=%s",(course_id,)).fetchone()["next"]

    @staticmethod
    def _insert_version(db, course_id, version, prompt, timeout, flow, draft=None, channel="formal"):
        if draft is not None:
            validate_material_refs(db,draft)
            for step in (draft.workflow or []):
                ref=getattr(step,"competency_id",None)
                if ref is not None:
                    known=db.execute("SELECT 1 FROM knowledge_entries WHERE id=%s AND kind='competency' AND status='approved' FOR SHARE",(ref,)).fetchone()
                    if not known:
                        raise HTTPException(422,"Activity competency must be an approved learning target.")
        row = db.execute("""INSERT INTO course_versions (course_id,version,step_id,prompt,timeout_seconds,flow,definition,release_channel)
                          VALUES (%s,%s,'S04',%s,%s,%s,%s,%s) RETURNING *""",
                         (course_id, version, prompt, timeout, flow,
                          Jsonb(draft.model_dump(mode="json")) if draft else None,channel)).fetchone()
        if channel=="formal":
            db.execute("""INSERT INTO active_courses (course_id,version) VALUES (%s,%s) ON CONFLICT (course_id)
                   DO UPDATE SET version=EXCLUDED.version""", (course_id, version))
        return public_course(row, definition(row))

    def publish(self, expected_version, prompt, flow=None):
        with self.transaction() as db:
            self._lock_course(db, COURSE_ID)
            current = self._active(db, COURSE_ID)
            if current is None:
                raise HTTPException(503, "No published course.")
            self._check_revision(current, expected_version)
            if current["definition"] is not None:
                raise HTTPException(409, "Use the snapshot editor for this course.")
            next_flow = flow or current["flow"]
            if current["prompt"] == prompt and current["flow"] == next_flow:
                return public_course(current, definition(current))
            return self._insert_version(db, COURSE_ID, self._next_version(db,COURSE_ID), prompt, current["timeout_seconds"],
                                        next_flow)

    def publish_snapshot(self, course_id, expected_version, draft, preparation_id=None):
        validate_course_template(course_id, draft)
        with self.transaction() as db:
            self._lock_course(db, course_id)
            current = self._active(db, course_id)
            self._check_revision(current, expected_version)
            prompt = draft.activities["vision" if "vision" in draft.activities else "picture"].prompt
            if preparation_id is not None:
                known=db.execute("SELECT 1 FROM knowledge_preparations WHERE id=%s AND course_id=%s",
                                 (preparation_id,course_id)).fetchone()
                if not known:
                    raise HTTPException(422,"Knowledge preparation is not for this course.")
            published=self._insert_version(db, course_id, self._next_version(db,course_id), prompt, draft.timeout_seconds,
                                        draft.flow, draft)
            if preparation_id is not None:
                db.execute("UPDATE course_versions SET knowledge_preparation_id=%s WHERE course_id=%s AND version=%s",
                           (preparation_id,course_id,published["version"]))
            return published

    @staticmethod
    def _authorize(row, token, *, require_browser_token=False):
        if row is None or (require_browser_token and not row["browser_token_hash"]) or (row["browser_token_hash"] and (
                not token or len(token) > 100 or not hmac.compare_digest(row["browser_token_hash"], _token_hash(token)))):
            raise HTTPException(404, "Classroom expired or missing.")

    @staticmethod
    def _family_source(db, row):
        if row["release_channel"]!="family":
            return None
        family=db.execute("SELECT source_snapshot FROM family_courses WHERE course_id=%s AND version=%s",
                          (row["course_id"],row["version"])).fetchone()
        return family["source_snapshot"] if family else None

    @staticmethod
    def _caption_source_available(db, source):
        # Check the already-pinned family revision again before committing
        # an observation. This cannot establish attention or audibility.
        from family_media import checked_media
        try:
            owner=UUID(source["media_owner"])
            media=db.execute("SELECT * FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                             (UUID(source["media_id"]),owner)).fetchone()
            if not media or media["mime"]!=source["mime"] or media["size"]!=source["size"]:
                return False
            checked_media(owner,media,source["media_sha"])
            return True
        except (HTTPException,KeyError,ValueError,TypeError):
            return False

    @staticmethod
    def _snapshot(db, sid, token, *, require_browser_token=False):
        row = db.execute("""SELECT s.session_id,s.phase,s.result,s.browser_token_hash,v.*
                         FROM classrooms s JOIN course_versions v USING (course_id,version)
                         WHERE s.session_id=%s AND s.expires_at > CURRENT_TIMESTAMP""", (sid,)).fetchone()
        PostgreSQL._authorize(row, token, require_browser_token=require_browser_token)
        evidence = db.execute("""SELECT stage,result FROM classroom_events WHERE session_id=%s AND stage IS NOT NULL
                              ORDER BY sequence""", (sid,)).fetchall()
        draft = definition(row)
        concealed=any(step.kind=="listening" and row["phase"] in {step.id,step.id+"-choice"} for step in (draft.workflow or []))
        source_review=committed_source_review(draft,evidence)
        source=PostgreSQL._family_source(db,row)
        if source_review and source and str(source_review["page"]) in (source.get("scan_texts") or {}):
            source_review["text_origin"]="guardian_reviewed_scan"
        # Missing family source provenance must not grant cached audio access.
        local_narration=(row["release_channel"]=="family" and source is None) or bool(
            source and (source.get("source_kind")=="private-reader" or source.get("caption_track") or source.get("transcript_track") or source.get("scene_recipe")))
        caption_review=None
        caption_teaching=None
        caption_source_missing=False
        activity=activity_view(draft,row["phase"])
        from family_caption import timed_checks
        caption_checks=timed_checks(source)
        if caption_checks:
            if activity.get("kind")=="media":
                # Only the selected, reviewed cues, not the full text track
                # or any answer key, are projected during the teaching phase.
                from family_caption import teaching_cues
                caption_teaching=teaching_cues(source)
            caption_source_missing=(row["phase"] in caption_checks and
                not any(e["stage"]=="w-original-media" and e["result"]=="media_viewed" for e in evidence))
            if caption_source_missing:
                # A room paused on an old, source-skipped question can finish
                # unverified without presenting choices or suggesting failure.
                activity={**activity,"prompt":None,"options":[]}
            elif evidence:
                last=evidence[-1]
                check=caption_checks.get(last["stage"])
                if check and last["result"] in {"comprehension_correct","comprehension_other","exercise_correct","exercise_other"}:
                    if not (source.get("scene_recipe") or source.get("transcript_windows")) or PostgreSQL._caption_source_available(db,source):
                        caption_review=check["cue"]

        if activity.get("kind")=="media" and any(step.reader_id=="family-pdf" for step in draft.workflow or []):
            activity["unit_companion"]=True
            pin=(source or {}).get("unit_media_pins",{}).get(activity["id"],{})
            if pin.get("scenes"):
                activity["unit_scenes"]=pin["scenes"]
            if pin.get("captions"):
                # Only a count is projected; verified cues use the phase-bound endpoint.
                activity["unit_caption_count"]=len(pin["captions"]["cues"])
            if pin.get("transcript") and pin.get("transcript_snapshot"):
                activity["unit_voice_count"]=len(pin["transcript_snapshot"]["cues"])
                if pin.get("segment"):
                    activity["unit_voice_segment"]={"index":pin["segment"],"total":sum(1 for other in source["unit_media_pins"].values()
                        if other.get("page")==pin["page"] and other.get("segment"))}
        if activity.get("kind")=="reading" and source and source.get("reader_vocabulary"):
            from reader_vocabulary import public_notes
            if notes:=public_notes(source,activity):
                activity["reader_vocabulary"]=notes
        if activity.get("kind")=="reading" and source and source.get("pupil_audio"):
            from private_reading import pupil_audio_binding,checked_pupil_audio
            audio=pupil_audio_binding(source,activity["id"])
            if audio:
                available=False
                try:
                    checked_pupil_audio(db,source,activity["id"],audio)
                    available=True
                except (HTTPException,KeyError,ValueError,TypeError):
                    pass
                results={e["result"] for e in evidence if e["stage"]==activity["id"]}
                activity["pupil_audio"]={"track_label":audio.track_label,"available":available,
                    "played":available and "pupil_audio_completed" in results,
                    "skipped":"pupil_audio_unavailable" in results}
        pupil_steps=[step.id for step in draft.workflow or [] if step.kind=="pupil_activity"]
        pupil_activity_progress=None
        if pupil_steps:
            if activity.get("kind")=="pupil_activity" and source:
                from private_reading import pupil_exercise_binding
                binding=pupil_exercise_binding(source,activity["id"])
                if binding and binding.scan_region:
                    activity["workbook_region"]=binding.scan_region.model_dump()
                if binding and binding.audio:
                    from private_reading import checked_pupil_activity_audio
                    available=False
                    try:
                        checked_pupil_activity_audio(db,source,activity["id"],binding)
                        available=True
                    except (HTTPException,KeyError,ValueError,TypeError):
                        pass
                    activity["pupil_activity_audio"]={"track_label":binding.audio.track_label,
                        "available":available,"played":available and any(e["stage"]==activity["id"] and
                            e["result"]=="pupil_activity_audio_completed" for e in evidence)}
            pupil_activity_progress={"total":len(pupil_steps),
                "index":pupil_steps.index(row["phase"])+1 if row["phase"] in pupil_steps else None,
                "attempted":sum(e["stage"] in pupil_steps and e["result"]=="pupil_activity_attempted" for e in evidence),
                "unverified":sum(e["stage"] in pupil_steps and e["result"]=="pupil_activity_unavailable" for e in evidence)}
            if source and any(item.get("audio") for item in source.get("pupil_exercises",[])):
                pupil_activity_progress["audio_played"]=sum(e["stage"] in pupil_steps and e["result"]=="pupil_activity_audio_completed" for e in evidence)
        workbook_steps=[step.id for step in draft.workflow or [] if step.kind=="workbook"]
        workbook_progress=None
        if workbook_steps and source and source.get("workbook"):
            if activity.get("kind")=="workbook":
                from private_reading import workbook_binding
                activity_binding=workbook_binding(source,activity["id"])
                if activity_binding and activity_binding.scan_region:
                    activity["workbook_region"]=activity_binding.scan_region.model_dump()
                if activity_binding and activity_binding.audio:
                    from private_reading import checked_workbook_audio
                    available=False
                    try:
                        checked_workbook_audio(db,source,activity["id"],activity_binding)
                        available=True
                    except (HTTPException,KeyError,ValueError,TypeError):
                        pass
                    activity["workbook_audio"]={"track_label":activity_binding.audio.track_label,
                        "available":available,"played":available and any(e["stage"]==activity["id"] and
                            e["result"]=="workbook_audio_completed" for e in evidence)}
            workbook_progress={"total":len(workbook_steps),
                "index":workbook_steps.index(row["phase"])+1 if row["phase"] in workbook_steps else None,
                "attempted":sum(e["stage"] in workbook_steps and e["result"]=="workbook_attempted" for e in evidence),
                "unverified":sum(e["stage"] in workbook_steps and e["result"]=="workbook_unavailable" for e in evidence)}
        understanding_progress=None
        if source and source.get("source_kind")=="private-reader":
            checks=[step.id for step in draft.workflow or [] if step.kind=="comprehension"]
            if len(checks)>1:
                from unit_progress import summarize_unit
                understanding_progress={
                    **summarize_unit([{"id":key,"kind":"comprehension"} for key in checks],evidence)["understanding"],
                    "index":checks.index(row["phase"])+1 if row["phase"] in checks else None}
        review=db.execute("SELECT focus_plan FROM learner_reviews WHERE retake_session_id=%s",(sid,)).fetchone()
        guidance=None
        coaching=None
        if review and review["focus_plan"]:
            focus=review["focus_plan"]
            missed=focus.get("missed_stages",[])
            guidance={"focus_count":len(missed),"current_focus":row["phase"] in missed,
                      "scored_stages":focus.get("scored_stages",0)}
            # The phase already points to the NEXT activity. Only the last
            # committed, scored miss can justify remedial feedback. No event
            # or score is emitted by reviewing the previous source.
            if evidence and not caption_source_missing:
                last=evidence[-1]
                if last["stage"] in missed and last["result"] in INCORRECT:
                    if source_review and source_review["question_id"]==last["stage"]:
                        coaching={"stage":last["stage"],"kind":"reader"}
                    elif source and (source.get("scene_recipe") or source.get("transcript_windows")) and last["stage"] in caption_checks and not caption_review:
                        coaching={"stage":last["stage"],"kind":"unavailable"}
                    elif caption_review:
                        if PostgreSQL._caption_source_available(db,source):
                            coaching={"stage":last["stage"],"kind":"timed"}
                        else:
                            caption_review=None
                            coaching={"stage":last["stage"],"kind":"unavailable"}
        return {"evidence": evidence, "session_id": str(sid), "phase": row["phase"], "result": row["result"],
                "feedback": None if concealed or caption_source_missing else workflow_feedback(draft,evidence[-1]["stage"] if evidence else None,row["result"]),
                "course": public_course(row, draft, row["phase"]), "activity":activity,
                **({"source_review":source_review} if source_review else {}),
                **({"narration_local_only":True} if local_narration else {}),
                **({"review_guidance":guidance} if guidance else {}),
                **({"review_coaching":coaching} if coaching else {}),
                **({"pupil_activity_progress":pupil_activity_progress} if pupil_activity_progress else {}),
                **({"workbook_course":True,"workbook_progress":workbook_progress} if workbook_progress else {}),
                **({"reading_check_progress":understanding_progress} if understanding_progress else {}),
                **({"caption_review":caption_review} if caption_review else {}),
                **({"caption_course":True,"timed_source_kind":"image" if source.get("scene_recipe")=="original-image-v1" else "scene" if source.get("scene_recipe") else "transcript" if source.get("transcript_track") else "caption"} if caption_checks else {}),
                **({"caption_teaching":caption_teaching} if caption_teaching else {}),
                **({"transcript_window":source["transcript_window"]} if caption_teaching and source.get("transcript_window") else {}),
                **({"transcript_windows":[{"start_ms":w["start_ms"],"end_ms":w["end_ms"]} for w in source["transcript_windows"]]}
                   if caption_teaching and source.get("transcript_windows") else {}),
                **({"caption_source_missing":True} if caption_source_missing else {})}

    def invitation_browser_token(self,course_id,invitation,opening_proof):
        # The server-only seed prevents the JS-held opening proof from deriving
        # an HttpOnly classroom cookie without going through the recovery gate.
        with self.transaction() as db:
            row=db.execute("SELECT opening_seed FROM classroom_invitations WHERE token_hash=%s AND course_id=%s",
                           (_token_hash(invitation),course_id)).fetchone()
        if not row:
            raise HTTPException(403,"Invitation expired, already used, or for another course.")
        return hmac.new(bytes.fromhex(row["opening_seed"]),
                        b"sfb-invitation-room-v1:"+opening_proof.encode("ascii"),hashlib.sha256).hexdigest()

    def start(self, course_id=COURSE_ID, token=None, invitation=None, *, require_invitation=False, learner_id=None, family_id=None, review_id=None, practice=None, unit_selection=None, recover_invitation=False):
        if not token:
            raise ValueError("New classrooms require a browser token.")
        if recover_invitation and (not invitation or learner_id is not None):
            raise ValueError("Invitation recovery only applies to an invited classroom.")
        sid = uuid4()
        with self.transaction() as db:
            if learner_id is not None:
                learner=db.execute("""SELECT id FROM learners WHERE id=%s AND family_id=%s AND consent_at IS NOT NULL
                    FOR KEY SHARE""",(learner_id,family_id)).fetchone()
                if not learner:
                    raise HTTPException(404,"Learner not found.")
            if practice is not None:
                if learner_id is None or review_id is not None or invitation or require_invitation:
                    raise HTTPException(422,"Alternate practice requires a guardian-owned learner.")
                # Serialize recommendation starts per learner and protect the
                # active version from concurrent teacher publication.
                db.execute("SELECT id FROM learners WHERE id=%s FOR NO KEY UPDATE",(learner_id,))
                self._lock_course(db,course_id)
                from alternate_practice import alternatives
                if not any(x["course_id"]==course_id and x["version"]==practice.version
                           and x["competency_id"]==practice.competency_id
                           for x in alternatives(db,learner_id)):
                    raise HTTPException(409,"Practice recommendation changed. Refresh the learning record.")
            selected_version=None
            if review_id is not None:
                if learner_id is None or invitation or require_invitation:
                    raise HTTPException(422,"A review requires its guardian-owned learner.")
                review=db.execute(f"""SELECT r.id,r.session_id,c.course_id,c.version FROM learner_reviews r JOIN classrooms c
                    ON c.session_id=r.session_id WHERE r.id=%s AND r.learner_id=%s AND r.due_at<=now()
                    AND c.learner_id=r.learner_id AND r.retake_session_id IS NULL AND {scored_completion("c")} FOR UPDATE OF r""",(review_id,learner_id)).fetchone()
                if not review or review["course_id"]!=course_id:
                    raise HTTPException(409,"Review is not due or has already been started.")
                selected_version=review["version"]
            if require_invitation or invitation:
                self._lock_course(db, course_id)
                if not invitation:
                    raise HTTPException(403, "Open a valid classroom invitation.")
                used = db.execute("""UPDATE classroom_invitations SET redeemed_at=CURRENT_TIMESTAMP
                    WHERE token_hash=%s AND course_id=%s AND redeemed_at IS NULL
                    AND expires_at > CURRENT_TIMESTAMP RETURNING course_id,release_version""",
                    (_token_hash(invitation), course_id)).fetchone()
                if not used:
                    if recover_invitation:
                        # Recover only the exact already-committed room for a
                        # short period, never authorize with the spent link alone.
                        existing=db.execute("""SELECT c.session_id,c.browser_token_hash
                            FROM classroom_invitations i JOIN classrooms c ON c.session_id=i.opened_session_id
                            WHERE i.token_hash=%s AND i.course_id=%s AND c.course_id=i.course_id
                              AND i.redeemed_at>CURRENT_TIMESTAMP-INTERVAL '15 minutes'
                              AND c.expires_at>CURRENT_TIMESTAMP""",
                            (_token_hash(invitation),course_id)).fetchone()
                        if existing and existing["browser_token_hash"] and hmac.compare_digest(
                            existing["browser_token_hash"],_token_hash(token)
                        ):
                            return self._snapshot(db,existing["session_id"],token,require_browser_token=True)
                    raise HTTPException(403, "Invitation expired, already used, or for another course.")
                selected_version=used["release_version"]
                if selected_version is None:
                    # Pre-upgrade formal links have no trustworthy issue-time
                    # version; never silently substitute the current course.
                    raise HTTPException(403,"Invitation has no fixed release. Request a new invitation.")
            if review_id is not None:
                pick=db.execute("SELECT * FROM course_versions WHERE course_id=%s AND version=%s",
                    (course_id,selected_version)).fetchone()
            elif selected_version is not None:
                if invitation and db.execute(
                    "SELECT 1 FROM active_courses WHERE course_id=%s AND paused", (course_id,)
                ).fetchone():
                    raise HTTPException(403, "Course is paused.")
                pick=db.execute("SELECT * FROM course_versions WHERE course_id=%s AND version=%s AND release_channel IN ('test','gray','formal')",
                    (course_id,selected_version)).fetchone()
            else:
                pick = db.execute("""SELECT v.* FROM active_courses a JOIN course_versions v
                    USING (course_id,version) WHERE a.course_id=%s AND NOT a.paused""", (course_id,)).fetchone()
                if pick is None and learner_id is not None and family_id is not None:
                    pick=db.execute("""SELECT v.* FROM family_courses f JOIN course_versions v USING(course_id,version)
                        WHERE f.course_id=%s AND f.family_id=%s AND v.release_channel='family'""",(course_id,family_id)).fetchone()
            if pick is None:
                raise HTTPException(404, "Course is not published.")
            if unit_selection is not None:
                if learner_id is None or review_id is not None or invitation or require_invitation or practice is not None:
                    raise HTTPException(422,"Unit selection requires its guardian-owned learner.")
                # Serialize explicit unit starts for this learner. A lost response
                # or another device must not create a second unfinished normal room.
                db.execute("SELECT id FROM learners WHERE id=%s FOR NO KEY UPDATE",(learner_id,))
                from family_unit_sources import check_unit_release,active_unit_room
                check_unit_release(db,family_id,unit_selection,pick)
                if active_unit_room(db,learner_id,course_id,pick["version"]):
                    raise HTTPException(409,"An unfinished unit classroom exists. Continue it instead.")
            db.execute("""INSERT INTO classrooms (session_id,course_id,version,phase,expires_at,browser_token_hash,learner_id)
                       VALUES (%s,%s,%s,%s,CURRENT_TIMESTAMP + INTERVAL '24 hours',%s,%s)""",
                       (sid, course_id, pick["version"], start_phase(definition(pick)), _token_hash(token),learner_id))
            if recover_invitation:
                db.execute("UPDATE classroom_invitations SET opened_session_id=%s WHERE token_hash=%s AND course_id=%s",
                           (sid,_token_hash(invitation),course_id))
            if review_id is not None:
                from review_policy import focus_for_original
                plan=focus_for_original(db,learner_id,review["session_id"])
                db.execute("UPDATE learner_reviews SET retake_session_id=%s,focus_plan=%s WHERE id=%s",
                           (sid,Jsonb(plan),review_id))
            return self._snapshot(db, sid, token)

    def restore(self, sid, token=None, *, require_browser_token=False):
        with self.transaction() as db:
            return self._snapshot(db, sid, token, require_browser_token=require_browser_token)

    def submit(self, sid, event, token=None, *, require_browser_token=False):
        with self.transaction() as db:
            row = db.execute("""SELECT s.phase,s.browser_token_hash,v.*
                             FROM classrooms s JOIN course_versions v USING (course_id,version)
                             WHERE s.session_id=%s AND s.expires_at > CURRENT_TIMESTAMP FOR UPDATE OF s""",
                             (sid,)).fetchone()
            self._authorize(row, token, require_browser_token=require_browser_token)
            previous = db.execute("SELECT input FROM classroom_events WHERE session_id=%s AND event_id=%s",
                                  (sid, event.event_id)).fetchone()
            payload = event.stored_payload()
            if previous:
                if previous["input"] != payload:
                    raise HTTPException(409, "Event ID already used with a different payload.")
                return self._snapshot(db, sid, token)
            draft=definition(row)
            source=self._family_source(db,row)
            from family_caption import timed_checks
            caption_checks=timed_checks(source)
            caption_media_required=bool(caption_checks and row["phase"]=="w-original-media")
            caption_source_missing=bool(row["phase"] in caption_checks and not db.execute(
                "SELECT 1 FROM classroom_events WHERE session_id=%s AND stage='w-original-media' AND result='media_viewed' LIMIT 1",
                (sid,)).fetchone())
            step=next((item for item in (draft.workflow or []) if row["phase"] in {item.id,item.id+"-choice"}),None)
            exercise=None
            if step and step.kind=="workbook" and source and source.get("workbook"):
                from private_reading import workbook_binding
                exercise=workbook_binding(source,step.id)
            pupil_audio=None
            if step and step.kind=="reading" and source and source.get("pupil_audio"):
                from private_reading import pupil_audio_binding
                pupil_audio=pupil_audio_binding(source,step.id)
            pupil_exercise=None
            if step and step.kind=="pupil_activity" and source:
                from private_reading import pupil_exercise_binding
                pupil_exercise=pupil_exercise_binding(source,step.id)
            pupil_activity_audio_required=bool(pupil_exercise and pupil_exercise.audio)
            audio_required=bool(exercise and exercise.audio)
            phase, result = transition(draft,row["phase"],event,allow_legacy=row["definition"] is None,
                caption_media_required=caption_media_required,caption_source_missing=caption_source_missing,
                workbook_audio_required=audio_required,pupil_audio_required=bool(pupil_audio),
                pupil_activity_audio_required=pupil_activity_audio_required)
            if step and step.kind=="media" and result=="media_viewed" and any(
                    item.reader_id=="family-pdf" for item in draft.workflow or []):
                from unit_media import checked_companion
                try:
                    checked_companion(db,source or {},step.id,step.media_sha,step.media_kind,step.prompt)
                except HTTPException as exc:
                    if exc.status_code==429:
                        raise
                    result="media_unavailable"
                except (KeyError,ValueError,TypeError):
                    # Optional companion does not invalidate original reading or workbook.
                    result="media_unavailable"
            if step and result=="unit_object_observed":
                from unit_objects import object_step_matches
                try:
                    object_step_matches(source or {},step)
                except (HTTPException,KeyError,ValueError,TypeError):
                    # Keep the original course sequence even if the optional
                    # practice can no longer verify its exact source.
                    result="unit_object_unverified"
            if caption_media_required and result=="media_viewed":
                if source.get("scene_recipe"):
                    from family_scenes import scene_source_available
                    available=scene_source_available(db,source)
                elif source.get("transcript_windows"):
                    from family_transcript import transcript_windows_available
                    available=transcript_windows_available(db,source)
                else:
                    available=self._caption_source_available(db,source)
                if not available:
                    phase,result="done","media_unavailable"
            if step and step.kind=="pupil_activity" and result in {"pupil_activity_attempted","pupil_activity_audio_completed"}:
                from private_reading import checked_pupil_exercise_step,checked_pupil_activity_audio
                try:
                    checked_pupil_exercise_step(source,step)
                    if pupil_activity_audio_required:
                        checked_pupil_activity_audio(db,source,step.id,pupil_exercise)
                except (HTTPException,KeyError,ValueError,TypeError):
                    if result=="pupil_activity_audio_completed":
                        raise HTTPException(409,"Original pupil activity audio is unavailable.")
                    result="pupil_activity_unavailable"
                if pupil_activity_audio_required and result in {"pupil_activity_attempted","pupil_activity_audio_completed"}:
                    played=db.execute("""SELECT 1 FROM classroom_events WHERE session_id=%s AND stage=%s
                        AND result='pupil_activity_audio_completed' LIMIT 1""",(sid,step.id)).fetchone()
                    if result=="pupil_activity_attempted" and not played:
                        raise HTTPException(409,"Play this original pupil activity audio before reporting an attempt.")
                    if result=="pupil_activity_audio_completed" and played:
                        return self._snapshot(db,sid,token)
            if step and step.kind=="workbook" and result in {"workbook_attempted","workbook_audio_completed"}:
                from private_reading import checked_workbook_step,checked_workbook_audio
                try:
                    checked_workbook_step(source,step)
                    if audio_required:
                        checked_workbook_audio(db,source,step.id,exercise)
                except (HTTPException,KeyError,ValueError,TypeError):
                    if result=="workbook_audio_completed":
                        raise HTTPException(409,"Original exercise source is unavailable.")
                    result="workbook_unavailable"
                if audio_required and result in {"workbook_attempted","workbook_audio_completed"}:
                    played=db.execute("""SELECT 1 FROM classroom_events WHERE session_id=%s AND stage=%s
                        AND result='workbook_audio_completed' LIMIT 1""",(sid,step.id)).fetchone()
                    if result=="workbook_attempted" and not played:
                        raise HTTPException(409,"Original audio must play before reporting an attempt.")
                    if result=="workbook_audio_completed" and played:
                        return self._snapshot(db,sid,token)
            if pupil_audio:
                from private_reading import checked_pupil_audio
                results={r["result"] for r in db.execute(
                    "SELECT result FROM classroom_events WHERE session_id=%s AND stage=%s",
                    (sid,step.id)).fetchall()}
                if result in {"pupil_audio_completed","pupil_audio_unavailable"}:
                    if result=="pupil_audio_completed":
                        checked_pupil_audio(db,source,step.id,pupil_audio)
                    if result in results:
                        return self._snapshot(db,sid,token)
                elif result=="reading_viewed":
                    if "pupil_audio_unavailable" not in results:
                        if "pupil_audio_completed" not in results:
                            raise HTTPException(409,"Play the original pupil audio or explicitly skip it.")
                        checked_pupil_audio(db,source,step.id,pupil_audio)
            ref=getattr(step,"competency_id",None) if step else None
            db.execute("INSERT INTO classroom_events (session_id,event_id,input,result,stage,competency_id) VALUES (%s,%s,%s,%s,%s,%s)",
                       (sid, event.event_id, Jsonb(payload), result, row["phase"],ref))
            db.execute("UPDATE classrooms SET phase=%s,result=%s WHERE session_id=%s", (phase, result, sid))
            return self._snapshot(db, sid, token)

    def studio_login(self, token):
        with self.transaction() as db:
            db.execute("DELETE FROM studio_sessions WHERE expires_at <= CURRENT_TIMESTAMP")
            db.execute("""INSERT INTO studio_sessions (token_hash,expires_at)
                     VALUES (%s,CURRENT_TIMESTAMP + INTERVAL '8 hours')""", (_token_hash(token),))

    def studio_authorized(self, token):
        if not token or len(token) > 100:
            return False
        with self.transaction() as db:
            return db.execute("""SELECT 1 FROM studio_sessions
                WHERE token_hash=%s AND expires_at > CURRENT_TIMESTAMP""", (_token_hash(token),)).fetchone() is not None

    def studio_logout(self, token):
        if token and len(token) <= 100:
            with self.transaction() as db:
                db.execute("DELETE FROM studio_sessions WHERE token_hash=%s", (_token_hash(token),))

    def create_invitation(self, course_id, token, release_version=None, *, expected_version=None):
        with self.transaction() as db:
            self._lock_course(db, course_id)
            active = db.execute("SELECT version,paused FROM active_courses WHERE course_id=%s", (course_id,)).fetchone()
            if (active and active["paused"]) or (release_version is None and not active):
                raise HTTPException(404, "Course is not open for new classrooms.")
            if release_version is None:
                if expected_version is not None:
                    self._check_revision(active,expected_version)
                release_version=active["version"]
            else:
                found=db.execute("SELECT 1 FROM course_versions WHERE course_id=%s AND version=%s AND release_channel IN ('test','gray')",
                    (course_id,release_version)).fetchone()
                if not found: raise HTTPException(404,"Preview release not found.")
            db.execute("""DELETE FROM classroom_invitations WHERE expires_at <= CURRENT_TIMESTAMP
                AND (opened_session_id IS NULL OR redeemed_at <= CURRENT_TIMESTAMP-INTERVAL '15 minutes')""")
            row = db.execute("""INSERT INTO classroom_invitations (token_hash,course_id,expires_at,release_version)
                VALUES (%s,%s,CURRENT_TIMESTAMP + INTERVAL '24 hours',%s) RETURNING expires_at""",
                (_token_hash(token), course_id,release_version)).fetchone()
            return {"token":token,"expires_at":row["expires_at"],"version":release_version}

    def reports(self):
        with self.transaction() as db:
            rows = db.execute("""WITH recent AS (
                SELECT session_id,course_id,version,phase,started_at FROM classrooms c
                WHERE NOT EXISTS(SELECT 1 FROM family_courses f WHERE f.course_id=c.course_id)
                ORDER BY started_at DESC,session_id LIMIT 100
            )
            SELECT r.session_id AS id,r.course_id,r.version AS course_version,r.phase AS stage,
                r.started_at AS created_at, COALESCE(MAX(e.created_at),r.started_at) AS updated_at,
                COALESCE(jsonb_agg(jsonb_build_object('stage',e.stage,'result',e.result)
                    ORDER BY e.created_at,e.event_id) FILTER (WHERE e.stage IS NOT NULL),'[]'::jsonb) AS evidence
            FROM recent r LEFT JOIN classroom_events e USING (session_id)
            GROUP BY r.session_id,r.course_id,r.version,r.phase,r.started_at
            ORDER BY r.started_at DESC,r.session_id""").fetchall()
            return {"sessions": rows}

    def get_draft(self, course_id):
        with self.transaction() as db:
            return db.execute("""SELECT revision,base_version,draft FROM studio_drafts
                WHERE course_id=%s""", (course_id,)).fetchone()

    def save_draft(self, course_id, base_version, revision, draft):
        with self.transaction() as db:
            self._lock_course(db, course_id)
            self._check_revision(self._active(db, course_id), base_version)
            current = db.execute("SELECT revision FROM studio_drafts WHERE course_id=%s", (course_id,)).fetchone()
            if (current["revision"] if current else 0) != revision:
                raise HTTPException(409, "Draft changed in another tab. Reload before saving.")
            return db.execute("""INSERT INTO studio_drafts (course_id,revision,base_version,draft)
                VALUES (%s,%s,%s,%s) ON CONFLICT (course_id) DO UPDATE
                SET revision=EXCLUDED.revision,base_version=EXCLUDED.base_version,draft=EXCLUDED.draft
                RETURNING revision,base_version,draft""", (course_id,revision+1,base_version,Jsonb(draft))).fetchone()

    def set_paused(self, course_id, expected_version, paused):
        with self.transaction() as db:
            self._lock_course(db, course_id)
            current=db.execute("SELECT version,paused FROM active_courses WHERE course_id=%s",(course_id,)).fetchone()
            self._check_revision(current,expected_version)
            row = db.execute("""UPDATE active_courses SET paused=%s WHERE course_id=%s RETURNING version,paused""",
                (paused,course_id)).fetchone()
            if not row:
                raise HTTPException(404, "Course is not published.")
            if paused or current["paused"]:
                # Clear any legacy invitation minted during a pause before
                # reopening. Repeated resume on an already-open course is safe.
                db.execute("DELETE FROM classroom_invitations WHERE course_id=%s AND redeemed_at IS NULL",
                           (course_id,))
            return row

    def versions(self, course_id):
        with self.transaction() as db:
            return db.execute("""SELECT version,published_at FROM course_versions WHERE course_id=%s AND release_channel='formal'
                ORDER BY version DESC""", (course_id,)).fetchall()

    def republish(self, course_id, expected_version, source_version):
        with self.transaction() as db:
            self._lock_course(db, course_id)
            self._check_revision(self._active(db, course_id), expected_version)
            old = db.execute("""SELECT * FROM course_versions WHERE course_id=%s AND version=%s AND release_channel='formal'""",
                (course_id,source_version)).fetchone()
            if not old:
                raise HTTPException(404, "Course version not found.")
            draft = definition(old) if old["definition"] is not None else None
            published=self._insert_version(db,course_id,self._next_version(db,course_id),old["prompt"],
                old["timeout_seconds"],old["flow"],draft)
            if old.get("knowledge_preparation_id"):
                db.execute("UPDATE course_versions SET knowledge_preparation_id=%s WHERE course_id=%s AND version=%s",
                           (old["knowledge_preparation_id"],course_id,published["version"]))
            return published


    def release_review(self,review_id,channel,*,staff_id=None,staff_token=None):
        from curriculum import Draft
        import staff_identity

        with self.transaction() as db:
            if staff_id is not None:
                staff_identity.require_locked(db,"reviewer",staff_token,staff_id)
            review=db.execute("SELECT * FROM course_reviews WHERE id=%s FOR UPDATE",(review_id,)).fetchone()
            if not review or review["status"]!="approved":
                raise HTTPException(409,"An approved review is required.")
            attributed=review["submitted_by_staff_id"] is not None and review["decided_by_staff_id"] is not None
            if ((staff_id is not None and (not attributed or staff_id==review["submitted_by_staff_id"]))
                    or (staff_id is None and (review["submitted_by_staff_id"] is not None or review["decided_by_staff_id"] is not None))):
                raise HTTPException(409,"Use an independently attributed review in the matching staff mode.")
            prior=db.execute("SELECT version,channel FROM course_review_releases WHERE review_id=%s",(review_id,)).fetchall()
            channels={row["channel"]:row["version"] for row in prior}
            course_id=review["course_id"]
            if channel in channels:
                return {"course_id":course_id,"version":channels[channel],"channel":channel}
            requires={"gray":"test","formal":"gray"}
            if channel in requires and requires[channel] not in channels:
                raise HTTPException(409,"Complete the previous release stage first.")
            self._lock_course(db,course_id)
            self._check_revision(self._active(db,course_id),review["base_version"])
            draft=Draft.model_validate(review["draft"])
            validate_course_template(course_id,draft)
            prompt=draft.activities["vision" if "vision" in draft.activities else "picture"].prompt
            version=self._next_version(db,course_id)
            self._insert_version(db,course_id,version,prompt,draft.timeout_seconds,draft.flow,draft,channel)
            if review["preparation_id"]:
                db.execute("UPDATE course_versions SET knowledge_preparation_id=%s WHERE course_id=%s AND version=%s",
                           (review["preparation_id"],course_id,version))
            db.execute("INSERT INTO course_review_releases(review_id,channel,course_id,version,released_by_staff_id) VALUES (%s,%s,%s,%s,%s)",
                       (review_id,channel,course_id,version,staff_id))
            return {"course_id":course_id,"version":version,"channel":channel}
