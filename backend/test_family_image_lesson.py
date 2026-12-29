"""Actual original still-image bytes, guardian review and independent questions."""
from base64 import b64decode
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

from PIL import Image,ImageDraw
from test_main import database
from test_family_library import guardian_client
from authoring_queue import AuthoringQueue
import family_authoring
import family_narration


def original_fixture(path):
    image=Image.new("RGB",(240,160),"white")
    draw=ImageDraw.Draw(image)
    draw.ellipse((10,20,90,100),fill="red")
    draw.rectangle((135,45,210,120),fill="blue")
    image.save(path,format="PNG")
    return path


def test_image_lesson(database,monkeypatch,tmp_path):
    storage=tmp_path/"owned"
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(storage))
    def forbidden(*args,**kwargs):
        raise AssertionError("Private images must not enter a model or remote narration.")
    monkeypatch.setattr(family_authoring,"request_family_plan",forbidden)
    monkeypatch.setattr(family_narration,"prepare_narration",forbidden)
    a,b=guardian_client(database),guardian_client(database)
    original=original_fixture(tmp_path/"shapes.png").read_bytes()
    route="/api/family/library/media"
    r=a.post(route,files={"file":("shapes.png",original,"image/png")})
    assert r.status_code==201,r.text
    root=route+"/"+r.json()["id"]
    preview=root+"/image-preview"
    assert b.post(preview,json={"confirm":True}).status_code==404
    assert a.post(preview,json={"confirm":False}).status_code==422
    assert a.post(root+"/scene-preview",json={"confirm":True,"at_ms":0}).status_code==422
    response=a.post(preview,json={"confirm":True})
    assert response.status_code==200,response.text
    assert "no-store" in response.headers["cache-control"]
    data=response.json()
    assert b64decode(data["image_base64"])==original
    assert data["media_sha"]==sha256(original).hexdigest() and data["mime"]=="image/png"
    image=Image.open(BytesIO(original))
    assert image.getpixel((50,50))==(255,0,0) and image.getpixel((160,60))==(0,0,255)
    questions=[
        {"description":"The circle is red.","question":"What color is the circle?","correct":"red","alternate":"green"},
        {"description":"The square is blue.","question":"What color is the square?","correct":"blue","alternate":"yellow"},
        {"description":"There is a circle.","question":"Which shape is on the left?","correct":"circle","alternate":"triangle"}]
    body={"request_id":str(uuid4()),"media_sha":data["media_sha"],"understanding":questions[:2],
          "homework":questions[2],"confirm_reviewed":True}
    endpoint=root+"/image-authoring-jobs"
    assert b.post(endpoint,json=body).status_code==404
    assert a.post(endpoint,json={**body,"confirm_reviewed":False}).status_code==422
    assert a.post(endpoint,json={**body,"media_sha":"f"*64}).status_code==409
    assert a.post(endpoint,json={**body,"homework":questions[0]}).status_code==422
    assert a.post(endpoint,json={**body,"homework":{**questions[2],"correct":"triangle"}}).status_code==422
    queued=a.post(endpoint,json=body)
    assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database)
    job=queue.claim(allow_model=False)
    result=family_authoring.prepare_family(job["request"])
    assert result["target"]=="image-reading" and result["source"]["scene_recipe"]=="original-image-v1"
    assert "image_base64" not in str(result)
    assert [s["prompt"] for s in result["draft"]["workflow"][1:]]==[q["question"] for q in questions]
    queue.succeed(job,result,[])
    approve="/api/family/authoring-jobs/"+body["request_id"]+"/approve"
    stored=next(p for p in storage.rglob("*") if p.is_file())
    stored.write_bytes(original[:-1]+bytes([original[-1]^1]))
    assert a.post(approve).status_code==409
    stored.write_bytes(original)
    approved=a.post(approve)
    assert approved.status_code==200,approved.text
    assert b.post(approve).status_code==404
    learner=a.post("/api/family/learners",json={"label":"Synthetic picture learner","consent":True}).json()["id"]
    path=f"/api/family/learners/{learner}"
    def start():
        r=a.post(path+"/classrooms",json={"course_id":approved.json()["course_id"]})
        assert r.status_code==201,r.text
        return r.json(),"/api/classrooms/"+r.json()["session_id"]
    room,url=start()
    assert room["timed_source_kind"]=="image" and room["narration_local_only"]
    assert len(room["caption_teaching"])==3
    for index in range(3):
        raw=a.get(url+"/source-scene/"+str(index))
        assert raw.status_code==200 and raw.content==original
        assert "image/png" in raw.headers["content-type"]
        assert "no-store" in raw.headers["cache-control"]
        assert b.get(url+"/source-scene/"+str(index)).status_code==404
    assert a.get(url+"/source-scene/9").status_code==404
    assert a.get(url+"/source-media").content==original
    def event(room,kind,choice=None):
        payload={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        r=a.post(url+"/events",json=payload)
        assert r.status_code==200,r.text
        return r.json()
    room=event(room,"continue")
    assert room["evidence"]==[{"stage":"w-original-media","result":"media_viewed"}]
    assert "caption_teaching" not in room and "caption_review" not in room
    assert a.get(url+"/source-scene/0").status_code==404
    room=event(room,"picture","choice-b")
    assert room["caption_review"]["text"]==questions[0]["description"]
    assert a.get(url+"/source-scene/0").content==original
    assert a.get(url+"/source-scene/1").status_code==404
    room=event(room,"picture","choice-a")
    assert room["caption_review"]["text"]==questions[1]["description"]
    room=event(room,"picture","choice-a")
    assert room["phase"]=="done" and len(room["evidence"])==4
    assert [e["result"] for e in room["evidence"]]==["media_viewed","comprehension_other","comprehension_correct","exercise_correct"]
    assert not a.get(path+"/progress").json()["competencies"]
    due=a.get(path+"/progress").json()["reviews"][0]["id"]
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(due,))
    retry=a.post(path+"/reviews/"+due)
    assert retry.status_code==201,retry.text
    room=retry.json();url="/api/classrooms/"+room["session_id"]
    room=event(room,"continue")
    room=event(room,"picture","choice-b")
    assert room["review_coaching"]=={"stage":"w-caption-check","kind":"timed"}
    assert a.get(url+"/source-scene/0").content==original
    assert a.get(url+"/source-scene/1").status_code==404
    recovered=a.get(url).json()
    assert recovered==room
    stored.unlink()
    try:
        assert a.get(url+"/source-scene/0").status_code==404
        assert "caption_review" not in a.get(url).json()
        assert a.get(url).json()["review_coaching"]["kind"]=="unavailable"
        room,url=start()
        assert event(room,"continue")["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    finally:stored.write_bytes(original)
    room,url=start()
    assert event(room,"media_skip")["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
