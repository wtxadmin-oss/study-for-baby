import io
import zipfile

import pytest

from knowledge_ingest import KnowledgeIngestError, parse_document, save_document


@pytest.fixture(autouse=True)
def personal_storage(tmp_path, monkeypatch):
    monkeypatch.setenv("STUDY_KNOWLEDGE_STORAGE", str(tmp_path))


def test_storage_dedup_chunks_and_integrity(tmp_path):
    data = ("Ball is a toy. " * 160).encode()
    first = save_document("ball.txt", data)
    second = save_document("another.txt", data)
    assert first["object_key"] == second["object_key"]
    files = list(tmp_path.glob("*/*"))
    assert len(files) == 1
    chunks = parse_document(first["object_key"], first["extension"])
    assert len(chunks) > 1 and all(len(c["text"]) <= 900 for c in chunks)
    assert [c["ordinal"] for c in chunks] == list(range(1, len(chunks) + 1))
    assert all(c["page"] is None for c in chunks)
    files[0].write_bytes(b"corrupted")
    with pytest.raises(KnowledgeIngestError, match="integrity"):
        parse_document(first["object_key"], first["extension"])


def test_docx_keeps_paragraph_separation():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>Ball</w:t></w:r></w:p><w:p><w:r><w:t>Show me</w:t></w:r></w:p></w:body></w:document>')
    doc = save_document("safe.docx", buffer.getvalue())
    assert parse_document(doc["object_key"], ".docx") == [{"page": None, "ordinal": 1, "text": "Ball Show me"}]


def test_reject_spoofed_pdf_and_path_traversal():
    with pytest.raises(KnowledgeIngestError, match="header"):
        save_document("spoof.pdf", b"not a PDF")
    with pytest.raises(KnowledgeIngestError, match="object key"):
        parse_document("../company", ".txt")


def test_pdf_extracts_with_page_number():
    pypdf = pytest.importorskip("pypdf")
    from pypdf.generic import (DecodedStreamObject, DictionaryObject, NameObject)
    writer = pypdf.PdfWriter()
    for content in (b"Ball", b"Car"):
        page = writer.add_blank_page(300, 300)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 10 10 Td (" + content + b") Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
    buffer = io.BytesIO()
    writer.write(buffer)
    document = save_document("chapter.pdf", buffer.getvalue())
    assert [(c["page"], c["text"]) for c in parse_document(document["object_key"], ".pdf")] == [(1, "Ball"), (2, "Car")]
