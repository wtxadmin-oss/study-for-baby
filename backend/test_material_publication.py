import io,os
from pathlib import Path
from uuid import uuid4

from PIL import Image
from fastapi.testclient import TestClient
from main import create_app
from test_main import database,HEADERS


def test_uploaded_material_is_only_readable_by_pinned_published_classroom(database,monkeypatch,tmp_path):
    root=Path("E:/study-for-baby-knowledge/material-test")/uuid4().hex if os.name=="nt" else tmp_path
    monkeypatch.setenv("STUDY_MATERIAL_STORAGE",str(root))
    c=TestClient(create_app(database))
    b=io.BytesIO();Image.new("RGB",(10,10),"red").save(b,format="PNG")
    raw=b.getvalue()
    uploaded=c.post("/api/studio/materials",files={"file":("qa-red.png",raw,"image/png")},headers=HEADERS)
    assert uploaded.status_code in (200,201),uploaded.text
    asset=uploaded.json()["id"]
    source=next(x for x in c.get("/api/studio/templates",headers=HEADERS).json() if x["course_id"]=="my-colors")
    draft=source["draft"]
    draft["activities"]["demo"]["asset_id"]=asset
    draft["workflow"]=[{**draft["activities"]["demo"],"id":"w-demo","kind":"demo"},
                       {**draft["activities"]["picture"],"id":"w-pick","kind":"picture"}]
    def preview(slug):
        return c.post("/api/studio/preview",headers=HEADERS,json={"course_id":slug,"expected_version":0,"draft":draft}).json()["preview_token"]
    slug="qa-material"
    token=preview(slug)
    assert c.post("/api/studio/publish",headers=HEADERS,json={"preview_token":token}).status_code==422
    assert c.post("/api/studio/materials/"+asset+"/review",headers=HEADERS,json={"status":"approved"}).status_code==200
    assert c.post("/api/studio/publish",headers=HEADERS,json={"preview_token":token}).status_code==200
    room=c.post("/api/classrooms",json={"course_id":slug}).json()
    url="/api/classrooms/"+room["session_id"]+"/materials/"+asset
    assert c.get(url).status_code==200 and c.get(url).content==raw
    assert TestClient(create_app(database)).get(url).status_code==404
    assert c.get("/api/studio/materials/"+asset+"/content").status_code==401
    assert c.post("/api/studio/materials/"+asset+"/review",headers=HEADERS,json={"status":"archived"}).status_code==200
    assert c.get(url).content==raw
    assert c.post("/api/studio/publish",headers=HEADERS,json={"preview_token":preview("qa-new-material")}).status_code==422
