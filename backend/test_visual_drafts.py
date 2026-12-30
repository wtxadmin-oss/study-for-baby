"""Private unfinished original visual drafts with exact source and revision."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from hashlib import sha256

from fastapi.testclient import TestClient

from main import create_app
from test_family_library import guardian_client
from test_main import database, HEADERS
from test_family_image_lesson import original_fixture
from test_family_scenes import scene_fixture
import family_authoring
import family_narration

ROOT="/api/family/library/media"


def upload(client, file, mime):
    r=client.post(ROOT,files={"file":(file.name,file.read_bytes(),mime)})
    assert r.status_code==201,r.text
    return ROOT+"/"+r.json()["id"]


def clients(database, monkeypatch, tmp_path):
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"owned"))
    def forbidden(*args,**kwargs):
        raise AssertionError("A private draft must never call a provider.")
    monkeypatch.setattr(family_authoring,"request_family_plan",forbidden)
    monkeypatch.setattr(family_narration,"prepare_narration",forbidden)
    owner=TestClient(create_app(database));peer=TestClient(create_app(database))
    key=owner.post("/api/studio/families",headers=HEADERS).json()["key"]
    for client in (owner,peer):
        assert client.post("/api/family/login",json={"key":key}).status_code==200
    return owner,peer,guardian_client(database)


def blank():
    return {"description":"","question":"","correct":"","alternate":""}


def no_publication(database):
    with database.transaction() as db:
        for table in ("family_courses","authoring_jobs","classrooms","classroom_events"):
            assert db.execute("SELECT count(*) AS n FROM "+table).fetchone()["n"]==0


def test_private_image_draft_revision_and_recovery(database,monkeypatch,tmp_path):
    owner,peer,other=clients(database,monkeypatch,tmp_path)
    file=original_fixture(tmp_path/"original.png")
    media=upload(owner,file,"image/png")
    endpoint=media+"/visual-draft"
    digest=sha256(file.read_bytes()).hexdigest()
    value={"kind":"image","reviews":[{**blank(),"description":"A red circle."},blank()]}
    body={"source_sha256":digest,"expected_revision":0,"draft":value}
    anon=TestClient(create_app(database))
    for client,code in ((other,404),(anon,401)):
        assert client.get(endpoint).status_code==code
        assert client.put(endpoint,json=body).status_code==code
    initial=owner.get(endpoint)
    assert initial.status_code==200 and initial.headers["Cache-Control"]=="no-store"
    assert initial.json()["revision"]==0 and initial.json()["draft"] is None
    assert initial.json()["source_sha256"]==digest
    assert owner.put(endpoint,json={**body,"source_sha256":"0"*64}).status_code==409
    for forbidden in ("confirm_reviewed","consent","image_base64","receipt","provider_key"):
        wrong=deepcopy(body);wrong["draft"]["reviews"][0][forbidden]=True
        assert owner.put(endpoint,json=wrong).status_code==422
    assert owner.put(endpoint,json={**body,"draft":{"kind":"scene","scenes":[]}}).status_code==422
    first=owner.put(endpoint,json=body)
    assert first.status_code==200,first.text
    saved=first.json()
    assert saved["draft"]==value and saved["revision"]==1
    assert owner.put(endpoint,json=body).json()==saved and peer.get(endpoint).json()==saved
    changed=deepcopy(body);changed["expected_revision"]=1;changed["draft"]["reviews"][0]["question"]="Second device"
    stale=deepcopy(changed);stale["draft"]["reviews"][0]["question"]="First device"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda v:v[0].put(endpoint,json=v[1]),((owner,stale),(peer,changed))))
    assert sorted(r.status_code for r in results)==[200,409]
    winner=next(r.json() for r in results if r.status_code==200)
    assert winner["revision"]==2 and owner.get(endpoint).json()==peer.get(endpoint).json()==winner
    assert owner.put(endpoint,json={**body,"draft":winner["draft"],"expected_revision":1}).json()==winner
    assert owner.put(endpoint,json={**body,"draft":winner["draft"],"expected_revision":0}).status_code==409
    # A separate upload, even identical content, has its own draft.
    separate=upload(owner,file,"image/png")+"/visual-draft"
    assert owner.get(separate).json()["draft"] is None
    # Same-size file corruption never rebinds the saved draft.
    stored=next(p for p in (tmp_path/"owned").rglob("*") if p.is_file() and p.name==media.split("/")[-1].replace("-",""))
    original=stored.read_bytes()
    stored.write_bytes(original[:-1]+bytes([original[-1]^1]))
    assert owner.get(endpoint).status_code==409
    assert owner.put(endpoint,json={**body,"expected_revision":2}).status_code==409
    stored.write_bytes(original)
    assert owner.get(endpoint).json()==winner
    no_publication(database)


def test_scene_draft_bound_frame_partial_and_migration(database,monkeypatch,tmp_path):
    owner,peer,other=clients(database,monkeypatch,tmp_path)
    clip=scene_fixture(tmp_path)
    media=upload(owner,clip,"video/webm")
    endpoint=media+"/visual-draft"
    frame=owner.post(media+"/scene-preview",json={"confirm":True,"at_ms":200}).json()
    value={"kind":"scene","scenes":[{**blank(),"description":"Red screen.","at_ms":200,"frame_sha":frame["frame_sha"]},
        {**blank(),"at_ms":1200,"frame_sha":None}]}
    body={"source_sha256":frame["media_sha"],"expected_revision":0,"draft":value}
    with database.transaction() as db:
        db.execute("DROP TABLE family_visual_drafts")
        db.execute("DELETE FROM study_schema_migrations WHERE filename='031_family_visual_drafts.sql'")
    database.migrate();database.migrate()
    assert owner.get(endpoint).json()["revision"]==0
    assert other.put(endpoint,json=body).status_code==404
    wrong=deepcopy(body);wrong["draft"]["scenes"][0]["frame_sha"]="0"*64
    assert owner.put(endpoint,json=wrong).status_code==409
    wrong=deepcopy(body);wrong["draft"]["scenes"][0]["at_ms"]=1200
    assert owner.put(endpoint,json=wrong).status_code==409
    wrong=deepcopy(body);wrong["draft"]["scenes"][0]["at_ms"]=None
    assert owner.put(endpoint,json=wrong).status_code==422
    wrong=deepcopy(body);wrong["draft"]["scenes"][1]["question"]="Unbound question"
    assert owner.put(endpoint,json=wrong).status_code==422
    wrong=deepcopy(body);wrong["draft"]["scenes"][0]["jpeg_base64"]=frame["jpeg_base64"]
    assert owner.put(endpoint,json=wrong).status_code==422
    r=owner.put(endpoint,json=body)
    assert r.status_code==200,r.text
    saved=r.json()
    assert saved["revision"]==1 and saved["draft"]==value
    assert peer.get(endpoint).json()==saved and owner.put(endpoint,json=body).json()==saved
    # Save incomplete source selections, including an empty time, but no approval.
    changed=deepcopy(body);changed["expected_revision"]=1;changed["draft"]["scenes"][1]["at_ms"]=None
    r=peer.put(endpoint,json=changed)
    assert r.status_code==200 and r.json()["revision"]==2
    database.migrate()
    assert owner.get(endpoint).json()==r.json()
    no_publication(database)
