"""Actual caption extraction, separate tracks, owner and optimistic revision."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from fastapi.testclient import TestClient

from main import create_app
from test_main import database
from test_visual_drafts import clients, upload, no_publication
from test_family_caption import caption_fixture


def test_caption_draft_partial_track_revision_and_ownership(database, monkeypatch, tmp_path):
    owner, peer, other = clients(database, monkeypatch, tmp_path)
    file = caption_fixture(tmp_path, extended=True)
    media = upload(owner, file, "video/webm")
    root = media+"/caption-drafts/"
    first = owner.post(media+"/captions", json={"confirm":True,"track":1}).json()
    second = owner.post(media+"/captions", json={"confirm":True,"track":2}).json()
    empty = {"cue_index":None,"question":"","correct":"","alternate":""}
    draft = {"understanding":{**first["suggestions"][0],"alternate":""},
             "homework":empty,"additional_checks":[empty],"additional_teaching_cues":[1]}
    body = {"source_sha256":first["media_sha"],"track_sha":first["track_sha"],"expected_revision":0,"draft":draft}
    for client, code in ((other,404),(TestClient(create_app(database)),401)):
        assert client.get(root+"1").status_code==code
        assert client.put(root+"1",json=body).status_code==code
    initial=owner.get(root+"1")
    assert initial.status_code==200 and initial.headers["Cache-Control"]=="no-store"
    assert initial.json()["revision"]==0 and initial.json()["draft"] is None
    for forbidden in ("receipt","confirm_reviewed","consent","cues","text"):
        bad=deepcopy(body);bad["draft"]["homework"][forbidden]=True
        assert owner.put(root+"1",json=bad).status_code==422
    wrong=deepcopy(body);wrong["draft"]["homework"]["cue_index"]=199
    assert owner.put(root+"1",json=wrong).status_code==422
    assert owner.put(root+"2",json=body).status_code==409
    assert owner.put(root+"1",json={**body,"track_sha":"1"*64}).status_code==409
    assert owner.put(root+"1",json={**body,"source_sha256":"2"*64}).status_code==409
    saved=owner.put(root+"1",json=body)
    assert saved.status_code==200,saved.text
    assert saved.json()["revision"]==1 and saved.json()["draft"]==draft
    assert owner.put(root+"1",json=body).json()==peer.get(root+"1").json()==saved.json()
    foreign={**body,"track_sha":second["track_sha"],"draft":{"understanding":{**empty,"cue_index":0},
        "homework":empty,"additional_checks":[],"additional_teaching_cues":[]}}
    assert owner.put(root+"2",json=foreign).json()["revision"]==1
    assert owner.get(root+"1").json()==saved.json()
    update=deepcopy(body);update["expected_revision"]=1;update["draft"]["homework"]["question"]="Finish later"
    stale=deepcopy(update);stale["draft"]["homework"]["question"]="Another session"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda v:v[0].put(root+"1",json=v[1]),((owner,update),(peer,stale))))
    assert sorted(r.status_code for r in results)==[200,409]
    winner=next(r.json() for r in results if r.status_code==200)
    assert winner["revision"]==2 and peer.get(root+"1").json()==winner
    assert owner.put(root+"1",json={**body,"expected_revision":1,"draft":winner["draft"]}).json()==winner
    assert owner.put(root+"1",json={**body,"draft":winner["draft"]}).status_code==409
    original=next(f for f in (tmp_path/"owned").rglob("*") if f.is_file())
    data=original.read_bytes();original.write_bytes(data[:-1]+bytes([data[-1]^1]))
    assert owner.get(root+"1").status_code==409
    assert owner.put(root+"1",json={**body,"expected_revision":2}).status_code==409
    original.write_bytes(data)
    assert owner.get(root+"1").json()==winner
    separate=upload(owner,file,"video/webm")+"/caption-drafts/1"
    assert owner.get(separate).json()["revision"]==0
    no_publication(database)
