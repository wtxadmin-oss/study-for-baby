"""Personal knowledge records. Immutable source references survive re-parsing."""
from uuid import uuid4

from fastapi import HTTPException
from psycopg.types.json import Jsonb

DOC_COLUMNS = "id,name,sha256,revision,status,error,created_at"
SOURCE_COLUMNS = "source_id,source_type,title,text,page,url,retrieved_at"


class KnowledgeStore:
    def __init__(self, db):
        self.db = db

    def documents(self):
        with self.db.transaction() as conn:
            return conn.execute(f"SELECT {DOC_COLUMNS} FROM knowledge_documents ORDER BY created_at DESC LIMIT 100").fetchall()

    def submit(self, name, info):
        with self.db.transaction() as conn:
            return conn.execute(f"""INSERT INTO knowledge_documents(id,name,sha256,object_key,extension,size_bytes,status)
                VALUES (%s,%s,%s,%s,%s,%s,'queued') ON CONFLICT(name,sha256)
                DO UPDATE SET name=EXCLUDED.name RETURNING {DOC_COLUMNS}""",
                (uuid4(),name,info["sha256"],info["object_key"],info["extension"],info["size_bytes"])).fetchone()

    def retry(self, document_id):
        with self.db.transaction() as conn:
            row = conn.execute(f"""UPDATE knowledge_documents SET revision=revision+1,status='queued',
                error=NULL,claim=NULL,lease_until=NULL WHERE id=%s AND (status IN ('failed','ready')
                OR (status='processing' AND lease_until <= CURRENT_TIMESTAMP)) RETURNING {DOC_COLUMNS}""",(document_id,)).fetchone()
            if not row:
                raise HTTPException(409,"Document is missing or already queued/processing.")
            return row

    def pending(self):
        with self.db.transaction() as conn:
            return conn.execute("""SELECT id FROM knowledge_documents WHERE status='queued'
                OR (status='processing' AND lease_until <= CURRENT_TIMESTAMP)
                ORDER BY created_at LIMIT 5""").fetchall()

    def claim(self, document_id):
        with self.db.transaction() as conn:
            return conn.execute("""UPDATE knowledge_documents SET status='processing',claim=%s,
                lease_until=CURRENT_TIMESTAMP+INTERVAL '5 minutes'
                WHERE id=%s AND (status='queued' OR (status='processing' AND lease_until<=CURRENT_TIMESTAMP))
                RETURNING id,name,object_key,extension,revision,claim""",(uuid4(),document_id)).fetchone()

    def finish(self, job, chunks, error=None):
        with self.db.transaction() as conn:
            changed=conn.execute("""UPDATE knowledge_documents SET status=%s,error=%s,claim=NULL,lease_until=NULL
                WHERE id=%s AND claim=%s RETURNING id""",
                ("failed" if error else "ready",error,job["id"],job["claim"])).fetchone()
            if not changed or error:
                return
            for chunk in chunks:
                conn.execute("""INSERT INTO knowledge_sources(source_id,source_type,document_id,revision,title,text,page,ordinal)
                  VALUES (%s,'local',%s,%s,%s,%s,%s,%s)""",
                  (uuid4(),job["id"],job["revision"],job["name"],chunk["text"],chunk["page"],chunk["ordinal"]))

    def search(self, query):
        with self.db.transaction() as conn:
            return conn.execute("""SELECT s.source_id,s.source_type,s.title,s.text,s.page,s.url,s.retrieved_at
                FROM knowledge_sources s JOIN knowledge_documents d ON s.document_id=d.id AND s.revision=d.revision
                WHERE d.status='ready' AND (to_tsvector('simple',s.text) @@ plainto_tsquery('simple',%s)
                OR strpos(lower(s.text),lower(%s))>0)
                ORDER BY ts_rank(to_tsvector('simple',s.text),plainto_tsquery('simple',%s)) DESC,s.source_id LIMIT 6""",
                (query,query,query)).fetchall()

    def save_web(self, result):
        with self.db.transaction() as conn:
            return conn.execute(f"""INSERT INTO knowledge_sources(source_id,source_type,title,text,url,retrieved_at)
                VALUES (%s,'web',%s,%s,%s,CAST(%s AS timestamptz)) RETURNING {SOURCE_COLUMNS}""",
                (uuid4(),result["title"],result["text"],result["url"],result["retrieved_at"])).fetchone()

    def entries(self):
        with self.db.transaction() as conn:
            return conn.execute("SELECT * FROM knowledge_entries ORDER BY created_at DESC,id LIMIT 200").fetchall()

    def propose(self, body):
        with self.db.transaction() as conn:
            if body.source_ids:
                known=conn.execute("SELECT count(*) AS n FROM knowledge_sources WHERE source_id=ANY(%s::uuid[])",
                    (body.source_ids,)).fetchone()["n"]
                if known != len(set(body.source_ids)):
                    raise HTTPException(422,"Unknown knowledge source.")
            return conn.execute("""INSERT INTO knowledge_entries(id,kind,term,meaning,metadata,source_ids,status)
                VALUES (%s,%s,%s,%s,%s,%s,'pending') RETURNING *""",
                (uuid4(),body.kind,body.term,body.meaning,Jsonb(body.metadata),body.source_ids)).fetchone()

    def edit_pending(self, entry_id, body):
        with self.db.transaction() as conn:
            if body.source_ids:
                known=conn.execute("SELECT count(*) AS n FROM knowledge_sources WHERE source_id=ANY(%s::uuid[])",
                    (body.source_ids,)).fetchone()["n"]
                if known != len(set(body.source_ids)):
                    raise HTTPException(422,"Unknown knowledge source.")
            row=conn.execute("""UPDATE knowledge_entries SET kind=%s,term=%s,meaning=%s,metadata=%s,source_ids=%s
                WHERE id=%s AND status='pending' RETURNING *""",
                (body.kind,body.term,body.meaning,Jsonb(body.metadata),body.source_ids,entry_id)).fetchone()
            if not row:
                raise HTTPException(409,"Only pending entries may be edited.")
            return row
    def review(self, entry_id, status):
        with self.db.transaction() as conn:
            row=conn.execute("""UPDATE knowledge_entries SET status=%s WHERE id=%s AND status='pending' RETURNING *""",
                (status,entry_id)).fetchone()
            if not row:
                raise HTTPException(409,"Entry is missing or already reviewed.")
            return row

    def record_prepare(self, course_id, sources, entries, draft):
        with self.db.transaction() as conn:
            return conn.execute("""INSERT INTO knowledge_preparations(id,course_id,source_ids,entry_ids,draft)
                VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                (uuid4(),course_id,[x["source_id"] for x in sources],[x["id"] for x in entries],Jsonb(draft))) .fetchone()["id"]

    def course_provenance(self, course_id, version):
        with self.db.transaction() as conn:
            row=conn.execute("""SELECT p.id,p.source_ids,p.entry_ids,p.created_at
                FROM course_versions v JOIN knowledge_preparations p ON v.knowledge_preparation_id=p.id
                WHERE v.course_id=%s AND v.version=%s""",(course_id,version)).fetchone()
            if not row:
                return None
            row["sources"]=conn.execute(f"SELECT {SOURCE_COLUMNS} FROM knowledge_sources WHERE source_id=ANY(%s::uuid[]) ORDER BY source_id",
                (row["source_ids"],)).fetchall()
            row["entries"]=conn.execute("SELECT * FROM knowledge_entries WHERE id=ANY(%s::uuid[]) ORDER BY id",
                (row["entry_ids"],)).fetchall()
            return row