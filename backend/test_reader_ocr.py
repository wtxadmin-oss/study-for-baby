"""Synthetic image-only PDF and immutable human-reviewed scan transcription."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from uuid import uuid4

import pytest
from PIL import Image,ImageDraw,ImageFont

from test_main import database
from test_family_library import guardian_client
from test_private_reading import private_env,pdf_bytes
from reader_storage import inspect_pdf,native_text,revision_path
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from reader_ocr import configuration
ROOT="/api/family"


def scan_pdf_bytes(lines,font_path=None):
    pages=[]
    for line in lines:
        im=Image.new("RGB",(900,1200),"white")
        font=ImageFont.truetype(str(font_path),48) if font_path else ImageFont.load_default(size=48)
        ImageDraw.Draw(im).text((45,130),line,font=font,fill="black")
        pages.append(im)
    output=BytesIO()
    pages[0].save(output,format="PDF",resolution=150,save_all=True,append_images=pages[1:])
    raw=output.getvalue()
    assert all(native_text(inspect_pdf(raw),n)=="" for n in range(1,len(lines)+1))
    return raw


def configure_real(monkeypatch):
    binary=os.getenv("SFB_TEST_OCR_EXECUTABLE")
    model=os.getenv("SFB_TEST_OCR_MODEL")
    if not binary or not model:
        pytest.skip("Explicit local OCR dependencies required.")
    for name,path in (("EXECUTABLE",binary),("MODEL",model)):
        monkeypatch.setenv("STUDY_LOCAL_OCR_"+name,path)
        monkeypatch.setenv("STUDY_LOCAL_OCR_"+name+"_SHA256",sha256(Path(path).read_bytes()).hexdigest())
    monkeypatch.setenv("STUDY_LOCAL_READER_OCR","1")
    monkeypatch.delenv("STUDY_PILOT_MODE",raising=False)
    monkeypatch.delenv("STUDY_PUBLIC_ORIGIN",raising=False)


def test_scan_review_and_pinned_complete_unit(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    monkeypatch.delenv("STUDY_LOCAL_READER_OCR",raising=False)
    a,b=guardian_client(database),guardian_client(database)
    # Synthetic raster PDF is used for the guardian-transcription fixture.
    # Actual OCR is exercised separately below.
    lines=["The room has a blue chair.","The book is on the table."]
    raw=scan_pdf_bytes(lines)
    def upload(data):
        response=a.post(ROOT+"/library/readers",files={"file":("sample.pdf",data,"application/pdf")},
            data={"title":"Synthetic scan","rights":"true"})
        assert response.status_code==201,response.text
        return response.json()
    reader=upload(raw)
    base=ROOT+"/library/readers/"+reader["id"]
    assert a.get(base+"/text/1").json()=={"text":"","origin":"scan_unreviewed"}
    assert b.get(base+"/text/1").status_code==404
    assert b.post(base+"/ocr/1",json={"confirm":True}).status_code==404
    assert a.post(base+"/ocr/1",json={"confirm":False}).status_code==403
    assert a.post(base+"/ocr/1",json={"confirm":True}).status_code==503
    assert b.put(base+"/scan-text/1",json={"text":lines[0],"confirm":True}).status_code==404
    assert a.put(base+"/scan-text/1",json={"text":lines[0],"confirm":False}).status_code==403
    assert a.put(base+"/scan-text/1",json={"text":"   ","confirm":True}).status_code==422
    assert a.put(base+"/scan-text/3",json={"text":lines[0],"confirm":True}).status_code==404
    native=upload(pdf_bytes(["Native page text"]))
    assert a.put(ROOT+"/library/readers/"+native["id"]+"/scan-text/1",
        json={"text":"different","confirm":True}).status_code==422
    brief={"request_id":str(uuid4()),"reader_id":reader["id"],"title":"Scan unit","objective":"Objects and location",
        "first_page":1,"last_page":2,"confirm_reviewed":True,
        "understanding":{"page":1,"question":"What color is the chair?","correct":"Blue","alternate":"Red","evidence":"blue chair"},
        "homework":{"page":2,"question":"Where is the book?","correct":"On the table","alternate":"Under the chair","evidence":"book is on the table"}}
    assert a.post(ROOT+"/reader-authoring-jobs",json=brief).status_code==422
    for page,line in enumerate(lines,1):
        response=a.put(base+f"/scan-text/{page}",json={"text":line,"confirm":True})
        assert response.status_code==200,response.text
        assert a.get(base+f"/text/{page}").json()=={"text":line,"origin":"guardian_reviewed_scan"}
        if page==1:
            assert a.post(ROOT+"/reader-authoring-jobs",json=brief).status_code==422
    response=a.post(ROOT+"/reader-authoring-jobs",json=brief)
    assert response.status_code==202,response.text
    # Later edits are not applied to an already-queued/published source.
    assert a.put(base+"/scan-text/1",json={"text":"The room has a green chair.","confirm":True}).status_code==200
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    assert job["request"]["source"]["scan_texts"]=={"1":lines[0],"2":lines[1]}
    result=prepare_family(job["request"])
    assert [s["reader_text"] for s in result["draft"]["workflow"] if s["kind"]=="reading"]==lines
    assert result["voice_ready"]==0
    queue.succeed(job,result,[])
    approved=a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve")
    assert approved.status_code==200,approved.text
    learner=a.post(ROOT+"/learners",json={"label":"Scan fixture","consent":True}).json()["id"]
    room=a.post(ROOT+"/learners/"+learner+"/classrooms",json={"course_id":approved.json()["course_id"]}).json()
    assert room["activity"]["reader_text"]==lines[0]
    assert room["narration_local_only"] is True
    sid=room["session_id"]
    page_url=f"/api/classrooms/{sid}/reader-page/1"
    assert a.get(page_url).content.startswith(b"\x89PNG")
    assert b.get(page_url).status_code==404
    original=revision_path(reader["sha256"],job["request"]["source"]["reader_owner"])
    original.unlink()
    assert a.get(page_url).status_code==409


def test_actual_local_ocr(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    configure_real(monkeypatch)
    a,b=guardian_client(database),guardian_client(database)
    assert configuration()
    line="The book is on the table."
    raw=scan_pdf_bytes([line],os.getenv("SFB_TEST_OCR_FONT"))
    reader=a.post(ROOT+"/library/readers",files={"file":("scan.pdf",raw,"application/pdf")},
        data={"title":"Actual image-only fixture","rights":"true"}).json()
    url=ROOT+"/library/readers/"+reader["id"]
    assert a.get(ROOT+"/library/readers/ocr-capability").json()["available"]
    result=a.post(url+"/ocr/1",json={"confirm":True})
    assert result.status_code==200,result.text
    assert result.json()=={"text":line,"page":1,"source_sha256":reader["sha256"],"requires_review":True}
    assert a.get(url+"/text/1").json()["origin"]=="scan_unreviewed"
    assert b.post(url+"/ocr/1",json={"confirm":True}).status_code==404
    monkeypatch.setenv("STUDY_LOCAL_OCR_MODEL_SHA256","0"*64)
    assert a.post(url+"/ocr/1",json={"confirm":True}).status_code==503
    monkeypatch.setenv("STUDY_PILOT_MODE","1")
    assert not a.get(ROOT+"/library/readers/ocr-capability").json()["available"]
    assert a.post(url+"/ocr/1",json={"confirm":True}).status_code==503


def test_runtime_lock_rejects_modified_and_extra_files(monkeypatch,tmp_path):
    import json
    from fastapi import HTTPException
    from reader_ocr import verify_runtime_lock
    runtime=tmp_path/"locked"
    runtime.mkdir()
    (runtime/"tessdata").mkdir()
    files={"tesseract.exe":b"not executable fixture", "libsample.dll":b"fixture-library",
           "tessdata/eng.traineddata":b"fixture-model"}
    for path,contents in files.items():
        (runtime/path).write_bytes(contents)
    lock=tmp_path/"lock.json"
    lock.write_text(json.dumps({"runtime_files":[
        {"path":path,"size":len(data),"sha256":sha256(data).hexdigest()} for path,data in files.items()]}),
        encoding="utf-8")
    monkeypatch.setenv("STUDY_LOCAL_OCR_LOCK",str(lock))
    monkeypatch.setenv("STUDY_LOCAL_OCR_LOCK_SHA256",sha256(lock.read_bytes()).hexdigest())
    executable=runtime/"tesseract.exe"
    model=runtime/"tessdata/eng.traineddata"
    verify_runtime_lock(executable,model)
    # A same-size library substitution cannot pass the digest check.
    (runtime/"libsample.dll").write_bytes(b"fixture-LIBRARY")
    with pytest.raises(HTTPException) as mismatch:
        verify_runtime_lock(executable,model)
    assert mismatch.value.status_code==503
    (runtime/"libsample.dll").write_bytes(files["libsample.dll"])
    unknown=runtime/"unlisted.dll"
    unknown.write_bytes(b"not executed")
    with pytest.raises(HTTPException) as extra:
        verify_runtime_lock(executable,model)
    assert extra.value.status_code==503
    unknown.unlink()
    monkeypatch.setenv("STUDY_LOCAL_OCR_LOCK_SHA256","0"*64)
    with pytest.raises(HTTPException) as forged:
        verify_runtime_lock(executable,model)
    assert forged.value.status_code==503
