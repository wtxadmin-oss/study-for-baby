"""Conservative local extraction of literal numbered activity prompts.

The PDF's text order is not proof of visual layout or full exercise coverage.
Source review, original audio binding and final classroom validation still apply.
"""
import re

from reader_storage import MAX_PAGE_TEXT

VERBS = r"(?:listen|look|read|write|draw|colour|color|circle|match|tick|count|trace|point|say|ask|answer|choose|complete|find|number|underline|cross|cut|stick|sing|chant|talk|play|spell|label|sort|connect|copy|put|make)"
START = re.compile(r"^[1-9][0-9]?(?:[.)][ ]*|[ ]+)" + VERBS + r"(?=[ .!?])", re.I)
NESTED = re.compile(r"(?:^| )[1-9][0-9]?(?:[.)][ ]*|[ ]+)" + VERBS + r"(?=[ .!?])", re.I)
AUDIO = re.compile(r"\b(?:listen|chant|sing|recording|audio|track)\b", re.I)
MAX_PER_PAGE = 12


def page_candidates(raw, *, reviewed_scan=False):
    """Return literal prompts and a reason if they need manual source inspection."""
    if not raw or not raw.strip():
        return [], "scan_region_required" if reviewed_scan else "scan_unreviewed"
    normalized = " ".join(raw.split())
    if len(normalized) > MAX_PAGE_TEXT:
        return [], "text_limit"
    folded = normalized.casefold()
    items = []
    ambiguous = False
    for row in raw.splitlines():
        label = " ".join(row.split())
        if not START.match(label):
            continue
        if (len(label) > 160 or len(label.split()) < 2 or
                any(ord(c) < 32 for c in label) or len(list(NESTED.finditer(label))) != 1):
            ambiguous = True
            continue
        phrase = label.casefold()
        position = folded.find(phrase)
        if position < 0 or folded.find(phrase, position + 1) >= 0:
            ambiguous = True
            continue
        items.append({"label": label, "position": position, "audio_may_be_required": bool(AUDIO.search(label))})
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
