"""Read-only search of the fixed public Open Library bibliographic service."""
import json
import os
import re
from urllib.parse import urlencode
from urllib.request import Request,build_opener

from ai_draft import NoRedirect


def available() -> bool:
    return os.getenv("STUDY_OPEN_LIBRARY_SEARCH")=="1"


def search(title: str,publisher: str|None=None) -> list[dict]:
    if not available():
        raise ValueError("Bibliography search is disabled.")
    # Fixed HTTPS host, no redirects, bounded public title, no credentials.
    # This dedicated integration may use the user's configured HTTPS proxy.
    params={"title":title,"fields":"key,title,publisher","limit":10}
    if publisher:
        params["publisher"]=publisher
    url="https://openlibrary.org/search.json?"+urlencode(params)
    request=Request(url,headers={"Accept":"application/json","User-Agent":"StudyForBaby/1.0"})
    with build_opener(NoRedirect()).open(request,timeout=12) as response:
        if response.status!=200 or response.headers.get_content_type()!="application/json":
            raise ValueError("Unexpected bibliography response.")
        raw=response.read(262145)
    if len(raw)>262144:
        raise ValueError("Bibliography response too large.")
    docs=json.loads(raw).get("docs")
    if not isinstance(docs,list):
        raise ValueError("Invalid bibliography response.")
    rows=[]
    for item in docs[:10]:
        if not isinstance(item,dict):
            continue
        key=item.get("key","")
        name=item.get("title","")
        if not isinstance(key,str) or not re.fullmatch(r"/works/OL\d+W",key) or not isinstance(name,str):
            continue
        name=" ".join(name.split())[:180]
        if not name:
            continue
        publishers=item.get("publisher",[])
        if not isinstance(publishers,list):
            publishers=[]
        publishers=[v[:100] for v in publishers if isinstance(v,str)]
        rows.append({"title":name,"url":"https://openlibrary.org"+key,"publishers":publishers})
    return rows
