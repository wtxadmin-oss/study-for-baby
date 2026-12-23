"""Durable, teacher-only job queue for authoring candidates."""
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb

PUBLIC="id,status,attempt,error,result"


class AuthoringQueue:
    def __init__(self, db):
        self.db=db

    def enqueue(self, job_id, request, family_id=None):
        with self.db.transaction() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema()), 41014)")
            existing=conn.execute(f"SELECT {PUBLIC},request,family_id FROM authoring_jobs WHERE id=%s",(job_id,)).fetchone()
            if existing:
                if existing.pop("family_id")!=family_id:
                    raise HTTPException(404,"Authoring job not found.")
                if existing.pop("request")!=request:
                    raise HTTPException(409,"Request ID already used for another brief.")
                return existing
            count=conn.execute("SELECT count(*) AS total FROM authoring_jobs WHERE status IN ('queued','running')").fetchone()
            if count["total"]>=20:
                raise HTTPException(429,"Too many queued lessons.")
            if family_id is not None:
                daily=conn.execute("SELECT count(*) AS n FROM authoring_jobs WHERE family_id=%s AND created_at>now()-interval '24 hours'",(family_id,)).fetchone()
                if daily["n"]>=6:
                    raise HTTPException(429,"Daily family generation limit reached.")
            return conn.execute(f"INSERT INTO authoring_jobs(id,request,status,family_id) VALUES (%s,%s,'queued',%s) RETURNING {PUBLIC}",
                                (job_id,Jsonb(request),family_id)).fetchone()

    def status(self, job_id, family_id=None):
        with self.db.transaction() as conn:
            row=conn.execute(f"SELECT {PUBLIC} FROM authoring_jobs WHERE id=%s AND family_id IS NOT DISTINCT FROM %s::uuid",(job_id,family_id)).fetchone()
            if not row:
                raise HTTPException(404,"Authoring job not found.")
            return row

    def retry(self, job_id, family_id=None):
        with self.db.transaction() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema()), 41014)")
            count=conn.execute("SELECT count(*) AS total FROM authoring_jobs WHERE status IN ('queued','running')").fetchone()
            if count["total"]>=20:
                raise HTTPException(429,"Too many queued lessons.")
            row=conn.execute(f"""UPDATE authoring_jobs SET status='queued',error=NULL,updated_at=now()
                WHERE id=%s AND family_id IS NOT DISTINCT FROM %s::uuid AND status='failed' AND attempt<3 RETURNING {PUBLIC}""",(job_id,family_id)).fetchone()
            if not row:
                raise HTTPException(409,"Job not eligible for retry.")
            return row

    def claim(self,allow_model=True):
        with self.db.transaction() as conn:
            conn.execute("""UPDATE authoring_jobs SET status='failed',error='Worker expired; retry explicitly.',
                lease_until=NULL,updated_at=now() WHERE status='running' AND lease_until<=now()""")
            return conn.execute("""UPDATE authoring_jobs SET status='running',attempt=attempt+1,
                lease_until=now()+interval '5 minutes',updated_at=now()
                WHERE id=(SELECT id FROM authoring_jobs WHERE status='queued'
                          AND (%s OR (family_id IS NOT NULL AND request->>'mode'='template')) ORDER BY updated_at,id
                          LIMIT 1 FOR UPDATE SKIP LOCKED)
                RETURNING id,attempt,request,family_id""",(allow_model,)).fetchone()

    def succeed(self, job, response, entry_ids):
        with self.db.transaction() as conn:
            row=conn.execute("""SELECT id FROM authoring_jobs
              WHERE id=%s AND status='running' AND attempt=%s AND lease_until>now() FOR UPDATE""",
              (job["id"],job["attempt"])).fetchone()
            if not row:
                return
            if job.get("family_id") is None:
                conn.execute("""INSERT INTO knowledge_preparations(id,course_id,source_ids,entry_ids,draft)
                    VALUES (%s,%s,%s,%s,%s)""",(job["id"],job["request"]["course_id"],
                    [s["source_id"] for s in response["sources"]],entry_ids,Jsonb(response["draft"])))
                response={**response,"preparation_id":job["id"]}
            conn.execute("""UPDATE authoring_jobs SET status='succeeded',result=%s,
                lease_until=NULL,updated_at=now() WHERE id=%s""",(Jsonb(jsonable_encoder(response)),job["id"]))

    def fail(self, job):
        with self.db.transaction() as conn:
            conn.execute("""UPDATE authoring_jobs SET status='failed',error='Unable to prepare lesson; check provider and retry.',
                lease_until=NULL,updated_at=now() WHERE id=%s AND attempt=%s AND status='running'""",
                (job["id"],job["attempt"]))
