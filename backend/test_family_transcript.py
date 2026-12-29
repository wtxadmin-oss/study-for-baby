"""Offline transcript boundary, including optional real whisper.cpp acceptance."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4
import wave

import pytest
from fastapi import HTTPException
from test_main import database
from test_family_library import guardian_client
import family_transcript as asr
import family_authoring
import family_narration
from authoring_queue import AuthoringQueue


def silent_wav():
    raw=io.BytesIO()
    with wave.open(raw,"wb") as out:
        out.setparams((1,2,16000,0,"NONE","not compressed"))
        out.writeframes(b"\0"*32000)
    return raw.getvalue()


def synthetic_speech(tmp_path):
    """Two original synthetic spoken instructions, not a real learner."""
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required.")
    source=tmp_path/"speech.wav"
    subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","flite=text='The book is on the table.':voice=slt",
        "-f","lavfi","-i","anullsrc=r=16000:cl=mono","-f","lavfi","-i","flite=text='The ball is under the chair.':voice=slt",
        "-filter_complex","[0:a]aresample=16000,atempo=0.85[a];[1:a]atrim=duration=3[b];[2:a]aresample=16000,atempo=0.85[c];[a][b][c]concat=n=3:v=0:a=1[out]",
        "-map","[out]","-ac","1","-ar","16000","-c:a","pcm_s16le",str(source)],check=True,timeout=20)
    return source


def long_speech(tmp_path):
    """Synthetic original at 95 s with outside-window nonzero samples."""
    short=synthetic_speech(tmp_path)
    outpath=tmp_path/"long-speech.wav"
    with wave.open(str(short),"rb") as source, wave.open(str(outpath),"wb") as out:
        out.setparams((1,2,16000,0,"NONE","not compressed"))
        out.writeframes(b"\x01\x20"*16000*95)
        out.writeframes(source.readframes(source.getnframes()))
        # silence before the clip's requested end, then another nonzero region
        out.writeframes(b"\0"*16000*2*2)
        out.writeframes(b"\x01\x20"*16000*8)
    return outpath


def test_selected_window_exact_pcm_and_delayed_audio(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required.")
    source=tmp_path/"long.wav"
    with wave.open(str(source),"wb") as out:
        out.setparams((1,2,16000,0,"NONE","not compressed"))
        out.writeframes(b"\x01\x20"*16000*100+b"\x00\x40"*16000*4+b"\x02\x10"*16000*6)
    track,pcm,duration,offset,total=asr.decode_audio(source,"audio/wav",0,(100000,104000))
    assert (duration,offset,total)==(4000,100000,110000)
    assert pcm==b"\x00\x40"*16000*4
    for window in [None,(0,91000),(100000,111000),(5,5),(109990,110000)]:
        with pytest.raises(HTTPException) as fail:
            asr.decode_audio(source,"audio/wav",0,window)
        assert fail.value.status_code==422
    # Actual WebM audio begins 100 seconds after its video. No shift to
    # zero and no padding from the beginning of the hour-long source.
    video=tmp_path/"late.webm"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=blue:s=160x120:r=5:d=110",
        "-itsoffset","100","-f","lavfi","-i","sine=frequency=500:duration=5:sample_rate=16000",
        "-c:v","libvpx","-c:a","libopus","-threads","1","-shortest",str(video)],check=True,timeout=20)
    _,pcm,duration,offset,total=asr.decode_audio(video,"video/webm",1,(99000,105000))
    assert offset==99000 and duration==6000 and total>=105000
    assert not any(pcm[:16000*2*9//10]) and any(pcm[32000:64000])
    # Strict request shape, including half-specified, fractional, and boolean boundaries.
    from pydantic import ValidationError
    for bounds in [{"start_ms":100},{"end_ms":100},{"start_ms":1.5,"end_ms":200},
                   {"start_ms":True,"end_ms":200},{"start_ms":100,"end_ms":90200}]:
        with pytest.raises(ValidationError):
            asr.TranscribeRequest(confirm=True,track=0,**bounds)


def test_transcript_parser_and_receipt(monkeypatch):
    raw=json.dumps({"transcription":[
        {"offsets":{"from":0,"to":2000},"text":" The book is on the table "},
        {"offsets":{"from":3000,"to":3200},"text":"[BLANK_AUDIO]"},
        {"offsets":{"from":4980,"to":6980},"text":"The ball is under the chair"}]}).encode()
    cues=asr.parse_whisper(raw,7105,100)
    assert [(c["start_ms"],c["end_ms"]) for c in cues]==[(100,2100),(5080,7080)]
    bad=json.dumps({"transcription":[{"offsets":{"from":0,"to":9000},"text":"bad"}]}).encode()
    with pytest.raises(HTTPException):
        asr.parse_whisper(bad,7105)
    fid,mid=uuid4(),uuid4()
    payload={"family_id":str(fid),"media_id":str(mid),"expires_at":2000,"draft":{"cues":cues}}
    monkeypatch.setattr(asr.time,"time",lambda:1000)
    receipt=asr.issue_receipt(payload,"synthetic-secret")
    assert asr.read_receipt(receipt,"synthetic-secret",fid,mid)==payload
    for value,owner,asset in [(receipt,uuid4(),mid),(receipt,fid,uuid4()),("A"+receipt[1:],fid,mid)]:
        with pytest.raises(HTTPException) as fail:
            asr.read_receipt(value,"synthetic-secret",owner,asset)
        assert fail.value.status_code==404
    monkeypatch.setattr(asr.time,"time",lambda:2001)
    with pytest.raises(HTTPException) as fail:
        asr.read_receipt(receipt,"synthetic-secret",fid,mid)
    assert fail.value.status_code==409


def test_reviewed_transcript_correction_is_selected_and_preserves_original():
    from pydantic import ValidationError
    draft={"track":{"index":0},"track_sha":"a"*64,"cues":[
        {"index":0,"start_ms":95000,"end_ms":97000,"text":"The book is on the cable."},
        {"index":1,"start_ms":99000,"end_ms":101000,"text":"The ball is under the chair."},
        {"index":2,"start_ms":101000,"end_ms":102000,"text":"Other."}]}
    body={"request_id":str(uuid4()),"receipt":"a"*30,"confirm_reviewed":True,
        "understanding":{"cue_index":0,"question":"Where is the book?","correct":"table","alternate":"cable"},
        "homework":{"cue_index":1,"question":"Where is the ball?","correct":"chair","alternate":"desk"}}
    with pytest.raises(HTTPException):
        asr.reviewed_transcript(asr.TranscriptBrief.model_validate(body),draft,"b"*64)
    good={**body,"corrections":[{"cue_index":0,"text":"The book is on the table."}]}
    checks,audit=asr.reviewed_transcript(asr.TranscriptBrief.model_validate(good),draft,"b"*64)
    assert checks["w-caption-check"]["cue"]=={"index":0,"start_ms":95000,"end_ms":97000,"text":"The book is on the table."}
    assert audit["w-caption-check"]=={"original":draft["cues"][0],"reviewed":checks["w-caption-check"]["cue"],"status":"guardian_corrected"}
    assert audit["w-caption-homework"]["status"]=="guardian_confirmed"
    assert draft["cues"][0]["text"]=="The book is on the cable."
    for corrections in ([{"cue_index":2,"text":"No."}],
        [{"cue_index":0,"text":"A."},{"cue_index":0,"text":"B."}],
        [{"cue_index":0,"text":"A.","start_ms":0}], [{"cue_index":True,"text":"A."}],
        [{"cue_index":0,"text":"   "}],[{"cue_index":0,"text":"<b>word</b>"}],
        [{"cue_index":0,"text":"x"*601}]):
        with pytest.raises(ValidationError):
            asr.TranscriptBrief.model_validate({**body,"corrections":corrections})
    with pytest.raises(HTTPException):
        asr.reviewed_transcript(asr.TranscriptBrief.model_validate({**good,
            "understanding":{**body["understanding"],"correct":"cable","alternate":"table"}}),draft,"b"*64)


def test_local_asr_default_off_and_no_signal(tmp_path,monkeypatch):
    monkeypatch.delenv("STUDY_LOCAL_ASR_ENABLED",raising=False)
    assert asr.configuration() is None
    monkeypatch.setenv("STUDY_LOCAL_ASR_ENABLED","1")
    monkeypatch.setenv("STUDY_PILOT_MODE","1")
    assert asr.configuration() is None
    if not shutil.which("ffmpeg"):
        pytest.skip("FFmpeg required.")
    path=tmp_path/"silent.wav";path.write_bytes(silent_wav())
    # No executable process is started for exact-zero samples.
    dummy=tmp_path/"fixture";dummy.write_bytes(b"not an executable")
    sha=hashlib.sha256(dummy.read_bytes()).hexdigest()
    result=asr.transcribe(path,"audio/wav",0,((dummy,sha),(dummy,sha),"synthetic"))
    assert result["transcript_status"]=="no_signal" and not result["cues"]
    with pytest.raises(HTTPException) as fail:
        asr.transcribe(path,"audio/wav",0,((dummy,"f"*64),(dummy,sha),"synthetic"))
    assert fail.value.status_code==503


@pytest.mark.skipif(os.getenv("SFB_REAL_LOCAL_ASR")!="1",reason="Explicit verified local ASR dependency required")
def test_real_offline_transcript_family_course(database,monkeypatch,tmp_path):
    cfg=asr.configuration()
    assert cfg, "configure pinned executable and model"
    storage=tmp_path/"owned"
    if os.name=="nt" and storage.drive.lower()!="e:":
        storage=Path("E:/study-for-baby-knowledge")/("transcript-test-"+uuid4().hex)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(storage))
    source=synthetic_speech(tmp_path)
    # Actual model output on both audio and video, not a stub.
    audio=asr.transcribe(source,"audio/wav",0,cfg)
    assert len(audio["cues"])>=2,audio
    assert "book" in audio["cues"][0]["text"].lower()
    assert any("chair" in c["text"].lower() for c in audio["cues"]),audio
    video=tmp_path/"speech.webm"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=c=blue:s=160x120:r=5",
        "-i",str(source),"-c:v","libvpx","-c:a","libopus","-threads","1","-shortest",str(video)],check=True,timeout=20)
    from family_media_analysis import analyze
    tracks=analyze(video,"video/webm")
    assert tracks["caption_tracks"]==[] and tracks["audio_tracks"]
    rendered=asr.transcribe(video,"video/webm",tracks["audio_tracks"][0]["index"],cfg)
    assert rendered["transcript_status"]=="draft" and "book" in " ".join(c["text"].lower() for c in rendered["cues"])
    a,b=guardian_client(database),guardian_client(database)
    root="/api/family/library/media"
    mid=a.post(root,files={"file":("speech.wav",source.read_bytes(),"audio/wav")}).json()["id"]
    route=root+"/"+mid
    assert b.post(route+"/transcriptions",json={"confirm":True,"track":0}).status_code==404
    assert a.post(route+"/transcriptions",json={"confirm":False,"track":0}).status_code==422
    assert a.post(route+"/transcriptions",json={"confirm":True,"track":1}).status_code==422
    response=a.post(route+"/transcriptions",json={"confirm":True,"track":0})
    assert response.status_code==200,response.text
    draft=response.json()
    assert draft["receipt"] and draft["track_sha"] and len(draft["suggestions"])>=2
    assert "no-store" in response.headers["cache-control"]
    # No raw derived WAV or JSON persists under private family storage.
    assert sum(p.is_file() for p in storage.rglob("*"))==1
    def forbidden(*args,**kw):
        raise AssertionError("Private transcript must not enter any drafting or TTS provider/cache")
    monkeypatch.setattr(family_authoring,"request_family_plan",forbidden)
    monkeypatch.setattr(family_narration,"prepare_narration",forbidden)
    monkeypatch.setattr(family_narration,"_path",forbidden)
    body={"request_id":str(uuid4()),"receipt":draft["receipt"],"understanding":draft["suggestions"][0],
          "homework":draft["suggestions"][-1],"confirm_reviewed":True}
    endpoint=route+"/transcript-authoring-jobs"
    assert b.post(endpoint,json=body).status_code==404
    assert a.post(endpoint,json={**body,"receipt":"A"+body["receipt"][1:]}).status_code==404
    assert a.post(endpoint,json={**body,"homework":body["understanding"]}).status_code==422
    assert a.post(endpoint,json={**body,"understanding":{**body["understanding"],"correct":"unseenplanet"}}).status_code==422
    original=next(p for p in storage.rglob("*") if p.is_file())
    data=original.read_bytes();original.write_bytes(data[:-1]+bytes([data[-1]^1]))
    try:
        assert a.post(endpoint,json=body).status_code==409
    finally:
        original.write_bytes(data)
    corrected=draft["cues"][0]["text"].rstrip(".").capitalize()+"."
    body["corrections"]=[{"cue_index":draft["cues"][0]["index"],"text":corrected}]
    assert a.post(endpoint,json={**body,"corrections":[{"cue_index":0,"text":"This is unrelated."}]}).status_code==422
    queued=a.post(endpoint,json=body);assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    prepared=family_authoring.prepare_family(job["request"])
    assert prepared["source"]["transcript_engine"]["name"]=="whisper.cpp"
    assert "caption_track" not in prepared["source"]
    audit=prepared["source"]["transcript_review_audit"]["w-caption-check"]
    assert audit["original"]==draft["cues"][0] and audit["reviewed"]["text"]==corrected
    assert audit["status"]=="guardian_corrected"
    assert prepared["draft"]["workflow"][1]["prompt"]==body["understanding"]["question"]
    queue.succeed(job,prepared,[])
    # A worker result that diverges from the reviewed source cannot publish.
    from psycopg.types.json import Jsonb
    broken={**prepared,"source":{**prepared["source"],"transcript_review_audit":{}}}
    with database.transaction() as db:
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(broken),job["id"]))
    assert a.post("/api/family/authoring-jobs/"+body["request_id"]+"/approve").status_code==409
    with database.transaction() as db:
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(prepared),job["id"]))
    assert b.get("/api/family/authoring-jobs/"+body["request_id"]).status_code==404
    published=a.post("/api/family/authoring-jobs/"+body["request_id"]+"/approve")
    assert published.status_code==200,published.text
    learner=a.post("/api/family/learners",json={"label":"Synthetic ASR learner","consent":True}).json()["id"]
    course=published.json()["course_id"]
    room=a.post(f"/api/family/learners/{learner}/classrooms",json={"course_id":course}).json()
    url="/api/classrooms/"+room["session_id"]
    assert room["timed_source_kind"]=="transcript" and room["narration_local_only"] is True
    assert [c["text"] for c in room["caption_teaching"]]==[corrected,draft["cues"][-1]["text"]]
    assert "transcript_review_audit" not in room
    newer={**body,"request_id":str(uuid4()),"corrections":[{"cue_index":0,"text":corrected.lower()}]}
    assert a.post(endpoint,json=newer).status_code==202
    pending=queue.claim(allow_model=False)
    queue.succeed(pending,family_authoring.prepare_family(pending["request"]),[])
    assert a.post("/api/family/authoring-jobs/"+newer["request_id"]+"/approve").status_code==200
    assert a.get(url).json()["caption_teaching"]==room["caption_teaching"]
    first=a.post(url+"/events",json={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":"continue"}).json()
    assert first["activity"]["kind"]=="comprehension" and "caption_teaching" not in first and "caption_review" not in first
    assert a.get(url+"/narration/"+first["phase"]).status_code==404
    next_room=a.post(url+"/events",json={"event_id":str(uuid4()),"activity_id":first["phase"],"kind":"picture","choice":"choice-a"}).json()
    assert next_room["caption_review"]["text"]==corrected
    done=a.post(url+"/events",json={"event_id":str(uuid4()),"activity_id":next_room["phase"],"kind":"picture","choice":"choice-b"}).json()
    assert done["phase"]=="done" and done["caption_review"]["text"]==draft["cues"][-1]["text"]
    assert [e["result"] for e in done["evidence"]]==["media_viewed","comprehension_correct","exercise_other"]
    skipped=a.post(f"/api/family/learners/{learner}/classrooms",json={"course_id":course}).json()
    result=a.post("/api/classrooms/"+skipped["session_id"]+"/events",json={"event_id":str(uuid4()),"activity_id":skipped["phase"],"kind":"media_skip"}).json()
    assert result["phase"]=="done" and result["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    assert not a.get(f"/api/family/learners/{learner}/progress").json()["competencies"]


@pytest.mark.skipif(os.getenv("SFB_REAL_LOCAL_ASR")!="1",reason="Explicit verified local ASR dependency required")
def test_long_selected_window_family_course(database,monkeypatch,tmp_path):
    assert asr.configuration()
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    source=long_speech(tmp_path)
    a,b=guardian_client(database),guardian_client(database)
    root="/api/family/library/media"
    mid=a.post(root,files={"file":("long.wav",source.read_bytes(),"audio/wav")}).json()["id"]
    route=root+"/"+mid
    request={"confirm":True,"track":0,"start_ms":95000,"end_ms":103000}
    assert a.post(route+"/transcriptions",json={"confirm":True,"track":0}).status_code==422
    assert b.post(route+"/transcriptions",json=request).status_code==404
    assert a.post(route+"/transcriptions",json={**request,"end_ms":115000}).status_code==422
    result=a.post(route+"/transcriptions",json=request)
    assert result.status_code==200,result.text
    draft=result.json()
    assert draft["selected_window"]=={"start_ms":95000,"end_ms":103000}
    assert draft["duration_ms"]>110000 and draft["audio_ms"]==8000 and draft["offset_ms"]==95000
    assert draft["coverage_kind"]=="local_ASR_selected_window_draft"
    assert len(draft["suggestions"])>=2,draft
    assert all(95000<=c["start_ms"]<c["end_ms"]<=103000 for c in draft["cues"])
    assert "book" in draft["cues"][0]["text"].lower() and "chair" in draft["cues"][-1]["text"].lower()
    body={"request_id":str(uuid4()),"receipt":draft["receipt"],"understanding":draft["suggestions"][0],
          "homework":draft["suggestions"][-1],"confirm_reviewed":True}
    endpoint=route+"/transcript-authoring-jobs"
    assert a.post(endpoint,json={**body,"start_ms":0}).status_code==422
    assert a.post(endpoint,json=body).status_code==202
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    prepared=family_authoring.prepare_family(job["request"])
    assert prepared["source"]["transcript_window"]==draft["selected_window"]
    queue.succeed(job,prepared,[])
    published=a.post("/api/family/authoring-jobs/"+body["request_id"]+"/approve")
    assert published.status_code==200,published.text
    learner=a.post("/api/family/learners",json={"label":"Synthetic long ASR learner","consent":True}).json()["id"]
    course=published.json()["course_id"]
    room=a.post(f"/api/family/learners/{learner}/classrooms",json={"course_id":course}).json()
    assert room["transcript_window"]==draft["selected_window"]
    assert room["caption_teaching"][0]["start_ms"]>=95000
    url="/api/classrooms/"+room["session_id"]
    first=a.post(url+"/events",json={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":"continue"}).json()
    assert "transcript_window" not in first and "caption_teaching" not in first
    result=a.post(url+"/events",json={"event_id":str(uuid4()),"activity_id":first["phase"],"kind":"picture","choice":"choice-a"}).json()
    assert result["caption_review"]["start_ms"]>=95000
