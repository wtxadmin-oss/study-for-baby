import io,os
from pathlib import Path
from uuid import uuid4
from PIL import Image
from fastapi.testclient import TestClient
from main import create_app
from test_main import database,HEADERS
import ai_draft
import lesson_authoring


def test_custom_approved_topic_via_real_database(database,monkeypatch,tmp_path):
    root=Path("E:/study-for-baby-knowledge/topic-test")/uuid4().hex if os.name=="nt" else tmp_path
    monkeypatch.setenv("STUDY_MATERIAL_STORAGE",str(root))
    c=TestClient(create_app(database))
    entry=c.post("/api/studio/knowledge/entries",headers=HEADERS,json={"kind":"word","term":"Fire Engine","meaning":"A vehicle","metadata":{},"source_ids":[]}).json()
    assert c.post("/api/studio/knowledge/entries/"+entry["id"]+"/review",headers=HEADERS,json={"status":"approved"}).status_code==200
    assets=[]
    for color in ("red","blue","green","yellow"):
        img=io.BytesIO();Image.new("RGB",(12,12),color).save(img,format="PNG")
        a=c.post("/api/studio/materials",headers=HEADERS,files={"file":(color+".png",img.getvalue(),"image/png")}).json()
        assert c.post("/api/studio/materials/"+a["id"]+"/review",headers=HEADERS,json={"status":"approved"}).status_code==200
        assets.append(a["id"])
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("https://example.org","synthetic","synthetic"))
    def fixture(config,payload):
        assert payload["target"]=="fire engine"
        return {"title":"Fire Engine Test","steps":[{"kind":k,"prompt":"Find the fire engine.","seconds":60,
            "feedback":"Try another.","asset_ids":payload["assets"][k],"knowledge_ids":[entry["id"]]}
            for k in ("demo","picture","transfer")],"review_suggestions":["Try tomorrow."]}
    monkeypatch.setattr(lesson_authoring,"request_plan",fixture)
    topic={"word_id":entry["id"],"target_image":assets[0],"foil_image":assets[1],
           "transfer_target":assets[2],"transfer_foil":assets[3]}
    body={"objective":"Teach the fire engine","mode":"local","course_id":"qa-fire-engine",
          "lesson":{"age":5,"level":"starter","duration":3,"goals":["Recognise fire engine"],"interactions":["picture"],"topic":topic}}
    r=c.post("/api/studio/knowledge/prepare",headers=HEADERS,json=body)
    assert r.status_code==200,r.text
    data=r.json()
    assert data["draft"]["workflow"][1]["correct_option_id"]=="target"
    assert next(o["asset_id"] for o in data["draft"]["workflow"][1]["options"] if o["id"]=="target")==assets[0]
    assert not any(x["course_id"]=="qa-fire-engine" for x in c.get("/api/courses").json())
    body["lesson"]["topic"]["foil_image"]=assets[0]
    assert c.post("/api/studio/knowledge/prepare",headers=HEADERS,json=body).status_code==422
