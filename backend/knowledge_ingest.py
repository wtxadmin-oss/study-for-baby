"""Bounded document storage and extraction for personal knowledge sources."""
import hashlib
import io
import os
import re
import tempfile
import zipfile
from pathlib import Path
from typing import TypedDict
from xml.etree import ElementTree


MAX_UPLOAD_BYTES = 12 * 1024 * 1024
MAX_TEXT_CHARS = 350_000
MAX_PAGES = 100
MAX_DOCX_XML = 4 * 1024 * 1024
CHUNK_SIZE = 900
EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}


class KnowledgeIngestError(ValueError):
    pass


class DocumentObject(TypedDict):
    sha256: str
    object_key: str
    extension: str
    size_bytes: int


class DocumentChunk(TypedDict):
    text: str
    page: int | None
    ordinal: int


def _object_path(key: str) -> Path:
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise KnowledgeIngestError("Invalid object key.")
    directory = os.getenv("STUDY_KNOWLEDGE_STORAGE")
    if not directory:
        raise KnowledgeIngestError("Set STUDY_KNOWLEDGE_STORAGE to a personal storage directory.")
    root = Path(directory)
    if not root.is_absolute():
        raise KnowledgeIngestError("Personal knowledge storage requires an absolute path.")
    root = root.resolve()
    if os.name == "nt" and root.drive.lower() != "e:":
        raise KnowledgeIngestError("Personal knowledge storage must stay on E:.")
    target = root / key[:2] / key
    if not target.resolve().is_relative_to(root):
        raise KnowledgeIngestError("Object path leaves personal storage.")
    return target


def _extension(filename: str, data: bytes) -> str:
    extension = Path(filename).suffix.lower()
    if extension not in EXTENSIONS:
        raise KnowledgeIngestError("Only PDF, DOCX, TXT and Markdown files are supported.")
    if extension == ".pdf" and not data.startswith(b"%PDF-"):
        raise KnowledgeIngestError("The file does not contain a PDF header.")
    if extension == ".docx" and not data.startswith(b"PK\x03\x04"):
        raise KnowledgeIngestError("The file does not contain a DOCX archive.")
    return extension


def save_document(filename: str, data: bytes) -> DocumentObject:
    if not 0 < len(data) <= MAX_UPLOAD_BYTES:
        raise KnowledgeIngestError("Upload must contain 1 byte to 12 MiB.")
    extension = _extension(filename, data)
    digest = hashlib.sha256(data).hexdigest()
    target = _object_path(digest)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists():
            _atomic_write(target, data)
    except OSError as exc:
        raise KnowledgeIngestError("Personal object storage is unavailable.") from exc
    return {"sha256": digest, "object_key": digest, "extension": extension, "size_bytes": len(data)}


def _atomic_write(target: Path, data: bytes) -> None:
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as file:
            temp = Path(file.name)
            file.write(data)
        os.replace(temp, target)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def _read_object(object_key: str) -> bytes:
    try:
        with _object_path(object_key).open("rb") as file:
            data = file.read(MAX_UPLOAD_BYTES + 1)
    except OSError as exc:
        raise KnowledgeIngestError("Stored document is missing or unavailable.") from exc
    if len(data) > MAX_UPLOAD_BYTES or hashlib.sha256(data).hexdigest() != object_key:
        raise KnowledgeIngestError("Stored document did not pass its integrity check.")
    return data


def _decode_text(data: bytes) -> str:
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise KnowledgeIngestError("Text files must be saved as UTF-8.") from exc
    if any(ord(char) < 32 and char not in "\r\n\t" for char in text):
        raise KnowledgeIngestError("The upload is not a plain text file.")
    return text


def _docx_text(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            info = archive.getinfo("word/document.xml")
            if info.file_size > MAX_DOCX_XML:
                raise KnowledgeIngestError("DOCX body is too large.")
            with archive.open(info) as file:
                xml = file.read(MAX_DOCX_XML + 1)
        if len(xml) > MAX_DOCX_XML:
            raise KnowledgeIngestError("DOCX body is too large.")
        # Require UTF-8 before scanning XML; alternate encodings must not hide declarations.
        xml_text = xml.decode("utf-8-sig")
        if "\0" in xml_text or re.search(r"<!(?:DOCTYPE|ENTITY)\b", xml_text, re.I):
            raise KnowledgeIngestError("DOCX XML declarations are unsupported.")
        root = ElementTree.fromstring(xml_text)
    except (zipfile.BadZipFile, KeyError, RuntimeError, ElementTree.ParseError, UnicodeDecodeError) as exc:
        raise KnowledgeIngestError("Malformed or encrypted DOCX.") from exc
    word = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    return "\n".join("".join(t.text or "" for t in p.iter(word + "t")) for p in root.iter(word + "p"))


def _pdf_pages(data: bytes):
    try:
        from pypdf import PdfReader
        from pypdf.errors import PyPdfError
    except ImportError as exc:
        raise KnowledgeIngestError("Install the personal knowledge PDF dependency.") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted or len(reader.pages) > MAX_PAGES:
            raise KnowledgeIngestError("PDF is encrypted or exceeds 100 pages.")
        for number, page in enumerate(reader.pages, 1):
            yield number, page.extract_text() or ""
    except (PyPdfError, RecursionError, OSError, TypeError, IndexError) as exc:
        raise KnowledgeIngestError("Unable to extract this PDF.") from exc


def parse_document(object_key: str, extension: str) -> list[DocumentChunk]:
    data = _read_object(object_key)
    _extension("document" + extension, data)
    if extension == ".pdf":
        pages = _pdf_pages(data)
    elif extension == ".docx":
        pages = [(None, _docx_text(data))]
    else:
        pages = [(None, _decode_text(data))]
    chunks: list[DocumentChunk] = []
    length = 0
    for number, raw in pages:
        length += len(raw)
        if length > MAX_TEXT_CHARS:
            raise KnowledgeIngestError("Extracted text exceeds the 350,000-character limit.")
        content = re.sub(r"\s+", " ", raw).strip()
        while content:
            end = len(content) if len(content) <= CHUNK_SIZE else content.rfind(" ", 400, CHUNK_SIZE + 1)
            end = CHUNK_SIZE if end < 0 else end
            chunks.append({"text": content[:end], "page": number, "ordinal": len(chunks) + 1})
            content = content[end:].lstrip()
    if not chunks:
        raise KnowledgeIngestError("No searchable text was found; scanned PDFs may need OCR.")
    return chunks
