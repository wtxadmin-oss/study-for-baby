"""Pinned original subtitle companions in paired units, actual local FFmpeg."""
from copy import deepcopy
from hashlib import sha256
from uuid import UUID,uuid4

import pytest
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from authoring_queue import AuthoringQueue
from family import COOKIE,digest
from family_authoring import prepare_family
from family_media import object_path
from test_family_caption import caption_fixture
from test_family_library import guardian_client
from test_main import database
from test_paired_drafts import draft_from
from test_private_reading import private_env
from test_private_reading_multi import event
from test_workbook_companion import fixture,ROOT


def test_unit_video_caption_exact_track_and_current_activity(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    source=caption_fixture(tmp_path,extended=True)
    data=source.read_bytes()
    a,b=guardian_client(database),guardian_client(database)
    pair,brief,*_=fixture(a)
    def upload(client):
        res=client.post(ROOT+"/library/media",files={"file":("synthetic.webm",data,"video/webm")})
        assert res.status_code==201,res.text
        return res.json()["id"]
    one,two,foreign=upload(a),upload(a),upload(b)
    def track(asset,index):
        r=a.post(ROOT+"/library/media/"+asset+"/captions",json={"confirm":True,"track":index})
        assert r.status_code==200,r.text
        return r.json()
    english=track(one,1)
    french=track(two,2)
    def pin(asset,page,track,indexes):
        return {"page":page,"media_id":asset,"sha256":sha256(data).hexdigest(),"label":"Look at the original video.",
                "captions":{"track":track["track"]["index"],"track_sha":track["track_sha"],
                            "cues":[track["cues"][i] for i in indexes]}}
    first,second=pin(one,1,english,[0,2]),pin(two,2,french,[0])
    brief["unit_media"]=[first,second]
    url=ROOT+"/paired-reader-authoring-jobs"
    for bad,status in [({**first,"media_id":foreign},404),({**first,"page":3},422),
        ({**first,"sha256":"0"*64},409),({**first,"scenes":[{"at_ms":100,"frame_sha":"0"*64,"description":"Wrong mode"}]},422)]:
        assert a.post(url,json={**brief,"unit_media":[bad]}).status_code==status
    for change,status in [({"track_sha":"0"*64},409),({"track":2},409),
        ({"cues":[{**english["cues"][0],"text":"False caption"}]},422),
        ({"cues":[{**english["cues"][0],"start_ms":100}]},422),
        ({"cues":[english["cues"][0],english["cues"][0]]},422),
        ({"cues":[english["cues"][2],english["cues"][0]]},422),
        ({"cues":[]},422)]:
        assert a.post(url,json={**brief,"unit_media":[{**first,"captions":{**first["captions"],**change}}]}).status_code==status
    assert b.post(url,json=brief).status_code==404
    draft_url=ROOT+"/library/unit-sources/"+pair["id"]+"/draft"
    saved={"manifest_digest":pair["digest"],"expected_revision":0,"draft":{**draft_from(brief),"unit_media":brief["unit_media"]}}
    ok=a.put(draft_url,json=saved)
    assert ok.status_code==200,ok.text
    assert a.put(draft_url,json=saved).json()==ok.json()
    assert b.get(draft_url).status_code==404
    queued=a.post(url,json=brief)
    assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    actual=object_path(owner,UUID(one));changed=data[:-1]+bytes([data[-1]^1])
    actual.write_bytes(changed)
    assert a.put(draft_url,json=saved).status_code==409
    with pytest.raises(HTTPException) as exc:
        prepare_family(job["request"])
    assert exc.value.status_code==409
    actual.write_bytes(data)
    result=prepare_family(job["request"])
    assert [s["id"] for s in result["draft"]["workflow"]]==["w-read-1","w-unit-media-1","w-read-2","w-understanding","w-unit-media-2","w-workbook"]
    assert result["source"]["unit_media_pins"]["w-unit-media-1"]["captions"]==first["captions"]
    forged=deepcopy(result)
    forged["source"]["unit_media_pins"]["w-unit-media-1"]["captions"]["cues"][0]["text"]="Another cue"
    queue.succeed(job,forged,[])
    approve=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    assert a.post(approve).status_code==409
    with database.transaction() as db:
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(result),job["id"]))
    actual.write_bytes(changed)
    assert a.post(approve).status_code==409
    actual.write_bytes(data)
    approved=a.post(approve);assert approved.status_code==200,approved.text
    child=a.post(ROOT+"/learners",json={"label":"Synthetic caption learner","consent":True}).json()["id"]
    room=a.post(ROOT+"/learners/"+child+"/classrooms",json={"course_id":approved.json()["course_id"]}).json()
    base="/api/classrooms/"+room["session_id"]
    cap=base+"/source-unit-captions/"
    assert a.get(cap+"w-unit-media-1").status_code==404
    room=event(a,room,"continue")
    assert room["phase"]=="w-unit-media-1" and room["activity"]["unit_caption_count"]==2
    assert english["cues"][0]["text"] not in str(room) and one not in str(room)
    got=a.get(cap+"w-unit-media-1")
    assert got.status_code==200 and got.json()=={"cues":first["captions"]["cues"]}
    assert "no-store" in got.headers["cache-control"]
    assert "garden" not in got.text and "Bonjour" not in got.text
    assert a.get(cap+"w-unit-media-2").status_code==404
    assert b.get(cap+"w-unit-media-1").status_code==404
    assert a.get(base+"/source-unit-scene/w-unit-media-1/0").status_code==404
    assert a.get(base+"/source-media?step_id=w-unit-media-1",headers={"Range":"bytes=0-127"}).content==data[:128]
    room=event(a,room,"continue")
    assert room["result"]=="media_viewed" and room["phase"]=="w-read-2"
    assert a.get(cap+"w-unit-media-1").status_code==404
    room=event(a,room,"continue");room=event(a,room,"picture",choice="choice-a")
    assert room["phase"]=="w-unit-media-2"
    assert a.get(cap+"w-unit-media-2").json()=={"cues":second["captions"]["cues"]}
    object_path(owner,UUID(two)).write_bytes(changed)
    assert a.get(cap+"w-unit-media-2").status_code==409
    room=event(a,room,"continue")
    assert room["phase"]=="w-workbook" and room["result"]=="media_unavailable"
    room=event(a,room,"workbook_attempt")
    assert room["phase"]=="done"
    assert [e["result"] for e in room["evidence"]]==["reading_viewed","media_viewed","reading_viewed","comprehension_correct","media_unavailable","workbook_attempted"]
