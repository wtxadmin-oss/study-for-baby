from unit_progress import summarize_unit


def test_unit_progress_separates_planned_steps_and_evidence():
    workflow = [{"id": key, "kind": kind} for key, kind in [
        ("p1", "reading"), ("p2", "reading"), ("p3", "reading"),
        ("q1", "comprehension"), ("q2", "comprehension"), ("q3", "comprehension"),
        ("w1", "workbook"), ("w2", "workbook"), ("w3", "workbook")]]
    events = [{"stage": key, "result": result} for key, result in [
        ("p1", "reading_viewed"), ("p1", "reading_viewed"),
        ("p1", "pupil_audio_unavailable"), ("p1", "pupil_audio_completed"),
        ("p2", "pupil_audio_unavailable"),
        ("q1", "comprehension_correct"), ("q1", "comprehension_correct"),
        ("q2", "comprehension_other"), ("q2", "comprehension_correct"),
        ("w1", "workbook_audio_completed"), ("w1", "workbook_attempted"),
        ("w2", "workbook_unavailable"),
        ("w3", "comprehension_correct"), ("foreign", "reading_viewed")]]
    assert summarize_unit(workflow, events) == {
        "reading": {"total": 3, "viewed": 1, "audio_played": 1, "audio_skipped": 1},
        "understanding": {"total": 3, "correct": 1, "incorrect": 0, "unverified": 1},
        "workbook": {"total": 3, "attempted": 1, "unverified": 1, "audio_played": 1}}
