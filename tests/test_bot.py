import asyncio
import json
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

import ai_evaluator as ai
import tech_news_bot as bot
from article_fetcher import fetch_article_content
from news_service import canonical_url, filter_candidates, get_top_news, merge_articles, search_topic


def article(id="1", title="Python release", **kwargs):
    return {"id": id, "title": title, "url": f"https://example.com/{id}",
            "published": datetime.now(timezone.utc).isoformat(), **kwargs}


def evaluation(**kwargs):
    return {"id": "1", "relevance_type": "direct", "relevance": 90,
            "technical_depth": 80, "importance": 70, "practical_value": 80,
            "evidence": "Python release", "matched_topic": "Python", **kwargs}


def mock_ai(monkeypatch, data):
    create = lambda **kwargs: SimpleNamespace(output_text=json.dumps(data))
    monkeypatch.setattr(ai, "get_client", lambda: SimpleNamespace(responses=SimpleNamespace(create=create)))


def test_general_news_accepts_empty_topics(monkeypatch):
    mock_ai(monkeypatch, {"evaluations": [evaluation(matched_topic="")]})
    assert ai._rank_articles([article()], [])[0]["id"] == "1"


@pytest.mark.parametrize("change", [
    {"matched_topic": "Java"}, {"evidence": "invented"},
    {"relevance": 79}, {"relevance_type": "indirect"},
    {"relevance": True}, {"importance": 101}, {"id": "unknown"},
])
def test_final_gate_rejects_invalid_matches(monkeypatch, change):
    mock_ai(monkeypatch, {"evaluations": [evaluation(**change)]})
    assert ai._rank_articles([article()], ["Python"]) == []


def test_preliminary_candidate_requires_final_verification(monkeypatch):
    mock_ai(monkeypatch, {"evaluations": [evaluation(relevance=60, relevance_type="indirect", evidence="")]})
    assert ai._rank_articles([article()], ["Python"], preliminary=True)
    assert not ai._rank_articles([article()], ["Python"])


def test_full_content_evidence_and_duplicate_ai_ids(monkeypatch):
    mock_ai(monkeypatch, {"evaluations": [evaluation(evidence="new compiler"), evaluation()]})
    result = ai._rank_articles([article(content="A new compiler is available.")], ["Python"])
    assert len(result) == 1


@pytest.mark.parametrize("data", [{}, {"evaluations": None}, []])
def test_invalid_ai_envelope(monkeypatch, data):
    mock_ai(monkeypatch, data)
    with pytest.raises(ValueError):
        ai._rank_articles([article()], [])


def test_deduplication_and_topic_balance():
    a = article(url="https://example.com/a?utm_source=hn#top")
    duplicate = article("2", "Another title", url="http://www.example.com/a")
    b = article("3", "Other story")
    assert [x["id"] for x in merge_articles([[a, duplicate], [b]])] == ["1", "3"]
    assert len(merge_articles([[a, article("1", "Different")]])) == 1
    assert len(merge_articles([[a, article("9", "  PYTHON   release ")]])) == 1
    assert canonical_url("https://x.com/?id=1") != canonical_url("https://x.com/?id=2")


def test_date_and_retail_filtering():
    old = (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()
    items = [article(), article("2", published=old), article("3", published=None),
             article("4", url="https://amazon.com/dp/item"), article("5", url="file:///tmp/a")]
    assert [a["id"] for a in filter_candidates(items)] == ["1"]


def test_partial_hn_failure():
    def handler(request):
        if "topstories" in request.url.path:
            return httpx.Response(200, json=[1, 2])
        if "/1.json" in request.url.path:
            return httpx.Response(503)
        return httpx.Response(200, json={"title": "Python", "time": 1})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            assert len(await get_top_news(client)) == 1
    asyncio.run(run())


def test_search_query_and_cutoff():
    def handler(request):
        assert request.url.params["query"] == '"Python"'
        assert "created_at_i>=" in request.url.params["numericFilters"]
        return httpx.Response(200, json={"hits": [{"objectID": "1", "title": "Python"}]})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            assert (await search_topic(client, " Python "))[0]["id"] == "1"
    asyncio.run(run())


@pytest.mark.parametrize("status,content_type,body,expected", [
    (200, "text/html", "<article><nav>Ignore</nav><p>Useful text</p></article>", "Useful text"),
    (503, "text/html", "Oops", None), (200, "application/pdf", "PDF", None),
])
def test_content_extraction(status, content_type, body, expected):
    async def run():
        transport = httpx.MockTransport(lambda r: httpx.Response(status, text=body, headers={"content-type": content_type}))
        async with httpx.AsyncClient(transport=transport) as client:
            assert await fetch_article_content(client, "https://example.com") == expected
    asyncio.run(run())


class Context:
    def __init__(self):
        self.send = AsyncMock()
    def typing(self):
        class Typing:
            async def __aenter__(self): pass
            async def __aexit__(self, *args): pass
        return Typing()


def test_default_command_and_summary_failure(monkeypatch):
    ctx = Context()
    monkeypatch.setattr(bot, "get_top_news", AsyncMock(return_value=[article()]))
    ranked = article(ai_score=90, content="Text")
    ranking = AsyncMock(return_value=[ranked])
    monkeypatch.setattr(bot, "rank_articles", ranking)
    monkeypatch.setattr(bot, "fetch_article_content", AsyncMock(return_value="Text"))
    monkeypatch.setattr(bot, "summarize_articles", AsyncMock(side_effect=ValueError("bad JSON")))
    asyncio.run(bot.news.callback(ctx))
    assert ranking.call_args_list[0].args[1] == []
    assert ranking.call_args_list[0].kwargs == {"preliminary": True}
    assert "Top Tech News" in ctx.send.call_args_list[0].args[0]
    assert "https://example.com/1" in ctx.send.call_args_list[-1].args[0]


def test_topic_partial_failure(monkeypatch):
    ctx = Context()
    monkeypatch.setattr(bot, "search_topic", AsyncMock(side_effect=[httpx.ConnectError("down"), [article()]]))
    monkeypatch.setattr(bot, "rank_articles", AsyncMock(return_value=[]))
    asyncio.run(bot.news.callback(ctx, topics="Python, databases"))
    assert "Some topic searches failed" in ctx.send.call_args_list[0].args[0]


def test_news_api_failure(monkeypatch):
    ctx = Context()
    monkeypatch.setattr(bot, "get_top_news", AsyncMock(side_effect=httpx.ConnectError("down")))
    asyncio.run(bot.news.callback(ctx))
    assert "Unable to fetch news" in ctx.send.call_args.args[0]


def test_message_splitting_preserves_content():
    ctx = Context()
    text = "x" * 4100 + "\n" + "y" * 3000
    asyncio.run(bot.send_text(ctx, text))
    chunks = [c.args[0] for c in ctx.send.call_args_list]
    assert all(len(c) <= 2000 for c in chunks)
    assert "".join(chunks) == text


def test_summary_rejects_unknown_ids_and_invalid_fields(monkeypatch):
    mock_ai(monkeypatch, {"summaries": [
        {"id": "unknown", "key_points": [], "why_it_matters": "wrong"},
        {"id": "1", "key_points": "wrong", "why_it_matters": "wrong"},
        {"id": "1", "key_points": ["Fact"], "why_it_matters": "Useful"}]})
    assert ai._summarize_articles([article()]) == {"1": {"key_points": ["Fact"], "why_it_matters": "Useful"}}
