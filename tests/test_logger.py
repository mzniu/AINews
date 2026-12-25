"""日志路径解析测试"""

import io
import os
import time
import warnings
from pathlib import Path

import logging

from src.utils.logger import (
    _LOCAL_TIME_FORMAT,
    _resolve_log_path,
    install_local_warning_timestamps,
    install_stdlib_local_timestamps,
    uvicorn_log_config,
)


def test_resolve_log_path_uses_pid_on_windows(monkeypatch):
    monkeypatch.setattr(os, "getpid", lambda: 4242)
    monkeypatch.setattr("src.utils.logger.sys.platform", "win32")
    monkeypatch.delenv("UVICORN_WORKERS", raising=False)
    assert Path(_resolve_log_path("data/logs/ainews.log")) == Path("data/logs/ainews.4242.log")


def test_resolve_log_path_explicit_pid_placeholder(monkeypatch):
    monkeypatch.setattr(os, "getpid", lambda: 99)
    assert _resolve_log_path("data/logs/run.{pid}.log") == "data/logs/run.99.log"


def test_uvicorn_log_config_uses_local_clock():
    config = uvicorn_log_config()
    for name in ("default", "access"):
        formatter = config["formatters"][name]
        assert "%(asctime)s" in formatter["fmt"]
        assert formatter["datefmt"] == _LOCAL_TIME_FORMAT
    assert "local_default_formatter" in config["formatters"]["default"]["()"]
    assert "local_access_formatter" in config["formatters"]["access"]["()"]


def test_warning_lines_start_with_local_time(monkeypatch):
    fixed = time.struct_time((2026, 11, 14, 15, 54, 1, 5, 318, 0))
    monkeypatch.setattr("src.utils.logger.time.localtime", lambda ts=None: fixed)
    original = warnings.showwarning
    try:
        install_local_warning_timestamps()
        buffer = io.StringIO()
        warnings.showwarning(UserWarning("clock-check"), UserWarning, "app.py", 3, file=buffer)
    finally:
        warnings.showwarning = original
    text = buffer.getvalue()
    assert text.startswith("2026-11-14 15:54:01 ")
    assert "clock-check" in text


def test_stdlib_log_uses_local_time(monkeypatch):
    fixed = time.struct_time((2026, 11, 14, 15, 54, 1, 5, 318, 0))
    monkeypatch.setattr(time, "localtime", lambda ts=None: fixed)
    root = logging.getLogger()
    previous = list(root.handlers)
    for handler in previous:
        root.removeHandler(handler)
    buffer = io.StringIO()
    try:
        install_stdlib_local_timestamps()
        handler = next(handler for handler in root.handlers if getattr(handler, "_ainews_local_time", False))
        handler.setStream(buffer)
        logging.getLogger("sample").warning("clock-check")
    finally:
        for handler in list(root.handlers):
            root.removeHandler(handler)
        for handler in previous:
            root.addHandler(handler)
    assert buffer.getvalue().startswith("2026-11-14 15:54:01 WARNING sample: clock-check")
