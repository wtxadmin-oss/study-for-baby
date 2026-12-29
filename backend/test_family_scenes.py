"""Actual FFmpeg stills of an original silent video; no model or child data."""
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

import pytest
from test_main import database
from test_family_library import guardian_client
from authoring_queue import AuthoringQueue
import ai_draft
import family_authoring
import family_narration
import family_scenes


def scene_fixture(tmp_path):
    if not(shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("FFmpeg / FFprobe required.")
    path=tmp_path/"silent-scenes.webm"
    subprocess.run(["ffmpeg","-v","error","-y",
        "-f","lavfi","-i","color=red:s=128x96:r=10:d=1",
        "-f","lavfi","-i","color=green:s=128x96:r=10:d=1",
        "-f","lavfi","-i","color=blue:s=128x96:r=10:d=1",
        "-filter_complex","[0:v][1:v][2:v]concat=n=3:v=1:a=0[v]","-map","[v]",
        "-an","-c:v","libvpx","-threads","1",str(path)],check=True,timeout=20)
    return path


def test_actual_scene_lesson(database,monkeypatch,tmp_path):
    file=scene_fixture(tmp_path)
    storage=tmp_path/"owned"
    if os.name=="nt" and storage.drive.lower()!="e:":
        storage=Path("E:/study-for-baby-knowledge")/("scene-test-"+uuid4().hex)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(storage))
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("https://example.com","fake","fake"))
    def forbidden(*args,**kwargs):raise AssertionError("Private scenes must not enter models/cached narration.")
    monkeypatch.setattr(family_authoring,"request_family_plan",forbidden)
    monkeypatch.setattr(family_narration,"prepare_narration",forbidden)
    monkeypatch.setattr(family_narration,"_path",forbidden)
    a,b=guardian_client(database),guardian_client(database)
    route="/api/family/library/media"
    uploaded=a.post(route,files={"file":(file.name,file.read_bytes(),"video/webm")})
    assert uploaded.status_code==201,uploaded.text
    root=route+"/"+uploaded.json()["id"]
    meta=a.post(root+"/analyze",json={"confirm":True}).json()
    assert meta["has_video"] and not meta["has_audio"] and not meta["caption_tracks"]
    assert b.post(root+"/scene-preview",json={"confirm":True,"at_ms":200}).status_code==404
    assert a.post(root+"/scene-preview",json={"confirm":False,"at_ms":200}).status_code==422
    assert a.post(root+"/scene-preview",json={"confirm":True,"at_ms":3100}).status_code==422
    from PIL import Image
    frames=[]
    for at,color in [(200,"red"),(1200,"green"),(2200,"blue")]:
        r=a.post(root+"/scene-preview",json={"confirm":True,"at_ms":at})
        assert r.status_code==200,r.text
        assert "no-store" in r.headers["cache-control"]
        f=r.json();raw=b64decode(f["jpeg_base64"])
        assert sha256(raw).hexdigest()==f["frame_sha"] and f["at_ms"]==at
        rgb=Image.open(BytesIO(raw)).convert("RGB").getpixel((40,40))
        assert max(range(3),key=lambda i:rgb[i])==["red","green","blue"].index(color)
        frames.append({"at_ms":at,"frame_sha":f["frame_sha"],"description":f"The {color} screen is visible.",
                       "question":f"What color is screen {at}?","correct":color,"alternate":"yellow"})
    assert len({f["frame_sha"] for f in frames})==3
    body={"request_id":str(uuid4()),"media_sha":f["media_sha"],"understanding":[frames[1],frames[0]],
          "homework":frames[2],"confirm_reviewed":True}
    endpoint=root+"/scene-authoring-jobs"
    assert b.post(endpoint,json=body).status_code==404
    assert a.post(endpoint,json={**body,"confirm_reviewed":False}).status_code==422
    assert a.post(endpoint,json={**body,"media_sha":"f"*64}).status_code==409
    for change in ({"frame_sha":"f"*64},{"at_ms":3000},{"at_ms":1200},{"frame_sha":frames[1]["frame_sha"]},
                   {"correct":"yellow"},{"alternate":"blue"},{"description":"I can see something."}):
        result=a.post(endpoint,json={**body,"homework":{**frames[2],**change}})
        assert result.status_code in (409,422),result.text
    queued=a.post(endpoint,json=body);assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    result=family_authoring.prepare_family(job["request"])
    assert "画面" in result["draft"]["title"]
    assert [s["prompt"] for s in result["draft"]["workflow"][1:]]==[f["question"] for f in frames]
    assert "jpeg_base64" not in str(result)
    forged={**result,"source":{**result["source"],"scene_recipe":"forged"}}
    queue.succeed(job,forged,[])
    approve="/api/family/authoring-jobs/"+body["request_id"]+"/approve"
    assert a.post(approve).status_code==409
    from psycopg.types.json import Jsonb
    with database.transaction() as db:
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(result),body["request_id"]))
    original=next(p for p in storage.rglob("*") if p.is_file())
    data=original.read_bytes()
    original.write_bytes(data[:-1]+bytes([data[-1]^1]))
    assert a.post(approve).status_code==409
    original.write_bytes(data)
    # A different locally decoded result is never silently substituted.
    with monkeypatch.context() as m:
        m.setattr(family_scenes,"preview",lambda *args:(b"other","image/jpeg"))
        assert a.post(approve).status_code==409
    approved=a.post(approve);assert approved.status_code==200,approved.text
    assert b.post(approve).status_code==404
    learner=a.post("/api/family/learners",json={"label":"Synthetic scene learner","consent":True}).json()["id"]
    path=f"/api/family/learners/{learner}"
    def start():
        r=a.post(path+"/classrooms",json={"course_id":approved.json()["course_id"]})
        assert r.status_code==201,r.text
        return r.json(),"/api/classrooms/"+r.json()["session_id"]
    room,url=start()
    assert room["timed_source_kind"]=="scene" and room["narration_local_only"]
    assert [c["start_ms"] for c in room["caption_teaching"]]==[200,1200,2200]
    for index,frame in enumerate(frames):
        r=a.get(url+"/source-scene/"+str(index));assert r.status_code==200,r.text
        assert sha256(r.content).hexdigest()==frame["frame_sha"]
        assert "no-store" in r.headers["cache-control"]
        assert b.get(url+"/source-scene/"+str(index)).status_code==404
    assert a.get(url+"/source-scene/9").status_code==404
    with monkeypatch.context() as m:
        m.setattr(family_scenes,"preview",lambda *args:(b"different bytes","image/jpeg"))
        assert a.get(url+"/source-scene/0").status_code==409
    def event(room,kind,choice=None):
        body={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice:body["choice"]=choice
        r=a.post(url+"/events",json=body);assert r.status_code==200,r.text
        return r.json()
    room=event(room,"continue")
    assert "caption_teaching" not in room and "caption_review" not in room
    assert a.get(url+"/source-scene/0").status_code==404
    assert a.get(url+"/narration/"+room["phase"]).status_code==404
    room=event(room,"picture","choice-b")
    assert room["caption_review"]["frame_sha"]==frames[0]["frame_sha"]
    assert sha256(a.get(url+"/source-scene/0").content).hexdigest()==frames[0]["frame_sha"]
    assert a.get(url+"/source-scene/1").status_code==404
    room=event(room,"picture","choice-a")
    assert room["caption_review"]["frame_sha"]==frames[1]["frame_sha"]
    assert a.get(url+"/source-scene/0").status_code==404
    room=event(room,"picture","choice-a")
    assert room["phase"]=="done"
    assert [e["result"] for e in room["evidence"]]==["media_viewed","comprehension_other","comprehension_correct","exercise_correct"]
    assert len(a.get(path+"/progress").json()["reviews"])==2
    assert not a.get(path+"/progress").json()["competencies"]
    # Deletion cannot leave an accessible copied frame or answer description.
    original.unlink()
    assert a.get(url+"/source-scene/2").status_code==404
    assert "caption_review" not in a.get(url).json()
    original.write_bytes(data)
    assert a.get(url+"/source-scene/2").status_code==200
    due=a.get(path+"/progress").json()["reviews"][0]["id"]
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(due,))
    retry=a.post(path+"/reviews/"+due)
    assert retry.status_code==201,retry.text
    room=retry.json();url="/api/classrooms/"+room["session_id"]
    room=event(room,"continue")
    room=event(room,"picture","choice-b")
    assert room["review_coaching"]=={"stage":"w-caption-check","kind":"timed"}
    assert a.get(url+"/source-scene/0").status_code==200
    assert a.get(url+"/source-scene/1").status_code==404
    original.unlink()
    try:
        degraded=a.get(url).json()
        assert degraded["review_coaching"]=={"stage":"w-caption-check","kind":"unavailable"}
        assert degraded["evidence"]==room["evidence"]
    finally:original.write_bytes(data)
    assert a.get(url).json()==room
    room=event(room,"picture","choice-a")
    assert "review_coaching" not in room
    room=event(room,"picture","choice-a")
    assert room["phase"]=="done" and len(room["evidence"])==4
    room,url=start()
    assert event(room,"media_skip")["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    assert a.get(url+"/source-scene/0").status_code==404
    room,url=start()
    from fastapi import HTTPException
    def busy(*args):raise HTTPException(429,"Busy")
    attempt={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":"continue"}
    with monkeypatch.context() as m:
        m.setattr(family_scenes,"decode_frame",busy)
        assert a.post(url+"/events",json=attempt).status_code==429
    assert a.get(url).json()["evidence"]==[]
    with monkeypatch.context() as m:
        m.setattr(family_scenes,"preview",lambda *args:(b"changed","image/jpeg"))
        r=a.post(url+"/events",json=attempt)
        assert r.status_code==200 and r.json()["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    room,url=start()
    original.unlink()
    try:
        unavailable=event(room,"continue")
        assert unavailable["phase"]=="done" and unavailable["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    finally:original.write_bytes(data)
