"""Local immutable reader objects; no private content is fetched or sent to providers."""
import os
from pathlib import Path
from hashlib import sha256
from io import BytesIO
from tempfile import NamedTemporaryFile
import re
from uuid import UUID

from fastapi import HTTPException
from pypdf import PdfReader

MAX_BYTES=8*1024*1024
MAX_PAGES=40
MAX_PAGE_TEXT=1800

def root_path():
    value=os.getenv("STUDY_READING_STORAGE") or (r"E:\study-for-baby-knowledge\open-readers" if os.name=="nt" else "")
    root=Path(value)
    if not value or not root.is_absolute():
        raise HTTPException(503,"Configure absolute private reader storage.")
    root=root.resolve()
    if os.name=="nt" and root.drive.lower()!="e:":
        raise HTTPException(503,"Reader storage must be on E:.")
    return root

def revision_path(digest:str, owner:UUID|None=None):
    if not re.fullmatch(r"[a-f0-9]{64}",digest):
        raise HTTPException(409,"Invalid reader revision.")
    root=root_path()
    parts=("private",UUID(str(owner)).hex) if owner is not None else ("licensed",)
    path=root.joinpath(*parts,digest+".pdf").resolve()
    if not path.is_relative_to(root):
        raise HTTPException(503,"Invalid reader object path.")
    return path

def read_revision(digest:str,owner:UUID|None=None):
    path=revision_path(digest,owner)
    try:
        with path.open("rb") as handle:
            data=handle.read(MAX_BYTES+1)
    except OSError as exc:
        raise HTTPException(409,"Original reader revision is unavailable; restore the exact source file.") from exc
    if not 1<=len(data)<=MAX_BYTES or sha256(data).hexdigest()!=digest:
        raise HTTPException(409,"Original reader revision is damaged or mismatched.")
    return path,data

def write_revision(data:bytes,owner:UUID|None=None):
    if not 1<=len(data)<=MAX_BYTES:
        raise HTTPException(413,"Reader must be at most 8 MiB.")
    digest=sha256(data).hexdigest()
    path=revision_path(digest,owner)
    if path.exists():
        read_revision(digest,owner)
        return path,digest
    path.parent.mkdir(parents=True,exist_ok=True)
    temp=None
    try:
        with NamedTemporaryFile(dir=path.parent,delete=False) as stream:
            temp=Path(stream.name)
            stream.write(data)
        # The filename is a hash of complete bytes. Concurrent writes of the
        # same digest can only install the same content.
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    read_revision(digest,owner)
    return path,digest

def inspect_pdf(data:bytes):
    if not 1<=len(data)<=MAX_BYTES or not data.startswith(b"%PDF"):
        raise HTTPException(422,"An unencrypted PDF reader is required.")
    try:
        reader=PdfReader(BytesIO(data))
        if reader.is_encrypted or not 1<=len(reader.pages)<=MAX_PAGES:
            raise ValueError("Unsupported reader length or encryption.")
        for page in reader.pages:
            width,height=float(page.mediabox.width),float(page.mediabox.height)
            if not 1<=width<=5000 or not 1<=height<=5000:
                raise ValueError("Unsupported page dimensions.")
        return reader
    except Exception as exc:
        raise HTTPException(422,"Invalid PDF, encrypted PDF or more than 40 pages.") from exc

def native_text(reader,number:int):
    try:
        text=" ".join((reader.pages[number-1].extract_text() or "").split())
    except Exception as exc:
        raise HTTPException(422,"Reader page extraction failed.") from exc
    return text

def page_text(reader,number:int):
    text=native_text(reader,number)
    if not 1<=len(text)<=MAX_PAGE_TEXT:
        raise HTTPException(422,"A selected page has no extractable text or exceeds 1800 characters; review the material first.")
    return text
