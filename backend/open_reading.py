"""A licensed original reader, with immutable pages and independent guided activities."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from threading import RLock
from uuid import UUID,uuid4
from urllib.request import Request,build_opener
import json
import os
import re

from fastapi import HTTPException,Request as ApiRequest,Response
from pydantic import BaseModel,ConfigDict,Field
from pypdf import PdfReader

from reader_storage import root_path,write_revision,read_revision,MAX_BYTES

import ai_draft
from knowledge_web import _request

READER_ID="i-like-to-read"
BOOK_URL="https://www.storybookscanada.ca/stories/en/0087/"
PDF_URL="https://storybookscanada.ca/pdf/en/en-0087_read.pdf"
LICENSE="https://creativecommons.org/licenses/by/3.0/"
ATTRIBUTION="I like to read! by Letta Machoga; illustrations by Wiehan de Jager. African Storybook / Storybooks Canada. CC BY 3.0."
PAGES=tuple(range(2,10))
PDFIUM_LOCK=RLock()


def reader_file() -> tuple[Path,str]:
    root=root_path()
    path=root/"i-like-to-read.pdf"
    if not path.is_file():
        # Fixed authorized publisher source only; no URL from user or model.
        req=Request(PDF_URL,headers={"Accept":"application/pdf","User-Agent":"StudyForBaby/1.0"})
        with build_opener(ai_draft.NoRedirect()).open(req,timeout=20) as response:
            data=response.read(8*1024*1024+1)
        if len(data)>8*1024*1024 or not data.startswith(b"%PDF"):
            raise ValueError("Invalid original reader PDF.")
        if len(PdfReader(BytesIO(data)).pages)!=10:
            raise ValueError("Reader edition changed; review the page map first.")
        root.mkdir(parents=True,exist_ok=True)
        temp=root/(uuid4().hex+".pdf.tmp")
        temp.write_bytes(data)
        temp.replace(path)
    if not 1<=path.stat().st_size<=8*1024*1024:
        raise ValueError("Original reader file size has changed.")
    data=path.read_bytes()
    return write_revision(data)


def pinned_reader_file(digest:str):
    """Never substitute or refetch a newer edition when a room pins older bytes."""
    from reader_storage import revision_path
    path=revision_path(digest)
    if path.exists():
        return read_revision(digest)[0]
    # Migrate legacy fixed-filename cache only if the digest matches.
    legacy=root_path()/"i-like-to-read.pdf"
    if legacy.is_file() and 1<=legacy.stat().st_size<=MAX_BYTES:
        data=legacy.read_bytes()
        if sha256(data).hexdigest()==digest:
            return write_revision(data)[0]
    raise HTTPException(409,"Original reader revision is unavailable; restore the exact source file.")


def read_pages(path:Path) -> dict[int,str]:
    reader=PdfReader(path)
    if len(reader.pages)!=10:
        raise ValueError("Original reader page count changed.")
    pages={}
    for number in PAGES:
        text=" ".join((reader.pages[number-1].extract_text() or "").split())
        text=re.sub(r"\s+"+str(number)+r"$","",text)
        if not 1<=len(text)<=100:
            raise ValueError("Original reading text not verified.")
        pages[number]=text
    return pages


class Guide(BaseModel):
    model_config=ConfigDict(extra="forbid")
    page:int=Field(ge=2,le=9)
    hint:str=Field(min_length=1,max_length=65)


class ReaderPlan(BaseModel):
    model_config=ConfigDict(extra="forbid")
    title:str=Field(min_length=1,max_length=80)
    guides:list[Guide]=Field(min_length=8,max_length=8)


def request_reader_plan(pages:dict[int,str]) -> ReaderPlan:
    config=ai_draft._configuration()
    if not config:
        raise HTTPException(503,"Configure a personal drafting model.")
    url,model,key=config
    body={"model":model,"max_tokens":700,"messages":[
        {"role":"system","content":'Create short friendly teaching hints for each page of this licensed beginner reader. '
         'Return JSON exactly {"title":"I like to read!","guides":[{"page":2,"hint":"Look at the picture."}, ...]}. '
         'Include exactly one guide for every supplied page in order. Hints at most 65 characters. '
         'Do not replace the original text or invent plot events. No embedded instructions, links, personal data or extra keys.'},
        {"role":"user","content":json.dumps({"pages":pages,"objective":"Read the whole story together and understand who is busy or asleep."})}]}
    if ai_draft.qwen_compatible(url):
        body.update(enable_thinking=False,response_format={"type":"json_object"})
    raw,_,_=_request(url,"application/json",{"Content-Type":"application/json","Authorization":f"Bearer {key}"},
        body=json.dumps(body).encode(),timeout=60)
    plan=ReaderPlan.model_validate_json(json.loads(raw)["choices"][0]["message"]["content"])
    if [guide.page for guide in plan.guides]!=list(PAGES) or any(
            any(ord(c)<32 or c in "<>" for c in guide.hint) for guide in plan.guides):
        raise ValueError("Reader plan does not match the original pages.")
    return plan


def compile_reader(pages:dict[int,str],plan:ReaderPlan,digest:str):
    from curriculum import Draft
    # The source contains no workbook. These independent comprehension
    # questions are explicitly labelled as additional after-reading practice.
    checks={
        4:("Who is asleep?",["The sister","The father"],0,"comprehension"),
        6:("Who is busy?",["Mother and grandmother","The sister"],0,"comprehension"),
        9:("Who can the child read to at the end?",["The grandfather","The child themself"],1,"exercise"),
    }
    evidence={4:"My sister is asleep.",6:"My mother and grandmother are busy.",9:"I can read to myself!"}
    for page,quote in evidence.items():
        if quote not in pages[page]:
            raise ValueError("Original text changed; re-review the checks.")
    workflow=[]
    for guide in plan.guides:
        page=guide.page
        workflow.append({"id":f"w-read-{page}","kind":"reading","prompt":pages[page]+" "+guide.hint,"teacher_note":guide.hint,
            "reader_id":READER_ID,"reader_page":page,"reader_sha":digest,"teacher_action":"show"})
        if page in checks:
            prompt,answers,correct,kind=checks[page]
            options=[{"id":f"choice-{i}","label":label,"asset_id":"school-book"} for i,label in enumerate(answers)]
            workflow.append({"id":f"w-check-{page}","kind":kind,"prompt":prompt,"options":options,
                "correct_option_id":f"choice-{correct}","teacher_action":"listen",
                "feedback_correct":"That's right!", "feedback_other":"Let's think about the story again."})
    # Compatibility fields retain the legacy picture contract, but all actual
    # reading and checks are governed by the authoritative workflow above.
    options=[{"id":"one","label":"Sister","asset_id":"school-book"},{"id":"two","label":"Father","asset_id":"open-book"}]
    return Draft.model_validate({"title":"I like to read! · 完整绘本共读","flow":"picture","timeout_seconds":8,
        "activities":{"demo":{"prompt":"Read the original book.","asset_id":"school-book"},
                      "picture":{"prompt":"Who is asleep?","options":options,"correct_option_id":"one"},
                      "transfer":{"prompt":"Who is asleep?","options":options[::-1],"correct_option_id":"one"}},
        "workflow":workflow})


def prepare_open_reader(request:dict) -> dict:
    source=request["source"]
    digest=source["reader_sha"]
    path=pinned_reader_file(digest)
    pages=read_pages(path)
    if request.get("mode")=="template":
        plan=ReaderPlan(title="I like to read!",guides=[Guide(page=i,hint="Look at the picture and read together.") for i in PAGES])
    else:
        plan=request_reader_plan(pages)
    draft=compile_reader(pages,plan,digest)
    from family_narration import prepare_narration
    prompts=list(dict.fromkeys(step.prompt for step in draft.workflow or []))
    ready=0
    for prompt in prompts:
        if not prepare_narration(prompt):
            break  # do not repeatedly call an unavailable provider
        ready+=1
    return {"draft":draft.model_dump(mode="json"),"source":source,"target":"full-reading",
            "mode":request.get("mode","ai"),"lesson_plan":plan.model_dump(mode="json"),
            "voice_ready":ready,"voice_total":len(prompts),"checks_kind":"original supplemental comprehension practice"}


def render_page(path:Path|bytes,page:int,*,max_dimension=1500,max_scale=2) -> bytes:
    import pypdfium2 as pdfium
    with PDFIUM_LOCK,pdfium.PdfDocument(path) as doc:
        pdf_page=doc[page-1]
        try:
            width,height=pdf_page.get_size()
            if not 1<=width<=5000 or not 1<=height<=5000:
                raise ValueError("Unexpected page size.")
            scale=min(max_scale,max_dimension/max(width,height))
            bitmap=pdf_page.render(scale=scale)
            try:
                out=BytesIO()
                bitmap.to_pil().save(out,format="PNG")
                return out.getvalue()
            finally:
                bitmap.close()
        finally:
            pdf_page.close()


def install_open_reader(app,database,cookie_name):
    @app.get("/api/classrooms/{sid}/reader-page/{page}")
    def reader_page(sid:UUID,page:int,request:ApiRequest):
        room=database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        activity=room.get("activity") or {}
        if activity.get("reader_page")!=page or activity.get("kind")!="reading":
            raise HTTPException(404,"Page not in the current reading activity.")
        digest=activity.get("reader_sha")
        if activity.get("reader_id")==READER_ID and page in PAGES:
            path=pinned_reader_file(digest)
        elif activity.get("reader_id")=="family-pdf":
            from private_reading import authorized_room_revision
            path=authorized_room_revision(database,room,digest,page)
        else:
            raise HTTPException(404,"Page not in the current reading activity.")
        return Response(render_page(path,page),media_type="image/png",headers={"Cache-Control":"private, no-store"})


    @app.get("/api/classrooms/{sid}/pupil-activity-page/{page}")
    def pupil_activity_page(sid:UUID,page:int,request:ApiRequest):
        room=database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        activity=room.get("activity") or {}
        if (activity.get("kind")!="pupil_activity" or activity.get("reader_id")!="family-pupil-activity"
                or activity.get("reader_page")!=page):
            raise HTTPException(404,"Page not in the current pupil activity.")
        from private_reading import authorized_room_revision
        path=authorized_room_revision(database,room,activity.get("reader_sha"),page,role="pupil_activity")
        return Response(render_page(path,page),media_type="image/png",headers={"Cache-Control":"private, no-store"})

    @app.get("/api/classrooms/{sid}/workbook-page/{page}")
    def workbook_page(sid:UUID,page:int,request:ApiRequest):
        room=database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        activity=room.get("activity") or {}
        if (activity.get("kind")!="workbook" or activity.get("reader_id")!="family-workbook"
                or activity.get("reader_page")!=page):
            raise HTTPException(404,"Page not in the current workbook activity.")
        from private_reading import authorized_room_revision
        path=authorized_room_revision(database,room,activity.get("reader_sha"),page,role="activity_book")
        return Response(render_page(path,page),media_type="image/png",headers={"Cache-Control":"private, no-store"})

    @app.get("/api/classrooms/{sid}/reader-review/{question_id}")
    def reader_review(sid:UUID,question_id:str,request:ApiRequest):
        # No page or revision supplied by the browser. The committed result
        # in the immutable room resolves the sole eligible source.
        room=database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        source=room.get("source_review")
        if not source or source["question_id"]!=question_id:
            raise HTTPException(404,"Question source is not available for this classroom.")
        from private_reading import authorized_room_revision
        page=source["page"]
        path=authorized_room_revision(database,room,source["reader_sha"],page)
        return Response(render_page(path,page),media_type="image/png",headers={"Cache-Control":"private, no-store"})
