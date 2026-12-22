"""Read-only teacher dashboard; no stored credentials or filesystem paths are returned."""
import os

from fastapi import Depends

import ai_draft
from knowledge_web import web_available
from media_runtime import provider


def install_admin_status(app,database,require_editor,pilot=False):
    @app.get("/api/studio/admin/status",dependencies=[Depends(require_editor)])
    def status():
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
        return {"counts":counts,
                "providers":{"draft":ai_draft.available(),"web":web_available(),
                             "speech":bool(provider("speech")),"vision":bool(provider("vision"))},
                "policy":{"pilot":pilot,"review_required":os.getenv("STUDY_REQUIRE_REVIEW")=="1",
                          "reviewer_configured":len(os.getenv("STUDY_REVIEWER_KEY",""))>=24},
                "storage":{"records":"PostgreSQL","documents":"Personal filesystem",
                           "materials":"Hash-addressed personal filesystem"}}
