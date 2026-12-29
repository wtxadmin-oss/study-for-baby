"""Actual same-item review intervals, not an estimate of mastery.

A retake answer only contributes when its original has the same approved
competency, course version, stage and scored choice. Use elapsed time since
the previous committed scored choice in that exact lineage, not delay_days.
"""
from analytics import CORRECT, INCORRECT, scored_completion

# Physical recognition is a different observation modality, not an
# independently answered recall item. Unverified and ungraded are excluded.
CHOICE_CORRECT=CORRECT-{"physical_correct"}
CHOICE_RESULTS=sorted(CHOICE_CORRECT|INCORRECT)
INTERVAL_SECONDS=24*60*60


def same_item_review_intervals(db, learner_id):
    return db.execute(f"""WITH originals AS (
        SELECT DISTINCT ON (c.session_id,e.competency_id,e.stage)
               c.session_id,c.course_id,c.version,e.competency_id,k.term,
               e.stage,e.created_at,e.sequence,e.result
        FROM classrooms c JOIN classroom_events e USING(session_id)
        JOIN knowledge_entries k ON k.id=e.competency_id AND k.kind='competency'
        WHERE c.learner_id=%s AND {scored_completion('c')}
          AND e.stage IS NOT NULL AND e.result=ANY(%s)
          AND EXISTS(SELECT 1 FROM learner_reviews r
                     WHERE r.session_id=c.session_id AND r.learner_id=c.learner_id)
          AND NOT EXISTS(SELECT 1 FROM learner_reviews parent
                         WHERE parent.retake_session_id=c.session_id)
        ORDER BY c.session_id,e.competency_id,e.stage,e.created_at DESC,e.sequence DESC
    ), attempts AS (
        SELECT session_id AS original_id,session_id,competency_id,term,stage,
               created_at,sequence,result,false AS is_retake,true AS eligible
        FROM originals
        UNION ALL
        SELECT o.session_id,retake.session_id,o.competency_id,o.term,o.stage,
               e.created_at,e.sequence,e.result,true,{scored_completion('retake')}
        FROM originals o JOIN learner_reviews r ON r.session_id=o.session_id
        JOIN classrooms retake ON retake.session_id=r.retake_session_id AND
            retake.course_id=o.course_id AND retake.version=o.version
        JOIN classroom_events e ON e.session_id=retake.session_id AND
            e.stage=o.stage AND e.competency_id=o.competency_id
        WHERE r.learner_id=%s AND retake.learner_id=r.learner_id
          AND e.result=ANY(%s) AND (e.created_at,e.sequence)>(o.created_at,o.sequence)
    ), previous AS (
        SELECT *,lag(created_at) OVER (
            PARTITION BY original_id,competency_id,stage ORDER BY created_at,sequence
        ) AS previous_at
        FROM attempts
    ), observed AS (
        SELECT *,floor(extract(epoch FROM created_at-previous_at))::bigint AS seconds,
               result=ANY(%s) AS correct,
               row_number() OVER (PARTITION BY competency_id ORDER BY created_at DESC,sequence DESC) AS newest
        FROM previous WHERE is_retake AND eligible AND previous_at IS NOT NULL
    )
    SELECT competency_id,term,
           count(*) FILTER (WHERE seconds>= {INTERVAL_SECONDS} AND correct) AS spaced_correct,
           count(*) FILTER (WHERE seconds>= {INTERVAL_SECONDS} AND NOT correct) AS spaced_incorrect,
           count(*) FILTER (WHERE seconds< {INTERVAL_SECONDS} AND correct) AS short_correct,
           count(*) FILTER (WHERE seconds< {INTERVAL_SECONDS} AND NOT correct) AS short_incorrect,
           count(DISTINCT session_id) FILTER (WHERE seconds>= {INTERVAL_SECONDS}) AS spaced_sessions,
           count(DISTINCT session_id) AS review_sessions,
           max(seconds) FILTER (WHERE newest=1) AS latest_seconds,
           bool_or(correct) FILTER (WHERE newest=1) AS latest_correct,
           max(created_at) AS latest_at
    FROM observed GROUP BY competency_id,term ORDER BY latest_at DESC,competency_id""",
        (learner_id,CHOICE_RESULTS,learner_id,CHOICE_RESULTS,sorted(CHOICE_CORRECT))).fetchall()
