import base64
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import media_runtime as media
from uuid import uuid4

def test_media_observation_is_not_score(monkeypatch):
    monkeypatch.setattr(media,"provider",lambda kind:("https://example.org","test"))
    monkeypatch.setattr(media,"_request",lambda *a,**k:(b'{"text":"ball","confidence":0.55}',"application/json","utf-8"))
    item=media.MediaRequest(kind="speech",consent=True,mime="audio/webm",payload=base64.b64encode(b"sample").decode())
    assert media.process(item)=={"status":"unverified"}

def test_websocket_blocks_cross_origin():
    app=FastAPI()
    class DB:
        def restore(self,*a,**kw):
            raise AssertionError("Cross-origin must not look up the classroom")
    media.install_media(app,DB(),lambda sid:"classroom")
    with pytest.raises(WebSocketDisconnect):
        with TestClient(app).websocket_connect(f"/api/classrooms/{uuid4()}/media/live",headers={"Origin":"https://other.example"}):
            pass



def test_media_socket_with_guardian_authorization(monkeypatch):
    app=FastAPI()
    sid=uuid4()
    class DB:
        def restore(self,received,token,*,require_browser_token):
            assert received==sid and require_browser_token
            if token!="test-browser":
                from fastapi import HTTPException
                raise HTTPException(404)
            return {"phase":"picture"}
    def guardian(received,request,kind):
        return received==sid and kind=="speech" and request.cookies.get("guardian")=="test-grant"
    monkeypatch.setattr(media,"provider",lambda kind:("https://example.org","test"))
    monkeypatch.setattr(media,"_request",lambda *a,**k:(b'{"text":"ball","confidence":0.93}',"application/json","utf-8"))
    media.install_media(app,DB(),lambda _: "classroom",guardian)
    path=f"/api/classrooms/{sid}/media/live"
    origin={"Origin":"http://testserver"}
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(path,headers={**origin,"Cookie":"classroom=test-browser"}):
                pass
        with client.websocket_connect(path,headers={**origin,"Cookie":"classroom=test-browser; guardian=test-grant"}) as ws:
            ws.send_json({"kind":"speech","consent":True,"mime":"audio/webm","payload":"dGVzdA=="})
            assert ws.receive_json()=={"status":"observed","observation":{"text":"ball","confidence":.93}}


def test_teacher_dialogue_never_uses_unapproved_text(monkeypatch):
    import teacher_dialogue as dialogue
    app=FastAPI()
    sid=uuid4()
    class DB:
        def restore(self,*args,**kwargs):return {"phase":"picture"}
    sent=[]
    monkeypatch.setattr(dialogue,"_intent",lambda text: sent.append(text) or "repeat")
    dialogue.install_dialogue(app,DB(),lambda _: "classroom",lambda *_: True)
    path=f"/api/classrooms/{sid}/dialogue"
    with TestClient(app) as client:
        data={"text":"please repeat","consent":True,"activity_id":"picture"}
        assert client.post(path,json=data).status_code==403
        headers={"Origin":"http://testserver"}
        assert client.post(path,headers=headers,json={**data,"consent":False}).status_code==422
        assert client.post(path,headers=headers,json={**data,"activity_id":"old"}).status_code==409
        assert sent==[]
        result=client.post(path,headers=headers,json=data)
        assert result.json()=={"feedback":dialogue.FEEDBACK["repeat"]}
        assert sent==[data["text"]]


@pytest.mark.parametrize("target",["book","cup","bottle","teddy-bear"])
def test_cloud_ball_adapter_rejects_nonball_even_with_guardian_consent(monkeypatch,target):
    app=FastAPI()
    sid=uuid4()
    class DB:
        def restore(self,*a,**kw):
            return {"phase":"w-camera","activity":{"id":"w-camera","kind":"vision","target":target}}
    calls=[]
    monkeypatch.setattr(media,"provider",lambda kind:("https://example.org","test") if kind=="vision" else None)
    monkeypatch.setattr(media,"_request",lambda *a,**k:calls.append(a))
    media.install_media(app,DB(),lambda _: "classroom",lambda *_:True)
    path=f"/api/classrooms/{sid}/media"
    with TestClient(app) as client:
        assert client.get(path).json()["vision"] is False
        # The socket can be allowed by speech consent, but must reject a vision
        # payload on this phase without ever reaching the provider.
        with client.websocket_connect(path+"/live",headers={"Origin":"http://testserver"}) as ws:
            ws.send_json({"kind":"vision","consent":True,"mime":"image/jpeg","payload":"dGVzdA=="})
            assert ws.receive_json()=={"status":"unverified"}
    assert calls==[]


def test_ball_cloud_activity_keeps_legacy_and_authored_ball():
    assert media.ball_cloud_activity({"phase":"vision","activity":{"id":"vision"}})
    assert media.ball_cloud_activity({"phase":"w-camera","activity":{"id":"w-camera","kind":"vision","target":"ball"}})
    assert not media.ball_cloud_activity({"phase":"w-camera","activity":{"id":"w-old","kind":"vision","target":"ball"}})
    assert not media.ball_cloud_activity({"phase":"picture"})
    assert not media.ball_cloud_activity({"phase":"w-unit-object-1","activity":{"id":"w-unit-object-1","kind":"vision","target":"ball","unit_object":{"page":1,"word":"ball"}}})
    assert not media.ball_cloud_activity({"phase":"w-unit-object-1","activity":{"id":"w-unit-object-1","kind":"vision","target":"ball"}})


def test_paired_ball_never_cloud_even_with_guardian_consent(monkeypatch):
    app=FastAPI()
    sid=uuid4()
    class DB:
        def restore(self,*args,**kwargs):
            return {"phase":"w-unit-object-1","activity":{"id":"w-unit-object-1","kind":"vision",
                "target":"ball","unit_object":{"page":1,"word":"ball"}}}
    calls=[]
    monkeypatch.setattr(media,"provider",lambda kind:("https://example.org","test"))
    monkeypatch.setattr(media,"_request",lambda *a,**k:calls.append(a))
    media.install_media(app,DB(),lambda _: "classroom",lambda *_:True)
    path=f"/api/classrooms/{sid}/media"
    with TestClient(app) as client:
        assert client.get(path).json()["vision"] is False
        with client.websocket_connect(path+"/live",headers={"Origin":"http://testserver"}) as ws:
            ws.send_json({"kind":"vision","consent":True,"mime":"image/jpeg","payload":"dGVzdA=="})
            assert ws.receive_json()=={"status":"unverified"}
    assert calls==[]
