import io
import os
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4
import wave

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import family_media_analysis as processing
from main import create_app
from test_main import HEADERS, database


@pytest.fixture
def ffmpeg_tools():
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("Install FFmpeg and FFprobe to test decoded media.")


@pytest.fixture
def synthetic_video(tmp_path, ffmpeg_tools):
    path=tmp_path/"demo.mp4"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc=size=320x180:rate=10",
                    "-f","lavfi","-i","sine=frequency=440:sample_rate=16000","-t","2",
                    "-threads","1","-c:v","mpeg4","-c:a","aac",str(path)],timeout=20,check=True)
    return path


def test_local_video_analysis_and_frame(synthetic_video):
    info=processing.analyze(synthetic_video,"video/mp4")
    assert info["duration_seconds"]==pytest.approx(2,abs=.1)
    assert info["has_audio"] and info["has_video"]
    assert info["transcript_status"]=="not_generated"
    assert info["caption_tracks"]==[]
    frame,mime=processing.preview(synthetic_video,"video/mp4",
        processing.PreviewRequest(confirm=True,kind="frame",start_seconds=.5))
    assert mime=="image/jpeg" and frame.startswith(b"\xff\xd8") and frame.endswith(b"\xff\xd9")
    assert len(frame)<=processing.MAX_OUTPUT
    with pytest.raises(HTTPException) as fail:
        processing.preview(synthetic_video,"video/mp4",
            processing.PreviewRequest(confirm=True,kind="frame",start_seconds=100))
    assert fail.value.status_code==422


def long_wav():
    raw=io.BytesIO()
    with wave.open(raw,"wb") as output:
        output.setparams((1,2,8000,0,"NONE","not compressed"))
        output.writeframes(b"\x00"*(8000*2*12))
    return raw.getvalue()


def test_audio_preview_has_real_wav_lengths(tmp_path,ffmpeg_tools):
    path=tmp_path/"lesson.wav"
    path.write_bytes(long_wav())
    info=processing.analyze(path,"audio/wav")
    assert info["has_audio"] and not info["has_video"]
    assert info["duration_seconds"]==12
    assert info["caption_tracks"]==[]
    capture,mime=processing.preview(path,"audio/wav",
        processing.PreviewRequest(confirm=True,kind="audio",start_seconds=1))
    assert mime=="audio/wav"
    assert int.from_bytes(capture[4:8],"little")==len(capture)-8
    with wave.open(io.BytesIO(capture),"rb") as audio:
        assert audio.getnchannels()==1 and audio.getframerate()==16000
        assert 0<audio.getnframes()<=16000*10
    with pytest.raises(HTTPException) as fail:
        processing.preview(path,"audio/wav",
            processing.PreviewRequest(confirm=True,kind="frame",start_seconds=0))
    assert fail.value.status_code==422


def test_tool_unavailable_busy_timeout_release(tmp_path,monkeypatch):
    path=tmp_path/"unused.wav"
    with monkeypatch.context() as unavailable:
        unavailable.setattr(processing.shutil,"which",lambda _:None)
        with pytest.raises(HTTPException) as fail:
            processing.analyze(path,"audio/wav")
        assert fail.value.status_code==503
    assert processing.SLOT.acquire(blocking=False)
    try:
        with pytest.raises(HTTPException) as fail:
            processing.analyze(path,"audio/wav")
        assert fail.value.status_code==429
    finally:
        processing.SLOT.release()
    with monkeypatch.context() as stalled:
        stalled.setattr(processing.shutil,"which",lambda _:"tool")
        def timeout(cmd,**kwargs):
            assert kwargs["timeout"]==processing.TIMEOUT
            raise subprocess.TimeoutExpired(cmd,processing.TIMEOUT)
        stalled.setattr(processing.subprocess,"run",timeout)
        with pytest.raises(HTTPException) as fail:
            processing.analyze(path,"audio/wav")
        assert fail.value.status_code==422
    assert processing.SLOT.acquire(blocking=False)
    processing.SLOT.release()


def test_owned_media_analysis_and_preview_http(database,monkeypatch,tmp_path,synthetic_video):
    if os.name=="nt" and tmp_path.drive.lower()!="e:":
        tmp_path=Path("E:/study-for-baby-knowledge")/("media-analysis-test-"+uuid4().hex)
    storage=tmp_path/"owned"
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(storage))
    a,b,anonymous=(TestClient(create_app(database)) for _ in range(3))
    root="/api/family/library/media"
    for client in (a,b):
        provision=client.post("/api/studio/families",headers=HEADERS)
        assert provision.status_code==200
        assert client.post("/api/family/login",json={"key":provision.json()["key"]}).status_code==200
    uploaded=a.post(root,files={"file":("demo.mp4",synthetic_video.read_bytes(),"video/mp4")})
    assert uploaded.status_code==201,uploaded.text
    route=root+"/"+uploaded.json()["id"]
    assert anonymous.post(route+"/analyze",json={"confirm":True}).status_code==401
    assert b.post(route+"/analyze",json={"confirm":True}).status_code==404
    assert b.post(route+"/preview",json={"confirm":True,"kind":"frame","start_seconds":0}).status_code==404
    assert a.post(route+"/analyze",json={"confirm":False}).status_code==422
    assert a.post(route+"/analyze",json={"confirm":True,"path":"/etc/passwd"}).status_code==422
    analyzed=a.post(route+"/analyze",json={"confirm":True})
    assert analyzed.status_code==200,analyzed.text
    assert analyzed.json()["processing"]=="local_only"
    assert analyzed.json()["transcript_status"]=="not_generated"
    frame=a.post(route+"/preview",json={"confirm":True,"kind":"frame","start_seconds":.5})
    assert frame.status_code==200,frame.text[:100] if frame.status_code!=200 else ""
    assert frame.headers["content-type"]=="image/jpeg"
    assert "no-store" in frame.headers["cache-control"]
    sound=a.post(route+"/preview",json={"confirm":True,"kind":"audio","start_seconds":.5})
    assert sound.status_code==200 and sound.headers["content-type"]=="audio/wav"
    assert a.post(route+"/preview",json={"confirm":True,"kind":"audio","start_seconds":-1}).status_code==422
    # The only file remains the original upload.
    assert sum(p.is_file() for p in storage.rglob("*"))==1
    assert a.delete(route).status_code==204
    assert a.post(route+"/analyze",json={"confirm":True}).status_code==404
    assert not any(p.is_file() for p in storage.rglob("*"))
