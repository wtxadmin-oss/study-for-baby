"""Read-only teacher dashboard; no stored credentials or filesystem paths are returned."""
import os

from fastapi import Depends,Request

import ai_draft
from knowledge_web import web_available
from media_runtime import provider
import private_speech
import local_classroom_speech
import staff_identity


def install_admin_status(app,database,require_editor,pilot=False):
    @app.get("/api/studio/admin/status",dependencies=[Depends(require_editor)])
    def status(request:Request):
        with database.transaction() as db:
            counts=db.execute("""SELECT
                (SELECT count(*) FROM active_courses WHERE NOT paused) AS courses,
                (SELECT count(*) FROM studio_drafts) AS drafts,
                (SELECT count(*) FROM knowledge_sources) AS sources,
                (SELECT count(*) FROM knowledge_entries WHERE status='approved') AS approved_entries,
                (SELECT count(*) FROM teaching_materials WHERE status='approved') AS materials,
                (SELECT count(*) FROM classrooms) AS classrooms,
                (SELECT count(*) FROM families) AS families,
                (SELECT count(*) FROM course_reviews WHERE status='pending') AS pending_reviews
                """).fetchone()
            reviewer_configured=(bool(db.execute("SELECT 1 FROM staff_accounts WHERE role='reviewer' AND revoked_at IS NULL LIMIT 1").fetchone())
                if staff_identity.enabled() else len(os.getenv("STUDY_REVIEWER_KEY",""))>=24)
        return {"counts":counts,
                "providers":{"draft":ai_draft.available(),"web":web_available(),
                              "speech":bool(provider("speech")) and not private_speech.requested(),
                             "local_speech":bool(local_classroom_speech.configured()),
                             "private_speech":private_speech.enabled_for(request),"vision":bool(provider("vision"))},
                "policy":{"pilot":pilot,"review_required":os.getenv("STUDY_REQUIRE_REVIEW")=="1",
                          "reviewer_configured":reviewer_configured},
                "storage":{"records":"PostgreSQL","documents":"Personal filesystem",
                           "materials":"Hash-addressed personal filesystem"}}
