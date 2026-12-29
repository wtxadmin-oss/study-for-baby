"""Suggest another published illustration for an already observed learning target.

This opens a normal guided course, never a transfer assessment. An asset ID
difference is only a conservative way to avoid showing the exact previous
answer image; it does not establish conceptual novelty or mastery.
"""
from analytics import scored_completion
from curriculum import definition
from retention import CHOICE_RESULTS

LIMIT = 3
KINDS = {"picture", "letter"}


def target_assets(draft):
    for step in draft.workflow or []:
        if step.kind in KINDS and step.competency_id and step.correct_option_id:
            asset = next(o.asset_id for o in step.options if o.id == step.correct_option_id)
            yield step.competency_id, asset


def alternatives(db, learner_id):
    # Only a completed classroom's actual scored choices trigger a suggestion.
    # Latest wrong answers come first; neither device failure nor observation
    # qualifies. A retired knowledge target must not be newly recommended.
    scores = db.execute(f"""SELECT DISTINCT ON (e.competency_id)
            e.competency_id,k.term,e.result,e.created_at
        FROM classroom_events e JOIN classrooms c USING(session_id)
        JOIN knowledge_entries k ON k.id=e.competency_id
        WHERE c.learner_id=%s AND {scored_completion('c')}
          AND k.kind='competency' AND k.status='approved'
          AND e.result=ANY(%s)
        ORDER BY e.competency_id,e.created_at DESC,e.sequence DESC""",
        (learner_id,CHOICE_RESULTS)).fetchall()
    if not scores:
        return []
    scores.sort(key=lambda s:(s['result'].endswith('_other'),s['created_at']),reverse=True)
    # Exclude any previously opened course entirely and all prior target
    # images, even if a previous guided activity was not actually scored.
    opened = db.execute("""SELECT DISTINCT v.* FROM classrooms c JOIN course_versions v
        USING(course_id,version) WHERE c.learner_id=%s""",(learner_id,)).fetchall()
    seen = {}
    for row in opened:
        for competency,asset in target_assets(definition(row)):
            seen.setdefault(competency,set()).add(asset)
    candidates = db.execute("""SELECT v.* FROM active_courses a JOIN course_versions v
        USING(course_id,version)
        WHERE NOT a.paused AND v.release_channel='formal'
          AND NOT EXISTS(SELECT 1 FROM classrooms c WHERE c.learner_id=%s AND c.course_id=a.course_id)
        ORDER BY a.course_id""",(learner_id,)).fetchall()
    # One card per course; only picture/letter examples with a different
    # answer asset from the learner's earlier courses. Never expose that asset
    # or an answer ID in the recommendation response.
    result=[]
    picked=set()
    for score in scores:
        competency=score['competency_id']
        if not seen.get(competency):
            continue
        for row in candidates:
            if row['course_id'] in picked:
                continue
            draft=definition(row)
            if any(ref==competency and asset not in seen[competency]
                    for ref,asset in target_assets(draft)):
                result.append({'course_id':row['course_id'],'version':row['version'],
                               'title':draft.title,'competency_id':competency,'term':score['term']})
                picked.add(row['course_id'])
                break
        if len(result)>=LIMIT:
            break
    return result
