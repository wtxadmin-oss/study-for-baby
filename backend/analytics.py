"""Aggregate teaching evidence, not mastery assessments."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import Depends, Query

# A detector sees a target in 2D imagery, not independent recall or a real object.
CORRECT={"listening_correct","picture_correct","transfer_correct","letter_correct","comprehension_correct","exercise_correct"}
INCORRECT={"listening_other","picture_other","transfer_other","letter_other","comprehension_other","exercise_other"}
OBSERVATION={"physical_correct","unit_object_observed","demo_viewed","audio_played","reading_viewed","media_viewed","workbook_attempted","pupil_activity_attempted","pupil_activity_audio_completed","workbook_audio_completed","pupil_audio_completed"}


def classify(result):
    return ("correct" if result in CORRECT else "incorrect" if result in INCORRECT else
            "observation" if result in OBSERVATION else "unverified")


def scored_completion(room_alias):
    """SQL predicate for terminal rooms with usable scored evidence.

    Aliases are internal query constants, never request input. Keep the
    result vocabulary aligned with classify(), including scored wrong answers.
    Source-dependent legacy endings cannot establish a completed review.
    """
    if room_alias not in {"c","retake"}:
        raise ValueError("Unknown classroom alias")
    valid=",".join("'"+value+"'" for value in sorted(CORRECT | INCORRECT))
    return f"""({room_alias}.phase='done'
        AND COALESCE({room_alias}.result,'')<>'caption_unverified'
        AND EXISTS(SELECT 1 FROM classroom_events scored
            WHERE scored.session_id={room_alias}.session_id
              AND scored.stage IS NOT NULL AND scored.result IN ({valid})))"""


def summarize(rows):
    grouped=defaultdict(lambda:{"correct":0,"incorrect":0,"unverified":0,"observation":0})
    for row in rows:
        key=(row["course_id"],row["version"],row["activity"],row["retake"])
        category=classify(row["result"])
        grouped[key][category]+=row["count"]
    output=[]
    for (course,version,activity,retake),values in grouped.items():
        denominator=values["correct"]+values["incorrect"]
        advisory=("Review prompts and practice design." if denominator>=5 and values["incorrect"]*2>=denominator
                  else "Check device and media availability." if values["unverified"]>=5 and values["unverified"]>denominator
                  else None)
        output.append({"course_id":course,"version":version,"activity":activity,"retake":retake,**values,
                       "valid":denominator,"advisory":advisory})
    return output


def install_analytics(app,database,require_editor):
    @app.get("/api/studio/analytics",dependencies=[Depends(require_editor)])
    def analytics(days:int=Query(30,ge=1,le=90)):
        since=datetime.now(timezone.utc)-timedelta(days=days)
        with database.transaction() as db:
            rows=db.execute("""SELECT c.course_id,c.version,COALESCE(e.stage,'unknown') AS activity,
                 COALESCE(r.delay_days,0) AS retake,e.result,count(*) AS count
                 FROM classroom_events e JOIN classrooms c USING(session_id)
                 LEFT JOIN learner_reviews r ON r.retake_session_id=c.session_id
                 WHERE c.started_at >= %s AND NOT EXISTS(SELECT 1 FROM family_courses f WHERE f.course_id=c.course_id)
                 GROUP BY 1,2,3,4,5 ORDER BY 1,2,3,4,5""",(since,)).fetchall()
            trend=db.execute("""SELECT (c.started_at AT TIME ZONE 'UTC')::date AS day,c.course_id,c.version,
              COALESCE(r.delay_days,0) AS retake,count(*) AS started,
              count(*) FILTER (WHERE c.phase='done') AS completed,
              count(*) FILTER (WHERE NOT EXISTS(SELECT 1 FROM classroom_events e WHERE e.session_id=c.session_id)) AS no_events
              FROM classrooms c LEFT JOIN learner_reviews r ON r.retake_session_id=c.session_id
              WHERE c.started_at >= %s AND NOT EXISTS(SELECT 1 FROM family_courses f WHERE f.course_id=c.course_id)
              GROUP BY 1,2,3,4 ORDER BY 1,2,3,4""",(since,)).fetchall()
            provenance=db.execute("""SELECT DISTINCT c.course_id,c.version,
              (v.knowledge_preparation_id IS NOT NULL) AS has_provenance
              FROM classrooms c JOIN course_versions v USING(course_id,version)
              WHERE c.started_at >= %s AND v.release_channel<>'family' ORDER BY 1,2""",(since,)).fetchall()
        return {"days":days,"evidence":summarize(rows),"trend":trend,"versions":provenance}
