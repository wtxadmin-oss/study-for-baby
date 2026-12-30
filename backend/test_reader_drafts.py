"""Incomplete unpaired PDF drafts remain private per exact immutable page range."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

from fastapi.testclient import TestClient

from main import create_app
from test_family_library import guardian_client
from test_main import database, HEADERS
from test_private_reading import pdf_bytes,private_env

ROOT="/api/family/library/readers"


def upload(client, lines):
    result=client.post(ROOT,data={"title":"Synthetic reader draft","rights":"true"},
        files={"file":("sample.pdf",pdf_bytes(lines),"application/pdf")})
    assert result.status_code==201,result.text
    return result.json()


def packet(first,last):
    blank=lambda page: {"page":page,"question":"","correct":"","alternate":"","evidence":""}
    return {"title":"Unfinished unit","objective":"","checks":[blank(first)],"homework":blank(last)}


def test_reader_draft_revision_ranges_and_privacy(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    owner=TestClient(create_app(database));peer=TestClient(create_app(database))
    key=owner.post("/api/studio/families",headers=HEADERS).json()["key"]
    for client in (owner,peer):
        assert client.post("/api/family/login",json={"key":key}).status_code==200
    other=guardian_client(database)
    anonymous=TestClient(create_app(database))
    reader=upload(owner,["Synthetic first","Synthetic second","Synthetic third"])
    path=ROOT+"/"+reader["id"]+"/drafts"
    full=path+"/1/3";partial=path+"/2/3"
    value=packet(1,3)
    body={"source_sha256":reader["sha256"],"expected_revision":0,"draft":value}
    for client,code in ((other,404),(anonymous,401)):
        assert client.get(path).status_code==code
        assert client.get(full).status_code==code
        assert client.put(full,json=body).status_code==code
    assert owner.get(path).json()["items"]==[]
    r=owner.get(full)
    assert r.headers["Cache-Control"]=="no-store"
    assert r.json()["revision"]==0 and r.json()["draft"] is None
    assert owner.get(path+"/1/4").status_code==422
    assert owner.put(partial,json=body).status_code==422
    assert owner.put(full,json={**body,"source_sha256":"0"*64}).status_code==409
    r=owner.put(full,json=body)
    assert r.status_code==200,r.text
    v1=r.json()
    assert v1["revision"]==1 and v1["draft"]==value
    assert owner.put(full,json=body).json()==v1
    assert peer.get(full).json()==v1
    assert owner.get(partial).json()["revision"]==0
    second={**body,"draft":packet(2,3)}
    assert peer.put(partial,json=second).json()["revision"]==1
    assert owner.get(full).json()==v1
    items=owner.get(path).json()["items"]
    assert {(i["first_page"],i["last_page"],i["revision"]) for i in items}=={(1,3,1),(2,3,1)}
    assert all("draft" not in i for i in items)
    forbidden=deepcopy(value);forbidden["checks"][0]["confirm_reviewed"]=True
    assert owner.put(full,json={**body,"expected_revision":1,"draft":forbidden}).status_code==422
    assert owner.put(full,json={**body,"expected_revision":1,"draft":{**value,"sharing":True}}).status_code==422
    new_version=upload(owner,["Different first","Different second","Different third"])
    assert new_version["sha256"]!=reader["sha256"]
    new_path=ROOT+"/"+new_version["id"]+"/drafts/1/3"
    assert owner.get(new_path).json()["draft"] is None
    assert owner.put(new_path,json=body).status_code==409
    drafts=[{**value,"objective":"First device"},{**value,"objective":"Second device"}]
    def save(index):
        return (owner,peer)[index].put(full,json={**body,"expected_revision":1,"draft":drafts[index]})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(save,(0,1)))
    assert sorted(r.status_code for r in results)==[200,409]
    winner=next(r.json() for r in results if r.status_code==200)
    assert winner["revision"]==2 and peer.get(full).json()==winner
    assert owner.put(full,json={**body,"expected_revision":1,"draft":winner["draft"]}).json()==winner
    assert owner.put(full,json={**body,"expected_revision":0,"draft":winner["draft"]}).status_code==409
    assert owner.get(partial).json()["draft"]==second["draft"]
    with database.transaction() as db:
        for table in ("family_courses","authoring_jobs","classrooms","classroom_events"):
            assert db.execute("SELECT count(*) AS n FROM "+table).fetchone()["n"]==0


def test_reader_drafts_migration_preserves_source(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    owner=guardian_client(database)
    reader=upload(owner,["Synthetic previous release"])
    path=ROOT+"/"+reader["id"]+"/drafts/1/1"
    with database.transaction() as db:
        db.execute("DROP TABLE family_reader_drafts")
        db.execute("DELETE FROM study_schema_migrations WHERE filename='030_family_reader_drafts.sql'")
    database.migrate();database.migrate()
    assert owner.get(ROOT).json()["items"][0]["sha256"]==reader["sha256"]
    assert owner.get(path).json()["draft"] is None
    result=owner.put(path,json={"source_sha256":reader["sha256"],"expected_revision":0,"draft":packet(1,1)})
    assert result.status_code==200,result.text
    database.migrate()
    assert owner.get(path).json()==result.json()
