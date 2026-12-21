"""PostgreSQL is the source of truth; never silently fall back to RAM."""
import json
import os
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

import psycopg
from fastapi import HTTPException
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

COURSE = json.loads(Path(__file__).with_name("course.json").read_text(encoding="utf-8"))
COURSE_ID = COURSE["course_id"]
COURSE_COLUMNS = "course_id,version,step_id,prompt,timeout_seconds"


class PostgreSQL:
    def __init__(self, dsn=None, schema="public"):
        self.dsn = dsn
        self.schema = schema

    @contextmanager
    def transaction(self):
        # An explicit database is required; never accidentally use a default local cluster.
        dsn = self.dsn if self.dsn is not None else os.getenv("STUDY_DATABASE_URL")
        if not dsn and not os.getenv("PGDATABASE"):
            raise HTTPException(503, "Classroom database has not been configured.")
        with psycopg.connect(dsn or "", row_factory=dict_row, connect_timeout=4) as db:
            db.execute(sql.SQL("SET LOCAL search_path TO {}, pg_catalog").format(sql.Identifier(self.schema)))
            yield db

    def migrate(self):
        migration = Path(__file__).with_name("migrations") / "001_s04.sql"
        with self.transaction() as db:
            db.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema()), 41004)")
            db.execute(migration.read_text(encoding="utf-8"))
            db.execute(
                """INSERT INTO course_versions (course_id,version,step_id,prompt,timeout_seconds)
                VALUES (%(course_id)s,%(version)s,%(step_id)s,%(prompt)s,%(timeout_seconds)s)
                ON CONFLICT DO NOTHING""", COURSE
            )
            db.execute("INSERT INTO active_courses VALUES (%s,%s) ON CONFLICT DO NOTHING",
                       (COURSE_ID, COURSE["version"]))

    def health(self):
        with self.transaction() as db:
            return self._active(db)

    @staticmethod
    def _active(db):
        course = db.execute(
            """SELECT v.course_id,v.version,v.step_id,v.prompt,v.timeout_seconds
            FROM active_courses a JOIN course_versions v USING (course_id,version)
            WHERE a.course_id=%s""", (COURSE_ID,)
        ).fetchone()
        if course is None:
            raise HTTPException(503, "No published course.")
        return course

    def publish(self, expected_version, prompt):
        with self.transaction() as db:
            locked = db.execute("SELECT version FROM active_courses WHERE course_id=%s FOR UPDATE",
                                (COURSE_ID,)).fetchone()
            if locked is None:
                raise HTTPException(503, "No published course.")
            current = self._active(db)
            if locked["version"] != expected_version:
                raise HTTPException(409, "Course version changed. Reload before publishing.")
            if current["prompt"] == prompt:
                return current
            next_version = expected_version + 1
            result = db.execute(
                """INSERT INTO course_versions (course_id,version,step_id,prompt,timeout_seconds)
                VALUES (%s,%s,%s,%s,%s) RETURNING course_id,version,step_id,prompt,timeout_seconds""",
                (COURSE_ID, next_version, current["step_id"], prompt, current["timeout_seconds"])
            ).fetchone()
            db.execute("UPDATE active_courses SET version=%s WHERE course_id=%s", (next_version, COURSE_ID))
            return result

    @staticmethod
    def _snapshot(db, sid):
        row = db.execute(
            """SELECT s.session_id,s.phase,s.result,v.course_id,v.version,v.step_id,v.prompt,v.timeout_seconds
               FROM classrooms s JOIN course_versions v USING (course_id,version)
               WHERE s.session_id=%s AND s.expires_at > CURRENT_TIMESTAMP""", (sid,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "Classroom expired or missing.")
        return {
            "session_id": str(row["session_id"]), "phase": row["phase"], "result": row["result"],
            "course": {key: row[key] for key in COURSE_COLUMNS.split(",")},
        }

    def start(self):
        sid = uuid4()
        with self.transaction() as db:
            pick = self._active(db)
            db.execute(
                """INSERT INTO classrooms (session_id,course_id,version,phase,expires_at)
                VALUES (%s,%s,%s,'vision',CURRENT_TIMESTAMP + INTERVAL '24 hours')""",
                (sid, pick["course_id"], pick["version"])
            )
            return self._snapshot(db, sid)

    def restore(self, sid):
        with self.transaction() as db:
            return self._snapshot(db, sid)

    def submit(self, sid, event):
        from domain import decide
        with self.transaction() as db:
            row = db.execute(
                """SELECT phase FROM classrooms WHERE session_id=%s
                   AND expires_at > CURRENT_TIMESTAMP FOR UPDATE""", (sid,)
            ).fetchone()
            if row is None:
                raise HTTPException(404, "Classroom expired or missing.")
            previous = db.execute("SELECT input FROM classroom_events WHERE session_id=%s AND event_id=%s",
                                  (sid, event.event_id)).fetchone()
            payload = event.model_dump(mode="json")
            if previous:
                if previous["input"] != payload:
                    raise HTTPException(409, "Event ID already used with a different payload.")
                return self._snapshot(db, sid)
            phase, result = decide(row["phase"], event)
            db.execute("INSERT INTO classroom_events (session_id,event_id,input,result) VALUES (%s,%s,%s,%s)",
                       (sid, event.event_id, Jsonb(payload), result))
            db.execute("UPDATE classrooms SET phase=%s,result=%s WHERE session_id=%s", (phase, result, sid))
            return self._snapshot(db, sid)
