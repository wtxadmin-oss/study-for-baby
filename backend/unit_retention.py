"""Same original, same pinned private unit comprehension question.

Unlike shared competency statistics, this is source-local evidence. Compare
actual committed times, never plan days, and never treat a paper attempt or
an audio observation as a scored response.
"""
from collections import defaultdict

from retention import INTERVAL_SECONDS


def unit_review_comparisons(db, learner_id, session_ids):
    if not session_ids:
        return {}
    # The caller provides only its already family-scoped, paired original
    # unit retakes. Preserve the same learner/course/version and original
    # lineage on *every* event join. Both original and current retake must
    # have reached done; intermediate committed scores still count as
    # prior exposure even if that other retake was not completed.
    rows = db.execute("""WITH current_answers AS (
        SELECT DISTINCT ON (c.session_id,e.stage)
            c.session_id,c.course_id,c.version,c.learner_id,
            o.session_id AS original_id,e.stage,e.created_at,e.sequence,e.result
        FROM classrooms c JOIN learner_reviews r ON r.retake_session_id=c.session_id
            AND r.learner_id=c.learner_id
        JOIN classrooms o ON o.session_id=r.session_id AND o.learner_id=c.learner_id
            AND o.course_id=c.course_id AND o.version=c.version
        JOIN course_versions v ON v.course_id=c.course_id AND v.version=c.version
        JOIN classroom_events e ON e.session_id=c.session_id
        WHERE c.learner_id=%s AND c.session_id=ANY(%s) AND c.phase='done' AND o.phase='done'
            AND NOT EXISTS(SELECT 1 FROM learner_reviews origin_review
                           WHERE origin_review.retake_session_id=o.session_id)
            AND e.result IN ('comprehension_correct','comprehension_other')
            AND EXISTS(SELECT 1 FROM jsonb_array_elements(v.definition->'workflow') step
                       WHERE step->>'kind'='comprehension' AND step->>'id'=e.stage)
            AND NOT EXISTS(SELECT 1 FROM classroom_events conflict
                           WHERE conflict.session_id=e.session_id AND conflict.stage=e.stage
                           AND conflict.result IN ('comprehension_correct','comprehension_other','comprehension_unverified')
                           AND conflict.result<>e.result)
        ORDER BY c.session_id,e.stage,e.created_at DESC,e.sequence DESC
    )
    SELECT a.session_id,a.stage,initial.result AS original_result,
           previous.result AS previous_result,a.result AS current_result,
           previous.session_id=a.original_id AS previous_is_original,
           previous.created_at AS previous_at,a.created_at AS answered_at,
           floor(extract(epoch FROM a.created_at-previous.created_at))::bigint AS elapsed_seconds
    FROM current_answers a
    JOIN LATERAL (
        SELECT e.created_at,e.sequence,e.result
        FROM classroom_events e WHERE e.session_id=a.original_id AND e.stage=a.stage
           AND e.result IN ('comprehension_correct','comprehension_other')
           AND NOT EXISTS(SELECT 1 FROM classroom_events conflict
                           WHERE conflict.session_id=e.session_id AND conflict.stage=e.stage
                           AND conflict.result IN ('comprehension_correct','comprehension_other','comprehension_unverified')
                           AND conflict.result<>e.result)
        ORDER BY e.created_at DESC,e.sequence DESC LIMIT 1
    ) initial ON (initial.created_at,initial.sequence)<(a.created_at,a.sequence)
    JOIN LATERAL (
        SELECT e.session_id,e.created_at,e.sequence,e.result
        FROM classrooms earlier JOIN classroom_events e ON e.session_id=earlier.session_id
        WHERE earlier.learner_id=a.learner_id AND earlier.course_id=a.course_id
          AND earlier.version=a.version AND earlier.session_id<>a.session_id
          AND (earlier.session_id=a.original_id OR EXISTS(
               SELECT 1 FROM learner_reviews linked WHERE linked.session_id=a.original_id
                 AND linked.learner_id=a.learner_id AND linked.retake_session_id=earlier.session_id))
          AND e.stage=a.stage AND e.result IN ('comprehension_correct','comprehension_other')
          AND (e.created_at,e.sequence)>=(initial.created_at,initial.sequence)
          AND (e.created_at,e.sequence)<(a.created_at,a.sequence)
        ORDER BY e.created_at DESC,e.sequence DESC LIMIT 1
    ) previous ON true
    WHERE NOT EXISTS(SELECT 1 FROM classroom_events conflict
                     WHERE conflict.session_id=previous.session_id AND conflict.stage=a.stage
                     AND conflict.result IN ('comprehension_correct','comprehension_other','comprehension_unverified')
                     AND conflict.result<>previous.result)
    ORDER BY a.session_id,a.stage""", (learner_id, session_ids)).fetchall()
    result = defaultdict(list)
    for row in rows:
        elapsed = row["elapsed_seconds"]
        result[row["session_id"]].append({
            "stage": row["stage"], "original_correct": row["original_result"] == "comprehension_correct",
            "previous_correct": row["previous_result"] == "comprehension_correct",
            "current_correct": row["current_result"] == "comprehension_correct",
            "previous_is_original": row["previous_is_original"],
            "previous_at": row["previous_at"], "answered_at": row["answered_at"],
            "elapsed_seconds": elapsed, "spaced": elapsed >= INTERVAL_SECONDS,
        })
    return result
