"""Teacher-only knowledge centre, local and web inputs never auto-publish."""
import asyncio
import json
import logging
import os
from contextlib import suppress
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, ConfigDict, Field

import ai_draft
import lesson_authoring
from authoring_queue import AuthoringQueue
import knowledge_ingest as ingest
import knowledge_web as web
from knowledge_store import KnowledgeStore
from studio import CourseID

logger=logging.getLogger(__name__)
Mode=Literal["local","web","mixed"]
MAX_UPLOAD=10*1024*1024


class Query(BaseModel):
    model_config=ConfigDict(extra="forbid")
    query: str=Field(min_length=1,max_length=300)
    mode: Mode="local"


class Entry(BaseModel):
    model_config=ConfigDict(extra="forbid")
    kind: Literal["word","sentence","competency","relationship"]
    term: str=Field(min_length=1,max_length=160)
    meaning: str=Field(min_length=1,max_length=500)
    metadata: dict=Field(default_factory=dict)
    source_ids: list[UUID]=Field(default_factory=list,max_length=20)


class Review(BaseModel):
    status: Literal["approved","rejected"]


class Prepare(BaseModel):
    model_config=ConfigDict(extra="forbid")
    objective: str=Field(min_length=1,max_length=300)
    mode: Mode="local"
    course_id: CourseID
    lesson: lesson_authoring.Brief | None = None


class AuthoringRequest(Prepare):
    model_config=ConfigDict(extra="forbid")
    request_id: UUID
    lesson: lesson_authoring.Brief


def install_knowledge(app, database, require_editor):
    store=KnowledgeStore(database)
    jobs=AuthoringQueue(database)
    router=APIRouter(prefix="/api/studio/knowledge",dependencies=[Depends(require_editor)])

    def process(document_id):
        job=store.claim(document_id)
        if not job:
            return
        try:
            chunks=ingest.parse_document(job["object_key"],job["extension"])
            if not chunks:
                raise ingest.KnowledgeIngestError("No text found")
            store.finish(job,chunks)
        except Exception:
            logger.warning("Knowledge parse failed for %s",document_id)
            store.finish(job,[],error="Unable to extract text; check the document or retry.")

    async def worker():
        while True:
            try:
                pending=await asyncio.to_thread(store.pending)
                for row in pending:
                    await asyncio.to_thread(process,row["id"])
            except Exception:
                logger.warning("Knowledge worker could not claim jobs")
            await asyncio.sleep(5)

    @app.on_event("startup")
    async def start_worker():
        app.state.knowledge_worker=asyncio.create_task(worker()) if os.getenv("STUDY_KNOWLEDGE_STORAGE") else None

    @app.on_event("shutdown")
    async def stop_worker():
        task=getattr(app.state,"knowledge_worker",None)
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    @router.get("/status")
    def status():
        return {"web_available":web.web_available(),"ai_available":ai_draft.available(),
                "storage_configured":bool(os.getenv("STUDY_KNOWLEDGE_STORAGE"))}

    @router.get("/documents")
    def documents():
        return {"documents":store.documents()}

    @router.post("/documents",status_code=202)
    def upload(tasks: BackgroundTasks,file: UploadFile=File(...)):
        name=Path((file.filename or "").replace("\\","/")).name
        if not name or len(name)>180 or any(ord(ch)<32 for ch in name):
            raise HTTPException(422,"Invalid filename.")
        data=file.file.read(MAX_UPLOAD+1)
        if not data or len(data)>MAX_UPLOAD:
            raise HTTPException(413,"Document must be between 1 byte and 10 MiB.")
        try:
            info=ingest.save_document(name,data)
        except ingest.KnowledgeIngestError as exc:
            raise HTTPException(422,str(exc)) from exc
        row=store.submit(name,info)
        if row["status"]=="queued":
            tasks.add_task(process,row["id"])
        return row

    @router.post("/documents/{document_id}/retry",status_code=202)
    def retry(document_id: UUID,tasks: BackgroundTasks):
        row=store.retry(document_id)
        tasks.add_task(process,row["id"])
        return row

    def select_sources(query, mode):
        query=query.strip()
        if not query:
            raise HTTPException(422,"Query is required.")
        sources=store.search(query) if mode in ("local","mixed") else []
        warning=None
        if mode=="web" or (mode=="mixed" and len(sources)<3):
            if not web.web_available():
                if mode=="web":
                    raise HTTPException(503,"Configure a personal web search provider first.")
                warning="Web search not configured; only local results returned."
            else:
                try:
                    found=web.search_web(query[:240],limit=3)
                    sources.extend(store.save_web(row) for row in found)
                except web.KnowledgeWebError as exc:
                    if mode=="web":
                        raise HTTPException(502,"Web search failed.") from exc
                    warning="Web search failed; only local results returned."
        return sources,warning

    @router.post("/search")
    def search(body: Query):
        rows,warning=select_sources(body.query,body.mode)
        return {"sources":rows,"warning":warning}

    @router.get("/entries")
    def entries():
        return {"entries":store.entries()}

    @router.post("/entries",status_code=201)
    def propose(body: Entry):
        if not body.term.strip() or not body.meaning.strip() or len(json.dumps(body.metadata))>4000:
            raise HTTPException(422,"Invalid entry fields.")
        return store.propose(body)

    @router.put("/entries/{entry_id}")
    def edit_pending(entry_id: UUID,body: Entry):
        if not body.term.strip() or not body.meaning.strip() or len(json.dumps(body.metadata))>4000:
            raise HTTPException(422,"Invalid entry fields.")
        return store.edit_pending(entry_id,body)

    class FetchURL(BaseModel):
        url: str=Field(min_length=1,max_length=2048)

    @router.post("/fetch")
    def fetch(body: FetchURL):
        try:
            return {"source":store.save_web(web.fetch_web_content(body.url))}
        except web.KnowledgeWebError as exc:
            raise HTTPException(502,"Public webpage could not be retrieved.") from exc
    @router.post("/entries/{entry_id}/review")
    def review(entry_id: UUID, body: Review):
        return store.review(entry_id,body.status)

    def build_preparation(body: Prepare):
        # Model runs only on explicit teacher action. Candidate, never a publication.
        if not ai_draft.available():
            raise HTTPException(503,"Configure a personal drafting model first.")
        database.require_revision(body.course_id,0)
        topic=lesson_authoring.resolve_topic(database,body.lesson.topic) if body.lesson else None
        target=topic["entry"]["term"] if topic else ai_draft.lesson_target(body.objective)
        rows=store.search(target) if body.mode=="mixed" else []
        if body.mode=="local":
            rows,warning=select_sources(target,"local")
        elif body.mode=="web" or len(rows)<3:
            decision=ai_draft.plan_search(body.objective,target,len(rows)) if web.web_available() else target
            if decision or body.mode=="web":
                try:
                    found,warning=select_sources(decision or target,"web")
                    rows.extend(found)
                except HTTPException:
                    if body.mode=="web":
                        raise
                    warning="Web search unavailable; retained local sources."
            else:
                warning="Model chose not to supplement local sources."
        else:
            warning=None
        words=[e for e in store.entries() if e["status"]=="approved"]
        # Pass the most relevant approved curriculum entries; raw sources are untrusted context.
        terms=set(body.objective.lower().replace("."," ").split()) | {target}
        relevant=[e for e in words if any(t in e["term"].lower() for t in terms if len(t)>1)][:8]
        if topic:
            chosen=topic["entry"]
            relevant=[chosen]+[item for item in relevant if item["id"]!=chosen["id"]][:7]
        context={"sources":[{"id":str(r["source_id"]),"snippet":r["text"][:700]} for r in rows[:6]],
                 "approved":[{"id":str(e["id"]),"kind":e["kind"],"term":e["term"],"meaning":e["meaning"]} for e in relevant]}
        plan=None
        if body.lesson is not None:
            draft,plan=lesson_authoring.generate(body.course_id,body.objective,body.lesson,context,topic=topic)
        else:
            draft=ai_draft.generate(body.course_id,body.objective,context=context)
        result=draft.model_dump(mode="json")
        return {"draft":result,"sources":rows[:6],"warning":warning,"lesson_plan":plan},relevant

    @router.post("/prepare")
    def prepare(body: Prepare):
        response,relevant=build_preparation(body)
        preparation=store.record_prepare(body.course_id,response["sources"],relevant,response["draft"])
        return {**response,"preparation_id":preparation}

    @router.post("/authoring-jobs",status_code=202)
    def enqueue(body: AuthoringRequest):
        if not ai_draft.available():
            raise HTTPException(503,"Configure a personal drafting model first.")
        database.require_revision(body.course_id,0)
        lesson_authoring.resolve_topic(database,body.lesson.topic)
        return jobs.enqueue(body.request_id,body.model_dump(mode="json",exclude={"request_id"}))

    @router.get("/authoring-jobs/{job_id}")
    def job_status(job_id: UUID):
        return jobs.status(job_id)

    @router.post("/authoring-jobs/{job_id}/retry",status_code=202)
    def retry_job(job_id: UUID):
        if not ai_draft.available():
            raise HTTPException(503,"Configure a personal drafting model first.")
        return jobs.retry(job_id)

    def process_authoring():
        job=jobs.claim()
        if not job:
            return
        try:
            if job["family_id"] is not None:
                from family_authoring import prepare_family
                jobs.succeed(job,prepare_family(job["request"]),[])
            else:
                response,relevant=build_preparation(Prepare.model_validate(job["request"]))
                jobs.succeed(job,response,[x["id"] for x in relevant])
        except Exception:
            logger.warning("Lesson authoring failed for job %s",job["id"])
            jobs.fail(job)

    async def authoring_worker():
        while True:
            try:
                await asyncio.to_thread(process_authoring)
            except Exception:
                logger.warning("Authoring worker could not claim a job")
            await asyncio.sleep(2)

    @app.on_event("startup")
    async def start_authoring_worker():
        app.state.authoring_worker=asyncio.create_task(authoring_worker()) if ai_draft.available() else None

    @app.on_event("shutdown")
    async def stop_authoring_worker():
        task=getattr(app.state,"authoring_worker",None)
        if task:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    @router.get("/course-provenance/{course_id}/{version}")
    def course_provenance(course_id: CourseID,version: int):
        return store.course_provenance(course_id,version)

    app.include_router(router)
