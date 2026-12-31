"""Independently signed selected tracks, actual local Whisper and exact replay."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import subprocess
from uuid import uuid4
import wave

import pytest
from fastapi import HTTPException
from test_main import database
from test_family_library import guardian_client
import family_transcript as asr
from authoring_queue import AuthoringQueue
import family_authoring
import family_narration


def original_windows(tmp_path):
    """Use the project's existing original Momo English clips, not a child."""
    assets=Path(__file__).resolve().parents[1]/"frontend/public/audio"
    output=tmp_path/"selected-windows.wav"
    def pcm(name):
        data=subprocess.check_output(["ffmpeg","-v","error","-i",str(assets/name),"-ac","1","-ar","16000","-f","s16le","pipe:1"],timeout=20)
        assert 0<len(data)<16000*2*5
        return data+b"\0"*(16000*2*5-len(data))
    with wave.open(str(output),"wb") as out:
        out.setparams((1,2,16000,0,"NONE","not compressed"))
        out.writeframes(pcm("this-is-a-ball-v1.mp3"))
        out.writeframes(pcm("momo-greeting-v1.mp3"))  # omitted speech
        out.writeframes(b"\0"*16000*2*85)
        out.writeframes(pcm("this-is-red-v1.mp3"))
    return output


def test_combine_window_validates_authored_boundaries():
    engine={"executable_sha":"a"*64,"model_sha":"b"*64}
    cfg=((None,"a"*64),(None,"b"*64),"synthetic")
    def draft(start,end,word):
        return {"media_sha":"c"*64,"draft":{"track":{"index":1},"duration_ms":300000,"engine":engine,
            "selected_window":{"start_ms":start,"end_ms":end},"offset_ms":start,"audio_ms":end-start,
            "pcm_sha":"d"*64,"track_sha":"e"*64,"transcript_status":"draft",
            "cues":[{"index":0,"start_ms":start,"end_ms":start+100,"text":word}]}}
    first,second=draft(0,5000,"one"),draft(95000,100000,"two")
    combined=asr.combine_windows([second,first],cfg)
    assert [c["index"] for c in combined["cues"]]==[0,1] and combined["audio_ms"]==10000
    assert [w["start_ms"] for w in combined["selected_windows"]]==[0,95000]
    for values in ([first,first],[first,draft(4000,9000,"overlap")],
                   [draft(0,90000,"one"),draft(90000,180000,"two"),draft(180000,180100,"three")]):
        with pytest.raises(HTTPException) as fail:asr.combine_windows(values,cfg)
        assert fail.value.status_code==422
    for change in ({"media_sha":"f"*64},{"draft":{**second["draft"],"track":{"index":0}}}):
        with pytest.raises(HTTPException) as fail:asr.combine_windows([first,{**second,**change}],cfg)
        assert fail.value.status_code==409
    with pytest.raises(HTTPException):
        asr.combine_windows([first,{**second,"draft":{**second["draft"],"audio_ms":4000}}],cfg)


def test_exact_replay_does_not_use_default_video_audio_track(tmp_path):
    import shutil
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("FFmpeg required.")
    path=tmp_path/"two-tracks.webm"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=128x96:r=5:d=5",
        "-f","lavfi","-i","sine=frequency=300:duration=5:sample_rate=16000",
        "-f","lavfi","-i","sine=frequency=700:duration=5:sample_rate=16000",
        "-map","0:v","-map","1:a","-map","2:a","-c:v","libvpx","-c:a","libopus",
        "-threads","1",str(path)],check=True,timeout=20)
    window=(1000,3000)
    _,selected,ms,offset,_=asr.decode_audio(path,"video/webm",2,window)
    _,default,_,_,_=asr.decode_audio(path,"video/webm",1,window)
    assert selected!=default and ms==2000 and offset==1000
    pin={"start_ms":1000,"end_ms":3000,"audio_ms":ms,"pcm_sha":sha256(selected).hexdigest()}
    with wave.open(BytesIO(asr.exact_segment(path,"video/webm",2,pin)),"rb") as wav:
        assert wav.readframes(wav.getnframes())==selected
    with pytest.raises(HTTPException) as fail:
        asr.exact_segment(path,"video/webm",1,pin)
    assert fail.value.status_code==409


@pytest.mark.skipif(os.getenv("SFB_REAL_WINDOW_ASR")!="1",reason="Explicit verified local ASR dependency required")
def test_real_multi_window_course(database,monkeypatch,tmp_path):
    assert asr.configuration()
    storage=tmp_path/"media"
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(storage))
    def forbidden(*args,**kwargs):
        raise AssertionError("Selected speech must not enter a provider.")
    monkeypatch.setattr(family_authoring,"request_family_plan",forbidden)
    monkeypatch.setattr(family_narration,"prepare_narration",forbidden)
    a,b=guardian_client(database),guardian_client(database)
    source=original_windows(tmp_path)
    base="/api/family/library/media"
    uploaded=a.post(base,files={"file":(source.name,source.read_bytes(),"audio/wav")})
    assert uploaded.status_code==201,uploaded.text
    route=base+"/"+uploaded.json()["id"]
    receipts=[]
    for lo,hi in [(0,5000),(95000,100000)]:
        response=a.post(route+"/transcriptions",json={"confirm":True,"track":0,"start_ms":lo,"end_ms":hi})
        assert response.status_code==200,response.text
        draft=response.json()
        assert draft["receipt"],draft
        receipts.append(draft["receipt"])
    endpoint=route+"/combine-transcriptions"
    payload={"confirm":True,"receipts":receipts[::-1]}
    assert b.post(endpoint,json=payload).status_code==404
    assert a.post(endpoint,json={**payload,"receipts":receipts[:1]*2}).status_code==422
    assert a.post(endpoint,json={**payload,"confirm":False}).status_code==422
    assert a.post(endpoint,json={**payload,"receipts":[receipts[0],"A"+receipts[1][1:]]}).status_code==404
    r=a.post(endpoint,json=payload);assert r.status_code==200,r.text
    combined=r.json();assert combined["audio_ms"]==10000
    assert [w["start_ms"] for w in combined["selected_windows"]]==[0,95000]
    assert all(c["end_ms"]<=5000 or c["start_ms"]>=95000 for c in combined["cues"])
    first=next(c for c in combined["cues"] if "ball" in c["text"].lower())
    last=next(c for c in combined["cues"] if "red" in c["text"].lower())
    assert first["start_ms"]<5000 and last["start_ms"]>=95000
    raw=[]
    for i,w in enumerate(combined["selected_windows"]):
        req={"confirm":True,"receipt":combined["receipt"],"index":i}
        response=a.post(route+"/transcription-segment",json=req)
        assert response.status_code==200,response.text
        assert "no-store" in response.headers["cache-control"]
        with wave.open(BytesIO(response.content),"rb") as wav, wave.open(str(source),"rb") as entire:
            pcm=wav.readframes(wav.getnframes())
            entire.setpos(w["start_ms"]*16)
            assert pcm==entire.readframes(5000*16)
            assert sha256(pcm).hexdigest()==w["pcm_sha"]
        raw.append(response.content)
        assert b.post(route+"/transcription-segment",json=req).status_code==404
    def question(c,text,correct,alternate):return {"cue_index":c["index"],"question":text,"correct":correct,"alternate":alternate}
    body={"request_id":str(uuid4()),"receipt":combined["receipt"],"confirm_reviewed":True,
          "understanding":question(first,"What is this?","ball","tree"),"homework":question(last,"What color?","red","green")}
    author=route+"/transcript-authoring-jobs"
    assert b.post(author,json=body).status_code==404
    result=a.post(author,json=body);assert result.status_code==202,result.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    prepared=family_authoring.prepare_family(job["request"])
    assert prepared["source"]["transcript_windows"]==combined["selected_windows"]
    assert "selected_window" not in prepared["source"]
    assert sum(p.is_file() for p in storage.rglob("*"))==1
    queue.succeed(job,prepared,[])
    approve="/api/family/authoring-jobs/"+body["request_id"]+"/approve"
    published=a.post(approve);assert published.status_code==200,published.text
    learner=a.post("/api/family/learners",json={"label":"Synthetic learner","consent":True}).json()["id"]
    def start():
        result=a.post(f"/api/family/learners/{learner}/classrooms",json={"course_id":published.json()["course_id"]})
        assert result.status_code==201,result.text
        return result.json(),"/api/classrooms/"+result.json()["session_id"]
    room,url=start()
    assert room["transcript_windows"]==[{"start_ms":0,"end_ms":5000},{"start_ms":95000,"end_ms":100000}]
    assert a.get(url+"/source-media").status_code==404
    for i,value in enumerate(raw):
        path=url+"/source-transcript-segment/"+str(i)
        response=a.get(path);assert response.status_code==200 and response.content==value
        probe=a.get(path,headers={"Range":"bytes=0-1"})
        assert probe.status_code==206 and probe.content==value[:2]
        assert probe.headers["Content-Range"]==f"bytes 0-1/{len(value)}"
        assert probe.headers["Accept-Ranges"]=="bytes" and "no-store" in probe.headers["Cache-Control"]
        tail=a.get(path,headers={"Range":"bytes=-32"})
        assert tail.status_code==206 and tail.content==value[-32:]
        denied=b.get(path,headers={"Range":"bytes=0-1"})
        assert denied.status_code==404 and "Content-Range" not in denied.headers
    assert a.get(url+"/source-transcript-segment/2").status_code==404
    def event(room,kind,choice=None):
        payload={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":kind}
        if choice:payload["choice"]=choice
        result=a.post(url+"/events",json=payload);assert result.status_code==200,result.text
        return result.json()
    room=event(room,"continue")
    assert not room.get("caption_teaching") and not room.get("transcript_windows")
    assert a.get(url+"/source-transcript-segment/0").status_code==404
    assert a.get(url+"/source-media").status_code==404
    room=event(room,"picture","choice-b")
    assert room["caption_review"]["text"]==first["text"]
    room=event(room,"picture","choice-a")
    assert [e["result"] for e in room["evidence"]]==["media_viewed","comprehension_other","exercise_correct"]
    previous_url=url
    room,url=start()
    def busy(*args):raise HTTPException(429,"Busy")
    attempt={"event_id":str(uuid4()),"activity_id":room["phase"],"kind":"continue"}
    with monkeypatch.context() as patch:
        patch.setattr(asr,"exact_segment",busy)
        assert a.post(url+"/events",json=attempt).status_code==429
    assert a.get(url).json()["evidence"]==[]
    original_decode=asr.decode_audio
    def changed(*args,**kwargs):
        track,pcm,ms,offset,total=original_decode(*args,**kwargs)
        return track,bytes([pcm[0]^1])+pcm[1:],ms,offset,total
    with monkeypatch.context() as patch:
        patch.setattr(asr,"decode_audio",changed)
        assert a.get(url+"/source-transcript-segment/0").status_code==409
        assert a.post(url+"/events",json=attempt).json()["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    room,url=start()
    stored=next(p for p in storage.rglob("*") if p.is_file())
    original=stored.read_bytes()
    stored.write_bytes(original[:-1]+bytes([original[-1]^1]))
    try:
        assert a.get(url+"/source-transcript-segment/0").status_code==409
        assert "caption_review" not in a.get(previous_url).json()
        room=event(room,"continue")
        assert room["phase"]=="done" and room["evidence"]==[{"stage":"w-original-media","result":"media_unavailable"}]
    finally:stored.write_bytes(original)
