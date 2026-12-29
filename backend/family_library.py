"""Discover legitimate textbook references and save them within one guardian account."""
from hashlib import sha256
import ipaddress
import re
import secrets
import unicodedata
from typing import Literal,NamedTuple
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StrictBool

import knowledge_web
import textbook_bibliography
from family_objectives import with_objectives
from open_reading import BOOK_URL,ATTRIBUTION


class Discovery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1,max_length=80)
    include_web: StrictBool = False


class SaveTextbook(BaseModel):
    model_config = ConfigDict(extra="forbid")
    receipt: str = Field(pattern=r"^[A-Za-z0-9_-]{43}$")


class Textbook(BaseModel):
    title: str
    edition: str
    level: str
    source_url: str
    summary: str
    source_kind: Literal["publisher","web"]
    study_topics: list[str] = Field(default_factory=list)


CATALOG = [
    Textbook(title="Power Up Level 1",edition="original",level="1",source_kind="publisher",
             source_url="https://www.cambridge.org/eh/files/8815/6768/4872/Power_Up_Power_Up_L1_Scope_And_Sequence_9781108413749_Scope_and_Sequence.pdf",
             summary="剑桥官方课程范围与进度表（初版）。这是教学目录，不是教材全文。",
             study_topics=["Unit 1：认识教室用品，练习物品的位置和名词复数。",
                           "Unit 5：识别玩具，用所有格和简单句描述归属、表达想要什么。"]),
    Textbook(title="Power Up Second Edition Level 1",edition="second",level="1",source_kind="publisher",
             source_url="https://shop.cambridge.org/english/product/2700248230",
             summary="剑桥第二版官方产品介绍。现有来源不足以核实逐单元内容。"),
    Textbook(title="Power Up Level 2",edition="original",level="2",source_kind="publisher",
             source_url="https://www.cambridge.org/us/files/3815/6768/5029/Power_Up_Power_Up_L2_Scope_And_Sequence_9781108413763_Scope_and_Sequence.pdf",
             summary="剑桥官方课程范围与进度表（初版）。这是教学目录，不是教材全文。",
             study_topics=["Unit 1：用英语描述日常作息并练习询问、表达时间。"]),
]
OPEN_BOOK=Textbook(title="I like to read! · 开放绘本",edition="open reader",level="1",source_kind="web",
    source_url=BOOK_URL,summary="完整原创绘本，CC BY 3.0，可用于原页共读。"+ATTRIBUTION)
COLUMNS="id,title,edition,level,source_url,summary,source_kind,study_topics,created_at"

# Exact publisher-issued references; do not copy or fetch the textbook pages.
# The 2026-12-28 interactive check of both demo launches displayed Login.
POWER_UP_SECOND_L1 = "https://shop.cambridge.org/english/product/2700248230"
POWER_UP_DIGITAL_INDEX = "https://www.cambridge.es/en/catalogue/primary/courses/powerup2ed/digital"


def with_publisher_resources(book: dict, requested_unit: int|None=None) -> dict:
    resources = []
    if requested_unit in (None,1) and (book.get("source_url"), book.get("edition"), book.get("level")) == (POWER_UP_SECOND_L1, "second", "1"):
        for role, label, isbn, component_url, launch in (
            ("pupil_book", "学生用书 · Unit 1", "9781009810029", POWER_UP_SECOND_L1,
             "https://www.blinklearning.com/v/1766063524/themes/tmpux/launch.php#responsive/book/6921232/638498196"),
            ("activity_book", "配套练习册 · Unit 1", "9781009810081", "https://shop.cambridge.org/english/product/2700248231",
             "https://www.blinklearning.com/v/1766063524/themes/tmpux/launch.php#responsive/book/6921236/638498412"),
        ):
            resources.append({"role":role,"label":label,"unit":1,"isbn":isbn,"publisher_index_url":POWER_UP_DIGITAL_INDEX,
                              "component_url":component_url,"demo_url":launch,"access":"login_required","checked_on":"2026-12-28"})
    return {**book, "publisher_resources":resources}



def tokenize(receipt: str) -> str:
    return sha256(receipt.encode()).hexdigest()


class TextbookRequest(NamedTuple):
    query: str
    pu: bool
    edition: str|None
    level: str|None
    unit: int|None

    def identity(self):
        return {"series":"Power Up" if self.pu else None,"edition":self.edition,
                "level":self.level,"unit":self.unit}


UNITS=re.compile(r"(?i)(?<![a-z])unit\s*(\d+)|第\s*([0-9]+|[一二三四五六七八九十]+)\s*单元")
LEVELS=re.compile(r"(?i)(?<![a-z])(?:level|l)\s*(\d+\+?)(?!\d)|级别\s*(\d+\+?)")
SECOND=re.compile(r"(?i)(?<![a-z])(?:second|2nd)(?:\s+edition)?(?![a-z])|第\s*(?:二|2)\s*版")
FIRST=re.compile(r"(?i)(?<![a-z])(?:original|first|1st)(?:\s+edition)?(?![a-z])|初版|第\s*(?:一|1)\s*版")
POWER_UP=re.compile(r"(?i)(?<![a-z])(?:power[ -]*up|pu)(?![a-z])")


def _unit_number(value):
    if value.isdigit():
        return int(value)
    nums={c:i for i,c in enumerate("一二三四五六七八九",1)}
    if len(value)==1:
        return 10 if value=="十" else nums.get(value,0)
    if value.count("十")==1:
        tens,ones=value.split("十")
        if (not tens or tens in nums) and (not ones or ones in nums):
            return 10*(nums[tens] if tens else 1)+(nums[ones] if ones else 0)
    return 0


def _one(values,message):
    if len(set(values))>1:
        raise HTTPException(422,message)
    return values[0] if values else None


def textbook_query(raw: str) -> TextbookRequest:
    query=" ".join(unicodedata.normalize("NFKC",raw).split())
    query=re.sub(r"^(?:我(?:想|要)(?:让孩子)?(?:去)?(?:学习|学)|让孩子(?:学习|学)|帮我(?:查找|找|搜)(?:一下)?)\s*","",query).strip()
    if (not query or "://" in query or any(not ch.isprintable() for ch in query)
            or re.search(r"[@<>]",query)):
        raise HTTPException(422,"Enter a textbook title, edition, level or unit.")
    pu=bool(POWER_UP.search(query))
    units=[_unit_number(match[1] or match[2]) for match in UNITS.finditer(query)]
    if any(not 1<=number<=99 for number in units):
        raise HTTPException(422,"Unit number must be between 1 and 99.")
    unit=_one(units,"Choose one requested unit.")
    # Consume explicit unit and edition phrases BEFORE accepting a level
    # shorthand. Unit 2 is never interpreted as Level 2.
    rest=UNITS.sub(" ",query)
    editions=[item for item,pattern in (("second",SECOND),("original",FIRST)) if pattern.search(rest)]
    edition=_one(editions,"Choose one edition.")
    rest=SECOND.sub(" ",FIRST.sub(" ",rest))
    if pu and re.search(r"(?i)(?:third|[3-9](?:rd|th)|第\s*(?:[3-9]|[三四五六七八九十]+)\s*版)",rest):
        raise HTTPException(422,"Only explicit first- or second-edition Power Up references are supported.")
    levels=[match[1] or match[2] for match in LEVELS.finditer(rest)]
    if pu:
        remaining=LEVELS.sub(" ",rest)
        shorthand=re.search(r"(?i)(?<![a-z])(?:power[ -]*up|pu)\s*(\d+)(?!\d)",remaining)
        if shorthand:
            levels.append(shorthand[1])
        if any(value.endswith('+') or not 1<=int(value)<=6 for value in levels):
            raise HTTPException(422,"Choose a valid Power Up level (1–6).")
    # Generic book references only retain explicit levels; never infer a
    # level from a trailing number in a title.
    level=_one([str(int(x.rstrip("+")))+("+" if x.endswith("+") else "") for x in levels],"Choose one requested level.")
    if pu:
        query="Cambridge Power Up"
        if edition:
            query+=" "+("second edition" if edition=="second" else "first edition")
        if level:
            query+=" Level "+level
        if unit is not None:
            query+=" Unit "+str(unit)
        query+=" official scope and sequence"
    return TextbookRequest(query,pu,edition,level,unit)


def requested_candidate(book:dict,requested:TextbookRequest):
    result=with_publisher_resources(book,requested.unit)
    if requested.unit is not None:
        # Only explicit reviewed unit metadata is evidence of a syllabus match;
        # a search result title/ISBN is not verified original material.
        topics=[topic for topic in book.get("study_topics",[])
                if re.match(r"(?i)^unit\s+"+str(requested.unit)+r"(?!\d)",topic)]
        result["study_topics"]=topics
        result["requested_unit"]=requested.unit
        result["unit_reference_status"]=("publisher_login_required" if result["publisher_resources"] else
            "syllabus_only" if topics else "unverified")
    return result


def safe_url(value: str) -> str | None:
    try:
        parts=urlsplit(value)
        host=(parts.hostname or "").rstrip(".").lower()
        if (parts.scheme!="https" or parts.username or parts.password or parts.port not in (None,443)
                or not re.fullmatch(r"[a-z0-9.-]+\.[a-z][a-z0-9-]+",host)
                or host.endswith((".local",".localhost",".internal",".test",".invalid"))
                or any(ord(ch)<=32 or ch=="\\" for ch in value) or len(value)>2048):
            return None
        try:
            ipaddress.ip_address(host)
            return None
        except ValueError:
            return urlunsplit(("https",host,parts.path or "/",parts.query,""))
    except (ValueError,TypeError):
        return None


def web_candidates(query: str, pu: bool, edition: str|None, level: str|None) -> list[Textbook]:
    results={}
    for row in knowledge_web.search_web(query,limit=5):
        url=safe_url(row["url"])
        if not url:
            continue
        host=urlsplit(url).hostname or ""
        title=row["title"].strip()[:180]
        if not title:
            continue
        publisher=host=="cambridge.org" or host.endswith(".cambridge.org")
        if pu and (not publisher or not re.search(r"power[ _-]*up",title,re.IGNORECASE)):
            continue
        normalized=title.lower()
        detected_edition=("second" if re.search(r"second|2nd",normalized) else
                          "original" if re.search(r"first|1st|original",normalized) else "未核实")
        detected_level=re.search(r"\blevel\s*([1-6])\b",normalized)
        item=next((item for item in CATALOG if item.source_url==url),None)
        if item is None:
            item=Textbook(title=title,edition=detected_edition,level=detected_level[1] if detected_level else "未核实",
                          source_url=url,source_kind="publisher" if publisher else "web",
                          summary="这是网络搜索找到的参考页面，尚未核实逐单元教学内容；请打开来源确认。")
        if pu and ((edition and edition!=item.edition) or (level and level!=item.level)):
            continue
        results[url]=item
    return list(results.values())


def discover(raw: str, *, use_network=True, parsed=None) -> tuple[list[Textbook],str]:
    request=parsed or textbook_query(raw)
    query,pu,edition,level,unit=request
    if re.search(r"(?i)i\s+like\s+to\s+read|开放绘本",query):
        return [OPEN_BOOK],"open-reader"
    fallback=[item for item in CATALOG if (not edition or item.edition==edition) and (not level or item.level==level)] if pu else []
    if use_network and knowledge_web.web_available():
        try:
            found=web_candidates(query,pu,edition,level)
        except knowledge_web.KnowledgeWebError:
            found=[]
        if found:
            # Keep exact curated editions before less precise live search results.
            seen={item.source_url for item in fallback}
            return (fallback+[item for item in found if item.source_url not in seen])[:8],"web"
    if use_network and textbook_bibliography.available():
        try:
            title=("Power Up"+(" Level "+level if level else "")) if pu else query
            rows=textbook_bibliography.search(title,"Cambridge" if pu else None)
            results=[]
            for row in rows:
                name=row["title"]
                if pu and (not re.search(r"power[ _-]*up",name,re.I)
                           or not any("cambridge" in p.lower() for p in row["publishers"])):
                    continue
                found_level=re.search(r"\blevel\s*([1-6])\b",name,re.I)
                detected_level=found_level[1] if found_level else "未核实"
                detected_edition=("second" if re.search(r"second|2nd",name,re.I) else
                                  "original" if re.search(r"first|1st|original",name,re.I) else "未核实")
                if pu and ((level and level!=detected_level) or (edition and edition!=detected_edition)):
                    continue
                results.append(Textbook(title=name,edition=detected_edition,level=detected_level,
                    source_kind="web",source_url=row["url"],
                    summary="Open Library 实时书目记录，未核实具体版本全文或单元内容。"))
            if results:
                # Keep separately verified official publisher links first.
                return (fallback+results)[:8],"bibliography"
            if not fallback:
                return [],"bibliography"
        except (OSError,ValueError,TypeError,AttributeError,KeyError):
            pass
    return fallback,"catalog" if fallback else "unavailable"


def install_family_library(router: APIRouter,database,guardian) -> None:
    @router.get("/library")
    def list_books(fid: UUID=Depends(guardian)):
        with database.transaction() as db:
            rows=db.execute(f"""SELECT {COLUMNS} FROM family_textbooks WHERE family_id=%s
                                ORDER BY created_at DESC,id LIMIT 100""",(fid,)).fetchall()
        return {"textbooks":[with_publisher_resources(with_objectives(row)) for row in rows],"search_available":knowledge_web.web_available() or textbook_bibliography.available()}

    @router.post("/library/discover")
    def discover_books(body: Discovery,fid: UUID=Depends(guardian)):
        request=textbook_query(body.query)
        from family_unit_sources import match_family_units
        local=match_family_units(database,fid,request.identity()) if request.pu and request.unit is not None else []
        books,method=discover(body.query,use_network=body.include_web or not bool(local),parsed=request)
        if local and not body.include_web:
            method="local"
        candidates=[]
        with database.transaction() as db:
            db.execute("DELETE FROM family_textbook_candidates WHERE family_id=%s AND expires_at<=now()",(fid,))
            for textbook in books:
                receipt=secrets.token_urlsafe(32)
                candidate=textbook.model_dump()
                db.execute("""INSERT INTO family_textbook_candidates(token_hash,family_id,candidate,expires_at)
                           VALUES (%s,%s,%s,now()+interval '30 minutes')""",
                           (tokenize(receipt),fid,Jsonb(candidate)))
                candidates.append({**requested_candidate(candidate,request),"receipt":receipt})
        return {"candidates":candidates,"method":method,"requested":request.identity(),"local_units":local}

    @router.post("/library/textbooks")
    def save_book(body: SaveTextbook,fid: UUID=Depends(guardian)):
        with database.transaction() as db:
            row=db.execute("""SELECT candidate FROM family_textbook_candidates
                            WHERE token_hash=%s AND family_id=%s AND expires_at>now()""",
                           (tokenize(body.receipt),fid)).fetchone()
            if not row:
                raise HTTPException(404,"Discovery result is missing or expired. Search again.")
            item=Textbook.model_validate(row["candidate"])
            saved=db.execute(f"""INSERT INTO family_textbooks
                (id,family_id,title,edition,level,source_url,summary,source_kind,study_topics)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT(family_id,source_url) DO UPDATE SET source_url=EXCLUDED.source_url RETURNING {COLUMNS}""",
                (uuid4(),fid,item.title,item.edition,item.level,item.source_url,item.summary,item.source_kind,
                 item.study_topics)).fetchone()
            return with_publisher_resources(with_objectives(saved))

    @router.delete("/library/textbooks/{book_id}")
    def delete_book(book_id: UUID,fid: UUID=Depends(guardian)):
        with database.transaction() as db:
            row=db.execute("DELETE FROM family_textbooks WHERE id=%s AND family_id=%s RETURNING id",
                           (book_id,fid)).fetchone()
            if not row:
                raise HTTPException(404,"Textbook not found.")
        return {"deleted":True}
