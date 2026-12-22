"""Knowledge centre tests against disposable PostgreSQL schema and local E-drive objects."""
import os
from pathlib import Path
from uuid import uuid4

import pytest

from test_main import database, client, HEADERS
import ai_draft
import knowledge_web


BASE="/api/studio/knowledge"


@pytest.fixture
def knowledge(client,monkeypatch,tmp_path):
    root=Path("E:/study-for-baby-knowledge/test-objects")/uuid4().hex if os.name=="nt" else tmp_path
    monkeypatch.setenv("STUDY_KNOWLEDGE_STORAGE",str(root))
    monkeypatch.delenv("STUDY_WEB_SEARCH_URL",raising=False)
    monkeypatch.delenv("STUDY_DRAFT_MODEL_URL",raising=False)
    return client


def test_local_upload_retry_approval(knowledge):
    c=knowledge
    assert c.get(BASE+"/documents").status_code==401
    assert c.get(BASE+"/status",headers=HEADERS).json()["storage_configured"]
    raw=b"Ball is a toy. Show me the ball."
    def upload():
        return c.post(BASE+"/documents",files={"file":("ball.txt",raw,"text/plain")},headers=HEADERS)
    first=upload(); assert first.status_code==202,first.text
    doc=first.json()
    assert upload().json()["id"]==doc["id"]
    docs=c.get(BASE+"/documents",headers=HEADERS).json()["documents"]
    assert len(docs)==1 and docs[0]["status"]=="ready"
    result=c.post(BASE+"/search",json={"query":"ball","mode":"local"},headers=HEADERS).json()
    assert len(result["sources"])==1 and result["sources"][0]["source_type"]=="local"
    source=result["sources"][0]["source_id"]
    proposal={"kind":"word","term":"Football","meaning":"足球","source_ids":[source],"metadata":{}}
    entry=c.post(BASE+"/entries",json=proposal,headers=HEADERS).json()
    assert entry["status"]=="pending"
    edit=c.put(BASE+"/entries/"+entry["id"],json={**proposal,"meaning":"足球运动"},headers=HEADERS)
    assert edit.status_code==200,edit.text
    approved=c.post(BASE+"/entries/"+entry["id"]+"/review",json={"status":"approved"},headers=HEADERS).json()
    assert approved["status"]=="approved"
    assert c.put(BASE+"/entries/"+entry["id"],json=proposal,headers=HEADERS).status_code==409
    assert c.post(BASE+"/documents/"+doc["id"]+"/retry",headers=HEADERS).status_code==202
    later=c.post(BASE+"/search",json={"query":"ball","mode":"local"},headers=HEADERS).json()["sources"]
    assert len(later)==1 and later[0]["source_id"]!=source
    assert any(e["source_ids"]==[source] for e in c.get(BASE+"/entries",headers=HEADERS).json()["entries"])
    assert c.post(BASE+"/search",json={"query":"ball","mode":"web"},headers=HEADERS).status_code==503
    mixed=c.post(BASE+"/search",json={"query":"ball","mode":"mixed"},headers=HEADERS).json()
    assert mixed["warning"] and mixed["sources"]
    assert c.post(BASE+"/documents",files={"file":("bad.exe",raw)},headers=HEADERS).status_code==422


def test_web_and_ai_are_referenced_not_published(knowledge,monkeypatch):
    c=knowledge
    monkeypatch.setattr(knowledge_web,"web_available",lambda:True)
    calls=[]
    def search(query,limit):
        calls.append(query)
        return [{"title":"Synthetic ball source","url":"https://example.org/ball",
                 "text":"A ball is round.","retrieved_at":"2026-12-22T00:00:00Z"}]
    monkeypatch.setattr(knowledge_web,"search_web",search)
    assert c.post(BASE+"/search",json={"query":"ball","mode":"local"},headers=HEADERS).json()["sources"]==[]
    assert not calls
    web=c.post(BASE+"/search",json={"query":"ball","mode":"web"},headers=HEADERS).json()["sources"]
    assert web[0]["url"]=="https://example.org/ball" and calls==["ball"]
    body={"objective":"Make a lesson for a five-year-old on Ball","course_id":"qa-knowledge-ball","mode":"mixed"}
    assert c.post(BASE+"/prepare",json=body,headers=HEADERS).status_code==503
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("https://example.org","fake","fake"))
    def complete(_config,objective,context,target):
        assert target=="ball" and context["sources"] and any(x["term"]=="Ball" for x in context["approved"])
        return {"title":"Ball time","demo":"This is a ball.","picture":"Find the ball.","transfer":"Which is the ball?"}
    monkeypatch.setattr(ai_draft,"_complete",complete)
    monkeypatch.setattr(ai_draft,"plan_search",lambda objective,target,count:target)
    response=c.post(BASE+"/prepare",json=body,headers=HEADERS)
    assert response.status_code==200,response.text
    info=response.json()
    assert info["draft"]["activities"]["picture"]["correct_option_id"]=="ball"
    assert info["sources"][0]["source_type"]=="web" and info["preparation_id"]
    assert not any(x["course_id"]=="qa-knowledge-ball" for x in c.get("/api/courses").json())
    assert c.get("/api/studio/drafts/qa-knowledge-ball",headers=HEADERS).json() is None
