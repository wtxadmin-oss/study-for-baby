"""Optional guardian teaching notes, limited to the active original pupil page."""
from collections import Counter
import re
from typing import Annotated

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

MAX_VOCABULARY = 20
MAX_PER_PAGE = 4
PHRASE = re.compile(r"[A-Za-z]+(?:[ '\-][A-Za-z]+)*")


class ReaderVocabulary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: int = Field(ge=1, le=40, strict=True)
    phrase: Annotated[str, StringConstraints(strip_whitespace=True,min_length=1,max_length=64,strict=True)]
    explanation: Annotated[str, StringConstraints(strip_whitespace=True,min_length=1,max_length=160,strict=True)]


class DraftVocabulary(BaseModel):
    model_config = ConfigDict(extra="forbid")
    page: int = Field(ge=1, le=40, strict=True)
    phrase: Annotated[str, StringConstraints(max_length=64,strict=True)]
    explanation: Annotated[str, StringConstraints(max_length=160,strict=True)]


def normalized(text):
    return " ".join(text.split()).casefold()


def check_vocabulary(pages, notes):
    """The selected phrase must be present as a whole phrase on its own page."""
    ordered = [n.page for n in notes]
    keys = [(n.page,normalized(n.phrase)) for n in notes]
    if (len(notes)>MAX_VOCABULARY or ordered!=sorted(ordered)
            or len(set(keys))!=len(keys) or any(n>MAX_PER_PAGE for n in Counter(ordered).values())):
        raise HTTPException(422,"Choose distinct vocabulary notes in original page order (at most four per page).")
    for note in notes:
        text = pages.get(note.page)
        phrase = normalized(note.phrase)
        if (not text or not PHRASE.fullmatch(phrase)
                or not re.search(r"(?<!\w)"+re.escape(phrase)+r"(?!\w)",normalized(text))
                or re.search(r"[<>\x00-\x1f]|://",note.explanation)):
            raise HTTPException(422,"Vocabulary must be an exact phrase on its selected pupil page with a plain reviewed explanation.")


def public_notes(source, activity):
    """Do not project other pages, questions or workbook notes into the room."""
    if (not source or not source.get("workbook") or activity.get("kind")!="reading"
            or activity.get("reader_id")!="family-pdf"
            or source.get("reader_sha")!=activity.get("reader_sha")):
        return []
    page=activity.get("reader_page")
    try:
        notes=[ReaderVocabulary.model_validate(n) for n in source.get("reader_vocabulary",[]) if n.get("page")==page]
        check_vocabulary({page:activity.get("reader_text")},notes)
    except (HTTPException,ValueError,TypeError,AttributeError):
        return []
    return [{"phrase":n.phrase,"explanation":n.explanation} for n in notes]
