"""Deterministic review guidance from committed, same-original scored evidence.

Never grade observations or infer mastery, never change a pinned course or
move due dates. A new retake pins guidance at launch.
"""
from analytics import CORRECT,INCORRECT,scored_completion

POLICY="latest_scored_stage_v1"
WINDOW=20
PLAN_SIZE=3
OVERDUE_SECONDS=7*86400


def _latest_rows(db,learner_id,original_ids):
    if not original_ids:
        return {}
    # Batch candidate originals. A different original on the same course
    # must not overwrite this task's latest scored stage.
    rows=db.execute(f"""SELECT DISTINCT ON (original.session_id,e.stage)
            original.session_id AS original_id,e.stage,e.result,e.created_at,e.sequence,
            k.id AS competency_id,k.term
        FROM classrooms original JOIN classrooms c
            ON c.learner_id=original.learner_id AND c.course_id=original.course_id
            AND c.version=original.version
        JOIN classroom_events e ON e.session_id=c.session_id
        LEFT JOIN knowledge_entries k ON k.id=e.competency_id AND k.kind='competency'
            AND k.status='approved'
        WHERE original.session_id=ANY(%s::uuid[]) AND original.learner_id=%s
            AND (c.session_id=original.session_id OR EXISTS(
                SELECT 1 FROM learner_reviews r WHERE r.session_id=original.session_id
                    AND r.learner_id=original.learner_id AND r.retake_session_id=c.session_id))
            AND {scored_completion('c')} AND e.stage IS NOT NULL AND e.result=ANY(%s)
        ORDER BY original.session_id,e.stage,e.created_at DESC,e.sequence DESC,c.session_id DESC""",
        (list(original_ids),learner_id,sorted(CORRECT|INCORRECT))).fetchall()
    grouped={}
    for row in rows:
        grouped.setdefault(str(row["original_id"]),[]).append(row)
    return grouped


def _focus(rows):
    missed=[row["stage"] for row in rows if row["result"] in INCORRECT]
    latest=max((row["created_at"] for row in rows),default=None)
    return {"policy":POLICY,"missed_stages":missed,"scored_stages":len(rows),
            "latest_scored_at":latest.isoformat() if latest is not None else None}


def focus_for_original(db,learner_id,original_id):
    return _focus(_latest_rows(db,learner_id,[original_id]).get(str(original_id),[]))


def _competencies(rows):
    # Use missed stages if present; otherwise describe the observed targets.
    relevant=[row for row in rows if row["result"] in INCORRECT] or rows
    return {str(row["competency_id"]):row["term"] for row in relevant if row["competency_id"]}


def _recently_reviewed(db,learner_id):
    # Actual scored completed retake within 24h; not merely its scheduled day,
    # room creation, or an unverified-only ending.
    rows=db.execute(f"""SELECT DISTINCT c.course_id,k.id AS competency_id
        FROM learner_reviews r JOIN classrooms original ON original.session_id=r.session_id
        JOIN classrooms c ON c.session_id=r.retake_session_id AND c.learner_id=r.learner_id
            AND c.course_id=original.course_id AND c.version=original.version
        JOIN classroom_events e ON e.session_id=c.session_id
        LEFT JOIN knowledge_entries k ON k.id=e.competency_id AND k.kind='competency'
            AND k.status='approved'
        WHERE r.learner_id=%s AND original.learner_id=r.learner_id
            AND {scored_completion('c')} AND e.result=ANY(%s)
            AND e.created_at>now()-interval '24 hours' AND e.created_at<=now()
        """,(learner_id,sorted(CORRECT|INCORRECT))).fetchall()
    return ({row["course_id"] for row in rows},
            {str(row["competency_id"]) for row in rows if row["competency_id"]})


def recommended_reviews(db,learner_id):
    """Primary recommendation plus at most three distinct due courses."""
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
    def public(row,action,reason,rows=()):
        competencies=_competencies(rows)
        return {"review_id":str(row["id"]),"course_id":row["course_id"],"version":row["version"],
                "title":row["title"],"delay_days":row["delay_days"],"due_at":row["due_at"],
                "action":action,"reason":reason,"focus_count":len(_focus(rows)["missed_stages"]),
                "competency_terms":list(dict.fromkeys(competencies.values()))[:4]}
    if started:
        return public(started,"resume","unfinished"),[]
    eligible=joins+f" AND r.retake_session_id IS NULL AND {scored_completion('c')}"
    candidates=db.execute(projection+eligible+f" ORDER BY r.due_at,r.id LIMIT {WINDOW}",
                          (learner_id,)).fetchall()
    if not candidates:
        return None,[]
    now=db.execute("SELECT now() AS now").fetchone()["now"]
    due=[row for row in candidates if row["due_at"]<=now]
    if not due:
        return public(candidates[0],"wait","not_due"),[]

    # One oldest due task per course supplements the chronological window;
    # twenty copies of one lesson cannot exclude every other course.
    more=db.execute("SELECT * FROM ("+projection.replace("SELECT ","SELECT DISTINCT ON (c.course_id) ",1)+
        eligible+""" AND r.due_at<=now() ORDER BY c.course_id,r.due_at,r.id
        ) different_courses ORDER BY due_at,id LIMIT """+str(WINDOW),(learner_id,)).fetchall()
    all_due={row["id"]:row for row in due+more}
    all_due=sorted(all_due.values(),key=lambda row:(row["due_at"],row["id"]))
    by_original=_latest_rows(db,learner_id,{row["session_id"] for row in all_due})
    def rows_for(row):
        return by_original.get(str(row["session_id"]),[])
    def has_miss(row):
        return any(e["result"] in INCORRECT for e in rows_for(row))
    def overdue(row):
        return (now-row["due_at"]).total_seconds()>=OVERDUE_SECONDS
    def reason(row):
        return "long_overdue" if overdue(row) else "recent_missed" if has_miss(row) else "scheduled_due"
    recent,recent_targets=_recently_reviewed(db,learner_id)
    # Preserve the familiar primary ordering for unfinished/long-overdue work.
    # Otherwise vary the next course after actual recent scored completion.
    oldest=due[0]
    if overdue(oldest):
        chosen=oldest
        primary_reason="long_overdue"
    else:
        baseline=next((row for row in due if has_miss(row)),oldest)
        fresh=[row for row in all_due if row["course_id"] not in recent]
        chosen=(min(fresh,key=lambda row:(not has_miss(row),
                    not bool(set(_competencies(rows_for(row)))-recent_targets),row["due_at"],row["id"]))
                if baseline["course_id"] in recent and fresh else baseline)
        primary_reason="varied_recent" if chosen["id"]!=baseline["id"] else reason(chosen)
    primary=public(chosen,"start",primary_reason,rows_for(chosen))
    plan=[primary]
    used_courses={chosen["course_id"]}
    used_targets=recent_targets|set(_competencies(rows_for(chosen)))
    while len(plan)<PLAN_SIZE:
        remaining=[row for row in all_due if row["course_id"] not in used_courses]
        if not remaining:
            break
        def ranking(row):
            if overdue(row):
                return (0,0,0,row["due_at"],row["id"])
            novelty=bool(set(_competencies(rows_for(row)))-used_targets)
            return (1 if has_miss(row) else 2,int(row["course_id"] in recent),
                    not novelty,row["due_at"],row["id"])
        chosen=min(remaining,key=ranking)
        plan.append(public(chosen,"start",reason(chosen),rows_for(chosen)))
        used_courses.add(chosen["course_id"])
        used_targets.update(_competencies(rows_for(chosen)))
    return primary,plan


def recommended_review(db,learner_id):
    return recommended_reviews(db,learner_id)[0]
