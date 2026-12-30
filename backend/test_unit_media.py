"""Full-unit optional media: original page order, immutable bytes and no scores."""
from copy import deepcopy
from hashlib import sha256
from uuid import UUID, uuid4

from analytics import classify
from authoring_queue import AuthoringQueue
from family import COOKIE,digest
from family_authoring import prepare_family
from family_media import object_path
from test_family_image_lesson import original_fixture
from test_family_library import guardian_client
from test_main import database
from test_paired_drafts import draft_from
from test_private_reading import private_env
from test_workbook_companion import fixture,ROOT


def test_optional_media_pins_keep_original_unit_and_workbook(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    a,b=guardian_client(database),guardian_client(database)
    pair,brief,*_=fixture(a)
    data=original_fixture(tmp_path/"synthetic.png").read_bytes()
    def upload(client):
        response=client.post(ROOT+"/library/media",files={"file":("synthetic.png",data,"image/png")})
        assert response.status_code==201,response.text
        return response.json()["id"]
    one,two,foreign=upload(a),upload(a),upload(b)
    def pin(asset,page):
        return {"page":page,"media_id":asset,"sha256":sha256(data).hexdigest(),"label":"Look at the shapes."}
    path=ROOT+"/library/media/"+one
    assert a.get(path+"/revision").json()=={"id":one,"sha256":sha256(data).hexdigest(),"mime":"image/png"}
    assert b.get(path+"/revision").status_code==404
    assert a.get(path+"/content?sha256="+sha256(data).hexdigest()).content==data
    assert a.get(path+"/content?sha256="+"0"*64).status_code==409
    brief["unit_media"]=[pin(one,1),pin(two,2)]
    draft={**draft_from(brief),"unit_media":brief["unit_media"]}
    draft_url=ROOT+"/library/unit-sources/"+pair["id"]+"/draft"
    saved={"manifest_digest":pair["digest"],"expected_revision":0,"draft":draft}
    rejected=deepcopy(saved);rejected["draft"]["unit_media"][0]["media_id"]=foreign
    assert a.put(draft_url,json=rejected).status_code==404
    assert b.put(draft_url,json=saved).status_code==404
    ok=a.put(draft_url,json=saved);assert ok.status_code==200,ok.text
    assert a.get(draft_url).json()==ok.json()==a.put(draft_url,json=saved).json()
    url=ROOT+"/paired-reader-authoring-jobs"
    for item,status in ((pin(foreign,1),404),(pin(one,3),422),({**pin(one,1),"sha256":"0"*64},409)):
        assert a.post(url,json={**brief,"unit_media":[item]}).status_code==status
    assert a.post(url,json={**brief,"unit_media":[pin(one,1),pin(two,1)]}).status_code==422
    assert a.post(url,json={**brief,"unit_media":[pin(one,2),pin(two,1)]}).status_code==422
    queued=a.post(url,json=brief);assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    steps=result["draft"]["workflow"]
    assert [s["id"] for s in steps]==["w-read-1","w-unit-media-1","w-read-2","w-understanding","w-unit-media-2","w-workbook"]
    media=[s for s in steps if s["kind"]=="media"]
    assert all(s["competency_id"] is None and not s["options"] and s["correct_option_id"] is None for s in media)
    assert all(s["media_sha"]==sha256(data).hexdigest() for s in media)
    queue.succeed(job,result,[])
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    original=object_path(owner,UUID(one));changed=data[:-1]+bytes([data[-1]^1])
    original.write_bytes(changed)
    approve=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    assert a.post(approve).status_code==409
    assert a.put(draft_url,json=saved).status_code==409
    original.write_bytes(data)
    approved=a.post(approve);assert approved.status_code==200,approved.text
    child=a.post(ROOT+"/learners",json={"label":"Synthetic unit learner","consent":True}).json()["id"]
    released=approved.json()
    selection={"manifest_id":pair["id"],"course_id":released["course_id"],"version":released["version"]}
    opened=a.post(ROOT+"/learners/"+child+"/unit-classrooms",json=selection)
    assert opened.status_code==201,opened.text
    room=opened.json();base="/api/classrooms/"+room["session_id"]
    source=base+"/source-media?step_id="
    def event(room,kind,choice=None):
        payload={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        response=a.post(base+"/events",json=payload)
        assert response.status_code==200,response.text
        return response.json()
    assert a.get(source+"w-unit-media-1").status_code==404
    room=event(room,"continue")
    assert room["phase"]=="w-unit-media-1" and room["activity"]["unit_companion"]
    assert one not in str(room) and two not in str(room)
    assert a.get(source+"w-unit-media-1").content==data
    assert a.get(source+"w-unit-media-2").status_code==404
    assert a.get(base+"/source-media").status_code==404
    assert b.get(source+"w-unit-media-1").status_code==404
    assert a.get(base).json()==room
    room=event(room,"continue")
    assert room["phase"]=="w-read-2" and room["result"]=="media_viewed"
    assert a.get(source+"w-unit-media-1").status_code==404
    room=event(room,"continue");room=event(room,"picture","choice-a")
    assert room["phase"]=="w-unit-media-2"
    assert a.get(source+"w-unit-media-1").status_code==404
    actual=object_path(owner,UUID(two));actual.write_bytes(changed)
    assert a.get(source+"w-unit-media-2").status_code==409
    room=event(room,"continue")
    assert room["phase"]=="w-workbook" and room["result"]=="media_unavailable"
    room=event(room,"workbook_attempt")
    assert room["phase"]=="done"
    assert classify("media_viewed")=="observation" and classify("media_unavailable")=="unverified"
    assert [e["result"] for e in room["evidence"]]==["reading_viewed","media_viewed","reading_viewed","comprehension_correct","media_unavailable","workbook_attempted"]
    result=a.get(ROOT+"/learners/"+child+"/classrooms").json()["rooms"][0]["unit_progress"]
    assert result["media"]=={"total":2,"viewed":1,"unverified":1}
    assert result["understanding"]["correct"]==1 and result["workbook"]["attempted"]==1
    # The optional original is unavailable even on a new room; skipping it is
    # not a reason to refuse start or discard original textbook evidence.
    again=a.post(ROOT+"/learners/"+child+"/unit-classrooms",json=selection)
    assert again.status_code==201,again.text
    next_room=again.json();base="/api/classrooms/"+next_room["session_id"]
    next_room=event(next_room,"continue")
    next_room=event(next_room,"media_skip")
    assert next_room["phase"]=="w-read-2" and next_room["result"]=="media_unavailable"


def test_reviewed_unit_frames_are_pinned_to_active_video(database,monkeypatch,tmp_path):
    from base64 import b64decode
    from test_family_scenes import scene_fixture
    private_env(monkeypatch,tmp_path)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    a,b=guardian_client(database),guardian_client(database)
    pair,brief,*_=fixture(a)
    data=scene_fixture(tmp_path).read_bytes()
    def upload(client):
        response=client.post(ROOT+"/library/media",files={"file":("colors.webm",data,"video/webm")})
        assert response.status_code==201,response.text
        return response.json()["id"]
    one,foreign=upload(a),upload(b)
    frames=[]
    for at,description in [(200,"Look at the red screen."),(1200,"Look at the green screen."),(2200,"Look at the blue screen.")]:
        r=a.post(ROOT+"/library/media/"+one+"/scene-preview",json={"at_ms":at,"confirm":True})
        assert r.status_code==200,r.text
        frame=r.json()
        frames.append({"at_ms":at,"frame_sha":frame["frame_sha"],"description":description})
        assert sha256(b64decode(frame["jpeg_base64"])).hexdigest()==frame["frame_sha"]
    pin={"page":1,"media_id":one,"sha256":sha256(data).hexdigest(),"label":"Watch the colors.","scenes":frames}
    brief["unit_media"]=[pin]
    draft_url=ROOT+"/library/unit-sources/"+pair["id"]+"/draft"
    draft={**draft_from(brief),"unit_media":[pin]}
    saved={"manifest_digest":pair["digest"],"expected_revision":0,"draft":draft}
    r=a.put(draft_url,json=saved);assert r.status_code==200,r.text
    assert r.json()["draft"]["unit_media"]==[pin]
    assert r.json()==a.put(draft_url,json=saved).json()==a.get(draft_url).json()
    assert b.get(draft_url).status_code==404
    url=ROOT+"/paired-reader-authoring-jobs"
    for changed,status in [
        ({**pin,"media_id":foreign},404),
        ({**pin,"scenes":[{**frames[0],"frame_sha":"0"*64}]},409),
        ({**pin,"scenes":[frames[1],frames[0]]},422),
        ({**pin,"scenes":[frames[0],{**frames[1],"frame_sha":frames[0]["frame_sha"]}]},422),
        ({**pin,"scenes":[{**frames[0],"at_ms":3100}]},422),
        ({**pin,"scenes":[*frames,{**frames[2],"at_ms":2500}]},422),
    ]:
        r=a.post(url,json={**brief,"unit_media":[changed]})
        assert r.status_code==status,r.text
    queued=a.post(url,json=brief);assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    result=prepare_family(job["request"])
    assert result["source"]["unit_media_pins"]["w-unit-media-1"]["scenes"]==frames
    assert "jpeg_base64" not in str(result)
    queue.succeed(job,result,[])
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    original=object_path(owner,UUID(one))
    changed=data[:-1]+bytes([data[-1]^1]);original.write_bytes(changed)
    approve=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    assert a.post(approve).status_code==409
    assert a.put(draft_url,json=saved).status_code==409
    original.write_bytes(data)
    approved=a.post(approve);assert approved.status_code==200,approved.text
    child=a.post(ROOT+"/learners",json={"label":"Synthetic unit frames learner","consent":True}).json()["id"]
    released=approved.json()
    selection={"manifest_id":pair["id"],"course_id":released["course_id"],"version":released["version"]}
    room=a.post(ROOT+"/learners/"+child+"/unit-classrooms",json=selection).json()
    base="/api/classrooms/"+room["session_id"]
    scene=base+"/source-unit-scene/w-unit-media-1/"
    def event(room,kind,choice=None):
        payload={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        response=a.post(base+"/events",json=payload)
        assert response.status_code==200,response.text
        return response.json()
    assert a.get(scene+"0").status_code==404 and "unit_scenes" not in room["activity"]
    room=event(room,"continue")
    assert room["activity"]["unit_scenes"]==frames and one not in str(room)
    assert b.get(scene+"0").status_code==404
    assert a.get(scene+"3").status_code==404 and a.get(scene+"-1").status_code==404
    assert a.get(base+"/source-unit-scene/w-unit-media-2/0").status_code==404
    for i,frame in enumerate(frames):
        r=a.get(scene+str(i));assert r.status_code==200,r.text
        assert r.headers["content-type"]=="image/jpeg" and "no-store" in r.headers["cache-control"]
        assert sha256(r.content).hexdigest()==frame["frame_sha"]
    assert a.get(base).json()==room
    room=event(room,"continue")
    assert room["result"]=="media_viewed" and room["phase"]=="w-read-2"
    assert a.get(scene+"0").status_code==404
    room=event(room,"continue");room=event(room,"picture","choice-a");room=event(room,"workbook_attempt")
    assert room["phase"]=="done"
    assert [e["result"] for e in room["evidence"]]==["reading_viewed","media_viewed","reading_viewed","comprehension_correct","workbook_attempted"]
    # A restored but changed original may not yield a previously reviewed frame or observation.
    room=a.post(ROOT+"/learners/"+child+"/unit-classrooms",json=selection).json()
    base="/api/classrooms/"+room["session_id"];scene=base+"/source-unit-scene/w-unit-media-1/"
    room=event(room,"continue")
    original.write_bytes(changed)
    assert a.get(scene+"0").status_code==409
    room=event(room,"continue")
    assert room["phase"]=="w-read-2" and room["result"]=="media_unavailable"
