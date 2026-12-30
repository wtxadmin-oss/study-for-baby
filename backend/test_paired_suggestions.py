"""Paired student book model suggestions keep the registered workbook private."""
from copy import deepcopy
import json
from uuid import UUID

import pytest
from fastapi import HTTPException
from psycopg.types.json import Jsonb

import ai_draft
import knowledge_web
from family import COOKIE,digest
from reader_storage import revision_path
from private_reading import suggest_unit
from test_private_reading import ROOT,database,guardian_client,pdf_bytes,private_env

PAGES={2:"Unit 1 Our new school",3:"A green chair."}
Q1={"page":2,"question":"What place is this?","correct":"School","alternate":"Garden","evidence":"Our new school"}
Q2={"page":3,"question":"What color is the chair?","correct":"Green","alternate":"Yellow","evidence":"green chair"}
SUG={"objective":"Learn about the school.","understanding_checks":[Q1,Q2]}
CONFIG=("https://example.invalid/v1","fixture","fixture-key")

def response(value):
    return json.dumps({"choices":[{"message":{"content":json.dumps(value)}}]}).encode(),"application/json","UTF-8"

@pytest.mark.parametrize("defect",["homework","workbook","reversed","wrong_quote","duplicate","count"])
def test_paired_suggestion_invalid_results(monkeypatch,defect):
    value=deepcopy(SUG)
    if defect=="homework": value["homework"]=Q1
    elif defect=="workbook": value["workbook"]={"answer":"Invented"}
    elif defect=="reversed": value["understanding_checks"].reverse()
    elif defect=="wrong_quote": value["understanding_checks"][1]["evidence"]="not in source"
    elif defect=="duplicate": value["understanding_checks"][1]["question"]=Q1["question"]
    elif defect=="count": value["understanding_checks"].pop()
    monkeypatch.setattr(knowledge_web,"_request",lambda *a,**kw:response(value))
    with pytest.raises(HTTPException,match="502"):
        suggest_unit(PAGES,CONFIG,2,paired=True)

def test_paired_suggestion_manifest_scope_consent_and_shared_budget(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    monkeypatch.delenv("STUDY_PILOT_MODE",raising=False)
    monkeypatch.delenv("STUDY_PUBLIC_ORIGIN",raising=False)
    monkeypatch.setattr(ai_draft,"_configuration",lambda:CONFIG)
    a,b=guardian_client(database),guardian_client(database)
    def upload(title,lines):
        data=pdf_bytes(lines)
        result=a.post(ROOT+"/library/readers",data={"title":title,"rights":"true"},files={"file":("unit.pdf",data,"application/pdf")})
        assert result.status_code==201,result.text
        return result.json(),data
    pupil,_=upload("Private pupil title",["OUTSIDE PUPIL RANGE",*PAGES.values(),"OTHER UNIT"])
    book,book_data=upload("Private workbook title",["Unit 1 Our new school","SECRET WORKBOOK TEXT"])
    def role(row,isbn,first,last):
        return {"reader_id":row["id"],"series":"Power Up","edition":"second","level":"1","isbn":isbn,
                "first_page":first,"last_page":last,"coverage":"guardian_reviewed_full","confirm_reviewed":True}
    body={"unit_number":1,"unit_title":"Our new school","pupil_book":role(pupil,"9781009810029",2,3),
          "activity_book":role(book,"9781009810081",1,2)}
    url=ROOT+"/library/unit-sources"
    missing=a.post(url,json={**body,"activity_book":None}).json()
    pair=a.post(url,json=body).json()
    route=url+"/"+pair["id"]+"/suggestions"
    payload={"manifest_digest":pair["digest"],"scope":"local","consent":True,"check_count":2}
    calls=[]
    def request(url,accept,headers,*,body,timeout):
        data=json.loads(body); calls.append(data["max_tokens"])
        assert json.loads(data["messages"][-1]["content"])=={"pages":[{"page":n,"text":t} for n,t in PAGES.items()]}
        assert all(x not in body.decode() for x in ["SECRET WORKBOOK TEXT","OUTSIDE PUPIL RANGE","OTHER UNIT",
                  "Private pupil title","Private workbook title",pair["id"],pupil["id"],book["id"]])
        assert timeout==35
        if data["max_tokens"]==950:
            assert "Do not generate any workbook tasks" in data["messages"][0]["content"]
            return response(SUG if len(calls)>1 else {**SUG,"homework":Q2})
        if data["max_tokens"]==550:
            return response({"objective":SUG["objective"],"understanding":Q1})
        assert data["max_tokens"]==900
        return response({"objective":SUG["objective"],"understanding":Q1,"homework":Q2})
    monkeypatch.setattr(knowledge_web,"_request",request)
    assert b.post(route,json=payload).status_code==404
    assert a.post(route,json={**payload,"consent":False}).status_code==403
    assert a.post(route,json={**payload,"scope":"hosted"}).status_code==403
    for changes in ({"first_page":1},{"workbook_text":"not allowed"},{"check_count":True},{"manifest_digest":"x"}):
        assert a.post(route,json={**payload,**changes}).status_code==422
    assert a.post(route,json={**payload,"manifest_digest":"a"*64}).status_code==409
    assert a.post(url+"/"+missing["id"]+"/suggestions",json={**payload,"manifest_digest":missing["digest"]}).status_code==422
    with database.transaction() as db:
        fid=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
        changed=deepcopy(pair["manifest"]); changed["pupil_book"]["first_page"]=1
        db.execute("UPDATE family_unit_sources SET manifest=%s WHERE id=%s",(Jsonb(changed),pair["id"]))
    assert a.post(route,json=payload).status_code==409
    with database.transaction() as db:
        db.execute("UPDATE family_unit_sources SET manifest=%s WHERE id=%s",(Jsonb(pair["manifest"]),pair["id"]))
    path=revision_path(book["sha256"],UUID(str(fid)))
    path.unlink()
    assert a.post(route,json=payload).status_code==409
    path.write_bytes(book_data)
    assert not calls
    assert a.post(route,json=payload).status_code==502
    res=a.post(route,json=payload)
    assert res.status_code==200,res.text
    assert res.json()=={"suggestion":SUG,"manifest_id":pair["id"],"manifest_digest":pair["digest"],"source_sha256":pupil["sha256"],
                        "first_page":2,"last_page":3,"requires_review":True}
    single=a.post(route,json={**payload,"check_count":1})
    assert single.status_code==200,single.text
    assert single.json()["suggestion"]=={"objective":SUG["objective"],"understanding":Q1}
    plain=ROOT+"/library/readers/"+pupil["id"]+"/suggestions"
    assert a.post(plain,json={"first_page":2,"last_page":3,"consent":True}).status_code==429
    assert calls==[950,950,550]
    assert a.get(ROOT+"/authoring-jobs").json()["jobs"]==[]
    assert not any(c.get("private") for c in a.get(ROOT+"/courses").json())
    with database.transaction() as db:
        rows=db.execute("SELECT * FROM family_reader_suggestion_requests").fetchall()
        assert len(rows)==3 and all(row["finished_at"] for row in rows)
