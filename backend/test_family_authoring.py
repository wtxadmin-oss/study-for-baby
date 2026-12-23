from uuid import uuid4

from fastapi.testclient import TestClient

import ai_draft
import knowledge_web
import family_authoring
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from main import create_app
from test_family_library import guardian_client
from test_main import HEADERS,database


def test_private_course_source_snapshot_and_classroom(database,monkeypatch):
    monkeypatch.setattr(knowledge_web,"web_available",lambda:False)
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("fixture","fixture","fixture"))
    monkeypatch.setattr(family_authoring,"request_family_plan",lambda *_:family_authoring.FamilyPlan(
        title="Books and pictures",stages=["demo","picture","transfer"]))
    a=guardian_client(database)
    b=guardian_client(database)
    public=TestClient(create_app(database))
    root="/api/family"
    discovery=a.post(root+"/library/discover",json={"query":"Power Up original Level 1"}).json()
    book=a.post(root+"/library/textbooks",json={"receipt":discovery["candidates"][0]["receipt"]}).json()
    assert [g["id"] for g in book["unit_objectives"][0]["goals"]]==["book","pencil"]
    assert [g["id"] for g in book["unit_objectives"][1]["goals"]]==["ball","car"]
    body={"request_id":str(uuid4()),"book_id":book["id"],"target":"book","topic_index":0}
    path=root+"/authoring-jobs"
    assert b.post(path,json=body).status_code==404
    assert a.post(path,json={**body,"target":"ball"}).status_code==422
    request=a.post(path,json=body)
    assert request.status_code==202,request.text
    assert a.post(path,json=body).json()==request.json()
    job_id=body["request_id"]
    job_path=path+"/"+job_id
    assert b.get(job_path).status_code==404
    assert a.get("/api/studio/knowledge/authoring-jobs/"+job_id,headers=HEADERS).status_code==404
    assert a.post(job_path+"/approve").status_code==404
    queue=AuthoringQueue(database)
    job=queue.claim()
    queue.succeed(job,prepare_family(job["request"]),[])
    result=a.get(job_path).json()["result"]
    assert result["source"]["source_url"]==book["source_url"]
    assert result["draft"]["workflow"][1]["competency_id"]=="48ce3822-2790-4bf8-8612-0ca113540014"
    assert b.post(job_path+"/approve").status_code==404
    approved=a.post(job_path+"/approve")
    assert approved.status_code==200,approved.text
    assert a.post(job_path+"/approve").json()==approved.json()
    course=approved.json()["course_id"]
    assert course in {r["course_id"] for r in a.get(root+"/courses").json()}
    assert course not in {r["course_id"] for r in b.get(root+"/courses").json()}
    assert course not in {r["course_id"] for r in public.get("/api/courses").json()}
    assert public.post("/api/classrooms",json={"course_id":course}).status_code==422
    learner=a.post(root+"/learners",json={"label":"Test child","consent":True}).json()["id"]
    other=b.post(root+"/learners",json={"label":"Other child","consent":True}).json()["id"]
    assert b.post(root+"/learners/"+other+"/classrooms",json={"course_id":course}).status_code==404
    started=a.post(root+"/learners/"+learner+"/classrooms",json={"course_id":course})
    assert started.status_code==201,started.text
    room=started.json()
    url="/api/classrooms/"+room["session_id"]
    for kind,choice in [("continue",None),("picture","target"),("picture","target")]:
        payload={"event_id":str(uuid4()),"activity_id":room["phase"],"step_id":"S04","kind":kind}
        if choice:
            payload["choice"]=choice
        answer=a.post(url+"/events",json=payload)
        assert answer.status_code==200,answer.text
        room=answer.json()
    assert room["phase"]=="done"
    assert b.get(url).status_code==404
    restarted=TestClient(create_app(database))
    restarted.cookies.update(a.cookies)
    assert restarted.get(url).json()["phase"]=="done"
    progress=restarted.get(root+"/learners/"+learner+"/progress").json()
    assert progress["competencies"][0]["correct"]==2
    assert len(progress["reviews"])==2
    assert all(row["course_id"]!=course for row in a.get("/api/studio/analytics",headers=HEADERS).json()["trend"])
    assert a.delete(root+"/library/textbooks/"+book["id"]).status_code==200
    assert restarted.get(job_path).json()["result"]["source"]["source_url"]==book["source_url"]
    assert b.post(root+"/learners/"+other+"/classrooms/"+room["session_id"]+"/resume").status_code==404
    assert restarted.get(root+"/learners/"+learner+"/classrooms").json()["rooms"][0]["phase"]=="done"
    assert restarted.post(root+"/learners/"+learner+"/classrooms/"+room["session_id"]+"/resume").status_code==200


def test_narration_requires_final_event():
    import base64
    import json
    import pytest
    from family_narration import decode_stream
    audio=b"ID3"+b"a"*200
    event=json.dumps({"event":"audio","audio":base64.b64encode(audio).decode()}).encode()
    with pytest.raises(ValueError):
        decode_stream(event)
    assert decode_stream(event+b'\n{"event":"final","is_final":true}')==audio


def test_verified_unit_template_without_model(database,monkeypatch):
    monkeypatch.setattr(knowledge_web,"web_available",lambda:False)
    monkeypatch.setattr(ai_draft,"_configuration",lambda:None)
    a=guardian_client(database)
    root="/api/family"
    search=a.post(root+"/library/discover",json={"query":"Power Up original Level 1"}).json()
    book=a.post(root+"/library/textbooks",json={"receipt":search["candidates"][0]["receipt"]}).json()
    row={"request_id":str(uuid4()),"book_id":book["id"],"topic_index":1,"target":"ball"}
    path=root+"/authoring-jobs"
    assert a.post(path,json=row).status_code==503
    assert a.post(path,json={**row,"mode":"template","target":"book"}).status_code==422
    assert a.post(path,json={**row,"mode":"template"}).status_code==202
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    assert job["request"]["mode"]=="template"
    result=prepare_family(job["request"])
    assert result["mode"]=="template" and result["target"]=="ball"
    assert result["draft"]["workflow"][1]["competency_id"]=="48ce3822-2790-4bf8-8612-0ca113540011"
    queue.succeed(job,result,[])
    assert a.post(path+"/"+row["request_id"]+"/approve").status_code==200


def test_token_plan_is_explicit_local_only(monkeypatch):
    monkeypatch.setenv("STUDY_DRAFT_MODEL_KEY","sk-sp-fixture")
    monkeypatch.setenv("STUDY_DRAFT_MODEL_ID","qwen3.7-plus")
    monkeypatch.setenv("STUDY_DRAFT_MODEL_URL","https://token-plan.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions")
    monkeypatch.delenv("STUDY_LOCAL_TOKEN_PLAN_PROTOTYPE",raising=False)
    monkeypatch.delenv("STUDY_PILOT_MODE",raising=False)
    assert not ai_draft.available()
    monkeypatch.setenv("STUDY_LOCAL_TOKEN_PLAN_PROTOTYPE","1")
    assert ai_draft.available()
    monkeypatch.setenv("STUDY_PILOT_MODE","1")
    assert not ai_draft.available()
    monkeypatch.delenv("STUDY_PILOT_MODE")
    monkeypatch.setenv("STUDY_DRAFT_MODEL_URL","https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions")
    assert not ai_draft.available()


def test_private_media_reference_never_sent_to_model(database,monkeypatch):
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("fixture","fixture","fixture"))
    a=guardian_client(database)
    b=guardian_client(database)
    from family import COOKIE,digest
    with database.transaction() as db:
        fid=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
        mid=uuid4()
        db.execute("INSERT INTO family_media(id,family_id,name,mime,size) VALUES (%s,%s,%s,'video/mp4',10)",
                   (mid,fid,"private-fixture.mp4"))
    body={"request_id":str(uuid4()),"media_id":str(mid),"target":"book"}
    route="/api/family/authoring-jobs"
    assert b.post(route,json=body).status_code==404
    assert a.post(route,json=body).status_code==202
    queue=AuthoringQueue(database)
    job=queue.claim()
    def plan(_target,source):
        assert source["title"]=="Guardian-provided resource"
        assert "private-fixture" not in str(source)
        return family_authoring.FamilyPlan(title="Book",stages=["demo","picture","transfer"])
    monkeypatch.setattr(family_authoring,"request_family_plan",plan)
    result=prepare_family(job["request"])
    assert result["source"]["media_id"]==str(mid)
    queue.succeed(job,result,[])
    assert a.post(route+"/"+body["request_id"]+"/approve").status_code==200


def test_qwen_search_uses_metadata_and_publisher_allowlist(monkeypatch):
    import json
    monkeypatch.setenv("STUDY_QWEN_SEARCH_KEY","fixture")
    def request(url,accepts,headers,*,body,timeout):
        payload=json.loads(body)
        assert payload["parameters"]["search_options"]["assigned_site_list"][0]=="cambridge.org"
        return json.dumps({"output":{"search_info":{"search_results":[
            {"title":"Power Up Level 1","url":"https://www.cambridge.org/official"},
            {"title":"Power Up Level 1","url":"https://pirate.example/"},
        ]}}}).encode(),"application/json","utf-8"
    monkeypatch.setattr(knowledge_web,"_request",request)
    rows=knowledge_web.search_web("Cambridge Power Up")
    assert [r["url"] for r in rows]==["https://www.cambridge.org/official"]
