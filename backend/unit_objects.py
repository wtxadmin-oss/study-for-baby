"""Optional source-anchored local object practice, not a publisher exercise."""
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from curriculum import (UnitObjectTarget,MAX_UNIT_OBJECT_STEPS,contains_object,object_prompt,
                        unit_object_id)
from reader_storage import MAX_PAGES,inspect_pdf,read_revision
from uuid import UUID


class UnitObject(BaseModel):
    model_config=ConfigDict(extra="forbid")
    page:int=Field(ge=1,le=MAX_PAGES,strict=True)
    target:UnitObjectTarget


def check_objects(pages,items):
    order=[item.page for item in items]
    if len(items)>MAX_UNIT_OBJECT_STEPS or order!=sorted(set(order)):
        raise HTTPException(422,"Choose at most two distinct original object-practice pages in order.")
    for item in items:
        if item.page not in pages or not contains_object(pages[item.page],item.target):
            raise HTTPException(422,"Choose a supported object word present on its exact original pupil page.")


def selected_page_text(data,first,last,scans,items):
    from private_reading import _selected_pages
    if any(not first<=item.page<=last for item in items):
        raise HTTPException(422,"Object practice page outside selected original unit.")
    reader=inspect_pdf(data)
    return {item.page:_selected_pages(reader,item.page,item.page,
            {str(item.page):scans[str(item.page)]} if str(item.page) in scans else {})[item.page]
            for item in items}


def checked_objects(source,items=None):
    if source.get("source_kind")!="private-reader" or not source.get("workbook"):
        raise HTTPException(409,"Original object-practice source unavailable.")
    selected=[UnitObject.model_validate(item) for item in source.get("unit_objects",[])]
    if items is not None and selected!=items:
        raise HTTPException(409,"Object practice no longer matches the reviewed source.")
    if not selected:return {}
    _,data=read_revision(source["reader_sha"],UUID(source["reader_owner"]))
    pages=selected_page_text(data,source["first_page"],source["last_page"],source.get("scan_texts") or {},selected)
    check_objects(pages,selected)
    return {unit_object_id(item.page):item for item in selected}


def draft_objects(db,owner,pupil,items):
    if not items:return
    _,data=read_revision(pupil["sha256"],owner)
    scans=db.execute("""SELECT t.page,t.text FROM family_reader_scan_texts t
        JOIN family_readers r ON r.id=t.reader_id WHERE r.id=%s AND r.family_id=%s
        AND t.page BETWEEN %s AND %s""",(UUID(pupil["reader_id"]),owner,pupil["first_page"],pupil["last_page"])).fetchall()
    pages=selected_page_text(data,pupil["first_page"],pupil["last_page"],
                             {str(row["page"]):row["text"] for row in scans},items)
    check_objects(pages,items)


def object_step_matches(source,step):
    selected=checked_objects(source)
    item=selected.get(step.id)
    if not item or step.target!=item.target or step.prompt!=object_prompt(item.target):
        raise HTTPException(409,"Original object-practice binding unavailable.")
