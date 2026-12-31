"""Private guardian resource library. Files are never exposed via static URLs or model calls."""
import os
import stat
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4
import wave

from fastapi import Depends, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse

from assets import inspect_material
from family_media_analysis import AnalysisRequest, PreviewRequest, analyze, preview
from verified_wav import verified_wav_response

MAX_BYTES = 30 * 1024 * 1024
MAX_ITEMS = 100
MAX_TOTAL = 300 * 1024 * 1024
IMAGE_EXTENSIONS = {".jpg":"image/jpeg",".jpeg":"image/jpeg",".png":"image/png",".webp":"image/webp"}
COLUMNS = "id,name,mime,size,created_at"


def object_path(family_id: UUID, asset_id: UUID):
    default = r"E:\study-for-baby-knowledge\family-media" if os.name == "nt" else ""
    setting = os.getenv("STUDY_FAMILY_MEDIA_STORAGE", default)
    root = Path(setting)
    if not root.is_absolute():
        raise HTTPException(503, "Configure an absolute private family media directory.")
    try:
        root = root.resolve()
        path = (root / family_id.hex / asset_id.hex).resolve()
    except (OSError,RuntimeError) as exc:
        raise HTTPException(503, "Invalid private family media directory.") from exc
    if (os.name == "nt" and root.drive.lower() != "e:") or not path.is_relative_to(root):
        raise HTTPException(503, "Invalid private family media directory.")
    return path


class PinnedMediaAbsent(HTTPException):
    """A registered owner's exact leaf is positively absent, not integrity failure."""
    def __init__(self):
        super().__init__(409,"Original pinned audio file is absent.")


def confirmed_missing_leaf(family_id,asset_id):
    # Treat a missing storage root/family directory, permission error, symlink
    # or reparse point as ambiguous, never as a safely skippable recording.
    default=r"E:\study-for-baby-knowledge\family-media" if os.name=="nt" else ""
    setting=Path(os.getenv("STUDY_FAMILY_MEDIA_STORAGE",default))
    if not setting.is_absolute():return False
    try:
        root=setting.resolve(strict=True)
        if os.name=="nt" and root.drive.lower()!="e:":return False
        parent=root/family_id.hex
        ps=parent.lstat()
        if (not stat.S_ISDIR(ps.st_mode) or stat.S_ISLNK(ps.st_mode)
                or getattr(ps,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)):
            return False
        leaf=parent/asset_id.hex
        try:
            leaf.lstat()
        except FileNotFoundError:
            # The registered family directory must still be the same directory.
            now=parent.lstat()
            return stat.S_ISDIR(now.st_mode) and os.path.samestat(ps,now) and not (
                getattr(now,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0))
        return False
    except (OSError,RuntimeError,ValueError):
        return False


def checked_media(family_id, row, expected_sha=None, *, distinguish_missing=False):
    """An uploaded UUID never changes content through the app. Check bytes
    against the pinned digest even after a filesystem restore."""
    if distinguish_missing and expected_sha and confirmed_missing_leaf(family_id,row["id"]):
        raise PinnedMediaAbsent()
    path=object_path(family_id,row["id"])
    try:
        if not path.is_file() or not 0<row["size"]<=MAX_BYTES or path.stat().st_size!=row["size"]:
            raise HTTPException(409,"Original family media unavailable.")
        checksum=sha256()
        total=0
        with path.open("rb") as f:
            while chunk:=f.read(1024*1024):
                total+=len(chunk)
                if total>MAX_BYTES:
                    raise HTTPException(409,"Original family media unavailable.")
                checksum.update(chunk)
        if total!=row["size"]:
            raise HTTPException(409,"Original family media unavailable.")
        digest=checksum.hexdigest()
    except OSError as exc:
        raise HTTPException(409,"Original family media unavailable.") from exc
    if expected_sha is not None and expected_sha!=digest:
        raise HTTPException(409,"Original family media revision unavailable.")
    return path,digest


def install_classroom_media(app,database,cookie_name):
    @app.get("/api/classrooms/{sid}/source-media")
    def classroom_media(sid:UUID,request:Request,step_id:str|None=None):
        room=database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        activity=room.get("activity") or {}
        if activity.get("kind")!="media":
            raise HTTPException(404,"No media in the current activity.")
        with database.transaction() as db:
            owner=db.execute("""SELECT f.family_id,f.source_snapshot FROM family_courses f
                JOIN classrooms c USING(course_id,version) JOIN learners l ON l.id=c.learner_id
                WHERE c.session_id=%s AND l.family_id=f.family_id AND c.phase=%s
                AND c.expires_at>now() FOR SHARE OF c""",(sid,room["phase"])).fetchone()
            if not owner:
                raise HTTPException(404,"Media not available for this classroom.")
            source=owner["source_snapshot"]
            if source.get("source_kind")=="private-reader" and source.get("reader_owner")==str(owner["family_id"]):
                if step_id!=activity["id"]:
                    raise HTTPException(404,"No companion in the requested activity.")
                from unit_media import checked_companion,bindings
                path,mime=checked_companion(db,source,activity["id"],activity["media_sha"],activity["media_kind"],activity["prompt"],verify_teaching=False)
                pin=bindings(source)[step_id]
                if pin.get("transcript"):
                    from unit_voice import verify_pcm
                    data=verify_pcm(path,mime,pin["transcript_snapshot"])
                    checked_media(owner["family_id"],{"id":UUID(pin["media_id"]),"size":pin["size"],"mime":mime},pin["sha256"])
                    return verified_wav_response(request,data)
                return FileResponse(path,media_type=mime,content_disposition_type="inline",
                                    headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})
            if source.get("transcript_windows"):
                raise HTTPException(404,"Only reviewed original audio segments are available for this lesson.")
            if (source.get("source_kind")!="private-media" or source.get("media_sha")!=activity.get("media_sha")
                    or source.get("media_owner")!=str(owner["family_id"])):
                raise HTTPException(404,"Media not available for this classroom.")
            row=db.execute(f"SELECT {COLUMNS} FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                           (UUID(source["media_id"]),owner["family_id"])).fetchone()
            if not row or row["mime"]!=source.get("mime") or row["size"]!=source.get("size"):
                raise HTTPException(409,"Original family media unavailable.")
            if row["mime"].split("/")[0]!=activity.get("media_kind"):
                raise HTTPException(404,"Media type does not match this activity.")
            path,_=checked_media(owner["family_id"],row,source["media_sha"])
        return FileResponse(path,media_type=row["mime"],content_disposition_type="inline",
                            headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})

    @app.get("/api/classrooms/{sid}/source-unit-captions/{step_id}")
    def unit_captions(sid:UUID,step_id:str,request:Request,response:Response):
        return unit_timed_notes(sid,step_id,request,response,voice=False)

    @app.get("/api/classrooms/{sid}/source-unit-voice/{step_id}")
    def unit_voice(sid:UUID,step_id:str,request:Request,response:Response):
        return unit_timed_notes(sid,step_id,request,response,voice=True)

    def unit_timed_notes(sid,step_id,request,response,*,voice):
        from unit_media import checked_companion,bindings
        from unit_voice import public_voice
        count="unit_voice_count" if voice else "unit_caption_count"
        mode="transcript" if voice else "captions"
        room=database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        activity=room.get("activity") or {}
        if (not activity.get("unit_companion") or activity.get("id")!=step_id
                or not activity.get(count)):
            raise HTTPException(404,"No reviewed companion subtitle for this activity.")
        with database.transaction() as db:
            owner=db.execute("""SELECT f.family_id,f.source_snapshot FROM family_courses f
                JOIN classrooms c USING(course_id,version) JOIN learners l ON l.id=c.learner_id
                WHERE c.session_id=%s AND l.family_id=f.family_id AND c.phase=%s
                AND c.expires_at>now() FOR SHARE OF c""",(sid,step_id)).fetchone()
            if not owner:
                raise HTTPException(404,"No reviewed companion subtitle for this activity.")
            source=owner["source_snapshot"]
            pin=bindings(source).get(step_id,{})
            if source.get("reader_owner")!=str(owner["family_id"]) or not pin.get(mode):
                raise HTTPException(404,"No reviewed companion subtitle for this activity.")
            checked_companion(db,source,step_id,activity["media_sha"],activity["media_kind"],activity["prompt"])
        response.headers["Cache-Control"]="private, no-store"
        return public_voice(pin["transcript_snapshot"]) if voice else {"cues":pin["captions"]["cues"]}

    @app.get("/api/classrooms/{sid}/source-unit-scene/{step_id}/{index}")
    def unit_scene(sid: UUID, step_id: str, index: int, request: Request):
        from unit_media import checked_companion, bindings
        from family_scenes import decode_frame
        room=database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        activity=room.get("activity") or {}
        scenes=activity.get("unit_scenes",[])
        if not activity.get("unit_companion") or activity.get("id")!=step_id or not 0<=index<len(scenes):
            raise HTTPException(404,"No reviewed companion frame for this activity.")
        with database.transaction() as db:
            owner=db.execute("""SELECT f.family_id,f.source_snapshot FROM family_courses f
                JOIN classrooms c USING(course_id,version) JOIN learners l ON l.id=c.learner_id
                WHERE c.session_id=%s AND l.family_id=f.family_id AND c.phase=%s
                AND c.expires_at>now() FOR SHARE OF c""",(sid,step_id)).fetchone()
            if not owner:
                raise HTTPException(404,"No reviewed companion frame for this activity.")
            source=owner["source_snapshot"]
            pin=bindings(source).get(step_id,{})
            if source.get("reader_owner")!=str(owner["family_id"]) or pin.get("scenes")!=scenes:
                raise HTTPException(404,"No reviewed companion frame for this activity.")
            path,mime=checked_companion(db,source,step_id,activity["media_sha"],activity["media_kind"],activity["prompt"],verify_teaching=False)
            cue=scenes[index]
            data,_=decode_frame(path,mime,cue["at_ms"],cue["frame_sha"])
            checked_media(owner["family_id"],{"id":UUID(pin["media_id"]),"size":pin["size"],"mime":mime},pin["sha256"])
        return Response(data,media_type="image/jpeg",headers={"Cache-Control":"private, no-store",
                        "X-Content-Type-Options":"nosniff"})

    @app.get("/api/classrooms/{sid}/source-transcript-segment/{index}")
    def classroom_segment(sid:UUID,index:int,request:Request):
        from family_transcript import exact_segment
        room=database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        if room["phase"]!="w-original-media" or not 0<=index<len(room.get("transcript_windows",[])):
            raise HTTPException(404,"No reviewed original audio segment for this activity.")
        with database.transaction() as db:
            owner=db.execute("""SELECT f.family_id,f.source_snapshot FROM family_courses f
                JOIN classrooms c USING(course_id,version) JOIN learners l ON l.id=c.learner_id
                WHERE c.session_id=%s AND l.family_id=f.family_id AND c.phase='w-original-media'
                AND c.expires_at>now() FOR SHARE OF c""",(sid,)).fetchone()
            if not owner:raise HTTPException(404,"No reviewed original audio segment for this activity.")
            source=owner["source_snapshot"]
            if source.get("media_owner")!=str(owner["family_id"]) or not 0<=index<len(source.get("transcript_windows",[])):
                raise HTTPException(404,"No reviewed original audio segment for this activity.")
            row=db.execute("SELECT * FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                           (UUID(source["media_id"]),owner["family_id"])).fetchone()
            if not row or row["mime"]!=source["mime"] or row["size"]!=source["size"]:
                raise HTTPException(409,"Original family media unavailable.")
            path,digest=checked_media(owner["family_id"],row,source["media_sha"])
            data=exact_segment(path,row["mime"],source["transcript_track"]["index"],source["transcript_windows"][index])
            checked_media(owner["family_id"],row,digest)
        return verified_wav_response(request,data)

    @app.get("/api/classrooms/{sid}/source-scene/{index}")
    def classroom_scene(sid:UUID,index:int,request:Request):
        from family_scenes import decode_frame,original_image
        room=database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        projected=room.get("caption_teaching",[]) if room["phase"]=="w-original-media" else [room.get("caption_review")]
        cue=next((item for item in projected if item and item.get("index")==index and item.get("frame_sha")),None)
        if room.get("timed_source_kind") not in {"scene","image"} or not cue:
            raise HTTPException(404,"No reviewed video frame for this activity.")
        with database.transaction() as db:
            owner=db.execute("""SELECT f.family_id,f.source_snapshot FROM family_courses f
                JOIN classrooms c USING(course_id,version) JOIN learners l ON l.id=c.learner_id
                WHERE c.session_id=%s AND l.family_id=f.family_id AND c.phase=%s
                AND c.expires_at>now() FOR SHARE OF c""",(sid,room["phase"])).fetchone()
            if not owner:raise HTTPException(404,"No reviewed video frame for this activity.")
            source=owner["source_snapshot"]
            if (source.get("media_owner")!=str(owner["family_id"]) or source.get("scene_recipe")!=("original-image-v1" if room["timed_source_kind"]=="image" else "ffmpeg-preview-jpeg-v1")
                    or not any(item["cue"]==cue for item in source.get("scene_checks",{}).values())):
                raise HTTPException(404,"No reviewed video frame for this activity.")
            row=db.execute("SELECT * FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                (UUID(source["media_id"]),owner["family_id"])).fetchone()
            if not row or row["mime"]!=source["mime"] or row["size"]!=source["size"]:
                raise HTTPException(409,"Original family video unavailable.")
            path,digest=checked_media(owner["family_id"],row,source["media_sha"])
            if room["timed_source_kind"]=="image":
                if cue["frame_sha"]!=digest:
                    raise HTTPException(409,"Reviewed image changed.")
                data=original_image(path,row["mime"],digest)
                mime=row["mime"]
            else:
                data,_=decode_frame(path,row["mime"],cue["start_ms"],cue["frame_sha"])
                mime="image/jpeg"
            checked_media(owner["family_id"],row,digest)
        return Response(data,media_type=mime,headers={"Cache-Control":"private, no-store",
                        "X-Content-Type-Options":"nosniff"})

    def original_audio(sid,step_id,request,kind):
        from private_reading import workbook_binding,checked_workbook_audio
        room=database.restore(sid,request.cookies.get(cookie_name(sid)),require_browser_token=True)
        activity=room.get("activity") or {}
        if activity.get("kind")!=kind or activity.get("id")!=step_id:
            raise HTTPException(404,"No original audio in the current activity.")
        with database.transaction() as db:
            owner=db.execute("""SELECT f.family_id,f.source_snapshot FROM family_courses f
                JOIN classrooms c USING(course_id,version) JOIN learners l ON l.id=c.learner_id
                WHERE c.session_id=%s AND c.phase=%s AND l.family_id=f.family_id
                AND c.expires_at>now() FOR SHARE OF c""",(sid,step_id)).fetchone()
            if not owner:
                raise HTTPException(404,"Original audio is not available for this classroom.")
            source=owner["source_snapshot"]
            if source.get("reader_owner")!=str(owner["family_id"]) or source.get("source_kind")!="private-reader":
                raise HTTPException(404,"Original audio is not available for this classroom.")
            if kind=="reading":
                from private_reading import pupil_audio_binding,checked_pupil_audio
                audio=pupil_audio_binding(source,step_id)
                if not audio or not audio.media_id:
                    raise HTTPException(404,"Original pupil audio was not supplied.")
                if audio.page!=activity.get("reader_page") or source["reader_sha"]!=activity.get("reader_sha"):
                    raise HTTPException(409,"Pupil page changed.")
                path,mime=checked_pupil_audio(db,source,step_id,audio)
            elif kind=="pupil_activity":
                from private_reading import pupil_exercise_binding,checked_pupil_activity_audio
                exercise=pupil_exercise_binding(source,step_id)
                if not exercise or not exercise.audio or not exercise.audio.media_id:
                    raise HTTPException(404,"Original pupil activity audio was not supplied.")
                if (exercise.label!=activity.get("prompt") or exercise.page!=activity.get("reader_page")
                        or source["reader_sha"]!=activity.get("reader_sha") or activity.get("reader_id")!="family-pupil-activity"):
                    raise HTTPException(409,"Pupil activity changed.")
                path,mime=checked_pupil_activity_audio(db,source,step_id,exercise)
            else:
                exercise=workbook_binding(source,step_id)
                if not exercise or not exercise.audio or not exercise.audio.media_id:
                    raise HTTPException(404,"Original audio was not supplied.")
                if (exercise.label!=activity.get("prompt") or exercise.page!=activity.get("reader_page")
                        or source["workbook"]["sha256"]!=activity.get("reader_sha")):
                    raise HTTPException(409,"Workbook activity changed.")
                path,mime=checked_workbook_audio(db,source,step_id,exercise)
        return FileResponse(path,media_type=mime,content_disposition_type="inline",
                            headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})


    @app.get("/api/classrooms/{sid}/workbook-audio/{step_id}")
    def workbook_audio(sid:UUID,step_id:str,request:Request):
        return original_audio(sid,step_id,request,"workbook")

    @app.get("/api/classrooms/{sid}/pupil-activity-audio/{step_id}")
    def pupil_activity_audio(sid:UUID,step_id:str,request:Request):
        return original_audio(sid,step_id,request,"pupil_activity")

    @app.get("/api/classrooms/{sid}/pupil-audio/{step_id}")
    def pupil_audio(sid:UUID,step_id:str,request:Request):
        return original_audio(sid,step_id,request,"reading")


def valid_mp4(source, size):
    """Validate top-level ISO-BMFF boxes, not just a filename or declared Content-Type."""
    seen = set()
    offset = 0
    for _ in range(1024):
        if offset == size:
            return {"ftyp","moov","mdat"}.issubset(seen)
        source.seek(offset)
        head = source.read(8)
        if len(head) != 8:
            return False
        length, kind = int.from_bytes(head[:4],"big"),head[4:]
        header_size = 8
        if length == 1:
            length = int.from_bytes(source.read(8),"big")
            header_size = 16
        elif length == 0:
            length = size - offset
        if length < header_size or offset+length > size:
            return False
        if offset == 0 and (kind != b"ftyp" or length < header_size+8):
            return False
        if kind in {b"ftyp",b"moov",b"mdat"}:
            if length <= header_size:
                return False
            seen.add(kind.decode("ascii"))
        offset += length
    return False


def valid_mp3(source, head, size):
    offset = 0
    if head.startswith(b"ID3") and len(head) >= 10:
        if any(byte & 128 for byte in head[6:10]) or head[3] not in (2,3,4):
            return False
        for byte in head[6:10]:
            offset = (offset << 7) | byte
        offset += 10
        if head[3] == 4 and head[5] & 16:
            offset += 10
    for _ in range(2):
        source.seek(offset)
        frame = source.read(4)
        if len(frame)!=4 or frame[0]!=255 or frame[1]&224!=224 or (frame[1]>>1)&3!=1:
            return False
        version, rate, freq = (frame[1]>>3)&3, (frame[2]>>4)&15, (frame[2]>>2)&3
        if version==1 or rate in (0,15) or freq==3:
            return False
        bitrates = [0,32,40,48,56,64,80,96,112,128,160,192,224,256,320] if version==3 else [0,8,16,24,32,40,48,56,64,80,96,112,128,144,160]
        sample = [44100,48000,32000][freq] // {3:1,2:2,0:4}[version]
        offset += (144000 if version==3 else 72000)*bitrates[rate]//sample + ((frame[2]>>1)&1)
        if offset > size:
            return False
    return True


def family_mime(source, extension, size):
    head = source.read(4096)
    if extension in IMAGE_EXTENSIONS:
        if size>5*1024*1024:
            raise HTTPException(413,"Family images are limited to 5 MiB.")
        source.seek(0)
        kind,mime=inspect_material(source.read(5*1024*1024+1))
        if kind=="image" and mime==IMAGE_EXTENSIONS[extension]:
            return mime
    elif extension==".wav" and head.startswith(b"RIFF") and head[8:12]==b"WAVE":
        try:
            source.seek(0)
            with wave.open(source,"rb") as audio:
                frames=audio.getnframes()
                width=audio.getnchannels()*audio.getsampwidth()
                if 0 < frames*width <= size-12 and 1<=audio.getnchannels()<=2:
                    audio.setpos(frames-1)
                    if len(audio.readframes(1))==width:
                        return "audio/wav"
        except (wave.Error,EOFError):
            pass
    elif extension==".mp4" and valid_mp4(source,size):
        return "video/mp4"
    elif extension==".webm" and head.startswith(b"\x1a\x45\xdf\xa3") and b"\x42\x82\x84webm" in head[:256] and b"\x18\x53\x80\x67" in head:
        return "video/webm"
    elif extension==".mp3" and valid_mp3(source,head,size):
        return "audio/mpeg"
    raise HTTPException(422,"Unsupported or invalid family media.")


def install_family_media(router,database,guardian,pilot=False):
    @router.get("/library/media")
    def listing(fid: UUID=Depends(guardian)):
        with database.transaction() as db:
            return {"items":db.execute(f"SELECT {COLUMNS} FROM family_media WHERE family_id=%s ORDER BY created_at DESC,id",(fid,)).fetchall()}

    @router.post("/library/media",status_code=201)
    def upload(file: UploadFile=File(...),fid: UUID=Depends(guardian)):
        name=Path((file.filename or "").replace("\\","/")).name.strip()
        if not 1<=len(name)<=160 or any(ord(c)<32 or ord(c)==127 for c in name):
            raise HTTPException(422,"Invalid filename.")
        asset_id=uuid4()
        path=object_path(fid,asset_id)
        temp=None
        moved=False
        committed=False
        try:
            path.parent.mkdir(parents=True,exist_ok=True)
            with NamedTemporaryFile(dir=path.parent,delete=False) as out:
                temp=Path(out.name)
                size=0
                while chunk:=file.file.read(1024*1024):
                    size+=len(chunk)
                    if size>MAX_BYTES:
                        raise HTTPException(413,"Family media is limited to 30 MiB.")
                    out.write(chunk)
            if not size:
                raise HTTPException(422,"Empty file.")
            with temp.open("rb") as source:
                mime=family_mime(source,Path(name).suffix.lower(),size)
            with database.transaction() as db:
                db.execute("SELECT pg_advisory_xact_lock(hashtext(current_schema()),hashtext(%s))",("family-media:"+str(fid),))
                used=db.execute("SELECT count(*) AS items,COALESCE(sum(size),0) AS bytes FROM family_media WHERE family_id=%s",(fid,)).fetchone()
                if used["items"]>=MAX_ITEMS or used["bytes"]+size>MAX_TOTAL:
                    raise HTTPException(413,"Family library quota reached.")
                os.replace(temp,path)
                moved=True
                row=db.execute(f"INSERT INTO family_media(id,family_id,name,mime,size) VALUES(%s,%s,%s,%s,%s) RETURNING {COLUMNS}",
                               (asset_id,fid,name,mime,size)).fetchone()
            committed=True
            return row
        except OSError as exc:
            raise HTTPException(503,"Family file storage unavailable.") from exc
        finally:
            if temp:
                temp.unlink(missing_ok=True)
            if moved and not committed:
                path.unlink(missing_ok=True)

    @router.get("/library/media/{asset_id}/revision")
    def media_revision(asset_id: UUID,response: Response,fid: UUID=Depends(guardian)):
        with database.transaction() as db:
            row=db.execute(f"SELECT {COLUMNS} FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                           (asset_id,fid)).fetchone()
            if not row:
                raise HTTPException(404,"Media not found.")
            _,checksum=checked_media(fid,row)
        response.headers["Cache-Control"]="private, no-store"
        return {"id":row["id"],"sha256":checksum,"mime":row["mime"]}

    @router.get("/library/media/{asset_id}/content")
    def content(asset_id: UUID,sha256: str|None=None,fid: UUID=Depends(guardian)):
        with database.transaction() as db:
            row=db.execute("SELECT id,name,mime,size FROM family_media WHERE id=%s AND family_id=%s",(asset_id,fid)).fetchone()
            if not row:
                raise HTTPException(404,"Media not found.")
            if sha256 is not None:
                checked_media(fid,row,sha256)
        path=object_path(fid,asset_id)
        if not path.is_file() or path.stat().st_size!=row["size"]:
            raise HTTPException(404,"Media file unavailable.")
        return FileResponse(path,media_type=row["mime"],filename=row["name"],content_disposition_type="inline",
                            headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})

    def process_owned(asset_id, fid, operation):
        # Keep the ownership row locked against deletion until the bounded
        # decode finishes. No derivatives or background tasks are created.
        with database.transaction() as db:
            row=db.execute("SELECT mime,size FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                           (asset_id,fid)).fetchone()
            if not row:
                raise HTTPException(404,"Media not found.")
            path=object_path(fid,asset_id)
            if not path.is_file() or path.stat().st_size!=row["size"]:
                raise HTTPException(404,"Media file unavailable.")
            return operation(path,row["mime"])

    @router.post("/library/media/{asset_id}/analyze")
    def analyze_owned(asset_id: UUID,body: AnalysisRequest,response: Response,fid: UUID=Depends(guardian)):
        response.headers["Cache-Control"]="private, no-store"
        return process_owned(asset_id,fid,analyze)

    @router.post("/library/media/{asset_id}/preview")
    def preview_owned(asset_id: UUID,body: PreviewRequest,fid: UUID=Depends(guardian)):
        data,mime=process_owned(asset_id,fid,lambda path,mime:preview(path,mime,body))
        return Response(data,media_type=mime,headers={"Cache-Control":"private, no-store",
                        "X-Content-Type-Options":"nosniff"})

    @router.delete("/library/media/{asset_id}",status_code=204)
    def delete(asset_id: UUID,fid: UUID=Depends(guardian)):
        with database.transaction() as db:
            row=db.execute("SELECT id FROM family_media WHERE id=%s AND family_id=%s FOR UPDATE",
                           (asset_id,fid)).fetchone()
            if not row:
                raise HTTPException(404,"Media not found.")
            path=object_path(fid,asset_id)
            try:
                path.unlink(missing_ok=True)
            except PermissionError as exc:
                raise HTTPException(409,"Media file is locked. Close the preview and retry.") from exc
            except OSError as exc:
                raise HTTPException(503,"Media storage unavailable; file was not removed.") from exc
            db.execute("DELETE FROM family_media WHERE id=%s AND family_id=%s",(asset_id,fid))
        return Response(status_code=204)
