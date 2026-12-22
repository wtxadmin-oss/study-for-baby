import io
import os
from pathlib import Path
from uuid import uuid4
import wave

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from family_media import family_mime
from main import create_app
from test_main import HEADERS,database


def wav():
    raw=io.BytesIO()
    with wave.open(raw,"wb") as output:
        output.setparams((1,2,8000,0,"NONE","not compressed"))
        output.writeframes(b"\x00"*160)
    return raw.getvalue()


def test_family_media_rejects_fake_container():
    bad=b"hello, I am not a video"
    for ext in (".mp4",".webm",".mp3",".wav",".svg"):
        with pytest.raises(HTTPException):
            family_mime(io.BytesIO(bad),ext,len(bad))
    data=wav()
    assert family_mime(io.BytesIO(data),".wav",len(data))=="audio/wav"


def test_family_media_access_upload_range_and_delete(database,monkeypatch,tmp_path):
    if os.name=="nt" and tmp_path.drive.lower()!="e:":
        tmp_path=Path("E:/study-for-baby-knowledge")/("family-media-test-"+uuid4().hex)
    monkeypatch.setenv("STUDY_FAMILY_MEDIA_STORAGE",str(tmp_path))
    a,b,anonymous=(TestClient(create_app(database)) for _ in range(3))
    route="/api/family/library/media"
    assert anonymous.get(route).status_code==401
    for client in (a,b):
        provision=client.post("/api/studio/families",headers=HEADERS)
        assert provision.status_code==200
        assert client.post("/api/family/login",json={"key":provision.json()["key"]}).status_code==200
    assert a.post(route,files={"file":("bad.mp4",b"<svg/>","video/mp4")}).status_code==422
    data=wav()
    upload=a.post(route,files={"file":("own.wav",data,"application/octet-stream")})
    assert upload.status_code==201,upload.text
    item=upload.json()
    assert item["mime"]=="audio/wav" and item["size"]==len(data)
    assert len(a.get(route).json()["items"])==1
    assert b.get(route).json()["items"]==[]
    item_path=route+"/"+item["id"]
    assert b.get(item_path+"/content").status_code==404
    assert b.delete(item_path).status_code==404
    partial=a.get(item_path+"/content",headers={"Range":"bytes=0-7"})
    assert partial.status_code==206 and partial.content==data[:8]
    assert "no-store" in partial.headers["cache-control"]
    original_unlink=Path.unlink
    def locked(path,*args,**kwargs):
        if path.name==item["id"].replace("-",""):
            raise PermissionError("Synthetic Windows sharing violation")
        return original_unlink(path,*args,**kwargs)
    with monkeypatch.context() as locked_file:
        locked_file.setattr(Path,"unlink",locked)
        assert a.delete(item_path).status_code==409
        assert a.get(route).json()["items"][0]["id"]==item["id"]
        assert a.get(item_path+"/content").content==data
    assert a.delete(item_path).status_code==204
    assert a.get(item_path+"/content").status_code==404
    assert a.get(route).json()["items"]==[]
