from io import BytesIO
from uuid import uuid4

from pypdf import PdfWriter
from pypdf.generic import NameObject,DictionaryObject,DecodedStreamObject

from test_main import database
from test_private_reading import private_env,pdf_bytes
from test_family_library import guardian_client
from workbook_candidates import page_candidates
from test_workbook_companion import ROOT
from family import COOKIE,digest
from reader_storage import revision_path
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family


def numbered_workbook():
    writer=PdfWriter()
    font=writer._add_object(DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),NameObject("/BaseFont"):NameObject("/Helvetica")}))
    for lines in [
        ["Unit 1 Our new school","1 Draw a desk.","2 Circle a book.","3.5 Read a number.","19"],
        ["3 Listen and point. Track 1","4 Match the pictures.","5 Read this. 6 Write that.","7 Draw a dog.","7 Draw a dog."],
        [],
        ["8 Unclear heading","The answer is here."],
        ["9 Draw an outside page."],
    ]:
        page=writer.add_blank_page(width=400,height=400)
        page[NameObject("/Resources")]=DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):font})})
        stream=DecodedStreamObject()
        stream.set_data(("BT /F1 14 Tf 20 340 Td 22 TL "+" T* ".join("("+line+") Tj" for line in lines)+" ET").encode())
        page[NameObject("/Contents")]=writer._add_object(stream)
    data=BytesIO();writer.write(data);return data.getvalue()


def paired(a):
    def upload(title,data):
        r=a.post(ROOT+"/library/readers",data={"title":title,"rights":"true"},files={"file":("s.pdf",data,"application/pdf")})
        assert r.status_code==201,r.text
        return r.json()
    pupil=upload("Synthetic pupil",pdf_bytes(["Unit 1 Our new school","The book is on the table."]))
    original=numbered_workbook()
    workbook=upload("Synthetic numbered workbook",original)
    def role(r,isbn,last):
        return {"reader_id":r["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                "first_page":1,"last_page":last,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
    body={"unit_number":1,"unit_title":"Our new school","pupil_book":role(pupil,"9781009810029",2),
          "activity_book":role(workbook,"9781009810081",4)}
    response=a.post(ROOT+"/library/unit-sources",json=body);assert response.status_code==201,response.text
    return response.json(),pupil,workbook,original,body


def test_literal_candidates_with_bounded_uncertainty():
    labels,status=page_candidates("1 Draw a desk.\n2 Listen and point.\n3.5 Read this\n8 Draw a dog.\n8 Draw a dog.")
    assert [a["label"] for a in labels]==["1 Draw a desk.","2 Listen and point."]
    assert [a["audio_may_be_required"] for a in labels]==[False,True]
    assert status=="partial_candidates"
    assert page_candidates("1 Read this. 2 Write that.")[0]==[]
    assert page_candidates("1 "+"Draw "*400)==([],"text_limit")
    assert page_candidates("",reviewed_scan=True)==([],"scan_region_required")
    assert page_candidates("Unit 1 School\n22\nThe book is blue.")==([],"manual_review")


def test_owned_fixed_complete_range_and_ungraded_workbook(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    a,b=guardian_client(database),guardian_client(database)
    pair,pupil,workbook,original,body=paired(a)
    url=ROOT+"/library/unit-sources/"+pair["id"]+"/workbook-candidates"
    params={"manifest_digest":pair["digest"]}
    assert b.get(url,params=params).status_code==404
    assert a.get(url,params={"manifest_digest":"0"*64}).status_code==409
    response=a.get(url,params=params);assert response.status_code==200,response.text
    result=response.json()
    assert result["requires_review"] and result["source_sha256"]==workbook["sha256"]
    assert [p["page"] for p in result["pages"]]==[1,2,3,4]
    assert [p["printed_page"] for p in result["pages"]]==[6,7,8,9]
    assert [(p["status"],[c["label"] for c in p["candidates"]]) for p in result["pages"]]==[
       ("candidates",["1 Draw a desk.","2 Circle a book."]),
       ("partial_candidates",["3 Listen and point. Track 1","4 Match the pictures."]),
       ("scan_unreviewed",[]),("manual_review",[])]
    scan=a.put(ROOT+"/library/readers/"+workbook["id"]+"/scan-text/3",json={"text":"1 Draw a map.","confirm":True})
    assert scan.status_code==200,scan.text
    assert a.get(url,params=params).json()["pages"][2]["status"]=="scan_region_required"
    no_workbook=a.post(ROOT+"/library/unit-sources",json={**body,"activity_book":None}).json()
    assert a.get(ROOT+"/library/unit-sources/"+no_workbook["id"]+"/workbook-candidates",params={"manifest_digest":no_workbook["digest"]}).status_code==422
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    path=revision_path(workbook["sha256"],owner);path.unlink()
    assert a.get(url,params=params).status_code==409
    path.write_bytes(original)
    exercises=[{"page":p["page"],"printed_page":p["printed_page"],"label":c["label"],"hint":"Take your time.",
                "confirm_reviewed":True,**({"audio":{"track_label":"Track 1","media_id":None}} if c["audio_may_be_required"] else {})}
               for p in result["pages"] for c in p["candidates"]]
    brief={"request_id":str(uuid4()),"manifest_id":pair["id"],"objective":"Learn classroom objects.",
           "understanding":{"page":2,"question":"Where is the book?","correct":"On the table","alternate":"Under the chair","evidence":"book is on the table"},
           "workbook_exercises":exercises,"confirm_reviewed":True}
    assert a.post(ROOT+"/paired-reader-authoring-jobs",json={**brief,"workbook_exercises":[{**exercises[0],"confirm_reviewed":False},*exercises[1:]]}).status_code==422
    r=a.post(ROOT+"/paired-reader-authoring-jobs",json=brief);assert r.status_code==202,r.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False);draft=prepare_family(job["request"])
    steps=[s for s in draft["draft"]["workflow"] if s["kind"]=="workbook"]
    assert [s["reader_page"] for s in steps]==[1,1,2,2]
    assert all(s["reader_sha"]==workbook["sha256"] and s["correct_option_id"] is None and s["competency_id"] is None for s in steps)
    queue.succeed(job,draft,[])
    assert a.post(ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve").status_code==200
