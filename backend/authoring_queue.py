"""Durable, teacher-only job queue for authoring candidates."""
from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from psycopg.types.json import Jsonb

PUBLIC="id,status,attempt,error,result"


class AuthoringQueue:
    def __init__(self, db):
        self.db=db

    def enqueue(self, job_id, request):
        with self.db.transaction() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema()), 41014)")
            existing=conn.execute(f"SELECT {PUBLIC},request FROM authoring_jobs WHERE id=%s",(job_id,)).fetchone()
            if existing:
                if existing.pop("request")!=request:
                    raise HTTPException(409,"Request ID already used for another brief.")
                return existing
            count=conn.execute("SELECT count(*) AS total FROM authoring_jobs WHERE status IN ('queued','running')").fetchone()
            if count["total"]>=20:
                raise HTTPException(429,"Too many queued lessons.")
            return conn.execute(f"INSERT INTO authoring_jobs(id,request,status) VALUES (%s,%s,'queued') RETURNING {PUBLIC}",
                                (job_id,Jsonb(request))).fetchone()

    def status(self, job_id):
        with self.db.transaction() as conn:
            row=conn.execute(f"SELECT {PUBLIC} FROM authoring_jobs WHERE id=%s",(job_id,)).fetchone()
            if not row:
                raise HTTPException(404,"Authoring job not found.")
            return row

    def retry(self, job_id):
        with self.db.transaction() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema()), 41014)")
            count=conn.execute("SELECT count(*) AS total FROM authoring_jobs WHERE status IN ('queued','running')").fetchone()
            if count["total"]>=20:
                raise HTTPException(429,"Too many queued lessons.")
            row=conn.execute(f"""UPDATE authoring_jobs SET status='queued',error=NULL,updated_at=now()
                WHERE id=%s AND status='failed' AND attempt<3 RETURNING {PUBLIC}""",(job_id,)).fetchone()
            if not row:
                raise HTTPException(409,"Job not eligible for retry.")
            return row

    def claim(self):
        with self.db.transaction() as conn:
            conn.execute("""UPDATE authoring_jobs SET status='failed',error='Worker expired; retry explicitly.',
                lease_until=NULL,updated_at=now() WHERE status='running' AND lease_until<=now()""")
            return conn.execute("""UPDATE authoring_jobs SET status='running',attempt=attempt+1,
                lease_until=now()+interval '5 minutes',updated_at=now()
                WHERE id=(SELECT id FROM authoring_jobs WHERE status='queued' ORDER BY updated_at,id
                          LIMIT 1 FOR UPDATE SKIP LOCKED)
                RETURNING id,attempt,request""").fetchone()

    def succeed(self, job, response, entry_ids):
        with self.db.transaction() as conn:
            row=conn.execute("""SELECT id FROM authoring_jobs
              WHERE id=%s AND status='running' AND attempt=%s AND lease_until>now() FOR UPDATE""",
              (job["id"],job["attempt"])).fetchone()
            if not row:
                return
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
