"""日志配置模块（Loguru）

Windows + uvicorn 多 worker 时，多个进程不能共享同一可轮转日志文件（rename 会 WinError 32）。
默认按进程 PID 分文件：data/logs/ainews.<pid>.log
"""
import logging
import os
import sys
import time
import warnings
from pathlib import Path

from loguru import logger as _logger

from src.utils.paths import get_data_dir

_configured = False
_LOCAL_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


def _local_stamp() -> str:
    return time.strftime(_LOCAL_TIME_FORMAT, time.localtime())


def _show_warning_with_local_time(message, category, filename, lineno, file=None, line=None):
    text = warnings.formatwarning(message, category, filename, lineno, line)
    stream = file if file is not None else sys.stderr
    stream.write(f"{_local_stamp()} {text}")


def install_local_warning_timestamps() -> None:
    """warnings.warn 直写 stderr，默认没有时间。补上本地时间。"""
    warnings.showwarning = _show_warning_with_local_time


def install_stdlib_local_timestamps() -> None:
    """标准库 logging 默认没有时间。根日志使用本地时间。"""
    root = logging.getLogger()
    if any(getattr(handler, "_ainews_local_time", False) for handler in root.handlers):
        return
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt=_LOCAL_TIME_FORMAT))
    handler.formatter.converter = time.localtime
    handler._ainews_local_time = True
    root.addHandler(handler)


def _local_uvicorn_formatter(kind: str, fmt: str, datefmt: str, use_colors=None):
    from uvicorn.logging import AccessFormatter, DefaultFormatter

    formatter_cls = AccessFormatter if kind == "access" else DefaultFormatter
    formatter = formatter_cls(fmt=fmt, datefmt=datefmt, use_colors=use_colors)
    formatter.converter = time.localtime
    return formatter


def local_default_formatter(fmt: str, datefmt: str = _LOCAL_TIME_FORMAT, use_colors=None):
    return _local_uvicorn_formatter("default", fmt, datefmt, use_colors)


def local_access_formatter(fmt: str, datefmt: str = _LOCAL_TIME_FORMAT, use_colors=None):
    return _local_uvicorn_formatter("access", fmt, datefmt, use_colors)


def uvicorn_log_config() -> dict:
    """Uvicorn 默认格式没有时间。asctime 使用本地时区。"""
    datefmt = _LOCAL_TIME_FORMAT
    return {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "default": {
                "()": "src.utils.logger.local_default_formatter",
                "fmt": "%(asctime)s %(levelprefix)s %(message)s",
                "datefmt": datefmt,
            },
            "access": {
                "()": "src.utils.logger.local_access_formatter",
                "fmt": '%(asctime)s %(levelprefix)s %(client_addr)s - "%(request_line)s" %(status_code)s',
                "datefmt": datefmt,
            },
        },
        "handlers": {
            "default": {
                "formatter": "default",
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stderr",
            },
            "access": {
                "formatter": "access",
                "class": "logging.StreamHandler",
                "stream": "ext://sys.stdout",
            },
        },
        "loggers": {
            "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
            "uvicorn.error": {"level": "INFO"},
            "uvicorn.access": {"handlers": ["access"], "level": "INFO", "propagate": False},
        },
    }


def _resolve_log_path(base_log: str) -> str:
    """多进程 / Windows 下为每个进程使用独立日志路径，避免轮转抢锁。"""
    if "{pid}" in base_log:
        return base_log.format(pid=os.getpid())

    base_path = Path(base_log)
    workers = os.getenv("UVICORN_WORKERS", "1")
    multi_worker = workers not in ("", "1", "0")
    if multi_worker or sys.platform == "win32":
        return str(base_path.with_name(f"{base_path.stem}.{os.getpid()}{base_path.suffix}"))
    return base_log


def configure_logging():
    """配置 Loguru（幂等，每个进程只执行一次）。"""
    global _configured
    if _configured:
        return _logger

    # Env is loaded by web_server via load_runtime_dotenv() before import (Nuitka-safe).
    _configured = True

    log_dir = get_data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)

    install_local_warning_timestamps()
    install_stdlib_local_timestamps()
    _logger.remove()

    log_level = os.getenv("LOG_LEVEL", "INFO")
    console_fmt = (
        "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | <level>{level: <8}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
        "<level>{message}</level>"
    )
    file_fmt = "{time:YYYY-MM-DD HH:mm:ss} | {level: <8} | {name}:{function}:{line} - {message}"

    if not os.getenv("AINEWS_NO_CONSOLE_LOG", "").strip():
        _logger.add(
            sys.stdout,
            format=console_fmt,
            level=log_level,
            colorize=True,
            enqueue=True,
            catch=True,
        )

    base_log = os.getenv("LOG_FILE", "").strip()
    if base_log:
        log_file = Path(base_log)
        if not log_file.is_absolute():
            parts = log_file.parts
            if parts and parts[0] == "data":
                log_file = get_data_dir() / Path(*parts[1:])
            else:
                log_file = get_data_dir() / log_file
    else:
        log_file = get_data_dir() / "logs" / "ainews.log"

    log_path = _resolve_log_path(str(log_file))
    _logger.add(
        log_path,
        format=file_fmt,
        level=os.getenv("LOG_FILE_LEVEL", "DEBUG"),
        rotation=os.getenv("LOG_ROTATION", "10 MB"),
        retention=os.getenv("LOG_RETENTION", "30 days"),
        compression="zip",
        enqueue=True,
        catch=True,
    )

    return _logger


logger = _logger

__all__ = ["logger", "configure_logging"]
