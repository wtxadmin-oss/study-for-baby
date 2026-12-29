"""Reviewed multi-cue lessons retain source, order and independent evidence."""
from uuid import uuid4
from fastapi import HTTPException
import pytest
from test_main import database
from test_family_library import guardian_client
from test_family_caption import caption_fixture
from authoring_queue import AuthoringQueue
from family_authoring import prepare_family
from family_caption import CaptionBrief,teaching_cues
from family_transcript import TranscriptBrief,reviewed_transcript


def test_multicue_caption_review_and_independent_checks(database,monkeypatch,tmp_path):
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    a,b=guardian_client(database),guardian_client(database)
    root="/api/family/library/media"
    clip=caption_fixture(tmp_path,extended=True)
    mid=a.post(root,files={"file":("synthetic.webm",clip.read_bytes(),"video/webm")}).json()["id"]
    url=root+"/"+mid
    track=a.post(url+"/captions",json={"confirm":True,"track":1}).json()
    assert len(track["cues"])==5
    q={x["cue_index"]:x for x in track["suggestions"]}
    # Submit the primary check later in the source, plus earlier question;
    # published order must follow original timeline, not request/JSON order.
    body={"request_id":str(uuid4()),"media_sha":track["media_sha"],"track":1,"track_sha":track["track_sha"],
        "understanding":q[2],"homework":q[4],"additional_checks":[q[0]],"additional_teaching_cues":[1],"confirm_reviewed":True}
    endpoint=url+"/caption-authoring-jobs"
    assert b.post(endpoint,json=body).status_code==404
    for change in ({"additional_teaching_cues":[1,1]},{"additional_teaching_cues":[2]},
                   {"additional_teaching_cues":[199]},{"additional_teaching_cues":[True]},
                   {"additional_checks":[q[2]]},{"additional_checks":[{**q[0],"correct":"unseen"}]},
                   {"additional_checks":[{**q[0],"question":q[2]["question"]}]}):
        assert a.post(endpoint,json={**body,**change}).status_code==422,change
    assert a.post(endpoint,json=body).status_code==202
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False);prepared=prepare_family(job["request"])
    assert [s["id"] for s in prepared["draft"]["workflow"]]==[
        "w-original-media","w-caption-check-1","w-caption-check","w-caption-homework"]
    assert [c["index"] for c in teaching_cues(prepared["source"])]==[0,1,2,4]
    assert prepared["source"]["extra_teaching_cues"]==[track["cues"][1]]
    assert "garden" not in str(prepared["source"])
    queue.succeed(job,prepared,[])
    # A queued worker may not substitute the extra reviewed teaching text.
    from copy import deepcopy
    from psycopg.types.json import Jsonb
    forged=deepcopy(prepared)
    forged["source"]["extra_teaching_cues"][0]["text"]="Unreviewed replacement."
    with database.transaction() as db:
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(forged),job["id"]))
    assert a.post("/api/family/authoring-jobs/"+body["request_id"]+"/approve").status_code==409
    with database.transaction() as db:
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(prepared),job["id"]))
    course=a.post("/api/family/authoring-jobs/"+body["request_id"]+"/approve")
    assert course.status_code==200,course.text
    learner=a.post("/api/family/learners",json={"label":"Synthetic learner","consent":True}).json()["id"]
    def start():
        response=a.post(f"/api/family/learners/{learner}/classrooms",json={"course_id":course.json()["course_id"]})
        assert response.status_code==201,response.text
        return response.json()
    def attempt(room,kind,choice=None):
        payload={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        response=a.post("/api/classrooms/"+room["session_id"]+"/events",json=payload)
        assert response.status_code==200,response.text
        return response.json()
    room=start()
    assert [c["index"] for c in room["caption_teaching"]]==[0,1,2,4]
    assert "garden" not in str(room) and "caption_review" not in room
    entered=attempt(room,"continue")
    assert entered["phase"]=="w-caption-check-1" and "caption_teaching" not in entered
    assert "The sun is shining." not in str(entered)
    first=attempt(entered,"picture","choice-b")
    assert first["phase"]=="w-caption-check" and first["caption_review"]==track["cues"][0]
    second=attempt(first,"picture","choice-a")
    assert second["caption_review"]==track["cues"][2] and second["phase"]=="w-caption-homework"
    restored=a.get("/api/classrooms/"+second["session_id"]).json()
    assert restored==second
    done=attempt(restored,"picture","choice-a")
    assert done["phase"]=="done" and done["caption_review"]==track["cues"][4]
    assert [e["result"] for e in done["evidence"]]==["media_viewed","comprehension_other","comprehension_correct","exercise_correct"]
    skipped=attempt(start(),"media_skip")
    assert skipped["phase"]=="done" and skipped["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]


def test_multicue_transcript_correction_and_bounds():
    raw=["The book is on the cable.","The sun is shining.","This is a red car.","The unselected sentence.","The ball is under the chair."]
    draft={"track":{"index":0},"track_sha":"a"*64,"cues":[{"index":i,"start_ms":i*2000,"end_ms":i*2000+1000,"text":v} for i,v in enumerate(raw)]}
    def q(i,question,correct,alternate):return {"cue_index":i,"question":question,"correct":correct,"alternate":alternate}
    body={"request_id":str(uuid4()),"receipt":"a"*30,"confirm_reviewed":True,
        "understanding":q(0,"Where is the book?","table","cable"),"homework":q(4,"Where is the ball?","chair","table"),
        "additional_checks":[q(2,"What color is the car?","red","blue")],
        "additional_teaching_cues":[1],"corrections":[{"cue_index":0,"text":"The book is on the table."},
                                                     {"cue_index":1,"text":"The sun is shining brightly."}]}
    checks,audit=reviewed_transcript(TranscriptBrief.model_validate(body),draft,"b"*64)
    assert set(audit)=={"w-caption-check","w-caption-check-1","w-caption-homework","cue-1"}
    assert audit["cue-1"]["original"]==draft["cues"][1]
    assert audit["cue-1"]["reviewed"]=={**draft["cues"][1],"text":"The sun is shining brightly."}
    assert checks["w-caption-check"]["cue"]["text"]=="The book is on the table."
    assert "unselected" not in str(audit) and draft["cues"][0]["text"]==raw[0]
    from pydantic import ValidationError
    for change in ({"corrections":[{"cue_index":3,"text":"not selected"}]},
                   {"additional_teaching_cues":[1,1]},
                   {"additional_teaching_cues":list(range(5,15))},
                   {"additional_checks":[body["additional_checks"][0]]*7}):
        with pytest.raises(ValidationError):TranscriptBrief.model_validate({**body,**change})
    with pytest.raises(HTTPException) as error:
        reviewed_transcript(TranscriptBrief.model_validate({**body,"additional_teaching_cues":[199],"corrections":body["corrections"][:1]}),draft,"b"*64)
    assert getattr(error.value,"status_code",None)==422


def multi_speech(tmp_path):
    """Four synthetic spoken sentences separated by silence, no real child."""
    import subprocess,wave
    sentences=["The book is on the table.","The sun is shining brightly.",
               "The dog is near the window.","The ball is under the chair."]
    output=tmp_path/"multi-speech.wav"
    with wave.open(str(output),"wb") as raw:
        raw.setparams((1,2,16000,0,"NONE","not compressed"))
        for i,sentence in enumerate(sentences):
            path=tmp_path/f"cue-{i}.wav"
            subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",
                f"flite=text='{sentence}':voice=slt","-af","atempo=0.85",
                "-ac","1","-ar","16000","-c:a","pcm_s16le",str(path)],check=True,timeout=15)
            with wave.open(str(path),"rb") as reader:
                raw.writeframes(reader.readframes(reader.getnframes()))
            if i!=len(sentences)-1:raw.writeframes(b"\0"*16000*2*3)
    return output


@pytest.mark.skipif(__import__("os").getenv("SFB_REAL_LOCAL_ASR")!="1",reason="Explicit verified local ASR dependency required")
def test_actual_multicue_asr_private_course(database,monkeypatch,tmp_path):
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    a,b=guardian_client(database),guardian_client(database)
    speech=multi_speech(tmp_path)
    root="/api/family/library/media"
    mid=a.post(root,files={"file":("speech.wav",speech.read_bytes(),"audio/wav")}).json()["id"]
    url=root+"/"+mid
    response=a.post(url+"/transcriptions",json={"confirm":True,"track":0})
    assert response.status_code==200,response.text
    draft=response.json()
    assert len(draft["cues"])>=4,draft["cues"]
    def cue(word):
        return next(c for c in draft["cues"] if word in c["text"].lower())
    first,sun,dog,last=(cue(word) for word in ("table","sun","window","chair"))
    def q(c,question,answer,alternate):return {"cue_index":c["index"],"question":question,"correct":answer,"alternate":alternate}
    body={"request_id":str(uuid4()),"receipt":draft["receipt"],"confirm_reviewed":True,
        "understanding":q(first,"Where is the book?","table","desk"),
        "homework":q(last,"Where is the ball?","chair","desk"),
        "additional_checks":[q(dog,"Where is the dog?","window","door")],
        "additional_teaching_cues":[sun["index"]],
        "corrections":[{"cue_index":sun["index"],"text":"The sun is shining brightly!"}]}
    endpoint=url+"/transcript-authoring-jobs"
    assert b.post(endpoint,json=body).status_code==404
    result=a.post(endpoint,json=body);assert result.status_code==202,result.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False);prepared=prepare_family(job["request"])
    audit=prepared["source"]["transcript_review_audit"][f"cue-{sun['index']}"]
    assert audit["original"]==sun and audit["reviewed"]["text"]=="The sun is shining brightly!" and audit["status"]=="guardian_corrected"
    assert len(teaching_cues(prepared["source"]))==4
    queue.succeed(job,prepared,[])
    # A queued worker may not substitute the extra reviewed teaching text.
    from copy import deepcopy
    from psycopg.types.json import Jsonb
    forged=deepcopy(prepared)
    forged["source"]["extra_teaching_cues"][0]["text"]="Unreviewed replacement."
    with database.transaction() as db:
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(forged),job["id"]))
    assert a.post("/api/family/authoring-jobs/"+body["request_id"]+"/approve").status_code==409
    with database.transaction() as db:
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(prepared),job["id"]))
    course=a.post("/api/family/authoring-jobs/"+body["request_id"]+"/approve")
    assert course.status_code==200,course.text
    learner=a.post("/api/family/learners",json={"label":"Synthetic audio learner","consent":True}).json()["id"]
    room=a.post(f"/api/family/learners/{learner}/classrooms",json={"course_id":course.json()["course_id"]}).json()
    assert room["caption_teaching"]==teaching_cues(prepared["source"])
    assert "transcript_review_audit" not in room
    assert room["narration_local_only"]
    for kind,choice in [("continue",None),("picture","choice-a"),("picture","choice-a"),("picture","choice-a")]:
        payload={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        r=a.post("/api/classrooms/"+room["session_id"]+"/events",json=payload);assert r.status_code==200,r.text
        room=r.json()
        assert "caption_teaching" not in room
    assert room["phase"]=="done"
    assert [e["result"] for e in room["evidence"]]==["media_viewed","comprehension_correct","comprehension_correct","exercise_correct"]
