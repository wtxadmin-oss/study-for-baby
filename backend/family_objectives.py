"""Map reviewed syllabus references to supported, assessable lesson objectives."""

GOALS={
    "book":{"id":"book","label":"Book · 书","description":"认识单词 book，并在不同图片中辨认书。"},
    "pencil":{"id":"pencil","label":"Pencil · 铅笔","description":"认识单词 pencil，并在不同图片中辨认铅笔。"},
    "ball":{"id":"ball","label":"Ball · 球","description":"认识单词 ball，并在不同图片中辨认球。"},
    "car":{"id":"car","label":"Car · 汽车","description":"认识单词 car，并在不同图片中辨认汽车。"},
    "red":{"id":"red","label":"Red · 红色","description":"认识单词 red，并在不同图片中辨认红色。"},
}
LEVEL_ONE="https://www.cambridge.org/eh/files/8815/6768/4872/Power_Up_Power_Up_L1_Scope_And_Sequence_9781108413749_Scope_and_Sequence.pdf"

# The curated scope identifies the unit topic. These are linked supplemental
# practice objectives, not a claim to reproduce the complete textbook unit.
REVIEWED={
    (LEVEL_ONE,"original","1","Unit 1：认识教室用品，练习物品的位置和名词复数。"):("book","pencil"),
    (LEVEL_ONE,"original","1","Unit 5：识别玩具，用所有格和简单句描述归属、表达想要什么。"):("ball","car"),
}


def unit_objectives(book:dict) -> list[dict]:
    return [{"index":i,"topic":topic,"goals":[GOALS[key] for key in REVIEWED.get(
        (book["source_url"],book["edition"],book["level"],topic),())]}
        for i,topic in enumerate(book.get("study_topics",[]))]


def with_objectives(book:dict) -> dict:
    return {**book,"unit_objectives":unit_objectives(book)}
