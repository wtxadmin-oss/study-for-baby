"""Unified read-only preview uses exact family-owned pupil and workbook sources."""
from test_main import database
from test_private_reading import private_env
from test_family_library import guardian_client
from test_reading_candidates import pupil_fact_pdf
from test_workbook_candidates import marked_workbook
from reader_storage import revision_path
from family import COOKIE,digest
import private_reading

ROOT="/api/family"


def test_combined_preview_same_individual_candidates_no_write(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    def no_model(*args,**kwargs):raise AssertionError("The local preview must not call a model.")
    monkeypatch.setattr(private_reading,"suggest_unit",no_model)
    a,b=guardian_client(database),guardian_client(database)
    def upload(title,data):
        r=a.post(ROOT+"/library/readers",data={"title":title,"rights":"true"},files={"file":("synthetic.pdf",data,"application/pdf")})
        assert r.status_code==201,r.text
        return r.json()
    pupil=upload("Synthetic pupil",pupil_fact_pdf())
    workbook_bytes=marked_workbook();workbook=upload("Synthetic workbook",workbook_bytes)
    def role(reader,isbn,last):
        return {"reader_id":reader["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                "first_page":1,"last_page":last,"printed_first_page":6,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
    body={"unit_number":1,"unit_title":"Our new school","pupil_book":role(pupil,"9781009810029",4),
          "activity_book":role(workbook,"9781009810081",4)}
    result=a.post(ROOT+"/library/unit-sources",json=body);assert result.status_code==201,result.text
    pair=result.json();base=ROOT+"/library/unit-sources/"+pair["id"]
    url=base+"/local-prep-preview";params={"manifest_digest":pair["digest"]}
    assert a.put(ROOT+"/library/readers/"+pupil["id"]+"/scan-text/3",json={"text":"The cup is under the chair.","confirm":True}).status_code==200
    assert b.get(url,params=params).status_code==404
    assert a.get(url,params={"manifest_digest":"0"*64}).status_code==409
    original_read=private_reading.read_revision
    verified=[]
    def counted(source_sha,owner):
        result=original_read(source_sha,owner)
        verified.append(source_sha)
        return result
    with monkeypatch.context() as trace:
        trace.setattr(private_reading,"read_revision",counted)
        response=a.get(url,params=params);assert response.status_code==200,response.text
    # One checked read per immutable source, not four reads from two GETs.
    assert verified==[pupil["sha256"],workbook["sha256"]]
    preview=response.json()
    assert preview["manifest_id"]==pair["id"] and preview["manifest_digest"]==pair["digest"] and preview["requires_review"]
    assert preview["reading"]==a.get(base+"/understanding-candidates",params=params).json()
    assert preview["workbook"]==a.get(base+"/workbook-candidates",params=params).json()
    assert preview["reading"]["source_sha256"]==pupil["sha256"]
    assert preview["workbook"]["source_sha256"]==workbook["sha256"]
    assert sum(len(p["candidates"]) for p in preview["reading"]["pages"])==3
    assert sum(len(p["candidates"]) for p in preview["workbook"]["pages"])==5
    assert [p["status"] for p in preview["reading"]["pages"]]==["candidates","candidates","candidates","manual_review"]
    assert [p["status"] for p in preview["workbook"]["pages"]]==["candidates","partial_candidates","scan_unreviewed","manual_review"]
    assert a.get(base+"/draft").json()["revision"]==0
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
        assert db.execute("SELECT count(*) AS n FROM authoring_jobs WHERE family_id=%s",(owner,)).fetchone()["n"]==0
    unpaired=a.post(ROOT+"/library/unit-sources",json={**body,"activity_book":None}).json()
    assert a.get(ROOT+"/library/unit-sources/"+unpaired["id"]+"/local-prep-preview",params={"manifest_digest":unpaired["digest"]}).status_code==422
    path=revision_path(workbook["sha256"],owner);path.unlink()
    assert a.get(url,params=params).status_code==409
    path.write_bytes(workbook_bytes)
    assert a.get(url,params=params).json()==preview
    # A fresh request must see current guardian-reviewed scan text even when
    # the PDF digest is unchanged. Only a later reviewed course pins evidence.
    scan=ROOT+"/library/readers/"+pupil["id"]+"/scan-text/3"
    assert a.put(scan,json={"text":"The cup is on the chair.","confirm":True}).status_code==200
    updated=a.get(url,params=params).json()
    assert updated["reading"]["source_sha256"]==pupil["sha256"]
    assert updated["reading"]["pages"][2]["candidates"][0]["evidence"]=="The cup is on the chair."
    assert updated["workbook"]==preview["workbook"]
    assert a.get(base+"/draft").json()["revision"]==0
    assert a.put(scan,json={"text":"The cup is under the chair.","confirm":True}).status_code==200
    assert a.get(url,params=params).json()==preview
