"""Real local ASR, exact reviewed original track and paired unit persistence."""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import os
import subprocess
import time
from uuid import UUID, uuid4
import wave

import pytest
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from authoring_queue import AuthoringQueue
from family import COOKIE,digest
from family_authoring import prepare_family
from family_media import object_path
import family_transcript as asr
from test_family_library import guardian_client
from test_main import database
from test_paired_drafts import draft_from
from test_private_reading import private_env
from test_private_reading_multi import event
from test_transcript_windows import original_windows
from test_workbook_companion import fixture,ROOT


def assert_wav_ranges(client,url,expected):
    full=client.get(url)
    assert full.status_code==200 and full.content==expected
    assert full.headers["Accept-Ranges"]=="bytes" and "no-store" in full.headers["Cache-Control"]
    size=len(expected)
    for header,start,end in [("bytes=0-1",0,1),("bytes=44-127",44,127),
        (f"bytes={size-16}-",size-16,size-1),("bytes=-16",size-16,size-1),
        (f"bytes={size-2}-{size+100}",size-2,size-1)]:
        result=client.get(url,headers={"Range":header})
        assert result.status_code==206,(header,result.status_code)
        assert result.content==expected[start:end+1]
        assert result.headers["Content-Range"]==f"bytes {start}-{end}/{size}"
        assert result.headers["Content-Length"]==str(end-start+1)
        assert result.headers["Accept-Ranges"]=="bytes"
        assert "no-store" in result.headers["Cache-Control"]
        assert result.headers["Content-Type"]=="audio/wav"
    for header in [f"bytes={size}-","bytes=-0","bytes=50-49"]:
        unavailable=client.get(url,headers={"Range":header})
        assert unavailable.status_code==416 and unavailable.headers["Content-Range"]==f"bytes */{size}"
        assert unavailable.content==b"" and "no-store" in unavailable.headers["Cache-Control"]
    for header in ["things=0-1","bytes=0-1,4-5","bytes=bad","bytes="+("9"*10000)+"-"]:
        # Unsupported or malformed range must not trigger expensive parsing/
        # leak anything beyond the verified original representation.
        response=client.get(url,headers={"Range":header})
        assert response.status_code==200 and response.content==expected
    stale=client.get(url,headers={"Range":"bytes=0-1","If-Range":'"stale"'})
    assert stale.status_code==200 and stale.content==expected


def two_track_speech(tmp_path):
    source=original_windows(tmp_path)
    path=tmp_path/"unit-voice.webm"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","color=blue:s=128x96:r=5:d=10",
        "-f","lavfi","-i","sine=frequency=523:duration=10:sample_rate=16000",
        "-i",str(source),"-map","0:v","-map","1:a","-map","2:a","-t","10",
        "-c:v","libvpx","-c:a","libopus","-threads","1",str(path)],check=True,timeout=20)
    return path


@pytest.mark.skipif(os.getenv("SFB_REAL_WINDOW_ASR")!="1",reason="Verified offline model required.")
def test_unit_voice_actual_owner_review_track_and_classroom(database,monkeypatch,tmp_path):
    private_env(monkeypatch,tmp_path)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    assert asr.configuration()
    a,b=guardian_client(database),guardian_client(database)
    pair,brief,*_=fixture(a)
    video=two_track_speech(tmp_path)
    data=video.read_bytes()
    def upload(client,path,mime):
        r=client.post(ROOT+"/library/media",files={"file":(path.name,path.read_bytes(),mime)})
        assert r.status_code==201,r.text
        return r.json()["id"]
    asset,foreign=upload(a,video,"video/webm"),upload(b,video,"video/webm")
    audio=upload(a,tmp_path/"selected-windows.wav","audio/wav")
    route=ROOT+"/library/media/"+asset
    r=a.post(route+"/transcriptions",json={"confirm":True,"track":2,"start_ms":0,"end_ms":5000})
    assert r.status_code==200,r.text
    transcription=r.json()
    assert transcription["receipt"] and "ball" in " ".join(c["text"].lower() for c in transcription["cues"])
    first=transcription["cues"][0]["index"]
    preview_body={"receipt":transcription["receipt"],"index":0,"confirm":True}
    preview=a.post(route+"/transcription-segment",json=preview_body)
    assert preview.status_code==200,preview.text[:100] if preview.status_code!=200 else ""
    pcm=asr.decode_audio(video,"video/webm",2,(0,5000))[1]
    default=asr.decode_audio(video,"video/webm",1,(0,5000))[1]
    assert pcm!=default
    with wave.open(BytesIO(preview.content),"rb") as wav:
        assert wav.readframes(wav.getnframes())==pcm
    body={"receipt":transcription["receipt"],"confirm_reviewed":True,"indexes":[first],
          "corrections":[{"cue_index":first,"text":"This is a ball. Listen carefully."}]}
    endpoint=route+"/unit-voice"
    assert b.post(endpoint,json=body).status_code==404
    assert a.post(ROOT+"/library/media/"+audio+"/unit-voice",json=body).status_code==404
    assert a.post(endpoint,json={**body,"confirm_reviewed":False}).status_code==422
    assert a.post(endpoint,json={**body,"indexes":[first,first]}).status_code==422
    assert a.post(endpoint,json={**body,"corrections":[{"cue_index":199,"text":"Other"}]}).status_code==422
    result=a.post(endpoint,json=body)
    assert result.status_code==201,result.text
    review=result.json()
    assert a.post(endpoint,json=body).json()==review
    assert a.get(endpoint).json()=={"revisions":[review]}
    assert b.get(endpoint).status_code==404
    assert "receipt" not in review and "original" not in review
    replay=endpoint+"/"+review["id"]+"/audio?digest="+review["digest"]
    assert_wav_ranges(a,replay,preview.content)
    denied=b.get(replay,headers={"Range":"bytes=0-1"})
    assert denied.status_code==404 and "Content-Range" not in denied.headers
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
        row=db.execute("SELECT snapshot FROM family_unit_voice WHERE id=%s",(review["id"],)).fetchone()
        assert row["snapshot"]["cues"][0]["original"]==transcription["cues"][0]
        assert row["snapshot"]["cues"][0]["reviewed"]["text"]==review["cues"][0]["text"]
        assert "receipt" not in row["snapshot"]
    # The already created artifact survives expiry and local ASR being disabled.
    cfg=asr.configuration()
    signed=asr.read_receipt(body["receipt"],cfg[2],owner,UUID(asset))
    expired=asr.issue_receipt({**signed,"expires_at":int(time.time())-1},cfg[2])
    assert a.post(endpoint,json={**body,"receipt":expired}).status_code==409
    # A second real audio-only selected window is a distinct artifact.
    audio_root=ROOT+"/library/media/"+audio
    recorded=a.post(audio_root+"/transcriptions",json={"confirm":True,"track":0,"start_ms":95000,"end_ms":100000})
    assert recorded.status_code==200,recorded.text
    raw=recorded.json()
    audio_review=a.post(audio_root+"/unit-voice",json={"receipt":raw["receipt"],"confirm_reviewed":True,"indexes":[0]})
    assert audio_review.status_code==201,audio_review.text
    audio_review=audio_review.json()
    assert audio_review["start_ms"]==95000 and audio_review["cues"][0]["start_ms"]<5000
    monkeypatch.setenv("STUDY_LOCAL_ASR_ENABLED","0")
    assert a.get(replay).content==preview.content
    assert a.get(endpoint).json()=={"revisions":[review]}
    def pin(asset,review,page):
        return {"page":page,"media_id":asset,"sha256":review["source_sha256"],"label":"Listen to the selected original.",
                "transcript":{k:review[k] for k in ("id","digest")}}
    first_pin,second_pin=pin(asset,review,1),pin(audio,audio_review,2)
    brief["unit_media"]=[first_pin,second_pin]
    queue_url=ROOT+"/paired-reader-authoring-jobs"
    for bad,status in [({**first_pin,"media_id":foreign},404),({**first_pin,"transcript":{"id":review["id"],"digest":"0"*64}},404),
        ({**first_pin,"scenes":[{"at_ms":100,"frame_sha":"0"*64,"description":"No"}]},422)]:
        assert a.post(queue_url,json={**brief,"unit_media":[bad]}).status_code==status
    draft_url=ROOT+"/library/unit-sources/"+pair["id"]+"/draft"
    packet={"manifest_digest":pair["digest"],"expected_revision":0,"draft":{**draft_from(brief),"unit_media":brief["unit_media"]}}
    saved=a.put(draft_url,json=packet)
    assert saved.status_code==200,saved.text
    assert saved.json()["draft"]["unit_media"]==brief["unit_media"] and "receipt" not in saved.text
    assert a.get(draft_url).json()==saved.json()
    queued=a.post(queue_url,json=brief);assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    prepared=prepare_family(job["request"])
    assert [s["media_kind"] for s in prepared["draft"]["workflow"] if s["kind"]=="media"]==["audio","audio"]
    invalid=deepcopy(job["request"])
    invalid["source"]["unit_media_pins"]["w-unit-media-1"]["transcript_snapshot"]["cues"][0]["reviewed"]["text"]="Forged"
    with pytest.raises(HTTPException) as exc:
        prepare_family(invalid)
    assert exc.value.status_code==409
    forged=deepcopy(prepared)
    forged["source"]["unit_media_pins"]["w-unit-media-1"]["transcript_snapshot"]["cue_count"]=10
    queue.succeed(job,forged,[])
    approve=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    assert a.post(approve).status_code==409
    with database.transaction() as db:
        db.execute("UPDATE authoring_jobs SET result=%s WHERE id=%s",(Jsonb(prepared),job["id"]))
    assert a.post(approve).status_code==200
    child=a.post(ROOT+"/learners",json={"label":"Synthetic voice learner","consent":True}).json()["id"]
    course=a.post(approve).json()["course_id"]
    room=a.post(ROOT+"/learners/"+child+"/classrooms",json={"course_id":course}).json()
    base="/api/classrooms/"+room["session_id"]
    cues=base+"/source-unit-voice/"
    media=base+"/source-media?step_id="
    assert a.get(cues+"w-unit-media-1").status_code==404
    room=event(a,room,"continue")
    assert room["phase"]=="w-unit-media-1" and room["activity"]["unit_voice_count"]==1
    assert review["cues"][0]["text"] not in str(room) and asset not in str(room)
    got=a.get(cues+"w-unit-media-1")
    assert got.status_code==200 and got.json()["cues"]==review["cues"] and got.json()["track"]==2
    assert_wav_ranges(a,media+"w-unit-media-1",preview.content)
    denied=b.get(media+"w-unit-media-1",headers={"Range":"bytes=0-1"})
    assert denied.status_code==404 and "Content-Range" not in denied.headers
    assert b.get(cues+"w-unit-media-1").status_code==404 and b.get(media+"w-unit-media-1").status_code==404
    assert a.get(cues+"w-unit-media-2").status_code==404
    assert a.get(base+"/source-unit-captions/w-unit-media-1").status_code==404
    room=event(a,room,"continue")
    assert room["result"]=="media_viewed" and room["phase"]=="w-read-2"
    assert a.get(cues+"w-unit-media-1").status_code==404
    stale=a.get(media+"w-unit-media-1",headers={"Range":"bytes=0-1"})
    assert stale.status_code==404 and "Content-Range" not in stale.headers
    room=event(a,room,"continue");room=event(a,room,"picture",choice="choice-a")
    assert room["phase"]=="w-unit-media-2"
    assert a.get(cues+"w-unit-media-2").json()["cues"]==audio_review["cues"]
    original=object_path(owner,UUID(audio));media_bytes=original.read_bytes()
    original.write_bytes(media_bytes[:-1]+bytes([media_bytes[-1]^1]))
    assert a.get(cues+"w-unit-media-2").status_code==409
    corrupt=a.get(media+"w-unit-media-2",headers={"Range":"bytes=0-1"})
    assert corrupt.status_code==409 and "Content-Range" not in corrupt.headers
    room=event(a,room,"continue")
    assert room["phase"]=="w-workbook" and room["result"]=="media_unavailable"
    room=event(a,room,"workbook_attempt")
    assert [e["result"] for e in room["evidence"]]==["reading_viewed","media_viewed","reading_viewed","comprehension_correct","media_unavailable","workbook_attempted"]


def test_series_window_order_and_total_bounds():
    from unit_media import UnitMedia, validate_selection, validate_voice_series
    def snap(lo,hi,track=2):
        return {"track":track,"track_sha":"a"*64,"window":{"start_ms":lo,"end_ms":hi,"audio_ms":hi-lo}}
    validate_voice_series([snap(0,90000),snap(120000,210000)])
    validate_voice_series([snap(0,10000),snap(20000,30000),snap(40000,50000)])
    refs=[{"id":str(uuid4()),"digest":str(i)*64} for i in (1,2,3)]
    media={"page":1,"media_id":str(uuid4()),"sha256":"a"*64,"label":"Original"}
    series=UnitMedia.model_validate({**media,"transcripts":refs})
    extra=UnitMedia.model_validate({**media,"page":2})
    validate_selection([series,extra],1,3)
    with pytest.raises(HTTPException):
        validate_selection([series,extra,UnitMedia.model_validate({**media,"page":3})],1,3)
    for series in ([snap(0,60000),snap(59000,90000)], [snap(80000,90000),snap(0,5000)],
                   [snap(0,5000),snap(10000,15000,1)],
                   [snap(0,90000),snap(100000,190000),snap(200000,200100)]):
        with pytest.raises(HTTPException) as e:
            validate_voice_series(series)
        assert e.value.status_code==422


@pytest.mark.skipif(os.getenv("SFB_REAL_WINDOW_ASR")!="1",reason="Verified offline model required.")
def test_paired_voice_series_exact_segments(database,monkeypatch,tmp_path):
    from unit_media import bindings
    private_env(monkeypatch,tmp_path)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path/"media"))
    assert asr.configuration()
    a,b=guardian_client(database),guardian_client(database)
    pair,brief,*_=fixture(a)
    source=original_windows(tmp_path)
    asset=a.post(ROOT+"/library/media",files={"file":(source.name,source.read_bytes(),"audio/wav")}).json()["id"]
    root=ROOT+"/library/media/"+asset
    rows=[];wavs=[]
    for lo,hi,word in [(0,5000,"ball"),(95000,100000,"red")]:
        r=a.post(root+"/transcriptions",json={"confirm":True,"track":0,"start_ms":lo,"end_ms":hi})
        assert r.status_code==200,r.text
        raw=r.json()
        assert word in " ".join(c["text"].lower() for c in raw["cues"])
        review=a.post(root+"/unit-voice",json={"receipt":raw["receipt"],"confirm_reviewed":True,"indexes":[0]})
        assert review.status_code==201,review.text
        rows.append(review.json())
        wav=a.get(root+"/unit-voice/"+review.json()["id"]+"/audio?digest="+review.json()["digest"])
        assert wav.status_code==200
        wavs.append(wav.content)
    assert wavs[0]!=wavs[1]
    refs=[{k:r[k] for k in ("id","digest")} for r in rows]
    item={"page":1,"media_id":asset,"sha256":rows[0]["source_sha256"],"label":"Listen to the original audio.","transcripts":refs}
    queue_path=ROOT+"/paired-reader-authoring-jobs"
    for invalid in ({**item,"transcripts":refs[::-1]}, {**item,"transcripts":[refs[0],refs[0]]},
                    {**item,"transcript":refs[0]}, {**item,"transcripts":[refs[0]]}):
        assert a.post(queue_path,json={**brief,"unit_media":[invalid]}).status_code==422
    assert a.post(queue_path,json={**brief,"unit_media":[{**item,"transcripts":[refs[0],{**refs[1],"digest":"0"*64}]}]}).status_code==404
    brief["unit_media"]=[item]
    draft_url=ROOT+"/library/unit-sources/"+pair["id"]+"/draft"
    saved=a.put(draft_url,json={"manifest_digest":pair["digest"],"expected_revision":0,
        "draft":{**draft_from(brief),"unit_media":[item]}})
    assert saved.status_code==200,saved.text
    assert a.get(draft_url).json()["draft"]["unit_media"]==[item]
    queued=a.post(queue_path,json=brief);assert queued.status_code==202,queued.text
    queue=AuthoringQueue(database);job=queue.claim(allow_model=False)
    prepared=prepare_family(job["request"])
    assert [s["id"] for s in prepared["draft"]["workflow"] if s["kind"]=="media"]==["w-unit-media-1-1","w-unit-media-1-2"]
    for mutate in ("missing","swapped","tamper"):
        snapshot=deepcopy(prepared["source"])
        pins=snapshot["unit_media_pins"]
        if mutate=="missing":pins.pop("w-unit-media-1-2")
        if mutate=="swapped":
            pins["w-unit-media-1-1"]["transcript_snapshot"],pins["w-unit-media-1-2"]["transcript_snapshot"]=pins["w-unit-media-1-2"]["transcript_snapshot"],pins["w-unit-media-1-1"]["transcript_snapshot"]
        if mutate=="tamper":pins["w-unit-media-1-2"]["label"]="Altered"
        with pytest.raises(HTTPException):bindings(snapshot)
    queue.succeed(job,prepared,[])
    approve=ROOT+"/authoring-jobs/"+brief["request_id"]+"/approve"
    r=a.post(approve);assert r.status_code==200,r.text
    child=a.post(ROOT+"/learners",json={"label":"Synthetic series learner","consent":True}).json()["id"]
    room=a.post(ROOT+"/learners/"+child+"/classrooms",json={"course_id":r.json()["course_id"]}).json()
    base="/api/classrooms/"+room["session_id"]
    room=event(a,room,"continue")
    first,second="w-unit-media-1-1","w-unit-media-1-2"
    cues=base+"/source-unit-voice/";media=base+"/source-media?step_id="
    assert room["phase"]==first and room["activity"]["unit_voice_segment"]=={"index":1,"total":2}
    assert a.get(cues+first).json()["cues"]==rows[0]["cues"]
    assert_wav_ranges(a,media+first,wavs[0])
    assert a.get(cues+second).status_code==404 and a.get(media+second).status_code==404
    assert b.get(cues+first).status_code==404 and b.get(media+first).status_code==404
    room=event(a,room,"continue")
    assert room["phase"]==second and room["activity"]["unit_voice_segment"]=={"index":2,"total":2}
    assert a.get(cues+first).status_code==404 and a.get(media+first).status_code==404
    assert a.get(cues+second).json()["cues"]==rows[1]["cues"]
    assert_wav_ranges(a,media+second,wavs[1])
    # First segment completion is retained even if the now-current source disappears.
    with database.transaction() as db:
        owner=db.execute("SELECT family_id FROM family_sessions WHERE token_hash=%s",(digest(a.cookies.get(COOKIE)),)).fetchone()["family_id"]
    path=object_path(owner,UUID(asset))
    original=path.read_bytes();path.write_bytes(original[:-1]+bytes([original[-1]^1]))
    assert a.get(cues+second).status_code==409
    room=event(a,room,"continue")
    assert room["phase"]=="w-read-2" and room["result"]=="media_unavailable"
    room=event(a,room,"continue");room=event(a,room,"picture",choice="choice-a")
    room=event(a,room,"workbook_attempt")
    assert [e["result"] for e in room["evidence"]]==["reading_viewed","media_viewed","media_unavailable","reading_viewed","comprehension_correct","workbook_attempted"]
