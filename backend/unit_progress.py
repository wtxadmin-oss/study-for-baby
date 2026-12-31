"""Read-only, session-specific evidence from the pinned paired unit workflow."""
from collections import defaultdict

from unit_retention import unit_review_comparisons
from curriculum import UNIT_OBJECT_PREFIX


def summarize_unit(workflow, events):
    """Count distinct planned steps, not event rows or combined attempts.

    Observations and ungraded paper attempts never count as scored answers.
    Conflicting terminal results remain unverified rather than inflating totals.
    """
    by_step = defaultdict(set)
    for event in events:
        by_step[event["stage"]].add(event["result"])
    reading = {"total": 0, "viewed": 0, "audio_played": 0, "audio_skipped": 0}
    understanding = {"total": 0, "correct": 0, "incorrect": 0, "unverified": 0}
    pupil_activities = {"total": 0, "attempted": 0, "unverified": 0}
    workbook = {"total": 0, "attempted": 0, "unverified": 0, "audio_played": 0}
    media = {"total": 0, "viewed": 0, "unverified": 0}
    objects = {"total": 0, "observed": 0, "unverified": 0}
    for step in workflow:
        results = by_step[step["id"]]
        if step["kind"] == "reading":
            reading["total"] += 1
            reading["viewed"] += int("reading_viewed" in results)
            reading["audio_played"] += int("pupil_audio_completed" in results)
            reading["audio_skipped"] += int("pupil_audio_unavailable" in results
                                           and "pupil_audio_completed" not in results)
        elif step["kind"] == "comprehension":
            understanding["total"] += 1
            terminal = results & {"comprehension_correct", "comprehension_other", "comprehension_unverified"}
            if terminal == {"comprehension_correct"}:
                understanding["correct"] += 1
            elif terminal == {"comprehension_other"}:
                understanding["incorrect"] += 1
            elif terminal:
                understanding["unverified"] += 1
        elif step["kind"] == "media":
            media["total"] += 1
            terminal = results & {"media_viewed", "media_unavailable"}
            if terminal == {"media_viewed"}:
                media["viewed"] += 1
            elif terminal:
                media["unverified"] += 1
        elif step["kind"] == "vision" and step["id"].startswith(UNIT_OBJECT_PREFIX):
            objects["total"] += 1
            terminal=results & {"unit_object_observed","unit_object_unverified"}
            if terminal=={"unit_object_observed"}:
                objects["observed"] += 1
            elif terminal:
                objects["unverified"] += 1
        elif step["kind"] == "pupil_activity":
            pupil_activities["total"] += 1
            if "pupil_activity_audio_completed" in results:
                pupil_activities["audio_played"]=pupil_activities.get("audio_played",0)+1
            terminal=results & {"pupil_activity_attempted","pupil_activity_unavailable"}
            if terminal=={"pupil_activity_attempted"}:
                pupil_activities["attempted"] += 1
            elif terminal:
                pupil_activities["unverified"] += 1
        elif step["kind"] == "workbook":
            workbook["total"] += 1
            terminal = results & {"workbook_attempted", "workbook_unavailable"}
            if terminal == {"workbook_attempted"}:
                workbook["attempted"] += 1
            elif terminal:
                workbook["unverified"] += 1
            workbook["audio_played"] += int("workbook_audio_completed" in results)
    return {"reading": reading, "understanding": understanding, "workbook": workbook,
            **({"pupil_activities":pupil_activities} if pupil_activities["total"] else {}),
            **({"media": media} if media["total"] else {}),
            **({"objects": objects} if objects["total"] else {})}


def attach_unit_progress(db, fid, learner_id, rooms):
    """Enrich at most the already bounded recent rooms; never expose source text."""
    if not rooms:
        return
    ids = [room["session_id"] for room in rooms]
    sources = db.execute("""SELECT c.session_id, v.definition->'workflow' AS workflow,
            m.manifest->>'unit_title' AS unit_title,
            m.manifest->>'unit_number' AS unit_number,
            m.manifest->>'coverage' AS coverage,
            m.manifest->'pupil_book'->>'series' AS series,
            m.manifest->'pupil_book'->>'edition' AS edition,
            m.manifest->'pupil_book'->>'level' AS level,
            r.delay_days AS review_days
        FROM classrooms c JOIN course_versions v USING(course_id,version)
        JOIN family_courses f ON f.course_id=c.course_id AND f.version=c.version
            AND f.family_id=%s
        JOIN family_unit_sources m ON m.family_id=f.family_id
            AND m.id::text=f.source_snapshot->>'manifest_id'
            AND m.digest=f.source_snapshot->>'manifest_digest'
        LEFT JOIN learner_reviews r ON r.retake_session_id=c.session_id AND r.learner_id=c.learner_id
        WHERE c.learner_id=%s AND c.session_id=ANY(%s)
            AND f.source_snapshot->>'source_kind'='private-reader'
            AND f.source_snapshot->>'reader_owner'=f.family_id::text
            AND jsonb_typeof(m.manifest->'activity_book')='object'
        """, (fid, learner_id, ids)).fetchall()
    if not sources:
        return
    by_room = defaultdict(list)
    for event in db.execute("""SELECT e.session_id,e.stage,e.result FROM classroom_events e
            JOIN classrooms c USING(session_id)
            WHERE c.learner_id=%s AND e.session_id=ANY(%s) AND e.stage IS NOT NULL""",
            (learner_id, [source["session_id"] for source in sources])).fetchall():
        by_room[event["session_id"]].append(event)
    by_id = {source["session_id"]: source for source in sources}
    comparisons = unit_review_comparisons(db, learner_id, [
        room["session_id"] for room in rooms if room["phase"] == "done"
        and room["session_id"] in by_id and by_id[room["session_id"]]["review_days"] is not None])
    for room in rooms:
        source = by_id.get(room["session_id"])
        if not source or not source["workflow"]:
            continue
        counts = summarize_unit(source["workflow"], by_room[room["session_id"]])
        room["unit_progress"] = {**counts,
            "review_comparisons": comparisons.get(room["session_id"], []),
            **{key: source[key] for key in ("series", "edition", "level", "unit_number",
                                             "unit_title", "coverage", "review_days")}}
