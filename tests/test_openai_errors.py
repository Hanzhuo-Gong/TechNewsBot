import asyncio
import json
import logging
from unittest.mock import AsyncMock

import httpx
import pytest
from openai import APIStatusError, APIConnectionError, APITimeoutError

import tech_news_bot as bot
from logging_config import JsonFormatter
from openai_errors import describe_openai_error


def api_error(status, code):
    response = httpx.Response(status, request=httpx.Request("POST", "https://api.openai.com/v1/responses"))
    return APIStatusError("DO_NOT_LOG_SECRET", response=response,
                          body={"code": code, "message": "DO_NOT_LOG_SECRET"})


@pytest.mark.parametrize("status,code,expected", [
    (401, "invalid_api_key", "authentication failed"),
    (429, "insufficient_quota", "quota is exhausted"),
    (429, "rate_limit_exceeded", "rate limit reached"),
    (403, "permission_denied", "model is unavailable"),
    (404, "model_not_found", "model is unavailable"),
    (400, "unsupported_parameter", "rejected the evaluation request"),
    (500, "DO_NOT_LOG_SECRET", "unavailable right now"),
])
def test_safe_api_error_classification(status, code, expected):
    metadata, message = describe_openai_error(api_error(status, code))
    assert expected in message
    assert metadata["http_status"] == status
    assert "DO_NOT_LOG_SECRET" not in json.dumps(metadata)
    record = logging.LogRecord("test", logging.WARNING, "", 0, "ai_api_unavailable", (), None)
    for key, value in metadata.items():
        setattr(record, key, value)
    rendered = JsonFormatter().format(record)
    assert "DO_NOT_LOG_SECRET" not in rendered
    assert json.loads(rendered)["http_status"] == status


@pytest.mark.parametrize("error_type,expected", [
    (APITimeoutError, "timed out"), (APIConnectionError, "network connection"),
])
def test_connection_errors(error_type, expected):
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    _, message = describe_openai_error(error_type(request=request))
    assert expected in message


def test_command_reports_safe_api_diagnostic(monkeypatch):
    from test_bot import Context, article
    ctx = Context()
    monkeypatch.setattr(bot, "get_top_news", AsyncMock(return_value=[article()]))
    monkeypatch.setattr(bot, "rank_articles", AsyncMock(side_effect=api_error(429, "insufficient_quota")))
    asyncio.run(bot.news.callback(ctx))
    message = ctx.send.call_args.args[0]
    assert "quota is exhausted" in message
    assert "DO_NOT_LOG_SECRET" not in message


def test_ranking_batches_are_bounded_and_globally_sorted(monkeypatch):
    import threading
    import time
    import ai_evaluator as ai
    lock = threading.Lock()
    sizes = []
    active = 0
    peak = 0

    def rank(batch, topics, *, preliminary=False):
        nonlocal active, peak
        assert topics == ["Python"]
        assert preliminary is True
        with lock:
            active += 1
            peak = max(peak, active)
            sizes.append(len(batch))
        time.sleep(0.01)
        with lock:
            active -= 1
        return [{**a, "ai_score": int(a["id"])} for a in batch]

    monkeypatch.setattr(ai, "_rank_articles", rank)
    articles = [{"id": str(i)} for i in range(25)]
    result = asyncio.run(ai.rank_articles(articles, ["Python"], preliminary=True))
    assert sorted(sizes) == [5, 10, 10]
    assert peak <= 2
    assert [a["id"] for a in result] == [str(i) for i in reversed(range(25))]


def test_empty_ranking_makes_no_api_requests(monkeypatch):
    import ai_evaluator as ai
    def unexpected(*args, **kwargs):
        raise AssertionError("No request expected")
    monkeypatch.setattr(ai, "_rank_articles", unexpected)
    assert asyncio.run(ai.rank_articles([], [])) == []
