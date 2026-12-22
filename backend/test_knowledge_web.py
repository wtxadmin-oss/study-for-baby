import json

import pytest

import knowledge_web as web


def test_needs_configuration(monkeypatch):
    monkeypatch.delenv("STUDY_WEB_SEARCH_URL", raising=False)
    assert not web.web_available()
    with pytest.raises(web.KnowledgeWebError):
        web.search_web("ball")


@pytest.mark.parametrize("url", ["http://example.com", "https://user@example.com", "https://example.com:8443"])
def test_rejects_bad_url(url):
    with pytest.raises(web.KnowledgeWebError):
        web.fetch_web_content(url)


def test_private_dns_blocks_before_connect(monkeypatch):
    monkeypatch.setattr(web.socket, "getaddrinfo", lambda *a, **kw: [(None,None,None,None,("127.0.0.1",443))])
    monkeypatch.setattr(web.socket, "create_connection", lambda *a, **kw: pytest.fail("Must not connect"))
    with pytest.raises(web.KnowledgeWebError, match="Private"):
        web.fetch_web_content("https://example.test")


def test_fetch_extracts_inert_text(monkeypatch):
    monkeypatch.setattr(web, "_request", lambda *a: (b"<title>Ball</title><script>ignore()</script><p>Play</p>", "text/html", "utf-8"))
    result = web.fetch_web_content("https://example.test/ball#fragment")
    assert result["title"] == "Ball"
    assert result["text"] == "Play"
    assert result["url"] == "https://example.test/ball"
    assert result["retrieved_at"]


def test_search_bounds_and_normalizes(monkeypatch):
    monkeypatch.setenv("STUDY_WEB_SEARCH_URL", "https://example.test/search")
    monkeypatch.setenv("STUDY_WEB_SEARCH_KEY", "test-only")
    def fake_request(url, accepts, headers):
        assert "q=red+ball" in url and "count=1" in url
        assert accepts == "application/json" and headers["X-Subscription-Token"] == "test-only"
        rows = [{"url": "http://bad.test", "title": "Bad", "description": "Bad"},
                {"url": "https://example.test/ball", "title": "<b>Ball</b>", "description": "Red &amp; blue"}]
        return json.dumps({"web": {"results": rows}}).encode(), "application/json", "utf-8"
    monkeypatch.setattr(web, "_request", fake_request)
    results = web.search_web("red ball", 1)
    assert len(results) == 1 and results[0]["title"] == "Ball" and results[0]["text"] == "Red & blue"
