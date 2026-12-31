"""Opt-in offline Whisper CPU transcription for bounded time windows in owned family media.

No external inference, no automatic publication. Timestamps are approximate;
a guardian must listen to and review the chosen spans. Full draft text is
returned in an expiring signed receipt, not written to the database.
"""
import base64
from hashlib import sha256
import hmac
import io
import json
import math
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
import time
from typing import Literal
from uuid import UUID
import wave

from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from authoring_queue import AuthoringQueue
from family_caption import TimedLessonBrief,MAX_LESSON_CUES,reviewed_extra_teaching,CaptionBrief, MAX_CHARS, MAX_CUES, Question, _canonical, reviewed_checks, suggest
from family_media_analysis import _acquire, _input, _probe, _run, SLOT, MAX_SECONDS

MAX_ASR_SECONDS=90
MAX_ASR_WINDOWS=3
MAX_ASR_TOTAL_MS=180000
RATE=16000
MAX_PCM=(MAX_ASR_SECONDS+1)*RATE*2
ASR_TIMEOUT=120
RECEIPT_SECONDS=1800
MAX_RECEIPT=100000


def configuration():
    # This personal opt-in must never enable itself on a public pilot.
    if (os.getenv("STUDY_LOCAL_ASR_ENABLED")!="1" or os.getenv("STUDY_PILOT_MODE")=="1"
            or os.getenv("STUDY_PUBLIC_ORIGIN")):
        return None
    return pinned_engine_configuration()


def pinned_engine_configuration():
    # Shared dependency validation; callers must enforce their own execution
    # scope. The authoring entry above still rejects every pilot/public host.
    if os.getenv("STUDY_LOCAL_ASR_ENABLED")!="1":
        return None
    secret=os.getenv("STUDY_EDITOR_KEY","")
    if len(secret)<24:
        return None
    paths=[]
    for name in ("EXECUTABLE","MODEL"):
        path=Path(os.getenv("STUDY_LOCAL_ASR_"+name,""))
        digest=os.getenv("STUDY_LOCAL_ASR_"+name+"_SHA256","").lower()
        if not path.is_absolute() or not re.fullmatch(r"[a-f0-9]{64}",digest):
            return None
        try:
            path=path.resolve()
            if (os.name=="nt" and path.drive.lower()!="e:") or not path.is_file():
                return None
            if not 0<path.stat().st_size<=500*1024*1024:
                return None
        except OSError:
            return None
        paths.append((path,digest))
    return paths[0],paths[1],secret


def verified_path(configured):
    path,digest=configured
    try:
        with path.open("rb") as file:
            checksum=sha256()
            while chunk:=file.read(1024*1024):checksum.update(chunk)
    except OSError as exc:
        raise HTTPException(503,"Local ASR dependency is unavailable.") from exc
    if not hmac.compare_digest(checksum.hexdigest(),digest):
        raise HTTPException(503,"Local ASR dependency digest does not match.")
    return path


def parse_whisper(raw:bytes,duration_ms:int,offset_ms:int=0):
    try:
        value=json.loads(raw)
        segments=value["transcription"]
        if not isinstance(segments,list) or len(segments)>MAX_CUES:
            raise ValueError("Unsupported transcript size")
        cues=[];chars=0
        for item in segments:
            span=item["offsets"]
            start,end=span["from"],span["to"]
            if (type(start) is not int or type(end) is not int or not 0<=start<end<=duration_ms+20):
                raise ValueError("Invalid ASR timestamps")
            end=min(end,duration_ms)
            if end<=start:
                raise ValueError("Empty ASR segment")
            # Whisper can emit non-speech markers, e.g. [BLANK_AUDIO].
            if not isinstance(item["text"],str):
                raise ValueError("Invalid ASR text")
            text=" ".join(item["text"].split())
            if not text or re.fullmatch(r"(?:\[[^\]]+\]|\([^\)]+\))",text):
                continue
            chars+=len(text)
            if not 1<=len(text)<=600 or chars>MAX_CHARS or any(ord(c)<32 for c in text):
                raise ValueError("Invalid ASR text")
            if cues and start+offset_ms<cues[-1]["start_ms"]:
                raise ValueError("Unordered ASR timestamps")
            cues.append({"index":len(cues),"start_ms":start+offset_ms,"end_ms":end+offset_ms,"text":text})
        return cues
    except (UnicodeError,ValueError,TypeError,KeyError) as exc:
        raise HTTPException(422,"Local ASR output is invalid or exceeds the complete-track limit.") from exc


def decode_audio(path,mime,index,window=None):
    meta=_probe(path,mime)
    track=next((t for t in meta["audio_tracks"] if t["index"]==index),None)
    total=math.floor(meta["duration_seconds"]*1000)
    if track is None:
        raise HTTPException(422,"Choose an existing audio track.")
    if window is not None:
        return decode_window(path,mime,track,meta,total,window)
    if meta["duration_seconds"]>MAX_ASR_SECONDS:
        raise HTTPException(422,"Choose an explicit time window of at most 90 seconds in longer media.")
    # Audio-only WAV/MP3 sometimes omit timestamps. For video, require
    # a known stream offset (or reject rather than report a misleading cue).
    try:
        format_start=float(meta["format_start"] or 0)
        start=float(track["start_time"] if track["start_time"] is not None else format_start)
        if meta["has_video"] and track["start_time"] is None:
            raise ValueError("Unknown audio stream start")
        offset=round((start-format_start)*1000)
        if not math.isfinite(start) or not math.isfinite(format_start) or not -20<=offset<=MAX_ASR_SECONDS*1000:
            raise ValueError("Unsupported audio origin")
        offset=max(0,offset)
    except (TypeError,ValueError,OverflowError) as exc:
        raise HTTPException(422,"Audio timing is unavailable; use a compatible short file.") from exc
    pcm=_run("ffmpeg",["-v","error","-nostdin","-max_alloc","67108864",*_input(path,mime),
        "-map",f"0:{track['index']}","-map_metadata","-1","-map_chapters","-1","-vn","-sn","-dn","-threads","1",
        "-t",str(MAX_ASR_SECONDS+1),"-af","asetpts=PTS-STARTPTS,aresample=16000:async=1:first_pts=0",
        "-ac","1","-ar",str(RATE),"-c:a","pcm_s16le","-f","s16le","pipe:1"],max_output=MAX_PCM)
    if len(pcm)%2 or len(pcm)>MAX_ASR_SECONDS*RATE*2:
        raise HTTPException(422,"Decoded audio is invalid or exceeds 90 seconds.")
    duration_ms=len(pcm)*1000//(RATE*2)
    if duration_ms<100 or offset+duration_ms>round(meta["duration_seconds"]*1000)+100:
        raise HTTPException(422,"Decoded audio duration does not match the media.")
    return track,pcm,duration_ms,offset,round(meta["duration_seconds"]*1000)


def decode_window(path,mime,track,meta,total,window):
    start,end=window
    if not 0<=start<end<=total or not 100<=end-start<=MAX_ASR_SECONDS*1000:
        raise HTTPException(422,"Choose a time window within the source, between 0.1 and 90 seconds.")
    # Preserve the source's normalized presentation timeline, including a
    # delayed selected audio stream. Trim BEFORE resetting PTS; then pad
    # missing leading samples relative to this window only, never to t=0
    # of a potentially hour-long source. No unselected speech enters Whisper.
    try:
        origin=float(meta["format_start"] or 0)
        if not math.isfinite(origin) or (meta["has_video"] and meta["format_start"] is None):
            raise ValueError()
    except (TypeError,ValueError,OverflowError) as exc:
        raise HTTPException(422,"Source timeline is unavailable.") from exc
    first,last,length=(f"{x/1000:.3f}" for x in (start,end,end-start))
    pcm=_run("ffmpeg",["-v","error","-nostdin","-max_alloc","67108864","-copyts","-start_at_zero",
        "-ss",first,*_input(path,mime),"-map",f"0:{track['index']}","-map_metadata","-1","-map_chapters","-1",
        "-vn","-sn","-dn","-threads","1","-af",
        f"atrim=start={first}:end={last},asetpts=PTS-{first}/TB,aresample=16000:async=1:first_pts=0",
        "-t",length,"-ac","1","-ar",str(RATE),"-c:a","pcm_s16le","-f","s16le","pipe:1"],max_output=MAX_PCM)
    duration_ms=len(pcm)*1000//(RATE*2)
    if len(pcm)%2 or len(pcm)>(end-start)*RATE*2//1000 or duration_ms<100:
        raise HTTPException(422,"No compatible audio for the selected source window.")
    return track,pcm,duration_ms,start,total


def transcribe(path,mime,index,config,window=None):
    _acquire()
    try:
        executable=verified_path(config[0]);model=verified_path(config[1])
        track,pcm,duration,offset,total=decode_audio(path,mime,index,window)
        engine={"name":"whisper.cpp","executable_sha":config[0][1],"model_sha":config[1][1],"language":"en","segmentation":"max64-word"}
        if not any(pcm):  # exact zero samples, not an ASR claim about speech
            cues=[]
            status="no_signal"
        else:
            try:
                # Model folder is operator-configured and on E for Windows.
                # Temporary WAV and JSON leave no derivative after normal exit.
                with TemporaryDirectory(prefix="sfb-asr-",dir=model.parent) as tmp:
                    wav=Path(tmp)/"input.wav"
                    with wave.open(str(wav),"wb") as output:
                        output.setparams((1,2,RATE,0,"NONE","not compressed"))
                        output.writeframes(pcm)
                    prefix=Path(tmp)/"result"
                    env={key:value for key,value in os.environ.items()
                         if key.upper() in {"PATH","SYSTEMROOT","WINDIR","TEMP","TMP","LANG","LC_ALL"}}
                    completed=subprocess.run([str(executable),"-m",str(model),"-f",str(wav),"-l","en",
                        "-t","2","-p","1","-ng","-oj","-of",str(prefix),"-np","-ml","64","-sow"],
                        cwd=tmp,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                        timeout=ASR_TIMEOUT,check=False)
                    result=prefix.with_suffix(".json")
                    if completed.returncode or not result.is_file() or not 0<result.stat().st_size<=1024*1024:
                        raise HTTPException(422,"Local speech transcription did not produce bounded output.")
                    cues=parse_whisper(result.read_bytes(),duration,offset)
            except subprocess.TimeoutExpired as exc:
                raise HTTPException(422,"Local ASR exceeded its 120-second time limit.") from exc
            except OSError as exc:
                raise HTTPException(503,"Local ASR could not run.") from exc
            status="draft" if cues else "no_transcript"
        # Report only model-draft coverage; no claims about other audio or visuals.
        payload={"track":track,"engine":engine,"cues":cues,"duration_ms":total,"audio_ms":duration,"offset_ms":offset,
                 "transcript_status":status,"coverage_kind":"local_ASR_draft"}
        if window is not None:
            payload["selected_window"]={"start_ms":window[0],"end_ms":window[1]}
            payload["pcm_sha"]=sha256(pcm).hexdigest()
            payload["coverage_kind"]="local_ASR_selected_window_draft"
        payload["track_sha"]=_canonical(payload)
        return payload
    finally:
        SLOT.release()


def issue_receipt(payload,secret):
    raw=json.dumps(payload,sort_keys=True,ensure_ascii=False,separators=(",",":")).encode()
    tag=hmac.new(secret.encode(),b"sfb-asr-v1\0"+raw,"sha256").digest()
    result=base64.urlsafe_b64encode(raw+tag).decode().rstrip("=")
    if len(result)>MAX_RECEIPT:
        raise HTTPException(422,"Transcript receipt is too large.")
    return result


def read_receipt(value,secret,fid,asset_id):
    try:
        raw=base64.b64decode(value+"="*(-len(value)%4),altchars=b"-_",validate=True)
        data,tag=raw[:-32],raw[-32:]
        expected=hmac.new(secret.encode(),b"sfb-asr-v1\0"+data,"sha256").digest()
        if not hmac.compare_digest(tag,expected):
            raise ValueError("Invalid receipt")
        result=json.loads(data)
        if result["family_id"]!=str(fid) or result["media_id"]!=str(asset_id):
            raise ValueError("Wrong owner")
        if result["expires_at"]<time.time():
            raise HTTPException(409,"Transcript review expired; transcribe again.")
        return result
    except (ValueError,TypeError,KeyError) as exc:
        raise HTTPException(404,"Transcript receipt unavailable.") from exc


class TranscribeRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    confirm:Literal[True]
    track:int=Field(ge=0,le=7)
    start_ms:int|None=Field(default=None,ge=0,le=MAX_SECONDS*1000,strict=True)
    end_ms:int|None=Field(default=None,ge=0,le=MAX_SECONDS*1000,strict=True)

    @model_validator(mode="after")
    def validate_window(self):
        if self.start_ms is None and self.end_ms is None:
            return self
        if self.start_ms is None or self.end_ms is None or not 100<=self.end_ms-self.start_ms<=MAX_ASR_SECONDS*1000:
            raise ValueError("Provide both window bounds, between 0.1 and 90 seconds.")
        return self


class CombineWindowsRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    confirm:Literal[True]
    receipts:list[str]=Field(min_length=2,max_length=MAX_ASR_WINDOWS)

    @model_validator(mode="after")
    def bounded(self):
        if any(not 20<=len(receipt)<=MAX_RECEIPT or not re.fullmatch(r"[A-Za-z0-9_-]+",receipt)
               for receipt in self.receipts):
            raise ValueError("Invalid bounded transcript receipt.")
        return self


class SegmentPreviewRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    receipt:str=Field(min_length=20,max_length=MAX_RECEIPT,pattern=r"^[A-Za-z0-9_-]+$")
    index:int=Field(strict=True,ge=0,lt=MAX_ASR_WINDOWS)
    confirm:Literal[True]


def combine_windows(signed,config):
    """Union individually authenticated drafts, never transcribe gaps."""
    try:
        rows=sorted(signed,key=lambda r:r["draft"]["selected_window"]["start_ms"])
        first=rows[0];base=first["draft"]
        total=base["duration_ms"]
        previous=-1;cues=[];windows=[];audio_ms=0
        for row in rows:
            draft=row["draft"];window=draft["selected_window"]
            start,end=window["start_ms"],window["end_ms"]
            if (row["media_sha"]!=first["media_sha"] or draft["track"]!=base["track"]
                    or draft["engine"]!=base["engine"] or draft["duration_ms"]!=total
                    or draft["engine"]["executable_sha"]!=config[0][1]
                    or draft["engine"]["model_sha"]!=config[1][1]):
                raise HTTPException(409,"Transcripts must use the same source, track and model revision.")
            if (not 0<=start<end<=total or previous>start or not 100<=end-start<=MAX_ASR_SECONDS*1000
                    or draft["offset_ms"]!=start or draft["audio_ms"]!=end-start
                    or not re.fullmatch(r"[a-f0-9]{64}",draft["pcm_sha"])
                    or not draft["cues"] or draft["transcript_status"]!="draft"):
                raise HTTPException(422,"Choose non-overlapping fully decoded windows with reviewed speech.")
            previous=end
            audio_ms+=end-start
            windows.append({**window,"audio_ms":draft["audio_ms"],"pcm_sha":draft["pcm_sha"],
                            "track_sha":draft["track_sha"]})
            for cue in draft["cues"]:
                if not start<=cue["start_ms"]<cue["end_ms"]<=end:
                    raise HTTPException(422,"Transcript cue is outside its selected window.")
                cues.append({**cue,"index":len(cues)})
        if (not 2<=len(windows)<=MAX_ASR_WINDOWS or audio_ms>MAX_ASR_TOTAL_MS
                or len(cues)>MAX_CUES or sum(len(c["text"]) for c in cues)>MAX_CHARS):
            raise HTTPException(422,"Selected windows or transcript exceed the lesson budget.")
        draft={"track":base["track"],"engine":base["engine"],"cues":cues,"duration_ms":total,
               "audio_ms":audio_ms,"transcript_status":"draft","coverage_kind":"local_ASR_selected_windows_draft",
               "selected_windows":windows}
        draft["track_sha"]=_canonical(draft)
        return draft
    except (KeyError,TypeError,ValueError,IndexError) as exc:
        raise HTTPException(422,"Explicit independently transcribed source windows are required.") from exc


def exact_segment(path,mime,track,window):
    """Decode the identical signed PCM used by the local speech recognizer."""
    _acquire()
    try:
        _,pcm,ms,offset,_=decode_audio(path,mime,track,(window["start_ms"],window["end_ms"]))
        if (offset!=window["start_ms"] or ms!=window["audio_ms"]
                or not hmac.compare_digest(sha256(pcm).hexdigest(),window["pcm_sha"])):
            raise HTTPException(409,"Selected original audio no longer matches the reviewed revision.")
        raw=io.BytesIO()
        with wave.open(raw,"wb") as out:
            out.setparams((1,2,RATE,0,"NONE","not compressed"))
            out.writeframes(pcm)
        return raw.getvalue()
    finally:
        SLOT.release()


def checked_transcript_windows(path,mime,source):
    windows=source["transcript_windows"]
    if (not 2<=len(windows)<=MAX_ASR_WINDOWS or
            sum(w["end_ms"]-w["start_ms"] for w in windows)>MAX_ASR_TOTAL_MS or
            any(i and windows[i-1]["end_ms"]>w["start_ms"] for i,w in enumerate(windows))):
        raise HTTPException(409,"Invalid reviewed original audio windows.")
    for window in windows:
        exact_segment(path,mime,source["transcript_track"]["index"],window)


def transcript_windows_available(db,source):
    from family_media import checked_media
    try:
        owner=UUID(source["media_owner"])
        row=db.execute("SELECT * FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",
                       (UUID(source["media_id"]),owner)).fetchone()
        if not row or row["mime"]!=source["mime"] or row["size"]!=source["size"]:
            return False
        path,digest=checked_media(owner,row,source["media_sha"])
        checked_transcript_windows(path,row["mime"],source)
        checked_media(owner,row,digest)
        return True
    except HTTPException as exc:
        if exc.status_code==429:raise
        return False
    except (KeyError,ValueError,TypeError):
        return False


class ReviewedCueText(BaseModel):
    model_config=ConfigDict(extra="forbid")
    cue_index:int=Field(ge=0,lt=MAX_CUES,strict=True)
    text:str=Field(min_length=1,max_length=600,strict=True)

    @model_validator(mode="after")
    def plain_text(self):
        if any(ord(c)<32 or c in "<>" for c in self.text) or "://" in self.text:
            raise ValueError("Use plain reviewed speech text.")
        self.text=" ".join(self.text.split())
        if not self.text:
            raise ValueError("Reviewed text cannot be empty.")
        return self


class TranscriptBrief(TimedLessonBrief):
    request_id:UUID
    receipt:str=Field(min_length=20,max_length=MAX_RECEIPT,pattern=r"^[A-Za-z0-9_-]+$")
    corrections:list[ReviewedCueText]=Field(default_factory=list,max_length=MAX_LESSON_CUES)

    @model_validator(mode="after")
    def selected_corrections(self):
        indexes=[item.cue_index for item in self.corrections]
        if len(set(indexes))!=len(indexes) or not set(indexes)<=set(self.selected_indexes()):
            raise ValueError("Only selected transcript spans can be corrected.")
        return self


def reviewed_transcript(brief,draft,digest):
    # The signed receipt is the only authority for source indices, timing,
    # engine and original recognition. Corrections change only reviewed text.
    original={cue["index"]:cue for cue in draft["cues"]}
    replacement={item.cue_index:item.text for item in brief.corrections}
    if not set(replacement)<=original.keys():
        raise HTTPException(422,"Choose an existing transcript span.")
    track={**draft,"cues":[{**cue,"text":replacement.get(cue["index"],cue["text"])}
                           for cue in draft["cues"]]}
    validated=CaptionBrief(request_id=brief.request_id,media_sha=digest,track=draft["track"]["index"],
        track_sha=draft["track_sha"],understanding=brief.understanding,homework=brief.homework,
        additional_checks=brief.additional_checks,additional_teaching_cues=brief.additional_teaching_cues,confirm_reviewed=True)
    checks=reviewed_checks(validated,track)
    extra=reviewed_extra_teaching(validated,track)
    # Preserve the exact recognizer result in the private immutable source;
    # learner projection reads only check["cue"], never the audit record.
    audit={step:{"original":original[check["cue"]["index"]],
                 "reviewed":check["cue"],"status":"guardian_corrected" if
                 original[check["cue"]["index"]]["text"]!=check["cue"]["text"] else "guardian_confirmed"}
           for step,check in checks.items()}
    audit.update({f"cue-{cue['index']}":{"original":original[cue["index"]],"reviewed":cue,
        "status":"guardian_corrected" if original[cue["index"]]["text"]!=cue["text"] else "guardian_confirmed"} for cue in extra})
    return checks,audit


def install_family_transcripts(router,database,guardian):
    from family_media import checked_media
    from family_authoring import media_snapshot
    queue=AuthoringQueue(database)

    def owned(db,fid,asset_id):
        row=db.execute("SELECT * FROM family_media WHERE id=%s AND family_id=%s FOR KEY SHARE",(asset_id,fid)).fetchone()
        if not row:
            raise HTTPException(404,"Family media not found.")
        return row

    @router.get("/library/transcription-capability")
    def capability(fid:UUID=Depends(guardian)):
        return {"available":configuration() is not None,"max_seconds":MAX_ASR_SECONDS,"language":"en","selected_windows":True,"max_windows":MAX_ASR_WINDOWS,"max_total_seconds":MAX_ASR_TOTAL_MS//1000}

    @router.post("/library/media/{asset_id}/transcriptions")
    def transcription(asset_id:UUID,body:TranscribeRequest,response:Response,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            config=configuration()
            if not config:
                raise HTTPException(503,"Local speech transcription is not enabled.")
            path,digest=checked_media(fid,row)
            window=(body.start_ms,body.end_ms) if body.start_ms is not None else None
            draft=transcribe(path,row["mime"],body.track,config,window)
            checked_media(fid,row,digest)
        receipt=None
        if draft["transcript_status"]=="draft":
            receipt=issue_receipt({"family_id":str(fid),"media_id":str(asset_id),"media_sha":digest,
                                  "expires_at":int(time.time())+RECEIPT_SECONDS,"draft":draft},config[2])
        response.headers["Cache-Control"]="private, no-store"
        return {**draft,"media_sha":digest,"receipt":receipt,"suggestions":[q for c in draft["cues"] if (q:=suggest(c,"transcript")) is not None]}

    @router.post("/library/media/{asset_id}/combine-transcriptions")
    def combine(asset_id:UUID,body:CombineWindowsRequest,response:Response,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            config=configuration()
            if not config:
                raise HTTPException(503,"Local speech transcription is not enabled.")
            signed=[read_receipt(v,config[2],fid,asset_id) for v in body.receipts]
            draft=combine_windows(signed,config)
            _,digest=checked_media(fid,row,signed[0]["media_sha"])
        receipt=issue_receipt({"family_id":str(fid),"media_id":str(asset_id),"media_sha":digest,
            "expires_at":min(r["expires_at"] for r in signed),"draft":draft},config[2])
        response.headers["Cache-Control"]="private, no-store"
        return {**draft,"media_sha":digest,"receipt":receipt,"suggestions":[q for c in draft["cues"] if (q:=suggest(c,"transcript")) is not None]}

    @router.post("/library/media/{asset_id}/transcription-segment")
    def preview_segment(asset_id:UUID,body:SegmentPreviewRequest,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            config=configuration()
            if not config:
                raise HTTPException(503,"Local speech transcription is not enabled.")
            signed=read_receipt(body.receipt,config[2],fid,asset_id)
            draft=signed["draft"]
            windows=draft.get("selected_windows",[])
            if "selected_window" in draft:
                windows=[{**draft["selected_window"],"audio_ms":draft["audio_ms"],"pcm_sha":draft["pcm_sha"]}]
            if body.index>=len(windows):
                raise HTTPException(404,"Reviewed audio segment not found.")
            path,digest=checked_media(fid,row,signed["media_sha"])
            data=exact_segment(path,row["mime"],draft["track"]["index"],windows[body.index])
            checked_media(fid,row,digest)
        return Response(data,media_type="audio/wav",headers={"Cache-Control":"private, no-store","X-Content-Type-Options":"nosniff"})

    @router.post("/library/media/{asset_id}/transcript-authoring-jobs",status_code=202)
    def enqueue(asset_id:UUID,brief:TranscriptBrief,fid:UUID=Depends(guardian)):
        with database.transaction() as db:
            row=owned(db,fid,asset_id)
            config=configuration()
            if not config:
                raise HTTPException(503,"Local speech transcription is not enabled.")
            signed=read_receipt(brief.receipt,config[2],fid,asset_id)
            _,digest=checked_media(fid,row,signed["media_sha"])
            draft=signed["draft"]
            if (draft["engine"]["executable_sha"]!=config[0][1] or draft["engine"]["model_sha"]!=config[1][1]):
                raise HTTPException(409,"Local ASR revision changed; review again.")
            # Reuse exact checked evidence logic, without rerunning slow ASR or
            # accepting client-supplied timestamps or model text as original.
            # A guardian may explicitly supply reviewed text for the selected originals.
            checks,audit=reviewed_transcript(brief,draft,digest)
            source=media_snapshot(row)
            source.update(media_sha=digest,media_owner=str(fid),transcript_track=draft["track"],
                transcript_track_sha=draft["track_sha"],transcript_engine=draft["engine"],transcript_checks=checks,
                transcript_review_audit=audit,
                duration_ms=draft["duration_ms"],topic="Reviewed local speech transcript practice",
                summary=("Selected guardian-reviewed speech texts; original recognizer output retained; approximate timestamps." if brief.additional_checks or brief.additional_teaching_cues else "Two selected guardian-reviewed speech texts; original recognizer output retained; approximate timestamps."))
            if brief.additional_teaching_cues:
                source["extra_teaching_cues"]=[audit[f"cue-{i}"]["reviewed"] for i in brief.additional_teaching_cues]
            if "selected_window" in draft:
                source["transcript_window"]=draft["selected_window"]
                source["topic"]="Reviewed selected source segment"
                source["summary"]=("Selected time window only; guardian-reviewed speech texts; approximate timestamps." if brief.additional_checks or brief.additional_teaching_cues else "Selected time window only; two guardian-reviewed speech texts; approximate timestamps.")
            if "selected_windows" in draft:
                # Every played segment needs at least one reviewed teaching cue;
                # do not silently include a window without guardian-reviewed content.
                selected=[item["reviewed"] for item in audit.values()]
                if any(not any(w["start_ms"]<=c["start_ms"]<c["end_ms"]<=w["end_ms"] for c in selected)
                       for w in draft["selected_windows"]):
                    raise HTTPException(422,"Review at least one teaching cue in every selected window.")
                source["transcript_windows"]=draft["selected_windows"]
                source["topic"]="Reviewed selected source segments"
                source["summary"]="Only selected non-overlapping audio windows from the same track; gaps excluded. Guardian-reviewed text and approximate timestamps."
            source["sha256"]=_canonical({k:v for k,v in source.items() if k!="sha256"})
        return queue.enqueue(brief.request_id,{"course_id":"family-"+brief.request_id.hex,
            "target":"transcript-reading","source":source,"mode":"template"},fid)
