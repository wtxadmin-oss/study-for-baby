"""Mixed native-heading and scanned interior paired workbook."""
from io import BytesIO
from uuid import uuid4
from pypdf import PdfWriter
from test_main import database
from test_family_library import guardian_client
from test_private_reading import private_env,pdf_bytes
from test_reader_ocr import scan_pdf_bytes
from test_workbook_companion import fixture
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from reader_storage import revision_path

ROOT="/api/family"
REGION={"left":40,"top":80,"right":750,"bottom":350}
LABEL="2 Draw a chair."
SCAN_TEXT="2 Draw a chair. 3 Count pencils."


def mixed_pdf(lines,scan_lines,font_path=None):
    writer=PdfWriter()
    writer.append(BytesIO(pdf_bytes(lines)))
    writer.append(BytesIO(scan_pdf_bytes(scan_lines,font_path)))
    out=BytesIO();writer.write(out)
    return out.getvalue()


def test_scanned_workbook_pinned_locator(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a,b=guardian_client(database),guardian_client(database)
    _,brief,pupil,_,_,body=fixture(a)
    assert a.post(ROOT+"/paired-reader-authoring-jobs",json={**brief,"workbook":{**brief["workbook"],"scan_region":REGION}}).status_code==422
    def upload(data):
        response=a.post(ROOT+"/library/readers",data={"title":"Mixed fixture","rights":"true"},
            files={"file":("mixed.pdf",data,"application/pdf")})
        assert response.status_code==201,response.text
        return response.json()
    # Mixed pupil has its own reviewed scan text, distinct from workbook text.
    pupil_scan=upload(mixed_pdf(["Unit 1 Our new school"],["The book is on the table."]))
    assert a.put(ROOT+"/library/readers/"+pupil_scan["id"]+"/scan-text/2",
                 json={"text":"The book is on the table.","confirm":True}).status_code==200
    body["pupil_book"]={**body["pupil_book"],"reader_id":pupil_scan["id"]}
    # Native opening gate remains authoritative.
    wrong=upload(mixed_pdf(["Unit 2 My toys"],[SCAN_TEXT]))
    form={**body,"activity_book":{**body["activity_book"],"reader_id":wrong["id"]}}
    assert a.post(ROOT+"/library/unit-sources",json=form).status_code==422
    scan=mixed_pdf(["Unit 1 Our new school"],[SCAN_TEXT])
    book=upload(scan)
    form["activity_book"]["reader_id"]=book["id"]
    pair=a.post(ROOT+"/library/unit-sources",json=form)
    assert pair.status_code==201,pair.text
    brief["manifest_id"]=pair.json()["id"]
    start=ROOT+"/paired-reader-authoring-jobs"
    locator={**brief["workbook"],"scan_region":REGION}
    with_region={**brief,"workbook":locator}
    assert a.post(start,json=with_region).status_code==422  # no guardian transcription
    review=ROOT+"/library/readers/"+book["id"]+"/scan-text/2"
    assert b.put(review,json={"text":SCAN_TEXT,"confirm":True}).status_code==404
    assert a.put(review,json={"text":SCAN_TEXT,"confirm":True}).status_code==200
    assert b.post(start,json=with_region).status_code==404
    assert a.post(start,json=brief).status_code==422  # no visible region
    assert a.post(start,json={**brief,"workbook":{**locator,"scan_region":{**REGION,"right":39}}}).status_code==422
    assert a.post(start,json={**brief,"workbook":{**locator,"label":"Not on this page"}}).status_code==422
    # Flattened OCR order is not authoritative. Both headings cannot bind on the same scan.
    second={**locator,"label":"3 Count pencils.","scan_region":{"left":40,"top":400,"right":750,"bottom":700}}
    multi={k:v for k,v in brief.items() if k!="workbook"}
    assert a.post(start,json={**multi,"workbook_exercises":[locator,second]}).status_code==422
    assert a.put(review,json={"text":SCAN_TEXT+" "+LABEL,"confirm":True}).status_code==200
    assert a.post(start,json=with_region).status_code==422  # ambiguous repeated short label
    assert a.put(review,json={"text":SCAN_TEXT,"confirm":True}).status_code==200
    queued=a.post(start,json=with_region)
    assert queued.status_code==202,queued.text
    assert a.post(start,json=with_region).json()==queued.json()
    # Rescans/review edits cannot change the already-queued workbook locator.
    assert a.put(review,json={"text":"Different later transcription.","confirm":True}).status_code==200
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    assert job["request"]["source"]["scan_texts"]=={"2":"The book is on the table."}
    assert job["request"]["source"]["workbook"]["scan_texts"]=={"2":SCAN_TEXT}
    assert job["request"]["source"]["workbook"]["scan_region"]==REGION
    result=prepare_family(job["request"]);queue.succeed(job,result,[])
    approve=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    assert a.post(approve).status_code==200
    course=a.post(approve).json()["course_id"]
    learner=a.post(ROOT+"/learners",json={"label":"Scanned workbook fixture","consent":True}).json()["id"]
    learner_url=ROOT+"/learners/"+learner
    def advance():
        room=a.post(learner_url+"/classrooms",json={"course_id":course}).json()
        for kind,choice in (("continue",None),("continue",None),("picture","choice-a")):
            payload={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
            if choice:payload["choice"]=choice
            posted=a.post("/api/classrooms/"+room["session_id"]+"/events",json=payload)
            assert posted.status_code==200,posted.text
            room=posted.json()
        assert room["phase"]=="w-workbook"
        assert room["activity"]["workbook_region"]==REGION and room["activity"]["options"]==[]
        return room
    room=advance();sid=room["session_id"];base="/api/classrooms/"+sid
    page_url=base+"/workbook-page/2"
    assert a.get(page_url).content.startswith(b"\x89PNG")
    assert b.get(page_url).status_code==404
    assert a.post(learner_url+"/classrooms/"+sid+"/resume").json()["activity"]["workbook_region"]==REGION
    a1=a.post(base+"/events",json={"event_id":str(uuid4()),"activity_id":"w-workbook","kind":"workbook_attempt"}).json()
    assert a1["phase"]=="done" and a1["evidence"][-1]["result"]=="workbook_attempted"
    room=advance();base="/api/classrooms/"+room["session_id"]
    file=revision_path(book["sha256"],job["request"]["source"]["reader_owner"])
    file.unlink()
    assert a.get(base+"/workbook-page/2").status_code==409
    lost=a.post(base+"/events",json={"event_id":str(uuid4()),"activity_id":"w-workbook","kind":"workbook_attempt"}).json()
    assert lost["evidence"][-1]["result"]=="workbook_unavailable"
    assert any(e["result"]=="comprehension_correct" for e in lost["evidence"])
    file.write_bytes(scan)
