"""Actual local FFmpeg extraction and private caption authoring boundary."""
import os
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

import pytest
from fastapi import HTTPException
from test_main import database
from test_family_library import guardian_client

import ai_draft
import family_authoring
import family_caption
import family_narration
from authoring_queue import AuthoringQueue
from family_media_analysis import analyze


def caption_fixture(tmp_path,extended=False):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("FFmpeg / FFprobe required.")
    english=tmp_path/"en.vtt"
    french=tmp_path/"fr.vtt"
    english.write_text("WEBVTT\n\n00:02.000 --> 00:04.000\nThis is a blue kite.\n\n00:29.500 --> 00:31.000\nNow find the green boat.\n",encoding="utf8")
    if extended:
        english.write_text("WEBVTT\n\n00:02.000 --> 00:04.000\nThis is a blue kite.\n\n00:08.000 --> 00:10.000\nThe sun is shining.\n\n00:12.000 --> 00:14.000\nThis is a red car.\n\n00:20.000 --> 00:22.000\nThe secret word is garden.\n\n00:29.500 --> 00:31.000\nNow find the green boat.\n",encoding="utf8")
    french.write_text("WEBVTT\n\n00:02.000 --> 00:04.000\nBonjour.\n",encoding="utf8")
    source=tmp_path/"captions.webm"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=red:s=160x120:r=5:d=32",
        "-i",str(english),"-i",str(french),"-map","0:v","-map","1:s","-map","2:s",
        "-c:v","libvpx","-c:s","webvtt","-metadata:s:s:0","language=eng","-metadata:s:s:1","language=fra",
        "-threads","1",str(source)],check=True,timeout=20)
    return source


def test_caption_parser_complete_and_bounds(tmp_path):
    source=caption_fixture(tmp_path)
    meta=analyze(source,"video/webm")
    assert not meta["has_audio"] and meta["preview_timestamps_seconds"]==[0,8,16,24]
    assert [(t["index"],t["language"]) for t in meta["caption_tracks"]]==[(1,"eng"),(2,"fra")]
    track=family_caption.extract_track(source,"video/webm",1)
    assert [(c["start_ms"],c["end_ms"]) for c in track["cues"]]==[(2000,4000),(29500,31000)]
    assert track["caption_covered_ms"]==3500 and track["duration_ms"]==32000
    assert "red" not in str(track["cues"])  # underlying visual content not inferred
    assert track["transcript_status"]=="not_generated" and track["coverage_kind"]=="caption_text_only"
    assert [q["correct"] for q in track["suggestions"]]==["blue","the green boat"]
    assert family_caption.extract_track(source,"video/webm",2)["track_sha"]!=track["track_sha"]
    with pytest.raises(HTTPException) as exc:
        family_caption.extract_track(source,"video/webm",0)
    assert exc.value.status_code==422
    for bad in [b"",b"1\n00:00:02,000 --> 00:00:34,000\nFake",b"1\n00:00:03,000 --> 00:00:02,000\nFake"]:
        with pytest.raises(HTTPException):
            family_caption.parse_srt(bad,32000)


def test_caption_ownership_exact_source_and_local_narration(database,monkeypatch,tmp_path):
    source=caption_fixture(tmp_path)
    storage=tmp_path/"owned"
    if os.name=="nt" and storage.drive.lower()!="e:":
        storage=Path("E:/study-for-baby-knowledge")/("caption-test-"+uuid4().hex)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(storage))
    monkeypatch.setattr(ai_draft,"_configuration",lambda:("https://example.com","fake-model","fake-key"))
    def forbidden(*args,**kwargs):
        raise AssertionError("Private caption must not enter a provider or cache lookup")
    monkeypatch.setattr(family_authoring,"request_family_plan",forbidden)
    monkeypatch.setattr(family_narration,"prepare_narration",forbidden)
    monkeypatch.setattr(family_narration,"_path",forbidden)
    a,b=guardian_client(database),guardian_client(database)
    route="/api/family/library/media"
    uploaded=a.post(route,files={"file":("fixture.webm",source.read_bytes(),"video/webm")})
    assert uploaded.status_code==201,uploaded.text
    mid=uploaded.json()["id"]
    root=route+"/"+mid
    assert b.post(root+"/captions",json={"confirm":True,"track":1}).status_code==404
    assert a.post(root+"/captions",json={"confirm":False,"track":1}).status_code==422
    response=a.post(root+"/captions",json={"confirm":True,"track":1})
    assert response.status_code==200,response.text
    assert "no-store" in response.headers["cache-control"]
    track=response.json()
    body={"request_id":str(uuid4()),"media_sha":track["media_sha"],"track":1,"track_sha":track["track_sha"],
          "understanding":track["suggestions"][0],"homework":track["suggestions"][1],"confirm_reviewed":True}
    enqueue=root+"/caption-authoring-jobs"
    assert b.post(enqueue,json=body).status_code==404
    assert a.post(enqueue,json={**body,"track":2}).status_code==409
    assert a.post(enqueue,json={**body,"media_sha":"f"*64}).status_code==409
    assert a.post(enqueue,json={**body,"understanding":{**body["understanding"],"correct":"red"}}).status_code==422
    assert a.post(enqueue,json={**body,"homework":body["understanding"]}).status_code==422
    assert a.post(enqueue,json={**body,"confirm_reviewed":False}).status_code==422
    # Private generated wording sentinel never reaches the fake provider or narration.
    body["homework"]={**body["homework"],"question":"What does the late caption PRIVATE-CAPTION-FIXTURE ask you to find?"}
    queued=a.post(enqueue,json=body)
    assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    result=family_authoring.prepare_family(job["request"])
    assert result["draft"]["workflow"][1]["prompt"]=="What color is the kite in the caption?"
    assert result["draft"]["workflow"][2]["options"][1]["label"]=="the green boat"
    assert result["source"]["caption_checks"]["w-caption-homework"]["cue"]["start_ms"]==29500
    queue.succeed(job,result,[])
    path="/api/family/authoring-jobs/"+body["request_id"]+"/approve"
    assert b.post(path).status_code==404
    original=next(p for p in storage.rglob("*") if p.is_file())
    data=original.read_bytes()
    original.write_bytes(data[:-1]+bytes([data[-1]^1]))
    assert a.post(path).status_code==409
    original.write_bytes(data)
    approved=a.post(path)
    assert approved.status_code==200,approved.text
    learner=a.post("/api/family/learners",json={"label":"Synthetic learner","consent":True}).json()["id"]
    started=a.post(f"/api/family/learners/{learner}/classrooms",json={"course_id":approved.json()["course_id"]})
    assert started.status_code==201,started.text
    room=started.json();url="/api/classrooms/"+room["session_id"]
    assert room["narration_local_only"] is True and "caption_review" not in room
    assert room["caption_teaching"]==track["cues"] and room["caption_course"] is True
    assert a.get(url+"/source-media").content==data
    def event(room,kind,choice=None):
        body={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice:body["choice"]=choice
        response=a.post(url+"/events",json=body);assert response.status_code==200,response.text
        return response.json()
    room=event(room,"continue")
    assert room["narration_local_only"] is True and "caption_review" not in room and "caption_teaching" not in room
    assert a.get(url+"/narration/"+room["phase"]).status_code==404
    assert room["activity"]["prompt"]=="What color is the kite in the caption?"
    room=event(room,"picture","choice-b")
    assert room["caption_review"]["start_ms"]==2000 and "blue kite" in room["caption_review"]["text"]
    assert a.get(url+"/narration/"+room["phase"]).status_code==404
    room=event(room,"picture","choice-a")
    assert room["phase"]=="done" and room["caption_review"]["start_ms"]==29500
    assert [e["result"] for e in room["evidence"]]==["media_viewed","comprehension_other","exercise_correct"]
    assert b.get(url).status_code==404
    assert not a.get(f"/api/family/learners/{learner}/progress").json()["competencies"]

    def new_room():
        created=a.post(f"/api/family/learners/{learner}/classrooms",json={"course_id":approved.json()["course_id"]})
        assert created.status_code==201,created.text
        new=created.json()
        return new,"/api/classrooms/"+new["session_id"]
    # Source-skipped caption lesson has no independent question or score.
    skip,skip_url=new_room()
    attempt={"event_id":str(uuid4()),"activity_id":skip["phase"],"kind":"media_skip"}
    skipped=a.post(skip_url+"/events",json=attempt)
    assert skipped.status_code==200 and skipped.json()["phase"]=="done"
    assert skipped.json()["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    assert a.post(skip_url+"/events",json=attempt).json()==skipped.json()
    assert a.post(skip_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-caption-check","kind":"picture","choice":"choice-a"}).status_code==409
    # Only the original with real scored answers produces review slots.
    path=f"/api/family/learners/{learner}"
    progress=a.get(path+"/progress").json()
    assert len(progress["reviews"])==2
    with database.transaction() as db:
        assert db.execute("SELECT count(*) AS n FROM learner_reviews WHERE session_id=%s",
                          (skip["session_id"],)).fetchone()["n"]==0
        # Previously scheduled but never-started tasks remain stored; they are
        # no longer actionable through either the list or a stale direct URL.
        stale_review=str(uuid4())
        db.execute("INSERT INTO learner_reviews(id,learner_id,session_id,delay_days,due_at) VALUES (%s,%s,%s,1,now())",
                   (stale_review,learner,skip["session_id"]))
        due=progress["reviews"][0]["id"]
        db.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(due,))
    assert a.post(path+"/reviews/"+stale_review).status_code==409
    assert len(a.get(path+"/reviews").json()["reviews"])==2
    retake=a.post(path+"/reviews/"+due)
    assert retake.status_code==201,retake.text
    retry=retake.json()
    assert retry["course"]["version"]==room["course"]["version"]
    retry_url="/api/classrooms/"+retry["session_id"]
    assert a.post(retry_url+"/events",json={"event_id":str(uuid4()),"activity_id":retry["phase"],
                  "kind":"media_skip"}).json()["phase"]=="done"
    progress=a.get(path+"/progress").json()
    assert len(progress["reviews"])==1
    retained=progress["completed_reviews"]
    assert len(retained)==1 and retained[0]["id"]==due
    assert retained[0]["status"]=="ended_unverified" and retained[0]["completed_at"] is None
    assert retained[0]["ended_at"] is not None
    assert a.get(path+"/reviews",params={"completed":True}).json()["reviews"]==retained
    assert a.post(path+"/reviews/"+due+"/resume").status_code==409
    assert a.post(path+"/reviews/"+due).status_code==409
    rooms=a.get(path+"/classrooms").json()["rooms"]
    by_id={r["session_id"]:r for r in rooms}
    assert by_id[room["session_id"]]["scored_completion"] is True
    assert by_id[skip["session_id"]]["scored_completion"] is False
    assert by_id[retry["session_id"]]["scored_completion"] is False
    assert a.get(retry_url).json()["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    # If bytes disappear between playback and commit, do not accept a new
    # observation merely because a client asks to Continue.
    missing,missing_url=new_room()
    original.unlink()
    try:
        missing_result=a.post(missing_url+"/events",json={"event_id":str(uuid4()),"activity_id":missing["phase"],"kind":"continue"})
        assert missing_result.status_code==200 and missing_result.json()["phase"]=="done"
        assert missing_result.json()["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    finally:
        original.write_bytes(data)
    # Reproduce a room paused after a historical skip, as if the old domain
    # transition had been used. Do not mutate the saved evidence afterwards.
    import store
    original_transition=store.transition
    def legacy_transition(draft,phase,event,**kwargs):
        return original_transition(draft,phase,event,allow_legacy=kwargs.get("allow_legacy",False))
    legacy,legacy_url=new_room()
    with monkeypatch.context() as old:
        old.setattr(store,"transition",legacy_transition)
        old_skip=a.post(legacy_url+"/events",json={"event_id":str(uuid4()),"activity_id":legacy["phase"],"kind":"media_skip"})
        assert old_skip.json()["phase"]=="w-caption-check"
    restored=a.get(legacy_url).json()
    assert restored["caption_source_missing"] and restored["activity"]["options"]==[] and restored["activity"]["prompt"] is None
    assert restored["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    # Legacy skipped-source rooms must not even mint a private choice ticket.
    import private_speech
    from fastapi import HTTPException
    from family import COOKIE
    with database.transaction() as conn:
        owner=conn.execute("SELECT family_id FROM learners WHERE id=%s",(learner,)).fetchone()["family_id"]
        conn.execute("UPDATE learners SET private_choice_speech_consent=true WHERE id=%s",(learner,))
    with pytest.raises(HTTPException) as denied:
        private_speech.issue_ticket(database,legacy["session_id"],"w-caption-check",owner,a.cookies.get(COOKIE),choice=True)
    assert denied.value.status_code==403
    # Even a valid choice-a (the correct answer) sent by a stale client is
    # not accepted as correct/incorrect when the source was never observed.
    stale=a.post(legacy_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-caption-check","kind":"picture","choice":"choice-a"})
    assert stale.status_code==200 and stale.json()["phase"]=="done"
    assert stale.json()["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"},
                                     {"stage":"w-caption-check","result":"caption_unverified"}]
    assert "caption_review" not in stale.json()
    assert not a.get(f"/api/family/learners/{learner}/progress").json()["competencies"]
    # Existing committed historical outcomes are not rewritten. Only the
    # next response under the new gate remains unverified.
    legacy2,legacy2_url=new_room()
    with monkeypatch.context() as old:
        old.setattr(store,"transition",legacy_transition)
        assert a.post(legacy2_url+"/events",json={"event_id":str(uuid4()),"activity_id":legacy2["phase"],"kind":"media_skip"}).json()["phase"]=="w-caption-check"
        prior_id=str(uuid4())
        prior=a.post(legacy2_url+"/events",json={"event_id":prior_id,"activity_id":"w-caption-check","kind":"picture","choice":"choice-b"})
        assert prior.json()["phase"]=="w-caption-homework"
    historical=a.get(legacy2_url).json()
    assert historical["caption_source_missing"] and historical["evidence"][-1]["result"]=="comprehension_other"
    assert "caption_review" not in historical and historical["feedback"] is None
    repaired=a.post(legacy2_url+"/events",json={"event_id":str(uuid4()),"activity_id":"w-caption-homework","kind":"media_skip"})
    assert repaired.status_code==200 and repaired.json()["phase"]=="done"
    assert [e["result"] for e in repaired.json()["evidence"]]==["media_unavailable","comprehension_other","caption_unverified"]
    assert not a.get(f"/api/family/learners/{learner}/progress").json()["competencies"]

    # The remaining due retake is focused on A; B is independent.
    due=a.get(path+"/progress").json()["reviews"][0]["id"]
    with database.transaction() as db:
        db.execute("UPDATE learner_reviews SET due_at=now() WHERE id=%s",(due,))
    room=a.post(path+"/reviews/"+due).json()
    url="/api/classrooms/"+room["session_id"]
    assert "review_coaching" not in room
    room=event(room,"continue")
    assert room["review_guidance"]["current_focus"] and "review_coaching" not in room
    assert "caption_review" not in room
    attempt={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":"picture","choice":"choice-b"}
    room=a.post(url+"/events",json=attempt).json()
    assert room["phase"]=="w-caption-homework" and not room["review_guidance"]["current_focus"]
    assert room["review_coaching"]=={"stage":"w-caption-check","kind":"timed"}
    assert room["caption_review"]==track["cues"][0]
    assert a.get(url).json()==room and a.post(url+"/events",json=attempt).json()==room
    assert b.get(url).status_code==404
    original.unlink()
    try:
        missing=a.get(url).json()
        assert missing["review_coaching"]=={"stage":"w-caption-check","kind":"unavailable"}
        assert "caption_review" not in missing and missing["evidence"]==room["evidence"]
    finally:
        original.write_bytes(data)
    assert a.get(url).json()==room
    room=event(room,"picture","choice-a")
    assert room["phase"]=="done" and "review_coaching" not in room
    assert room["caption_review"]==track["cues"][1]
