"""Family-owned, revisioned incomplete draft; never a queued or approved course."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from io import BytesIO
import wave

from fastapi.testclient import TestClient

from main import create_app
from test_main import database, HEADERS
from test_family_library import guardian_client
from test_private_reading import private_env
from test_workbook_companion import fixture


def draft_from(brief):
    exercise = {k: v for k, v in brief["workbook"].items() if k != "confirm_reviewed"}
    return {"objective": brief["objective"], "checks": [brief["understanding"]],
            "exercises": [{**exercise, "scan_region": None, "audio": None}], "pupil_audio": []}


def audio(client):
    data = BytesIO()
    with wave.open(data, "wb") as out:
        out.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        out.writeframes(bytes(16000))
    r = client.post("/api/family/library/media", files={"file": ("fixture.wav", data.getvalue(), "audio/wav")})
    assert r.status_code == 201
    return r.json()["id"]


def test_paired_draft_scope_revision_and_no_publication(database, monkeypatch, tmp_path):
    private_env(monkeypatch, tmp_path)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"family-media"))
    owner = TestClient(create_app(database))
    key = owner.post("/api/studio/families", headers=HEADERS).json()["key"]
    peer = TestClient(create_app(database))
    for client in (owner, peer):
        assert client.post("/api/family/login", json={"key": key}).status_code == 200
    other = guardian_client(database)
    anonymous = TestClient(create_app(database))
    pair, brief, _, _, _, pair_body = fixture(owner)
    path = "/api/family/library/unit-sources/" + pair["id"] + "/draft"
    empty = owner.get(path)
    assert empty.status_code == 200, empty.text
    assert empty.headers["Cache-Control"] == "no-store"
    assert empty.json()["draft"] is None and empty.json()["revision"] == 0
    original = draft_from(brief)
    original["objective"] = ""
    original["checks"][0]["alternate"] = ""
    original["exercises"][0]["hint"] = ""
    original["pupil_audio"] = [{"page": 2, "track_label": "", "media_id": audio(owner)}]
    request = {"manifest_digest": pair["digest"], "expected_revision": 0, "draft": original}
    for client, status in ((other, 404), (anonymous, 401)):
        assert client.get(path).status_code == status
        assert client.put(path, json=request).status_code == status
    saved = owner.put(path, json=request)
    assert saved.status_code == 200, saved.text
    v1 = saved.json()
    assert v1["revision"] == 1 and v1["draft"] == original
    assert peer.get(path).json() == v1
    assert owner.put(path, json=request).json() == v1
    assert peer.put(path, json={**request, "expected_revision": 1}).json() == v1
    # A different immutable range/printed-page attestation cannot adopt this draft.
    different=deepcopy(pair_body)
    different["activity_book"]["printed_first_page"]=9
    next_pair=owner.post("/api/family/library/unit-sources",json=different).json()
    next_path="/api/family/library/unit-sources/"+next_pair["id"]+"/draft"
    assert next_pair["digest"]!=pair["digest"] and owner.get(next_path).json()["draft"] is None
    assert owner.put(next_path,json=request).status_code==409
    unpaired=owner.post("/api/family/library/unit-sources",json={**pair_body,"activity_book":None}).json()
    assert owner.get("/api/family/library/unit-sources/"+unpaired["id"]+"/draft").status_code==409

    forbidden = deepcopy(original)
    forbidden["exercises"][0]["confirm_reviewed"] = True
    assert owner.put(path,json={**request,"expected_revision":1,"draft":forbidden}).status_code==422
    bad_page = deepcopy(original)
    bad_page["checks"][0]["page"] = 3
    assert owner.put(path,json={**request,"expected_revision":1,"draft":bad_page}).status_code==422
    foreign = deepcopy(original)
    foreign["pupil_audio"][0]["media_id"] = audio(other)
    assert owner.put(path,json={**request,"expected_revision":1,"draft":foreign}).status_code==404
    assert owner.put(path,json={**request,"expected_revision":1,"manifest_digest":"0"*64}).status_code==409

    drafts = [{**original, "objective":"First device"}, {**original, "objective":"Second device"}]
    def save(index):
        return (owner, peer)[index].put(path,json={**request,"expected_revision":1,"draft":drafts[index]})
    with ThreadPoolExecutor(max_workers=2) as pool:
        result=list(pool.map(save,(0,1)))
    assert sorted(r.status_code for r in result)==[200,409]
    winner=result[0].json() if result[0].status_code==200 else result[1].json()
    assert winner["revision"]==2 and peer.get(path).json()==winner
    assert owner.put(path,json={**request,"expected_revision":1,"draft":winner["draft"]}).json()==winner
    with database.transaction() as db:
        for table in ("family_courses","authoring_jobs","classrooms","classroom_events"):
            assert db.execute("SELECT count(*) AS n FROM "+table).fetchone()["n"]==0


def test_draft_migration_preserves_manifest_and_existing_readers(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    owner=guardian_client(database)
    pair,brief,*_=fixture(owner)
    path="/api/family/library/unit-sources/"+pair["id"]
    with database.transaction() as db:
        db.execute("DROP TABLE family_unit_drafts")
        db.execute("DELETE FROM study_schema_migrations WHERE filename='027_family_unit_drafts.sql'")
    database.migrate()
    database.migrate()
    assert owner.get(path).json()==pair
    assert owner.get(path+"/draft").json()["revision"]==0
    assert owner.put(path+"/draft",json={"manifest_digest":pair["digest"],"expected_revision":0,
                                        "draft":draft_from(brief)}).status_code==200
    database.migrate()
    assert owner.get(path+"/draft").json()["revision"]==1
