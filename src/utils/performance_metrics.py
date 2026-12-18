"""Opt-in request and SQL timing for local performance investigations."""
from __future__ import annotations

import contextvars
import os
import random
import time
from typing import Any

from loguru import logger
from sqlalchemy import event
from sqlalchemy.engine import Engine

_request_metrics: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "ainews_request_performance_metrics", default=None
)
_listeners_installed = False


def _sample_rate() -> float:
    try:
        return min(1.0, max(0.0, float(os.getenv("AINEWS_PERF_SAMPLE_RATE", "0"))))
    except (TypeError, ValueError):
        return 0.0


def _before_cursor_execute(_conn, _cursor, _statement, _parameters, context, _many) -> None:
    metrics = _request_metrics.get()
    if metrics is None:
        return
    metrics["sql_count"] += 1
    context._ainews_perf_started = time.perf_counter()


def _after_cursor_execute(_conn, _cursor, _statement, _parameters, context, _many) -> None:
    metrics = _request_metrics.get()
    started = getattr(context, "_ainews_perf_started", None)
    if metrics is not None and started is not None:
        metrics["sql_ms"] += (time.perf_counter() - started) * 1000


def install_sql_timing_listeners() -> None:
    global _listeners_installed
    if _listeners_installed:
        return
    event.listen(Engine, "before_cursor_execute", _before_cursor_execute)
    event.listen(Engine, "after_cursor_execute", _after_cursor_execute)
    _listeners_installed = True


class PerformanceMetricsMiddleware:
    """Log sampled request duration and aggregate SQL cost without SQL text."""

    def __init__(self, app):
        self.app = app
        self.sample_rate = _sample_rate()
        if self.sample_rate > 0:
            install_sql_timing_listeners()

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        rate = self.sample_rate
        if rate <= 0 or random.random() >= rate:
            await self.app(scope, receive, send)
            return

        metrics: dict[str, Any] = {"sql_count": 0, "sql_ms": 0.0}
        token = _request_metrics.set(metrics)
        started = time.perf_counter()
        status_code = 500

        async def tracked_send(message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, tracked_send)
        finally:
            route = scope.get("route")
            route_path = getattr(route, "path", None) or "unmatched"
            try:
                logger.info(
                    "perf_request method={} route={} status={} duration_ms={:.2f} sql_count={} sql_ms={:.2f}",
                    scope.get("method", ""),
                    route_path,
                    status_code,
                    (time.perf_counter() - started) * 1000,
                    metrics["sql_count"],
                    metrics["sql_ms"],
                )
            except Exception:
                # Instrumentation must not turn an otherwise successful request
                # into an application error when a logging sink is unavailable.
                pass
            finally:
                _request_metrics.reset(token)
