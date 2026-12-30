"""Real private offline ASR draft bindings; no paid provider or child recording."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import os
import time
from uuid import UUID
import wave

import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException

from main import create_app
from test_main import database
from test_visual_drafts import clients,upload,no_publication
from test_transcript_windows import original_windows
import family_transcript as asr
from transcript_drafts import parse_selection


def test_canonical_windows():
    for valid in ("full","0-5000","0-5000_95000-100000","0-100_100-200_200-300"):
        parse_selection(valid)
    for bad in ("","00-5000","0-99","5000-0","95000-100000_0-5000",
                "0-5000_4000-10000","0-90000_90000-180000_180000-180100","0-3600100"):
        with pytest.raises(HTTPException) as exc:parse_selection(bad)
        assert exc.value.status_code==422


@pytest.mark.skipif(os.getenv("SFB_REAL_WINDOW_ASR")!="1",reason="Verified offline whisper dependency required")
def test_real_transcript_draft_scopes_and_versions(database,monkeypatch,tmp_path):
    owner,peer,other=clients(database,monkeypatch,tmp_path)
    source=original_windows(tmp_path)
    media=upload(owner,source,"audio/wav")
    route=media+"/transcript-drafts"
    def transcribe(lo,hi):
        response=owner.post(media+"/transcriptions",json={"confirm":True,"track":0,"start_ms":lo,"end_ms":hi})
        assert response.status_code==200,response.text
        value=response.json();assert value["receipt"] and value["media_sha"];return value
    first,second=transcribe(0,5000),transcribe(95000,100000)
    def combine():
        r=owner.post(media+"/combine-transcriptions",json={"confirm":True,"receipts":[second["receipt"],first["receipt"]]})
        assert r.status_code==200,r.text;return r.json()
    combined=combine();endpoint=route+"/0/0-5000_95000-100000"
    assert owner.get(endpoint).json()["revision"]==0
    assert owner.get(endpoint).headers["Cache-Control"]=="no-store"
    empty={"cue_index":None,"question":"","correct":"","alternate":""}
    index=combined["cues"][0]["index"]
    draft={"understanding":{**empty,"cue_index":index,"question":"Partial question"},"homework":empty,
           "additional_checks":[],"additional_teaching_cues":[],"corrections":[{"cue_index":index,"text":"Edited partial"}]}
    body={"source_sha256":combined["media_sha"],"track_sha":combined["track_sha"],"proof":combined["receipt"],
          "expected_revision":0,"draft":draft}
    for client,code in ((other,404),(TestClient(create_app(database)),401)):
        assert client.get(route).status_code==code
        assert client.get(endpoint).status_code==code
        assert client.put(endpoint,json=body).status_code==code
    assert owner.put(route+"/0/0-5000",json=body).status_code==409
    assert owner.put(route+"/1/0-5000_95000-100000",json=body).status_code==409
    assert owner.put(endpoint,json={**body,"track_sha":"a"*64}).status_code==409
    assert owner.put(endpoint,json={**body,"proof":"A"+body["proof"][1:]}).status_code==404
    for key in ("confirm_reviewed","receipt","raw_transcript","consent","engine"):
        bad=deepcopy(body);bad["draft"][key]=True
        assert owner.put(endpoint,json=bad).status_code==422
    bad=deepcopy(body);bad["draft"]["corrections"][0]["cue_index"]=199
    assert owner.put(endpoint,json=bad).status_code==422
    bad=deepcopy(body);bad["draft"]["understanding"]["cue_index"]=199;bad["draft"]["corrections"][0]["cue_index"]=199
    assert owner.put(endpoint,json=bad).status_code==422
    # Expiry and engine identity must be verified against the actual signed receipt.
    cfg=asr.configuration()
    with database.transaction() as db:
        row=db.execute("SELECT family_id FROM family_media WHERE id=%s",(media.rsplit("/",1)[1],)).fetchone()
    signed=asr.read_receipt(body["proof"],cfg[2],row["family_id"],UUID(media.rsplit("/",1)[1]))
    expired=asr.issue_receipt({**signed,"expires_at":int(time.time())-1},cfg[2])
    assert owner.put(endpoint,json={**body,"proof":expired}).status_code==409
    bad=deepcopy(signed);bad["draft"]["engine"]["model_sha"]="f"*64
    assert owner.put(endpoint,json={**body,"proof":asr.issue_receipt(bad,cfg[2])}).status_code==409
    saved=owner.put(endpoint,json=body)
    assert saved.status_code==200,saved.text
    assert saved.json()["revision"]==1 and saved.json()["draft"]==draft
    assert peer.get(endpoint).json()==owner.put(endpoint,json=body).json()==saved.json()
    with database.transaction() as db:
        stored=db.execute("SELECT draft FROM family_transcript_drafts").fetchone()["draft"]
        assert stored==draft and body["proof"] not in str(stored)
    assert owner.get(route).json()["drafts"]==[{"track":0,"selection":"0-5000_95000-100000","revision":1,"updated_at":saved.json()["updated_at"]}]
    # A separately selected source window never overwrites the multi-window draft.
    single=route+"/0/0-5000"
    other_body={**body,"track_sha":first["track_sha"],"proof":first["receipt"]}
    assert owner.put(single,json=other_body).json()["revision"]==1
    assert owner.get(endpoint).json()==saved.json()
    # The full short source has its own binding and accepts incomplete/blank edits.
    short=tmp_path/"short.wav"
    with wave.open(str(source),"rb") as src,wave.open(str(short),"wb") as out:
        out.setparams(src.getparams());out.writeframes(src.readframes(80000))
    short_media=upload(owner,short,"audio/wav")
    full=owner.post(short_media+"/transcriptions",json={"confirm":True,"track":0}).json()
    assert full["receipt"]
    full_body={**body,"source_sha256":full["media_sha"],"track_sha":full["track_sha"],"proof":full["receipt"]}
    assert owner.put(short_media+"/transcript-drafts/0/full",json=full_body).json()["revision"]==1
    changed=deepcopy(body);changed["expected_revision"]=1;changed["draft"]["corrections"][0]["text"]=""
    stale=deepcopy(changed);stale["draft"]["corrections"][0]["text"]="Peer change"
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda v:v[0].put(endpoint,json=v[1]),((owner,changed),(peer,stale))))
    assert sorted(r.status_code for r in results)==[200,409]
    winner=next(r.json() for r in results if r.status_code==200)
    assert winner["revision"]==2 and owner.get(endpoint).json()==peer.get(endpoint).json()==winner
    assert owner.put(endpoint,json={**body,"expected_revision":1,"draft":winner["draft"]}).json()==winner
    stored=next(f for f in (tmp_path/"owned").rglob("*") if f.is_file() and f.name==media.rsplit("/",1)[1].replace("-",""))
    data=stored.read_bytes();stored.write_bytes(data[:-1]+bytes([data[-1]^1]))
    assert owner.get(route).status_code==409 and owner.get(endpoint).status_code==409
    assert owner.put(endpoint,json={**body,"expected_revision":2}).status_code==409
    stored.write_bytes(data)
    assert owner.get(endpoint).json()==winner
    no_publication(database)
