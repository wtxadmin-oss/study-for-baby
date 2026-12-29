"""Explicit local-only OCR of a bounded original PDF page.

OCR is a draft, not proof of correct transcription. No media or text is sent
to a model. A guardian may correct/enter text after inspecting the original.
"""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import subprocess
from threading import BoundedSemaphore

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool

from reader_storage import MAX_PAGE_TEXT

SLOT=BoundedSemaphore(1)
TIMEOUT=20


def reviewed_text(value):
    text=" ".join(value.split())
    if not 1<=len(text)<=MAX_PAGE_TEXT or any(ord(c)<32 for c in text):
        raise HTTPException(422,"Review a nonempty page transcription of at most 1800 characters.")
    return text


class OCRRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    confirm:StrictBool


class ScanReview(OCRRequest):
    text:str=Field(min_length=1,max_length=MAX_PAGE_TEXT)


def configuration():
    if (os.getenv("STUDY_LOCAL_READER_OCR")!="1" or os.getenv("STUDY_PILOT_MODE")=="1"
            or os.getenv("STUDY_PUBLIC_ORIGIN")):
        return None
    lock=os.getenv("STUDY_LOCAL_OCR_LOCK")
    lock_digest=os.getenv("STUDY_LOCAL_OCR_LOCK_SHA256","")
    if bool(lock)!=bool(lock_digest) or (lock and (
            not Path(lock).is_absolute() or not re.fullmatch(r"[a-f0-9]{64}",lock_digest))):
        return None
    result=[]
    for name in ("EXECUTABLE","MODEL"):
        path=Path(os.getenv("STUDY_LOCAL_OCR_"+name,""))
        digest=os.getenv("STUDY_LOCAL_OCR_"+name+"_SHA256","").lower()
        if not path.is_absolute() or not re.fullmatch(r"[a-f0-9]{64}",digest):
            return None
        try:
            path=path.resolve()
            if (os.name=="nt" and path.drive.lower()!="e:") or not path.is_file() or not 0<path.stat().st_size<=100*1024*1024:
                return None
        except OSError:
            return None
        result.append((path,digest))
    if result[1][0].name!="eng.traineddata":
        return None
    return tuple(result)


def verified(configured):
    path,digest=configured
    try:
        with path.open("rb") as stream:
            checksum=hashlib.file_digest(stream,"sha256").hexdigest()
    except OSError as exc:
        raise HTTPException(503,"Local OCR dependency is unavailable.") from exc
    if not hmac.compare_digest(checksum,digest):
        raise HTTPException(503,"Local OCR dependency digest does not match.")
    return path


def verify_runtime_lock(executable,model):
    """The verified portable launcher pins every private runtime binary.
    Do not allow an unexpected sibling DLL or language file to enter it.
    Existing explicit Linux/manual executable+model configuration still works.
    """
    lock=os.getenv("STUDY_LOCAL_OCR_LOCK")
    digest=os.getenv("STUDY_LOCAL_OCR_LOCK_SHA256","")
    if not lock and not digest:
        return
    try:
        if not lock or not re.fullmatch(r"[a-f0-9]{64}",digest):
            raise ValueError("Missing runtime lock")
        path=Path(lock)
        if not path.is_absolute() or path.stat().st_size>100_000:
            raise ValueError("Invalid runtime lock")
        checked=verified((path,digest))
        entries=json.loads(checked.read_text(encoding="utf-8"))["runtime_files"]
        runtime=executable.parent
        if model!=runtime/"tessdata"/"eng.traineddata" or not 1<=len(entries)<=100:
            raise ValueError("Wrong model location")
        expected={}
        for entry in entries:
            name,size,sha=entry["path"],entry["size"],entry["sha256"]
            if (not re.fullmatch(r"[A-Za-z0-9_.+-]+(?:/[A-Za-z0-9_.+-]+)*",name)
                    or any(part in {".",".."} for part in name.split("/"))
                    or name in expected or not isinstance(size,int) or not 0<size<=100*1024*1024
                    or not re.fullmatch(r"[a-f0-9]{64}",sha)):
                raise ValueError("Unsafe runtime entry")
            expected[name]=(size,sha)
        if executable.name!="tesseract.exe" or not {"tesseract.exe","tessdata/eng.traineddata"} <= expected.keys():
            raise ValueError("Missing execution files")
        files={}
        for item in runtime.rglob("*"):
            if item.is_symlink() or (hasattr(item,"is_junction") and item.is_junction()):
                raise ValueError("Linked runtime file")
            if item.is_file():
                files[item.relative_to(runtime).as_posix()]=item
            elif not item.is_dir():
                raise ValueError("Unexpected runtime node")
        if files.keys()!=expected.keys():
            raise ValueError("Unexpected or missing runtime files")
        for name,item in files.items():
            size,sha=expected[name]
            if item.stat().st_size!=size:
                raise ValueError("Runtime size mismatch")
            verified((item,sha))
    except (OSError,ValueError,TypeError,KeyError) as exc:
        raise HTTPException(503,"Local OCR runtime lock does not match.") from exc


def extract(data,page,config):
    if not SLOT.acquire(blocking=False):
        raise HTTPException(429,"Another local OCR operation is in progress.")
    try:
        executable,model=map(verified,config)
        verify_runtime_lock(executable,model)
        from open_reading import render_page
        # Render the exact validated in-memory PDF bytes. Existing PDFium
        # dimensions are bounded; a small RGB page is sent only to local stdin.
        try:
            png=render_page(data,page,max_dimension=2200,max_scale=3)
        except (ValueError,RuntimeError,OSError,IndexError) as exc:
            raise HTTPException(422,"Original scan could not be rendered.") from exc
        if not 0<len(png)<=12*1024*1024:
            raise HTTPException(422,"Rendered scan exceeds the local OCR limit.")
        env={k:v for k,v in os.environ.items() if k.upper() in
             {"PATH","SYSTEMROOT","WINDIR","TEMP","TMP","LANG","LC_ALL"}}
        env["OMP_THREAD_LIMIT"]="1"
        if os.name=="nt":
            system=Path(os.environ.get("SystemRoot",r"C:\Windows"))
            env["PATH"]=os.pathsep.join(map(str,(executable.parent,system/"System32",system)))
        try:
            result=subprocess.run([str(executable),"stdin","stdout","--tessdata-dir",str(model.parent),
                "-l","eng","--psm","3"],input=png,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                timeout=TIMEOUT,check=False,env=env,cwd=executable.parent)
        except subprocess.TimeoutExpired as exc:
            raise HTTPException(422,"Local OCR exceeded its time limit.") from exc
        except OSError as exc:
            raise HTTPException(503,"Local OCR engine is unavailable.") from exc
        if result.returncode or not 0<len(result.stdout)<=8192:
            raise HTTPException(422,"No bounded OCR text; transcribe the original page manually.")
        try:
            return reviewed_text(result.stdout.decode("utf-8"))
        except UnicodeDecodeError as exc:
            raise HTTPException(422,"Local OCR returned invalid text.") from exc
    finally:
        SLOT.release()
