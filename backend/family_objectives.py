"""Map reviewed syllabus references to supported, assessable lesson objectives."""
import re

GOALS={
    "book":{"id":"book","label":"Book · 书","description":"认识单词 book，并在不同图片中辨认书。"},
    "pencil":{"id":"pencil","label":"Pencil · 铅笔","description":"认识单词 pencil，并在不同图片中辨认铅笔。"},
    "ball":{"id":"ball","label":"Ball · 球","description":"认识单词 ball，并在不同图片中辨认球。"},
    "car":{"id":"car","label":"Car · 汽车","description":"认识单词 car，并在不同图片中辨认汽车。"},
    "red":{"id":"red","label":"Red · 红色","description":"认识单词 red，并在不同图片中辨认红色。"},
    "phonics-book-1":{"id":"phonics-book-1","label":"Book 1 · s / a / t / p","description":"按参考进度练习四个小写字母的形状识别；听说只做练习，不评定音素发音。"},
    "phonics-book-2":{"id":"phonics-book-2","label":"Book 2 · i / n / m / d","description":"练习下一组小写字母的形状识别，不把认字母作为发音或拼读掌握的证据。"},
    "full-reading":{"id":"full-reading","label":"完整绘本共读 + 理解检查 + 课后练习","description":"按原书所有正文页顺序读完，穿插理解检查，再做独立编写的课后练习。"},
}
PHONICS_GROUPS={"phonics-book-1":("s","a","t","p"),"phonics-book-2":("i","n","m","d")}
OXFORD_STAGE_ONE="https://openlibrary.org/works/OL4678691W"
OXFORD_PROGRESS="https://cdn.oxfordowl.co.uk/2023/05/15/13/59/54/f9562ff1-410c-49ed-8ca1-e5cf9ba3ac0d/Floppys_Phonics_progression_resources.pdf"
LEVEL_ONE="https://www.cambridge.org/eh/files/8815/6768/4872/Power_Up_Power_Up_L1_Scope_And_Sequence_9781108413749_Scope_and_Sequence.pdf"

# The curated scope identifies the unit topic. These are linked supplemental
# practice objectives, not a claim to reproduce the complete textbook unit.
REVIEWED={
    (LEVEL_ONE,"original","1","Unit 1：认识教室用品，练习物品的位置和名词复数。"):("book","pencil"),
    (LEVEL_ONE,"original","1","Unit 5：识别玩具，用所有格和简单句描述归属、表达想要什么。"):("ball","car"),
}


def unit_objectives(book:dict) -> list[dict]:
    from open_reading import BOOK_URL,LICENSE,ATTRIBUTION
    if book["source_url"]==BOOK_URL:
        return [{"index":0,"topic":"全书共读 · I like to read! (8 正文页)","goals":[GOALS["full-reading"]],
                 "reference_url":BOOK_URL,"reference_note":ATTRIBUTION+" "+LICENSE}]
    if book["source_url"]==OXFORD_STAGE_ONE and "floppy" in book["title"].lower():
        # This work contains multiple 2007 editions. The later official
        # programme is a same-series level reference, not an exact ISBN match.
        return [{"index":i,"topic":f"Sounds Book {i+1} · 字母识别（Level 1+ 参考）",
                 "goals":[GOALS[key]],"reference_url":OXFORD_PROGRESS,
                 "reference_note":"匹配牛津同系列 Level 1+ 后续官方进度，未核实你收藏的 2007 单册 ISBN。课堂素材和练习独立制作。"}
                for i,key in enumerate(PHONICS_GROUPS)]
    return [{"index":i,"unit_number":int(match[1]) if (match:=re.match(r"(?i)^Unit\s+(\d+)(?!\d)",topic)) else None,
             "topic":topic,"goals":[GOALS[key] for key in REVIEWED.get(
        (book["source_url"],book["edition"],book["level"],topic),())],"reference_url":book["source_url"]}
        for i,topic in enumerate(book.get("study_topics",[]))]


def with_objectives(book:dict) -> dict:
    return {**book,"unit_objectives":unit_objectives(book)}
