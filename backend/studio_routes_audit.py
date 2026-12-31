"""Bounded structural rehearsal over the same transition function as the classroom.

Only editor preview data is returned; no classroom rows, provider calls, asset
checks, or answer keys. It is a review aid, not an approval or mastery test.
"""
from collections import deque
from uuid import UUID

from fastapi import HTTPException
from pydantic import ValidationError

from analytics import CORRECT, INCORRECT
from curriculum import STEPS, start_phase
from domain import Attempt, transition


def _phases(draft):
    planned = []
    states = {}
    issues = []
    if draft.workflow:
        for step in draft.workflow:
            planned.append(step.id)
            phases = [(step.id, False)]
            if step.kind == "listening":
                phases.append((step.id + "-choice", True))
            for phase, is_choice in phases:
                if phase in states or len(phase) > 40:
                    issues.append({"phase": phase, "reason": "ambiguous_or_invalid_phase"})
                states[phase] = (step.kind, step, is_choice)
    else:
        planned = list(draft.order or (("listening",) if "listening" in draft.activities else ()) + STEPS[draft.flow])
        for phase in planned:
            states[phase] = (phase, draft.activities[phase], False)
            if phase == "listening":
                states["listening_choice"] = (phase, draft.activities[phase], True)
    return planned, states, issues


def _outcomes(draft, kind, activity, is_choice):
    if kind == "listening":
        if not is_choice:
            return [{"kind": "audio_played"}, {"kind": "audio_fallback"}]
        choices = [(f"option-{i}" if draft.workflow else option.id, option.id)
                   for i, option in enumerate(activity.options, 1)]
        return [{"kind": "listening", "choice": next(value for value, oid in choices
                 if oid == activity.correct_option_id)},
                {"kind": "listening", "choice": next(value for value, oid in choices
                 if oid != activity.correct_option_id)}, {"kind": "audio_fallback"}]
    if kind in {"picture", "transfer", "letter", "comprehension", "exercise"}:
        return [{"kind": "picture" if draft.workflow else kind, "choice": option}
                for option in (activity.correct_option_id, next(
                    item.id for item in activity.options if item.id != activity.correct_option_id))]
    if kind == "vision":
        target = activity.target if draft.workflow else "ball"
        return [{"kind": "vision", "choice": target, "confidence": .95, "source": "local"},
                {"kind": "vision", "choice": "other", "confidence": .95, "source": "local"},
                {"kind": "vision", "choice": target, "confidence": .3, "source": "local"},
                {"kind": "camera_unavailable"}, {"kind": "timeout"}]
    if kind == "speaking":
        return [{"kind": "practice_done"}, {"kind": "practice_skip"}]
    if kind in {"demo", "reading"}:
        return [{"kind": "continue"}]
    # Private source-specific steps must use their own family rehearsal flow.
    return []


def audit_routes(draft):
    planned, states, issues = _phases(draft)
    start = start_phase(draft)
    result = {"start": start, "planned": planned, "edges": [], "unreachable": [],
              "issues": issues, "unscored_path": None}
    if issues:
        return result
    visited = set()
    queue = deque([start])
    adjacency = {}
    while queue:
        phase = queue.popleft()
        if phase == "done" or phase in visited:
            continue
        visited.add(phase)
        if phase not in states:
            issues.append({"phase": phase, "reason": "unknown_phase"})
            continue
        kind, activity, is_choice = states[phase]
        candidates = _outcomes(draft, kind, activity, is_choice)
        if not candidates:
            issues.append({"phase": phase, "reason": "unsupported_source"})
            continue
        edges = adjacency[phase] = []
        for payload in candidates:
            try:
                event = Attempt(event_id=UUID(int=0), activity_id=phase, **payload)
                target, outcome = transition(draft, phase, event)
            except (HTTPException, ValidationError):
                issues.append({"phase": phase, "reason": "transition_rejected"})
                continue
            edge = {"stage": phase, "result": outcome, "target": target}
            if edge not in edges:
                edges.append(edge)
                queue.append(target)
    result["edges"] = [edge for phase in states for edge in adjacency.get(phase, [])]
    result["unreachable"] = [step for step in planned if step not in visited]
    # Explore only non-scoring transitions. This finds a witness without
    # enumerating exponentially many full paths or confusing skipped media
    # with wrong answers.
    queue = deque([(start, [])])
    seen = set()
    while queue:
        phase, path = queue.popleft()
        if phase == "done":
            result["unscored_path"] = path
            break
        if phase in seen:
            continue
        seen.add(phase)
        for edge in adjacency.get(phase, []):
            if edge["result"] not in CORRECT | INCORRECT:
                queue.append((edge["target"], [*path, edge]))
    return result
