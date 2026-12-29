"""Deterministic review guidance from committed, same-original scored evidence.

Never grade observations or infer mastery, never change a pinned course or
move due dates. A new retake pins guidance at launch.
"""
from analytics import CORRECT,INCORRECT,scored_completion

POLICY="latest_scored_stage_v1"
WINDOW=20


def focus_for_original(db,learner_id,original_id):
    # Only the exact original and its terminal, scored retakes (same learner,
    # course and version) participate. Later unverified observations are not
    # wrong answers and do not overwrite the latest scored response.
    rows=db.execute(f"""SELECT DISTINCT ON (e.stage) e.stage,e.result,e.created_at,e.sequence
        FROM classrooms original JOIN classrooms c
            ON c.learner_id=original.learner_id AND c.course_id=original.course_id
            AND c.version=original.version
        JOIN classroom_events e ON e.session_id=c.session_id
        WHERE original.session_id=%s AND original.learner_id=%s
            AND (c.session_id=original.session_id OR EXISTS(
                SELECT 1 FROM learner_reviews r WHERE r.session_id=original.session_id
                    AND r.learner_id=original.learner_id AND r.retake_session_id=c.session_id))
            AND {scored_completion('c')} AND e.stage IS NOT NULL AND e.result=ANY(%s)
        ORDER BY e.stage,e.created_at DESC,e.sequence DESC""",
        (original_id,learner_id,sorted(CORRECT|INCORRECT))).fetchall()
    missed=[row["stage"] for row in rows if row["result"] in INCORRECT]
    latest=max((row["created_at"] for row in rows),default=None)
    return {"policy":POLICY,"missed_stages":missed,"scored_stages":len(rows),
            "latest_scored_at":latest.isoformat() if latest is not None else None}


def recommended_review(db,learner_id):
    # Started reviews always take precedence, including an expired room
    # that the ordinary resume endpoint can safely renew.
    projection="""SELECT r.id,r.session_id,c.course_id,c.version,
                   r.delay_days,r.due_at,retake.session_id AS retake_id,
                   COALESCE(v.definition->>'title',v.course_id) AS title"""
    joins=""" FROM learner_reviews r JOIN classrooms c ON c.session_id=r.session_id
        JOIN course_versions v ON v.course_id=c.course_id AND v.version=c.version
        LEFT JOIN classrooms retake ON retake.session_id=r.retake_session_id
        WHERE r.learner_id=%s AND c.learner_id=r.learner_id"""
    started=db.execute(projection+joins+""" AND retake.learner_id=r.learner_id
        AND retake.course_id=c.course_id AND retake.version=c.version AND retake.phase<>'done'
        ORDER BY retake.started_at,r.id LIMIT 1""",(learner_id,)).fetchone()
    def public(row,action,reason,focus=None):
        return {"review_id":str(row["id"]),"course_id":row["course_id"],"version":row["version"],
                "title":row["title"],"delay_days":row["delay_days"],"due_at":row["due_at"],
                "action":action,"reason":reason,"focus_count":len(focus["missed_stages"]) if focus else 0}
    if started:
        return public(started,"resume","unfinished")
    # The same eligibility predicate used by actual launch.
    candidates=db.execute(projection+joins+f""" AND r.retake_session_id IS NULL
        AND {scored_completion('c')} ORDER BY r.due_at,r.id LIMIT {WINDOW}""",(learner_id,)).fetchall()
    if not candidates:
        return None
    now=db.execute("SELECT now() AS now").fetchone()["now"]
    due=[row for row in candidates if row["due_at"]<=now]
    if not due:
        return public(candidates[0],"wait","not_due")
    # Bound the candidate window and avoid repeatedly prioritizing newer
    # mistakes over old overdue work. Actual spaced-review dates stay intact.
    focus_by_origin={}
    for row in due:
        key=row["session_id"]
        if key not in focus_by_origin:
            focus_by_origin[key]=focus_for_original(db,learner_id,key)
    oldest=due[0]
    if (now-oldest["due_at"]).total_seconds()>=7*86400:
        chosen=oldest
        reason="long_overdue"
    else:
        chosen=next((row for row in due if focus_by_origin[row["session_id"]]["missed_stages"]),oldest)
        reason="recent_missed" if focus_by_origin[chosen["session_id"]]["missed_stages"] else "scheduled_due"
    return public(chosen,"start",reason,focus_by_origin[chosen["session_id"]])
