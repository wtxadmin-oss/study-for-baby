"""Local supplemental reading checks from narrow literal beginner-English facts.

This is deliberately not a language model, a publisher answer key, or general
natural-language understanding. Unsupported and conflicting pages stay manual.
The guardian must review all choices against the pinned original before use.
"""
import re

from reader_storage import MAX_PAGE_TEXT
from reader_ocr import reviewed_text

OBJECT = r"(?:school bag|teddy bear|apple|bag|ball|bed|book|bottle|box|bus|car|cat|chair|clock|cup|desk|dog|door|hat|house|kite|pen|pencil|ruler|shoe|star|table|toy|train|tree|window)"
COLORS = ("red", "blue", "green", "yellow", "black", "white", "brown", "orange", "pink", "purple")
COLOR = re.compile(rf"The (?P<subject>{OBJECT}) is (?P<color>{'|'.join(COLORS)})\.", re.I)
PLACE = re.compile(rf"The (?P<subject>{OBJECT}) is (?P<relation>on|under|in) the (?P<location>{OBJECT})\.", re.I)
# A sentence can look simple while surrounding prose negates, hypothesizes,
# quotes, or refers back to its object. Leave these contexts for human review.
UNSAFE_CONTEXT = re.compile(r"""["“”‘’]|(?:^|\s)'|'(?:\s|$)|\b(?:if|maybe|perhaps|imagine|pretend|would|could|might|not|never|unless)\b|n['’]t\b|\b(?:it|this|that|they|he|she|its|their|his|her)\b""",re.I)
MAX_PER_PAGE = 4


def normalized(value):
    return " ".join(value.split())


def occurrences(text, phrase):
    return len(re.findall(r"(?<!\w)"+re.escape(phrase)+r"(?!\w)", text, re.I))


def page_candidates(raw, page):
    text = normalized(raw)
    if not text:
        return [], "manual_review"
    if len(text) > MAX_PAGE_TEXT:
        return [], "text_limit"
    if UNSAFE_CONTEXT.search(text):
        return [], "manual_review"
    items = []
    ambiguous = False
    # Native PDF row boundaries can separate titles from complete sentences.
    # Never join a split or incomplete statement into a new fact. Reviewed
    # scan text has already been flattened, so only sentence punctuation
    # provides a reliable boundary there.
    for row in raw.splitlines():
        for sentence in re.split(r"(?<=[.!?]) +", normalized(row)):
            match = COLOR.fullmatch(sentence)
            location = PLACE.fullmatch(sentence) if match is None else None
            matched = match or location
            if not matched:
                continue
            subject = matched["subject"].lower()
            if occurrences(text, subject) != 1 or occurrences(text, sentence) != 1:
                ambiguous = True
                continue
            if match:
                value = match["color"].lower()
                alternative = next((c for c in COLORS if c != value and not occurrences(text, c)), None)
                question = f"What color is the {subject}?"
            else:
                relation, place = location["relation"].lower(),location["location"].lower()
                if subject == place:
                    ambiguous = True
                    continue
                value = f"{relation} the {place}"
                other = "under" if relation=="on" else "on"
                alternative = f"{other} the {place}"
                if occurrences(text, alternative):
                    alternative = None
                question = f"Where is the {subject}?"
            if alternative is None:
                ambiguous = True
                continue
            items.append({"page":page,"question":question,"correct":value.capitalize(),
                          "alternate":alternative.capitalize(),"evidence":sentence})
    if len(items)>MAX_PER_PAGE:
        ambiguous=True
    return items[:MAX_PER_PAGE], "partial_candidates" if items and ambiguous else (
        "candidates" if items else "manual_review")


def collect_candidates(reader, first, last, printed_first, scans):
    pages = []
    seen = set()
    for page in range(first,last+1):
        origin = None
        try:
            raw = reader.pages[page-1].extract_text() or ""
            if normalized(raw):
                origin = "pdf_text"
                found,status = page_candidates(raw,page)
            elif str(page) in scans:
                origin = "guardian_reviewed_scan"
                found,status = page_candidates(reviewed_text(scans[str(page)]),page)
            else:
                found,status = [],"scan_unreviewed"
        except Exception:
            found,status = [],"extraction_failed"
        # The existing course invariant prohibits duplicate question wording
        # even across pages; the first source-ordered occurrence is offered.
        candidates = []
        for item in found:
            key = item["question"].casefold()
            if key not in seen:
                seen.add(key)
                candidates.append(item)
        if len(candidates)<len(found):
            status = "partial_candidates" if candidates else "manual_review"
        printed = printed_first+page-first if printed_first is not None else None
        pages.append({"page":page,"printed_page":printed if printed is None or printed<=9999 else None,
                      "origin":origin,"status":status,"candidates":candidates})
    return pages
