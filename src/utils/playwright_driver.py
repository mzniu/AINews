"""Playwright's Node 24 driver crashes on Windows extended paths.

``\\\\?\\C:\\...\\cli.js`` makes ``realpathSync`` call ``lstat('C:')`` and exit.
The desktop process loads modules with that prefix, so strip it before launch.
"""
from __future__ import annotations

import sys

_EXTENDED = "\\\\?\\"
_EXTENDED_UNC = "\\\\?\\UNC\\"


def strip_extended_win_path(path: str) -> str:
    text = str(path)
    if text.startswith(_EXTENDED_UNC):
        return "\\\\" + text[len(_EXTENDED_UNC) :]
    if text.startswith(_EXTENDED):
        return text[len(_EXTENDED) :]
    return text


def install_playwright_windows_path_fix() -> None:
    if sys.platform != "win32":
        return
    from playwright._impl import _driver

    current = _driver.compute_driver_executable
    if getattr(current, "_ainews_stripped", False):
        return
    original = current

    def compute_driver_executable():
        node, cli = original()
        return strip_extended_win_path(node), strip_extended_win_path(cli)

    compute_driver_executable._ainews_stripped = True
    _driver.compute_driver_executable = compute_driver_executable
    transport = sys.modules.get("playwright._impl._transport")
    if transport is not None and getattr(transport, "compute_driver_executable", None) is original:
        transport.compute_driver_executable = compute_driver_executable
