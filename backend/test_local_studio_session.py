from fastapi.testclient import TestClient
from main import create_app
from test_main import database,EDITOR_KEY,HEADERS

def test_local_teacher_login_reused_between_pages_and_csrf(database):
    client=TestClient(create_app(database),base_url="http://127.0.0.1:5173")
    assert client.get("/api/studio/admin/status").status_code==401
    origin={"Origin":"http://127.0.0.1:5173"}
    signed=client.post("/api/studio/login",json={"key":EDITOR_KEY},headers=origin)
    assert signed.status_code==200
    assert "HttpOnly" in signed.headers["set-cookie"] and "SameSite=strict" in signed.headers["set-cookie"]
    assert client.get("/api/studio/session").json()=={"pilot":False,"authenticated":True}
    for path in ("/api/studio/admin/status","/api/studio/templates","/api/studio/knowledge/entries","/api/studio/materials"):
        assert client.get(path).status_code==200
    assert client.post("/api/studio/families",json={},headers={"Origin":"http://127.0.0.1:9999"}).status_code==403
    assert client.post("/api/studio/families",json={},headers=origin).status_code==200
    assert client.delete("/api/studio/login",headers=origin).status_code==200
    assert client.get("/api/studio/templates").status_code==401
    assert client.get("/api/studio/templates",headers=HEADERS).status_code==200
