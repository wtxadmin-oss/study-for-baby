import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
from datetime import datetime, timezone
from html import unescape
from html.parser import HTMLParser
from urllib.parse import urlencode, urlsplit


class KnowledgeWebError(ValueError):
    pass


def _url(value):
    try:
        if not 1 <= len(value) <= 2048 or any(not 32 < ord(c) < 127 or c == "\\" for c in value):
            raise ValueError
        parts = urlsplit(value)
        host = parts.hostname or ""
        if (parts.scheme != "https" or not re.fullmatch(r"[a-z0-9.-]+", host)
                or "." not in host or parts.port not in (None, 443)
                or parts.username is not None or parts.password is not None):
            raise ValueError
        return parts
    except ValueError as error:
        raise KnowledgeWebError("Only public HTTPS sources are allowed.") from error


def _public_ip(host):
    records = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = [ipaddress.ip_address(record[4][0]) for record in records]
    if not addresses or any(not ip.is_global or ip.is_multicast or getattr(ip, "ipv4_mapped", None)
                            for ip in addresses):
        raise KnowledgeWebError("Private source addresses are not allowed.")
    return str(addresses[0])


def _request(value, accepts, extra=None, *, body=None, timeout=6):
    parts = _url(value)
    host = parts.hostname
    target = (parts.path or "/") + ("?" + parts.query if parts.query else "")
    context = ssl.create_default_context()
    connection = http.client.HTTPSConnection(host, timeout=timeout, context=context)
    try:
        # Pin the checked address rather than resolving again inside the HTTP client.
        with socket.create_connection((_public_ip(host), 443), timeout=timeout) as raw:
            with context.wrap_socket(raw, server_hostname=host) as tls:
                connection.sock = tls
                connection.request("GET" if body is None else "POST", target, body=body, headers={"Accept": accepts, "User-Agent": "StudyForBaby/1", **(extra or {})})
                with connection.getresponse() as response:
                    if response.status != 200:
                        raise KnowledgeWebError("Web source unavailable; redirects are not followed.")
                    mime = response.headers.get_content_type()
                    if mime not in accepts.split(", ") or response.getheader("Content-Encoding", "identity").lower() != "identity":
                        raise KnowledgeWebError("Unsupported web response format.")
                    data = response.read(524289)
                    if len(data) > 524288:
                        raise KnowledgeWebError("Web response exceeds size limit.")
                    return data, mime, response.headers.get_content_charset() or "utf-8"
    except (OSError, http.client.HTTPException) as error:
        raise KnowledgeWebError("Unable to retrieve the web source.") from error
    finally:
        connection.close()


class _Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.hidden = []
        self.in_title = False
        self.title = []
        self.body = []

    def handle_starttag(self, tag, _attrs):
        if tag in {"script", "style", "template", "noscript", "svg"}:
            self.hidden.append(tag)
        if tag == "title":
            self.in_title = True

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if not self.hidden:
            (self.title if self.in_title else self.body).append(data)


def _source(url, title, text):
    return {"url": _url(url).geturl().split("#", 1)[0], "title": " ".join(title.split())[:200],
            "text": " ".join(text.split())[:6000], "retrieved_at": datetime.now(timezone.utc).isoformat()}


def fetch_web_content(url: str) -> dict[str, str]:
    """Return public HTML/text as untrusted evidence, never execute it."""
    raw, mime, encoding = _request(url, "text/html, text/plain")
    try:
        content = raw.decode(encoding, errors="replace")
    except (LookupError, UnicodeError) as error:
        raise KnowledgeWebError("Unsupported text encoding.") from error
    host = _url(url).hostname
    if mime == "text/plain":
        return _source(url, host, content)
    parser = _Document()
    parser.feed(content)
    parser.close()
    return _source(url, " ".join(parser.title) or host, " ".join(parser.body))


def web_available() -> bool:
    if qwen_search_available():
        return True
    try:
        parts = _url(os.getenv("STUDY_WEB_SEARCH_URL", ""))
    except KnowledgeWebError:
        return False
    key = os.getenv("STUDY_WEB_SEARCH_KEY", "").strip()
    return bool(key and "\r" not in key and "\n" not in key and not parts.query and not parts.fragment)


def qwen_search_available() -> bool:
    return bool(os.getenv("STUDY_QWEN_SEARCH_KEY","").strip())


def qwen_search(query: str, limit: int) -> list[dict[str,str]]:
    # Only provider-returned search metadata is evidence; never parse invented URLs from model prose.
    sites=[]
    if re.search(r"power[ -]*up|cambridge",query,re.I):
        sites=["cambridge.org","cambridgeenglish.org","cambridgeone.org"]
    elif re.search(r"oxford",query,re.I):
        sites=["oup.com","oxfordlearnersbookshelf.com"]
    elif re.search(r"pearson",query,re.I):
        sites=["pearson.com"]
    options={"forced_search":True,"enable_source":True,"search_strategy":"turbo"}
    if sites:
        options["assigned_site_list"]=sites
    payload={"model":"qwen3.7-plus","input":{"messages":[{"role":"user","content":[
        {"text":"Search for public educational source references for this query. Return concise results only: "+query}]}]},
        "parameters":{"enable_search":True,"search_options":options,"enable_thinking":False,"max_tokens":300}}
    raw,_,_=_request("https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation",
        "application/json",{"Content-Type":"application/json","Authorization":"Bearer "+os.environ["STUDY_QWEN_SEARCH_KEY"]},
        body=json.dumps(payload,ensure_ascii=False).encode(),timeout=40)
    try:
        rows=json.loads(raw)["output"]["search_info"]["search_results"]
        if not isinstance(rows,list):
            raise ValueError
    except (ValueError,KeyError,TypeError) as exc:
        raise KnowledgeWebError("Search provider did not return verifiable sources.") from exc
    result=[]
    for row in rows:
        if not isinstance(row,dict) or not isinstance(row.get("url"),str) or not isinstance(row.get("title"),str):
            continue
        try:
            host=_url(row["url"]).hostname
            if sites and not any(host==site or host.endswith("."+site) for site in sites):
                continue
            result.append(_source(row["url"],row["title"],str(row.get("snippet") or row.get("description") or row.get("text") or "")))
        except KnowledgeWebError:
            continue
        if len(result)>=limit:
            break
    return result


def search_web(query: str, limit: int = 5) -> list[dict[str, str]]:
    """Search a configured Brave-compatible HTTPS API."""
    if not web_available():
        raise KnowledgeWebError("Web search is not configured.")
    query = " ".join(query.split())
    if not query or len(query) > 240 or not 1 <= limit <= 5:
        raise KnowledgeWebError("Invalid search query or limit.")
    if qwen_search_available():
        return qwen_search(query,limit)
    endpoint = os.environ["STUDY_WEB_SEARCH_URL"]
    raw, _, _ = _request(endpoint + "?" + urlencode({"q": query, "count": limit}),
                         "application/json", {"X-Subscription-Token": os.environ["STUDY_WEB_SEARCH_KEY"].strip()})
    try:
        payload = json.loads(raw)
        rows = payload.get("web", payload).get("results", [])
        if not isinstance(rows, list):
            raise ValueError
    except (ValueError, AttributeError) as error:
        raise KnowledgeWebError("Invalid search provider response.") from error
    results = []
    seen = set()
    for row in rows[:30]:
        if len(results) == limit:
            break
        if not isinstance(row, dict):
            continue
        url, title, description = row.get("url"), row.get("title"), row.get("description", row.get("text"))
        if not all(isinstance(value, str) for value in (url, title, description)):
            continue
        try:
            result = _source(url, unescape(re.sub(r"<[^>]*>", "", title)),
                             unescape(re.sub(r"<[^>]*>", "", description)))
        except KnowledgeWebError:
            continue
        if result["url"] not in seen:
            seen.add(result["url"])
            results.append(result)
    return results
