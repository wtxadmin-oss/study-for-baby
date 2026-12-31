"""Actual native and raster PDF facts, scope, review and pinned original classroom."""
from io import BytesIO
from uuid import uuid4

from pypdf import PdfWriter

from test_main import database
from test_private_reading import private_env,pdf_bytes
from test_family_library import guardian_client
from test_workbook_candidates import workbook_pdf
from test_reader_ocr import scan_pdf_bytes
from reading_candidates import page_candidates,collect_candidates
from reader_storage import inspect_pdf,revision_path
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from family import COOKIE,digest
import private_reading

ROOT="/api/family"


def pupil_fact_pdf():
    writer=PdfWriter()
    writer.append(BytesIO(workbook_pdf([
      ["Unit 1 Our new school","The door is blue."],
      ["The book is on the table."],
    ])))
    writer.append(BytesIO(scan_pdf_bytes(["The cup is under the chair."])))
    writer.append(BytesIO(workbook_pdf([
      ["The ball is red. The ball is green."],
      ["The pencil is yellow."],
    ])))
    out=BytesIO();writer.write(out);return out.getvalue()


def make_pair(a):
    def upload(title,data):
        r=a.post(ROOT+"/library/readers",data={"title":title,"rights":"true"},files={"file":("synthetic.pdf",data,"application/pdf")})
        assert r.status_code==201,r.text
        return r.json()
    original=pupil_fact_pdf()
    pupil=upload("Synthetic pupil facts",original)
    workbook=upload("Synthetic workbook",pdf_bytes(["Unit 1 Our new school","1 Draw a desk."]))
    def role(reader,isbn,last):
        return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                "first_page":1,"last_page":last,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
    body={"unit_number":1,"unit_title":"Our new school","pupil_book":role(pupil,"9781009810029",4),
          "activity_book":role(workbook,"9781009810081",2)}
    result=a.post(ROOT+"/library/unit-sources",json=body);assert result.status_code==201,result.text
    return result.json(),pupil,workbook,original,body


def test_literal_supplemental_color_and_location_candidates():
    result,status=page_candidates("Unit 1 School\nThe door is blue. The book is on the table.",7)
    assert status=="candidates"
    assert result==[
      {"page":7,"question":"What color is the door?","correct":"Blue","alternate":"Red","evidence":"The door is blue."},
      {"page":7,"question":"Where is the book?","correct":"On the table","alternate":"Under the table","evidence":"The book is on the table."}]
    assert page_candidates("The cup is in the bag.",2)[0][0]["alternate"]=="On the bag"
    assert page_candidates("The door is blue. The walls are red.",1)[0][0]["alternate"]=="Green"
    for text in [
        "The door is blue. The door is red.", "The door is blue. My door is red.", "The door is blue. It looks red.",
        "The ball is not green.", "If we paint the door, the door is blue.", "The book is on the table. Maybe we can move it.",
        "The door is blue. The door is blue.", "'The book is on the table.'", '"She says. The door is blue. Come here."',
        "The book is on the\n table.", "The book is on the book.", "The door is blue", "This is a book.",
        "The door is red. The cup is yellow. The cup is blue. The door is green.",
    ]:
        assert page_candidates(text,1)==([],"manual_review"),text
    assert page_candidates("The door is blue. "+"x"*1800,1)==([],"text_limit")
    subset=collect_candidates(inspect_pdf(pdf_bytes(["The door is blue.","The door is red.","The book is in the box."])),1,3,10,{})
    assert [p["status"] for p in subset]==["candidates","manual_review","candidates"]
    assert [p["printed_page"] for p in subset]==[10,11,12]


def test_owned_fixed_pupil_candidates_scan_and_reviewed_course(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    def no_model(*args,**kwargs):raise AssertionError("Local candidate route must never send materials to a model.")
    monkeypatch.setattr(private_reading,"suggest_unit",no_model)
    a,b=guardian_client(database),guardian_client(database)
    pair,pupil,workbook,original,body=make_pair(a)
    base=ROOT+"/library/unit-sources/"+pair["id"]
    url=base+"/understanding-candidates"
    params={"manifest_digest":pair["digest"]}
    assert b.get(url,params=params).status_code==404
    assert a.get(url,params={"manifest_digest":"0"*64}).status_code==409
    result=a.get(url,params=params);assert result.status_code==200,result.text
    first=result.json()
    assert first["requires_review"] and first["source_sha256"]==pupil["sha256"]
    assert [p["page"] for p in first["pages"]]==[1,2,3,4]
    assert [p["status"] for p in first["pages"]]==["candidates","candidates","scan_unreviewed","manual_review"]
    assert [p["printed_page"] for p in first["pages"]]==[6,7,8,9]
    assert first["pages"][0]["origin"]=="pdf_text"
    assert a.get(base+"/draft").json()["revision"]==0
    scan=ROOT+"/library/readers/"+pupil["id"]+"/scan-text/3"
    assert a.put(scan,json={"text":"The cup is under the chair.","confirm":True}).status_code==200
    reviewed=a.get(url,params=params).json()
    assert reviewed["pages"][2]["origin"]=="guardian_reviewed_scan"
    assert reviewed["pages"][2]["candidates"][0]["evidence"]=="The cup is under the chair."
    assert not reviewed["pages"][3]["candidates"]
    unpaired=a.post(ROOT+"/library/unit-sources",json={**body,"activity_book":None}).json()
    assert a.get(ROOT+"/library/unit-sources/"+unpaired["id"]+"/understanding-candidates",params={"manifest_digest":unpaired["digest"]}).status_code==422
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    path=revision_path(pupil["sha256"],owner);path.unlink()
    assert a.get(url,params=params).status_code==409
    path.write_bytes(original)
    checks=[c for p in reviewed["pages"] for c in p["candidates"]]
    brief={"request_id":str(uuid4()),"manifest_id":pair["id"],"objective":"Read the unit and answer supported checks.",
           "understanding_checks":checks,"workbook":{"page":2,"printed_page":7,"label":"1 Draw a desk.","hint":"Take your time.","confirm_reviewed":True},
           "confirm_reviewed":True}
    start=ROOT+"/paired-reader-authoring-jobs"
    assert a.post(start,json={**brief,"confirm_reviewed":False}).status_code==422
    assert a.post(start,json={**brief,"understanding_checks":[{**checks[0],"evidence":"The door is red."},*checks[1:]]}).status_code==422
    assert a.put(scan,json={"text":"The cup is on the chair.","confirm":True}).status_code==200
    assert a.post(start,json=brief).status_code==422
    assert a.put(scan,json={"text":"The cup is under the chair.","confirm":True}).status_code==200
    request=a.post(start,json=brief);assert request.status_code==202,request.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False);draft=prepare_family(job["request"])
    steps=draft["draft"]["workflow"]
    assert [s["kind"] for s in steps]==["reading","comprehension","reading","comprehension","reading","comprehension","reading","workbook"]
    assert [s["reader_page"] for s in steps if s["kind"]=="reading"]==[1,2,3,4]
    assert steps[-1]["reader_sha"]==workbook["sha256"] and steps[-1]["correct_option_id"] is None
    queue.succeed(job,draft,[])
    assert a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve").status_code==200
