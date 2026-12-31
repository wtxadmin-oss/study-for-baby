"""Guardian-reviewed private lessons, using the shared authoring queue and classroom engine."""
from hashlib import sha256
import json
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator

import ai_draft
import lesson_authoring
from authoring_queue import AuthoringQueue, PUBLIC
from curriculum import Draft, definition, validate_course_template
from knowledge_web import _request
from family_objectives import GOALS,PHONICS_GROUPS,unit_objectives

Target = Literal["ball", "car", "red", "book", "pencil","phonics-book-1","phonics-book-2","full-reading"]
TOPICS = {
    "ball": (["soccer-ball","car"],["playground-ball","toy-truck"],11),
    "car": (["car","soccer-ball"],["toy-truck","playground-ball"],12),
    "red": (["red-circle","blue-circle"],["red-square","blue-square"],13),
    "book": (["school-book","pencil"],["open-book","yellow-pencil"],14),
    "pencil": (["pencil","school-book"],["yellow-pencil","open-book"],15),
}


class FamilyBrief(BaseModel):
    model_config=ConfigDict(extra="forbid")
    request_id: UUID
    book_id: UUID | None=None
    media_id: UUID | None=None
    target: Target
    topic_index: int | None=Field(default=None,ge=0,le=100)
    mode: Literal["ai","template"]="ai"
    include_media: bool=False

    @model_validator(mode="after")
    def one_source(self):
        if bool(self.book_id)==bool(self.media_id) or (self.media_id and self.topic_index is not None):
            raise ValueError("Select exactly one family source.")
        if self.include_media and not self.media_id:
            raise ValueError("Original media requires an owned upload.")
        return self


class FamilyPlan(BaseModel):
    model_config=ConfigDict(extra="forbid")
    title: str=Field(min_length=1,max_length=80)
    stages: list[Literal["demo","picture","speaking","transfer"]]=Field(min_length=3,max_length=5)


def request_family_plan(target:str,source:dict) -> FamilyPlan:
    config=ai_draft._configuration()
    if not config:
        raise HTTPException(503,"A drafting model is not configured.")
    url,model,key=config
    body={"model":model,"max_tokens":384,"messages":[
        {"role":"system","content":"Plan a short child English practice with the one specified word. "
         'Return exactly one JSON object like {"title":"Book practice","stages":["demo","picture","speaking","transfer"]}. '
         "The stages array contains only strings, never objects. Exactly two top-level keys: title and stages. "
         "Exactly one demo first, exactly one transfer last, one or two picture stages. "
         "At most one speaking stage. Do not add content, links, or claims about the referenced textbook."},
        {"role":"user","content":json.dumps({"target":target,"reference":source},ensure_ascii=False)}]}
    if ai_draft.qwen_compatible(url):
        body.update(enable_thinking=False,response_format={"type":"json_object"})
    raw,_,_=_request(url,"application/json",{"Content-Type":"application/json","Authorization":f"Bearer {key}"},
                     body=json.dumps(body).encode(),timeout=60)
    return FamilyPlan.model_validate_json(json.loads(raw)["choices"][0]["message"]["content"])


def source_snapshot(row: dict, topic_index: int | None) -> dict:
    units=unit_objectives(row)
    if topic_index is not None and topic_index>=len(units):
        raise HTTPException(422,"Select an available syllabus topic.")
    snapshot={k:row[k] for k in ("title","edition","level","source_url","source_kind","summary")}
    snapshot["topic"]=units[topic_index]["topic"] if topic_index is not None else None
    if topic_index is not None:
        unit=units[topic_index]
        snapshot["curriculum_reference"]={"url":unit.get("reference_url",row["source_url"]),
                                        "note":unit.get("reference_note","Reviewed source topic.")}
    snapshot["book_id"]=str(row["id"])
    snapshot["sha256"]=sha256(json.dumps(snapshot,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return snapshot


def media_snapshot(row:dict) -> dict:
    snapshot={"title":row["name"],"edition":"local","level":"guardian-selected","source_url":None,
              "source_kind":"private-media","summary":"Guardian-selected supplemental practice; media not analyzed.",
              "topic":None,"media_id":str(row["id"]),"mime":row["mime"],"size":row["size"]}
    snapshot["sha256"]=sha256(json.dumps(snapshot,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return snapshot


def _letter_activities(letter:str,foil:str,transfer_foil:str) -> dict:
    def choice(value,key):
        return {"id":key,"label":value,"asset_id":"letter-"+value}
    return {"demo":{"prompt":f"Look at the letter {letter}.","asset_id":"letter-"+letter},
            "picture":{"prompt":f"Choose the letter {letter}.","options":[choice(letter,"target"),choice(foil,"foil")],
                       "correct_option_id":"target"},
            "transfer":{"prompt":f"Find the letter {letter}.","options":[choice(transfer_foil,"foil"),choice(letter,"target")],
                        "correct_option_id":"target"}}


def _phonics_document(target:str,plan:FamilyPlan) -> dict:
    letters=PHONICS_GROUPS[target]
    # Four children-friendly letter rounds, max 16 activities. No scored listening
    # or phoneme mastery without a verified pure-sound recording.
    stages=list(dict.fromkeys(plan.stages))
    workflow=[]
    document=None
    for i,letter in enumerate(letters):
        fixed=_letter_activities(letter,letters[(i+1)%4],letters[(i+2)%4])
        if document is None:
            document={"title":plan.title,"flow":"picture","timeout_seconds":8,"activities":fixed}
        competency=21+"satpinmd".index(letter)
        for stage in stages:
            activity=fixed.get(stage,{"prompt":"Try saying the letter shown.","asset_id":"letter-"+letter,"options":[]})
            step={**activity,"kind":"letter" if stage in {"picture","transfer"} else stage,
                  "id":f"w-{len(workflow)+1}-{stage}","teacher_action":"show" if stage=="demo" else "listen"}
            if stage in {"picture","transfer"}:
                step.update(competency_id=f"48ce3822-2790-4bf8-8612-0ca1135400{competency}",
                            feedback_correct="Great job!",feedback_other="Let's look again.")
            workflow.append(step)
    document["workflow"]=workflow
    return document


def prepare_family(request: dict) -> dict:
    """The model proposes wording; fixed materials and the server define all answers."""
    target=request["target"]
    if target in {"caption-reading","transcript-reading","scene-reading","image-reading"}:
        from family_caption import prepare_caption
        return prepare_caption(request)
    if target=="private-reading":
        from private_reading import prepare_private_reader
        return prepare_private_reader(request)
    if target=="full-reading":
        from open_reading import prepare_open_reader
        return prepare_open_reader(request)
    source=request["source"]
    # Uploaded private media names or bytes never leave the family's storage.
    context=({"title":"Guardian-provided resource","edition":"local","level":"guardian-selected","topic":None}
             if source["source_kind"]=="private-media" else {k:source[k] for k in ("title","edition","level","topic")})
    phonics=target in PHONICS_GROUPS
    model_target="recognize the lowercase letters "+", ".join(PHONICS_GROUPS[target]) if phonics else target
    plan=(FamilyPlan(title=GOALS[target]["label"],stages=["demo","picture","speaking","transfer"])
          if request.get("mode")=="template" else request_family_plan(model_target,context))
    stages=plan.stages
    if (not plan.title.strip() or any(ord(c)<32 or c in "<>" for c in plan.title)
            or stages[0]!="demo" or stages[-1]!="transfer" or stages.count("demo")!=1
            or stages.count("transfer")!=1 or not 1<=stages.count("picture")<=2 or stages.count("speaking")>1):
        raise ValueError("Invalid family teaching plan.")
    if phonics:
        document=_phonics_document(target,plan)
    else:
        pair,transfer,competency=TOPICS[target]
        ref=f"48ce3822-2790-4bf8-8612-0ca1135400{competency}"
        topic={"entry":{"term":target},"pair":pair,"transfer":transfer}
        document=lesson_authoring._teacher_template(target,topic)
        fixed=lesson_authoring._teacher_template(target,topic)["activities"]
        document["title"]=plan.title.strip()
        workflow=[]
        # The model chooses the lesson structure. Only server-authored prompts and answer keys can be scored.
        for index,stage in enumerate(stages,1):
            activity=fixed.get(stage,{"prompt":f"Try saying {target}.","options":[]})
            step={**activity,"kind":"picture" if stage=="transfer" else stage,
                  "id":f"w-{index}-{stage}","teacher_action":"show" if stage=="demo" else "listen"}
            if stage in {"picture","transfer"}:
                step["competency_id"]=ref
                step["feedback_correct"]="Great job!"
                step["feedback_other"]="Let's look again."
            workflow.append(step)
        document["workflow"]=workflow
    if source.get("media_sha"):
        # This is observation of the actual authorized upload, followed by
        # independent supplementary practice, not a semantic transcription.
        document["workflow"].insert(0,{"id":"w-original-media","kind":"media","prompt":"Let's look at or listen to your material.",
            "media_kind":source["mime"].split("/")[0],"media_sha":source["media_sha"],"teacher_action":"show"})
    draft=Draft.model_validate(document)
    validate_course_template(request["course_id"],draft)
    from family_narration import prepare_narration
    prompts={step.prompt for step in draft.workflow or [] if step.kind!="media"}
    voice_ready=sum(prepare_narration(prompt) for prompt in prompts)
    return {"draft":draft.model_dump(mode="json"),"source":source,"target":target,
            "mode":request.get("mode","ai"),
            "lesson_plan":plan.model_dump(mode="json"),"voice_ready":voice_ready,"voice_total":len(prompts)}


def install_family_authoring(router: APIRouter, database, guardian) -> None:
    queue=AuthoringQueue(database)
    from private_reading import install_private_reading
    install_private_reading(router,database,guardian)
    from family_unit_sources import install_unit_sources
    install_unit_sources(router,database,guardian)
    from paired_drafts import install_paired_drafts
    install_paired_drafts(router,database,guardian)
    from reader_drafts import install_reader_drafts
    install_reader_drafts(router,database,guardian)
    from family_caption import install_family_captions
    install_family_captions(router,database,guardian)
    from family_transcript import install_family_transcripts
    install_family_transcripts(router,database,guardian)
    from family_scenes import install_family_scenes
    install_family_scenes(router,database,guardian)
    from visual_drafts import install_visual_drafts
    install_visual_drafts(router,database,guardian)
    from caption_drafts import install_caption_drafts
    install_caption_drafts(router,database,guardian)
    from transcript_drafts import install_transcript_drafts
    install_transcript_drafts(router,database,guardian)
    from unit_voice import install_unit_voice
    install_unit_voice(router,database,guardian)

    @router.get("/courses")
    def courses(fid: UUID=Depends(guardian)):
        with database.transaction() as db:
            private=db.execute("""SELECT v.* FROM family_courses f JOIN course_versions v USING(course_id,version)
                WHERE f.family_id=%s ORDER BY v.published_at DESC""",(fid,)).fetchall()
        return [{"course_id":r["course_id"],"version":r["version"],"title":definition(r).title,"private":True}
                for r in private]+database.catalog()

    @router.get("/authoring-jobs")
    def jobs(focus: UUID|None=None,fid: UUID=Depends(guardian)):
        with database.transaction() as db:
            rows=db.execute(f"""SELECT {PUBLIC},request,(SELECT course_id FROM family_courses c WHERE c.job_id=authoring_jobs.id) AS course_id
                FROM authoring_jobs WHERE family_id=%s
                ORDER BY (id IS NOT DISTINCT FROM %s::uuid) DESC,created_at DESC,id LIMIT 50""",(fid,focus)).fetchall()
        return {"available":ai_draft.available(),"jobs":rows}

    @router.post("/authoring-jobs",status_code=202)
    def enqueue(body: FamilyBrief,fid: UUID=Depends(guardian)):
        if body.mode=="ai" and not ai_draft.available():
            raise HTTPException(503,"Configure the personal drafting model first.")
        with database.transaction() as db:
            if body.book_id:
                book=db.execute("SELECT * FROM family_textbooks WHERE id=%s AND family_id=%s",(body.book_id,fid)).fetchone()
                source=source_snapshot(book,body.topic_index) if book else None
                if book and body.topic_index is not None:
                    choices=unit_objectives(book)[body.topic_index]["goals"]
                    if body.target not in {goal["id"] for goal in choices}:
                        raise HTTPException(422,"The selected goal is not supported for this syllabus unit.")
            else:
                media=db.execute("SELECT * FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",(body.media_id,fid)).fetchone()
                source=media_snapshot(media) if media else None
                if media and body.include_media:
                    from family_media import checked_media
                    _,digest=checked_media(fid,media)
                    source.update(media_sha=digest,media_owner=str(fid),
                        summary="Guardian-authorized original media followed by supplemental practice; no semantic analysis.")
                    source["sha256"]=sha256(json.dumps({k:v for k,v in source.items() if k!="sha256"},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if source is None:
            raise HTTPException(404,"Family source not found.")
        if (body.target in PHONICS_GROUPS or body.target=="full-reading") and body.topic_index is None:
            raise HTTPException(422,"Select the reviewed phonics reference unit.")
        if body.target=="full-reading":
            from open_reading import reader_file,BOOK_URL,ATTRIBUTION
            if source["source_url"]!=BOOK_URL:
                raise HTTPException(422,"Original reading material is not available for this textbook.")
            _,digest=reader_file()
            source["reader_sha"]=digest
            source["attribution"]=ATTRIBUTION
            source["sha256"]=sha256(json.dumps({k:v for k,v in source.items() if k!="sha256"},sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        request={"course_id":"family-"+body.request_id.hex,"target":body.target,
                 "source":source}
        if body.mode=="template":
            request["mode"]="template"
        return queue.enqueue(body.request_id,request,fid)

    @router.get("/authoring-jobs/{job_id}")
    def status(job_id: UUID,fid: UUID=Depends(guardian)):
        return queue.status(job_id,fid)

    @router.post("/authoring-jobs/{job_id}/retry",status_code=202)
    def retry(job_id: UUID,fid: UUID=Depends(guardian)):
        if not ai_draft.available():
            with database.transaction() as db:
                job=db.execute("SELECT request FROM authoring_jobs WHERE id=%s AND family_id=%s",(job_id,fid)).fetchone()
            if not job:
                raise HTTPException(404,"Authoring job not found.")
            if job["request"].get("mode")!="template":
                raise HTTPException(503,"Configure the personal drafting model first.")
        return queue.retry(job_id,fid)

    @router.post("/authoring-jobs/{job_id}/approve")
    def approve(job_id: UUID,fid: UUID=Depends(guardian)):
        with database.transaction() as db:
            job=db.execute("""SELECT request,result FROM authoring_jobs WHERE id=%s AND family_id=%s
                AND status='succeeded' FOR UPDATE""",(job_id,fid)).fetchone()
            if job is None:
                raise HTTPException(404,"Completed lesson not found.")
            prior=db.execute("SELECT course_id,version FROM family_courses WHERE job_id=%s",(job_id,)).fetchone()
            if prior:
                return prior
            course_id=job["request"]["course_id"]
            draft=Draft.model_validate(job["result"]["draft"])
            validate_course_template(course_id,draft)
            source=job["request"]["source"]
            if job["request"].get("target") in {"caption-reading","transcript-reading","scene-reading","image-reading"}:
                from family_caption import prepare_caption
                expected=prepare_caption(job["request"])
                if (Draft.model_validate(expected["draft"])!=draft or job["result"].get("source")!=source):
                    raise HTTPException(409,"Timed lesson draft no longer matches the reviewed source.")
            if source.get("workbook") or source.get("scan_texts"):
                from private_reading import prepare_private_reader
                if source.get("reader_owner")!=str(fid):
                    raise HTTPException(409,"Private reader source owner does not match.")
                expected=prepare_private_reader(job["request"])
                reviewed_notes=any(step.kind=="pupil_activity" for step in draft.workflow or []) or source.get("pupil_exercises") or source.get("reader_vocabulary") or source.get("unit_objects") or any(pin.get("captions") or pin.get("transcript")
                    for pin in source.get("unit_media_pins",{}).values())
                if (Draft.model_validate(expected["draft"])!=draft or
                        (reviewed_notes and job["result"].get("source")!=source)):
                    raise HTTPException(409,"Private reader draft no longer matches the reviewed source.")
                if source.get("workbook_audio_pins"):
                    from private_reading import workbook_bindings,checked_workbook_audio
                    for step_id,exercise in workbook_bindings(source):
                        if exercise.audio and exercise.audio.media_id:
                            checked_workbook_audio(db,source,step_id,exercise)
                if source.get("pupil_activity_audio_pins"):
                    from private_reading import pupil_exercise_bindings,checked_pupil_activity_audio
                    for step_id,exercise in pupil_exercise_bindings(source):
                        if exercise.audio and exercise.audio.media_id:
                            checked_pupil_activity_audio(db,source,step_id,exercise)
                if source.get("pupil_audio"):
                    from private_reading import pupil_audio_bindings,checked_pupil_audio
                    for step_id,audio in pupil_audio_bindings(source):
                        if audio.media_id:checked_pupil_audio(db,source,step_id,audio)
                if source.get("unit_media_pins"):
                    from unit_media import checked_companion
                    for companion in (step for step in draft.workflow or [] if step.kind=="media"):
                        checked_companion(db,source,companion.id,companion.media_sha,companion.media_kind,companion.prompt)
            elif any(step.kind in {"workbook","pupil_activity"} for step in draft.workflow or []):
                raise HTTPException(409,"Workbook source binding is unavailable.")
            step=draft.workflow[0] if draft.workflow and draft.workflow[0].kind=="media" else None
            if bool(step)!=bool(source.get("media_sha")):
                raise HTTPException(409,"Media source binding is unavailable.")
            if source.get("media_sha"):
                from family_media import checked_media
                if (step.media_sha!=source["media_sha"] or source.get("media_owner")!=str(fid)
                        or step.media_kind!=source["mime"].split("/")[0]):
                    raise HTTPException(409,"Media source binding is unavailable.")
                media=db.execute("SELECT * FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                    (UUID(source["media_id"]),fid)).fetchone()
                if not media or media["mime"]!=source["mime"] or media["size"]!=source["size"]:
                    raise HTTPException(409,"Original family media unavailable.")
                path,digest=checked_media(fid,media,source["media_sha"])
                if source.get("scene_recipe"):
                    from family_scenes import checked_visual
                    checked_visual(path,media["mime"],source)
                    checked_media(fid,media,digest)
                if source.get("transcript_windows"):
                    from family_transcript import checked_transcript_windows
                    checked_transcript_windows(path,media["mime"],source)
                    checked_media(fid,media,digest)
            database._insert_version(db,course_id,1,draft.activities["picture"].prompt,
                draft.timeout_seconds,draft.flow,draft,"family")
            return db.execute("""INSERT INTO family_courses(family_id,course_id,version,job_id,source_snapshot)
                VALUES (%s,%s,1,%s,%s) RETURNING course_id,version""",
                (fid,course_id,job_id,Jsonb(job["request"]["source"]))).fetchone()
