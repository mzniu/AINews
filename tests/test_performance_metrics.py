from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine

from src.utils import performance_metrics as metrics


async def _invoke(
    middleware, engine, *, fail: bool = False, include_route: bool = True
):
    async def app(scope, receive, send):
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        if fail:
            raise RuntimeError("expected request failure")
        await send({"type": "http.response.start", "status": 204, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    sent = []

    async def send(message):
        sent.append(message)

    wrapped = metrics.PerformanceMetricsMiddleware(app)
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/private?q=do-not-log-this",
        "route": SimpleNamespace(path="/api/items/{item_id}") if include_route else None,
    }
    await wrapped(scope, receive, send)
    return sent


def test_sampled_middleware_logs_route_and_sql_totals_without_query_text(monkeypatch):
    monkeypatch.setenv("AINEWS_PERF_SAMPLE_RATE", "1")
    engine = create_engine("sqlite:///:memory:")
    records: list[str] = []
    sink_id = metrics.logger.add(lambda message: records.append(str(message)))
    try:
        sent = asyncio.run(_invoke(None, engine))
    finally:
        metrics.logger.remove(sink_id)
        engine.dispose()

    assert [message["status"] for message in sent if message["type"] == "http.response.start"] == [204]
    line = "".join(records)
    assert "route=/api/items/{item_id}" in line
    assert "status=204" in line
    assert "sql_count=1" in line
    assert "sql_ms=" in line
    assert "do-not-log-this" not in line
    assert "SELECT 1" not in line
    assert event.contains(Engine, "before_cursor_execute", metrics._before_cursor_execute)
    assert event.contains(Engine, "after_cursor_execute", metrics._after_cursor_execute)


def test_sampled_middleware_resets_context_when_request_raises(monkeypatch):
    monkeypatch.setenv("AINEWS_PERF_SAMPLE_RATE", "1")
    engine = create_engine("sqlite:///:memory:")
    records: list[str] = []
    sink_id = metrics.logger.add(lambda message: records.append(str(message)))
    try:
        with pytest.raises(RuntimeError, match="expected request failure"):
            asyncio.run(_invoke(None, engine, fail=True))
        assert metrics._request_metrics.get() is None
        line = "".join(records)
        assert "status=500" in line
        assert "sql_count=1" in line
    finally:
        metrics.logger.remove(sink_id)
        engine.dispose()


def test_unmatched_request_does_not_log_raw_path(monkeypatch):
    monkeypatch.setenv("AINEWS_PERF_SAMPLE_RATE", "1")
    engine = create_engine("sqlite:///:memory:")
    records: list[str] = []
    sink_id = metrics.logger.add(lambda message: records.append(str(message)))
    try:
        sent = asyncio.run(_invoke(None, engine, include_route=False))
    finally:
        metrics.logger.remove(sink_id)
        engine.dispose()

    assert any(message["type"] == "http.response.start" for message in sent)
    line = "".join(records)
    assert "route=unmatched" in line
    assert "/api/private?q=do-not-log-this" not in line


def test_logging_sink_failure_does_not_break_request_or_leak_context(monkeypatch):
    monkeypatch.setenv("AINEWS_PERF_SAMPLE_RATE", "1")
    engine = create_engine("sqlite:///:memory:")

    def broken_sink(*_args, **_kwargs):
        raise RuntimeError("log sink unavailable")

    monkeypatch.setattr(metrics.logger, "info", broken_sink)
    try:
        sent = asyncio.run(_invoke(None, engine))
        assert metrics._request_metrics.get() is None
    finally:
        engine.dispose()

    assert any(message["type"] == "http.response.start" for message in sent)
