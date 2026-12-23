from fastapi import FastAPI, HTTPException, Header
from fastapi.testclient import TestClient

from admin_status import install_admin_status
from test_main import database


def test_teacher_only_dashboard_has_real_counts_and_no_secrets(database,monkeypatch):
    app=FastAPI()
    def editor(x_editor_key: str | None = Header(default=None)):
        if x_editor_key!="synthetic-editor":
            raise HTTPException(401)
    monkeypatch.setenv("STUDY_REVIEWER_KEY","fixture-secret-not-returned-123")
    install_admin_status(app,database,editor)
    client=TestClient(app)
    route="/api/studio/admin/status"
    assert client.get(route).status_code==401
    response=client.get(route,headers={"X-Editor-Key":"synthetic-editor"})
    assert response.status_code==200,response.text
    status=response.json()
    assert status["counts"]["courses"]==1
    assert status["counts"]["approved_entries"]==11
    assert status["counts"]["families"]==0
    assert status["policy"]["reviewer_configured"]
    assert "fixture-secret" not in response.text
