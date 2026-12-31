"""Conservative local extraction of literal numbered activity prompts.

The PDF's text order is not proof of visual layout or full exercise coverage.
Source review, original audio binding and final classroom validation still apply.
"""
from collections import Counter
import re

from reader_storage import MAX_PAGE_TEXT

VERBS = r"(?:listen|look|read|write|draw|colour|color|circle|match|tick|count|trace|point|say|ask|answer|choose|complete|find|number|underline|cross|cut|stick|sing|chant|talk|play|spell|label|sort|connect|copy|put|make)"
NUMBER = r"[1-9][0-9]?"
DECIMAL = r"[0-9]{1,2}\.[0-9]{1,2}"
MARKER = rf"(?:{DECIMAL}|\({DECIMAL}\))"
# A recording locator is plausible only alongside a separate integer exercise
# number and an actual listening/singing instruction. Never interpret a lone
# decimal, a body number, or a second locator as an original exercise.
START = re.compile(
    rf"(?<!\S)(?:(?P<exercise_first>{NUMBER})[.)]? (?P<marker_after>{MARKER}) |"
    rf"(?P<marker_before>{MARKER}) (?P<exercise_after>{NUMBER})[.)]? |"
    rf"(?P<exercise_plain>{NUMBER})(?:[.)] *| +))(?P<verb>{VERBS})(?=[ .!?]|$)", re.I)
AUDIO = re.compile(r"\b(?:listen|chant|sing|recording|audio|track)\b", re.I)
AUDIO_ACTION = re.compile(r"\b(?:listen|chant|sing)\b", re.I)
BARE_MARKER = re.compile(MARKER)
DECIMAL_IN_BODY = re.compile(r"(?<![\w.])"+DECIMAL+r"(?!\w|\.\d)")
NUMERIC_START = re.compile(r"^\(?[0-9]")
DANGLING = re.compile(r"(?:\b(?:and|or|then|to|with|the|a|an|of|for|in|on)|[,;:\-])$", re.I)
CONTINUATION = re.compile(r"^(?:and|or|then|to|with)\b", re.I)
COMPLETE = re.compile(r"(?:[.!?]|[.!?] track [0-9]{1,2}(?:\.[0-9]{1,2})?)$", re.I)
MAX_PER_PAGE = 12


def activity_number(match):
    return match["exercise_first"] or match["exercise_after"] or match["exercise_plain"]


def page_candidates(raw, *, reviewed_scan=False):
    """Return literal prompts and a reason if they need manual source inspection."""
    if not raw or not raw.strip():
        return [], "scan_region_required" if reviewed_scan else "scan_unreviewed"
    normalized = " ".join(raw.split())
    if len(normalized) > MAX_PAGE_TEXT:
        return [], "text_limit"
    folded = normalized.casefold()
    lines = [" ".join(row.split()) for row in raw.splitlines() if row.strip()]
    matches = [START.match(line) for line in lines]
    numbers = Counter(activity_number(match) for match in matches if match)
    items = []
    ambiguous = False
    for i, (label, match) in enumerate(zip(lines, matches)):
        if not match:
            # A track-shaped number without an independent exercise anchor, or
            # a numbered audio-looking line we cannot parse, needs manual review.
            if BARE_MARKER.fullmatch(label) or (NUMERIC_START.match(label) and AUDIO_ACTION.search(label)):
                ambiguous = True
            continue
        marker = match["marker_after"] or match["marker_before"]
        body = label[match.start("verb"):]
        following = lines[i+1] if i+1 < len(lines) else ""
        next_numbered = i+1 < len(lines) and matches[i+1] is not None
        complete = COMPLETE.search(label) is not None
        # Never join extracted rows. Text order is not page layout. An
        # unpunctuated final/wrapped line or explicit continuation needs review
        # unless a separate numbered instruction clearly bounds it.
        incomplete = DANGLING.search(label) or (not complete and not next_numbered) or (
            bool(following) and CONTINUATION.match(following))
        if (len(label) > 160 or len(label.split()) < 2 or
                any(ord(c) < 32 for c in label) or START.search(label, match.end()) or
                numbers[activity_number(match)] != 1 or incomplete or
                (marker and (not AUDIO_ACTION.search(body) or DECIMAL_IN_BODY.search(body)))):
            ambiguous = True
            continue
        phrase = label.casefold()
        position = folded.find(phrase)
        if position < 0 or folded.find(phrase, position + 1) >= 0:
            ambiguous = True
            continue
        item = {"label": label, "position": position, "audio_may_be_required": bool(AUDIO.search(label))}
        if marker:
            item["track_locator_suggestion"] = marker.strip("()")
        items.append(item)
    if len(items) > MAX_PER_PAGE:
        ambiguous = True
    return items[:MAX_PER_PAGE], "partial_candidates" if items and ambiguous else (
        "candidates" if items else "manual_review")


def collect_candidates(reader, first, last, printed_first, scans):
    pages = []
    for page in range(first, last + 1):
        try:
            raw = reader.pages[page - 1].extract_text() or ""
            candidates, status = page_candidates(raw, reviewed_scan=str(page) in scans)
        except Exception:
            candidates, status = [], "extraction_failed"
        printed = printed_first + page - first if printed_first is not None else None
        pages.append({"page": page, "printed_page": printed if printed is None or printed <= 9999 else None,
                      "status": status, "candidates": candidates})
    return pages
