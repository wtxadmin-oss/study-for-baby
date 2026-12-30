"""Opt-in short microphone input, entirely on the private app host.

This deliberately uses pipes rather than the lesson-authoring temporary-file
path. Recognition is editable draft text, not pronunciation or mastery.
"""
import base64
import binascii
import io
import json
import os
import re
import shutil
import struct
import subprocess
import wave
from threading import Event, Thread
from pathlib import Path

from fastapi import HTTPException

from family_transcript import configuration, pinned_engine_configuration, verified_path
from family_media_analysis import SLOT

MAX_BYTES=400_000
MAX_SAMPLES=88_000  # 5.5 s: 5 s recorder plus a small container/timer allowance
FORMATS={"audio/webm":("matroska","opus"),"audio/ogg":("ogg","opus"),"audio/mp4":("mov","aac")}


class Unverified(Exception):
    pass


class Cancelled(Exception):
    pass


def configured():
    if os.getenv("STUDY_LOCAL_CLASSROOM_ASR")!="1":
        return None
    cfg=configuration()  # includes explicit local ASR, E paths and public/pilot denial
    if not cfg or not media_tools():
        return None
    return cfg


def private_configured():
    if (os.getenv("STUDY_PILOT_MODE")!="1" or os.getenv("STUDY_PILOT_PRIVATE_LOCAL_ASR")!="1"
            or os.getenv("STUDY_LOCAL_CLASSROOM_ASR")!="1"):
        return None
    cfg=pinned_engine_configuration()
    return cfg if cfg and media_tools() else None


def media_tools():
    paths=(shutil.which("ffprobe"),shutil.which("ffmpeg"))
    if not all(paths):
        return None
    # Never pick up another project's executable from a Windows PATH.
    try:
        if os.name=="nt" and any(Path(p).resolve().drive.lower()!="e:" for p in paths):
            return None
    except OSError:
        return None
    return paths


def _pipe(args, data, cancel, *, timeout, limit, cwd=None):
    if cancel.is_set():
        raise Cancelled()
    env={k:v for k,v in os.environ.items() if k.upper() in
         {"PATH","SYSTEMROOT","WINDIR","TEMP","TMP","LANG","LC_ALL"}}
    try:
        with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,cwd=cwd,env=env) as child:
            finished=Event()
            def watch_cancel():
                while not finished.wait(.1):
                    if cancel.is_set():
                        try:child.kill()
                        except OSError:pass
                        return
            watcher=Thread(target=watch_cancel,daemon=True)
            watcher.start()
            try:
                # One communicate call is important: Whisper loads weights
                # before consuming stdin, so a large WAV may still be writing
                # when a short polling timeout expires. Retrying communicate
                # without input would leave that pipe open on POSIX.
                output,_=child.communicate(input=data,timeout=timeout)
                if cancel.is_set():
                    raise Cancelled()
                if child.returncode or len(output)>limit:
                    raise Unverified()
                return output
            except subprocess.TimeoutExpired as exc:
                raise Unverified() from exc
            finally:
                try:
                    if child.poll() is None:
                        child.kill()
                        child.communicate()
                finally:
                    finished.set()
                    watcher.join(1)
    except OSError as exc:
        raise Unverified() from exc


def decode(data, mime, cancel):
    if mime not in FORMATS or not 0<len(data)<=MAX_BYTES:
        raise Unverified()
    demuxer,codec=FORMATS[mime]
    options=["-protocol_whitelist","pipe","-f",demuxer,"-max_streams","2",
             "-probesize","500000","-analyzeduration","3000000","-threads","1"]
    if mime=="audio/mp4":
        options+=["-enable_drefs","0","-use_absolute_path","0"]
    options+=["-i","pipe:0"]
    tools=media_tools()
    if not tools:
        raise Unverified()
    ffprobe,ffmpeg=tools
    try:
        metadata=json.loads(_pipe([ffprobe,"-v","error","-max_alloc","67108864",*options,
                "-show_entries","stream=index,codec_type,codec_name,channels,sample_rate","-of","json"],
                data,cancel,timeout=5,limit=8192))
        streams=metadata["streams"]
        if len(streams)!=1:
            raise Unverified()
        audio=streams[0]
        if (audio["codec_type"]!="audio" or audio["codec_name"]!=codec or
                audio["index"]!=0 or not 1<=int(audio["channels"])<=2 or
                not 8000<=int(audio["sample_rate"])<=96000):
            raise Unverified()
    except (ValueError,KeyError,TypeError) as exc:
        raise Unverified() from exc
    pcm=_pipe([ffmpeg,"-v","error","-nostdin","-max_alloc","67108864",*options,
               "-map","0:0","-map_metadata","-1","-map_chapters","-1","-vn","-sn","-dn",
               "-threads","1","-t","6","-ac","1","-ar","16000","-c:a","pcm_s16le","-f","s16le","pipe:1"],
              data,cancel,timeout=8,limit=192000)
    # Reject, do not truncate longer input. Streaming container duration is
    # often unknown; decoded samples are the meaningful bounded duration.
    if len(pcm)%2 or not 4800<=len(pcm)<=MAX_SAMPLES*2:
        raise Unverified()
    return pcm


def recognize(encoded,mime,config,cancel=None):
    cancel=cancel or Event()
    try:
        data=base64.b64decode(encoded,validate=True)
    except (ValueError,binascii.Error) as exc:
        raise Unverified() from exc
    if not SLOT.acquire(blocking=False):
        return {"status":"busy"}
    try:
        executable=verified_path(config[0]);model=verified_path(config[1])
        pcm=decode(data,mime,cancel)
        samples=len(pcm)//2
        # Conservative quiet-input gate. Not a detector for actual speech.
        if sum(x*x for (x,) in struct.iter_unpack("<h",pcm))<=samples*16*16:
            return {"status":"unverified"}
        wav=io.BytesIO()
        with wave.open(wav,"wb") as output:
            output.setparams((1,2,16000,0,"NONE","not compressed"))
            output.writeframes(pcm)
        # whisper.cpp v1.8.6: stdin '-' defaults its output name to '-' too,
        # which suppresses the stdout segment callback. Explicit inert
        # basename restores the callback; NO output-* flags create files.
        # Avoid -of - / CON on Windows: stdout remains a captured pipe.
        raw=_pipe([str(executable),"-m",str(model),"-f","-","-of","sfb-no-output",
                   "-l","en","-t","2","-p","1","-ng","-np","-nt","-nf","-bo","1","-bs","1"],wav.getvalue(),cancel,
                  timeout=20,limit=4096,cwd=model.parent)
        text=" ".join(raw.decode("utf-8").split())
        if (not text or len(text)>300 or any(ord(c)<32 or c in "<>" for c in text)
                or re.fullmatch(r"(?:\[[^\]]+\]|\([^\)]+\))(?:\s*(?:\[[^\]]+\]|\([^\)]+\)))*",text)):
            return {"status":"unverified"}
        return {"status":"draft","text":text}
    except (Unverified,Cancelled,HTTPException,UnicodeError):
        return {"status":"unverified"}
    finally:
        SLOT.release()
