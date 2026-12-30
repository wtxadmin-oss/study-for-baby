"""Bounded, explicitly authorized multi-check suggestions with no real provider calls."""
from copy import deepcopy
import json

import pytest
from fastapi import HTTPException

import ai_draft
import knowledge_web
from private_reading import suggest_unit
from test_private_reading import ROOT, database, guardian_client, pdf_bytes, private_env

PAGES={1:"The school has a blue door.",2:"The classroom has a green chair."}
Q1={"page":1,"question":"What color is the door?","correct":"Blue","alternate":"Red","evidence":"blue door"}
Q2={"page":2,"question":"What color is the chair?","correct":"Green","alternate":"Yellow","evidence":"green chair"}
HW={"page":2,"question":"What is in the classroom?","correct":"A chair","alternate":"A bed","evidence":"classroom has a green chair"}
SUGGESTION={"objective":"Learn about the school.","understanding_checks":[Q1,Q2],"homework":HW}
CONFIG=("https://example.invalid/v1","fixture-model","fixture-key")

def response(result):
    return json.dumps({"choices":[{"message":{"content":json.dumps(result)}}]}).encode(),"application/json","UTF-8"

@pytest.mark.parametrize("defect",["too_few","too_many","reversed","duplicate","homework_duplicate","wrong_evidence","outside","both","bad_text","oversize","legacy"])
def test_invalid_multi_suggestion_rejected(monkeypatch,defect):
    result=deepcopy(SUGGESTION)
    checks=result["understanding_checks"]
    if defect=="too_few": checks.pop()
    elif defect=="too_many": checks.append({**Q2,"question":"Is the chair green?"})
    elif defect=="reversed": checks.reverse()
    elif defect=="duplicate": checks[1]["question"]="  WHAT  COLOR is the door? "
    elif defect=="homework_duplicate": result["homework"]["question"]="What  color is the chair?"
    elif defect=="wrong_evidence": checks[1]["evidence"]="blue door"
    elif defect=="outside": checks[1]["page"]=3
    elif defect=="both": result["understanding"]=Q1
    elif defect=="bad_text": checks[1]["correct"]="https://example.invalid"
    elif defect=="legacy": result["understanding"]=checks[0]; del result["understanding_checks"]
    monkeypatch.setattr(knowledge_web,"_request",lambda *a,**k:((b"x"*32769,"application/json","UTF-8") if defect=="oversize" else response(result)))
    with pytest.raises(HTTPException,match="502"):
        suggest_unit(PAGES,CONFIG,2)

def test_multi_suggestions_route_consent_limits_and_review(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    monkeypatch.delenv("STUDY_PILOT_MODE",raising=False)
    monkeypatch.delenv("STUDY_PUBLIC_ORIGIN",raising=False)
    monkeypatch.setattr(ai_draft,"_configuration",lambda:CONFIG)
    a=guardian_client(database); b=guardian_client(database)
    r=a.post(ROOT+"/library/readers",data={"title":"Private fixture title","rights":"true"},
             files={"file":("private-fixture.pdf",pdf_bytes(list(PAGES.values())),"application/pdf")})
    assert r.status_code==201,r.text
    row=r.json(); route=ROOT+"/library/readers/"+row["id"]+"/suggestions"
    body={"first_page":1,"last_page":2,"consent":True,"check_count":2}
    calls=[]
    def request(url,accept,headers,*,body,timeout):
        payload=json.loads(body)
        assert json.loads(payload["messages"][-1]["content"])=={"pages":[{"page":n,"text":t} for n,t in PAGES.items()]}
        assert "Private fixture title" not in body.decode() and row["id"] not in body.decode()
        assert payload["max_tokens"]==1300 and timeout==35
        assert "exactly 2 distinct understanding checks" in payload["messages"][0]["content"]
        calls.append(1)
        return response(SUGGESTION if len(calls)!=1 else {**SUGGESTION,"understanding_checks":[Q2,Q1]})
    monkeypatch.setattr(knowledge_web,"_request",request)
    for bad in [0,9,True,"2",2.5,None]:
        assert a.post(route,json={**body,"check_count":bad}).status_code==422
    assert b.post(route,json=body).status_code==404
    assert a.post(route,json={**body,"consent":False}).status_code==403
    assert a.post(route,json={**body,"scope":"hosted"}).status_code==403
    assert not calls
    assert a.post(route,json=body).status_code==502
    result=a.post(route,json=body)
    assert result.status_code==200,result.text
    assert result.json()=={"suggestion":SUGGESTION,"source_sha256":row["sha256"],"first_page":1,"last_page":2,"requires_review":True}
    assert a.post(route,json=body).status_code==200
    assert a.post(route,json=body).status_code==429
    assert len(calls)==3
    assert a.get(ROOT+"/authoring-jobs").json()["jobs"]==[]
    assert not any(c.get("private") for c in a.get(ROOT+"/courses").json())
    with database.transaction() as db:
        rows=db.execute("SELECT * FROM family_reader_suggestion_requests").fetchall()
        assert len(rows)==3 and all(r["finished_at"] is not None for r in rows)

def test_eight_questions_bounded_request(monkeypatch):
    proposed={**SUGGESTION,"understanding_checks":[{**Q1,"question":f"Check {i}?"} for i in range(8)]}
    def request(url,accept,headers,*,body,timeout):
        payload=json.loads(body)
        assert payload["max_tokens"]==3700
        expected=json.loads(payload["messages"][0]["content"].split("Return only this JSON shape; each text field is at most 160 characters: ")[1])
        assert [q["page"] for q in expected["understanding_checks"]]==[1,1,1,1,1,1,1,2]
        assert expected["homework"]["page"]==2
        return response(proposed)
    monkeypatch.setattr(knowledge_web,"_request",request)
    result=suggest_unit(PAGES,CONFIG,8)
    assert len(result.selected_checks())==8
