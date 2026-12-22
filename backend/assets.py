"""Personal teaching assets. Only published-session references authorize learner downloads."""
import hashlib
import io
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID
import wave

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel
from typing import Literal

MAX_BYTES=5*1024*1024
ASSET_PATTERN=re.compile(r"asset-[0-9a-f]{64}")
COLS="id,name,kind,mime,size_bytes,revision,status,created_at,transcript"


class Review(BaseModel):
    status: Literal["approved","archived"]


def inspect_material(raw):
    if not raw or len(raw)>MAX_BYTES:
        raise HTTPException(413,"Material must be between 1 byte and 5 MiB.")
    if raw.startswith(b"RIFF") and raw[8:12]==b"WAVE":
        try:
            with wave.open(io.BytesIO(raw)) as audio:
                frames=audio.getnframes()
                if not 1 <= audio.getnchannels() <= 2 or not 8000 <= audio.getframerate() <= 48000 or not 0 < frames <= audio.getframerate()*120:
                    raise ValueError
                if len(audio.readframes(frames))!=frames*audio.getnchannels()*audio.getsampwidth():
                    raise ValueError
            return "audio","audio/wav"
        except (ValueError,wave.Error,EOFError) as exc:
            raise HTTPException(422,"Invalid WAV.") from exc
    try:
        from PIL import Image
        with Image.open(io.BytesIO(raw),formats=["PNG","JPEG","WEBP"]) as image:
            fmt=image.format
            if not 0 < image.width*image.height <= 16_000_000 or getattr(image,"n_frames",1)!=1:
                raise ValueError
            image.verify()
        with Image.open(io.BytesIO(raw),formats=["PNG","JPEG","WEBP"]) as image:
            image.load()
        return "image",{"PNG":"image/png","JPEG":"image/jpeg","WEBP":"image/webp"}[fmt]
    except ImportError as exc:
        raise HTTPException(503,"Install Pillow to enable image uploads.") from exc
    except Exception as exc:
        raise HTTPException(422,"Expected a valid PNG, JPEG, WebP or WAV.") from exc


def _object(asset_id):
    if not ASSET_PATTERN.fullmatch(asset_id):
        raise HTTPException(404,"Material not found.")
    root=Path(os.getenv("STUDY_MATERIAL_STORAGE",r"E:\study-for-baby-knowledge\materials"))
    if not root.is_absolute():
        raise HTTPException(503,"Configure an absolute material directory.")
    root=root.resolve()
    if os.name=="nt" and root.drive.lower()!="e:":
        raise HTTPException(503,"Material storage must stay on E:.")
    path=(root/asset_id[6:8]/asset_id).resolve()
    if not path.is_relative_to(root):
        raise HTTPException(503,"Invalid material directory.")
    return path


def references(value):
    if isinstance(value,dict):
        for key,item in value.items():
            if key in {"asset_id","audio_asset_id"} and isinstance(item,str) and ASSET_PATTERN.fullmatch(item):
                yield item
            elif isinstance(item,(dict,list)):
                yield from references(item)
    elif isinstance(value,list):
        for item in value:
            yield from references(item)


def validate_material_refs(db,draft):
    data=draft.model_dump(mode="json")
    activities=list(data.get("activities",{}).items())
    activities.extend((step.get("kind"),step) for step in (data.get("workflow") or []))
    for kind,activity in activities:
        images=[activity.get("asset_id"),*(option.get("asset_id") for option in activity.get("options",[]))]
        for asset_id in images:
            if not isinstance(asset_id,str) or not ASSET_PATTERN.fullmatch(asset_id):
                continue
            row=db.execute("SELECT kind,status FROM teaching_materials WHERE id=%s FOR SHARE",(asset_id,)).fetchone()
            if not row or row["status"]!="approved" or row["kind"]!="image":
                raise HTTPException(422,"A referenced visual material is not approved.")
        audio_id=activity.get("audio_asset_id")
        if isinstance(audio_id,str) and ASSET_PATTERN.fullmatch(audio_id):
            row=db.execute("SELECT kind,status,transcript FROM teaching_materials WHERE id=%s FOR SHARE",(audio_id,)).fetchone()
            if (kind in {"listening","listening_choice"} or not row or row["status"]!="approved"
                    or row["kind"]!="audio" or row["transcript"]!=activity.get("prompt")):
                raise HTTPException(422,"Use approved WAV narration with an exact matching transcript, not for scored listening.")

def _transcript_conflict():
    raise HTTPException(409,"This recording already has an immutable transcript.")


def install_assets(app,database,require_editor,cookie_name):
    router=APIRouter(prefix="/api/studio/materials",dependencies=[Depends(require_editor)])

    def content(asset_id):
        path=_object(asset_id)
        with database.transaction() as db:
            row=db.execute("SELECT mime,size_bytes FROM teaching_materials WHERE id=%s",(asset_id,)).fetchone()
        if not row:
            raise HTTPException(404,"Material missing.")
        try:
            with path.open("rb") as inp:
                raw=inp.read(MAX_BYTES+1)
            if len(raw)!=row["size_bytes"] or hashlib.sha256(raw).hexdigest()!=asset_id[6:]:
                raise OSError
        except OSError as exc:
            raise HTTPException(503,"Material storage is missing or damaged.") from exc
        return Response(raw,media_type=row["mime"],headers={"X-Content-Type-Options":"nosniff","Cache-Control":"private, no-store"})

    @router.get("")
    def listing():
        with database.transaction() as db:
            return {"materials":db.execute(f"SELECT {COLS} FROM teaching_materials ORDER BY created_at DESC LIMIT 200").fetchall()}

    @router.post("",status_code=201)
    def upload(file: UploadFile=File(...),transcript: str|None=Form(default=None)):
        name=Path((file.filename or "").replace("\\","/")).name.strip()
        if not name or len(name)>160 or any(ord(c)<32 for c in name):
            raise HTTPException(422,"Invalid material name.")
        raw=file.file.read(MAX_BYTES+1)
        kind,mime=inspect_material(raw)
        transcript=transcript.strip() if transcript else None
        if (kind=="audio") != bool(transcript) or (transcript and (len(transcript)>160 or any(ord(c)<32 for c in transcript))):
            raise HTTPException(422,"WAV requires a single-line transcript of 1 to 160 characters; images do not use transcripts.")
        asset_id="asset-"+hashlib.sha256(raw).hexdigest()
        path=_object(asset_id)
        temp=None
        try:
            path.parent.mkdir(parents=True,exist_ok=True)
            if not path.exists():
                with NamedTemporaryFile(dir=path.parent,delete=False) as out:
                    temp=Path(out.name)
                    out.write(raw)
                os.replace(temp,path)
        except OSError as exc:
            raise HTTPException(503,"Material storage unavailable.") from exc
        finally:
            if temp:
                temp.unlink(missing_ok=True)
        with database.transaction() as db:
            db.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema()),hashtext(%s))",("material:"+name,))
            row=db.execute(f"SELECT {COLS} FROM teaching_materials WHERE id=%s",(asset_id,)).fetchone()
            if row:
                if row["transcript"]!=transcript:
                    raise HTTPException(409,"This recording already has an immutable transcript.")
                return row
            return db.execute(f"""INSERT INTO teaching_materials(id,name,kind,mime,size_bytes,revision,transcript)
                VALUES (%s,%s,%s,%s,%s,(SELECT COALESCE(MAX(revision),0)+1 FROM teaching_materials WHERE name=%s),%s)
                ON CONFLICT(id) DO UPDATE SET id=EXCLUDED.id WHERE teaching_materials.transcript IS NOT DISTINCT FROM EXCLUDED.transcript RETURNING {COLS}""",(asset_id,name,kind,mime,len(raw),name,transcript)).fetchone() or _transcript_conflict()

    @router.post("/{asset_id}/review")
    def review(asset_id:str,body:Review):
        with database.transaction() as db:
            row=db.execute(f"UPDATE teaching_materials SET status=%s WHERE id=%s AND (%s <> 'approved' OR kind <> 'audio' OR transcript IS NOT NULL) RETURNING {COLS}",(body.status,asset_id,body.status)).fetchone()
        if not row:
            raise HTTPException(404,"Material missing.")
        return row

    @router.get("/{asset_id}/content")
    def teacher_content(asset_id:str):
        return content(asset_id)

    @app.get("/api/classrooms/{sid}/materials/{asset_id}")
    def learner_content(sid:UUID,asset_id:str,request:Request):
        database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        with database.transaction() as db:
            row=db.execute("""SELECT v.definition FROM classrooms c JOIN course_versions v USING(course_id,version)
                             WHERE c.session_id=%s""",(sid,)).fetchone()
        if not row or asset_id not in set(references(row["definition"])):
            raise HTTPException(404,"Material is not in this classroom.")
        return content(asset_id)

    app.include_router(router)
