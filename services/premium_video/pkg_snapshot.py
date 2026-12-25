"""Keep the director process on a drive the bundled runtime can load."""
from __future__ import annotations

import os
from pathlib import Path

# The packaged dsh executable only extracts native addons when the process
# cwd resolves the snapshot as C:\snapshot or V:\snapshot. Any other drive
# makes Windows try to load D:\snapshot\...\koffi.node and fail with
# "The specified module could not be found."
_SNAPSHOT_DRIVES = frozenset({"C", "V"})


def drive_letter(path: Path) -> str:
    return (path.drive or "")[:1].upper()


def choose_pkg_temp_base(bases: list[Path], present: set[str]) -> Path | None:
    for base in bases:
        letter = drive_letter(base)
        if letter in _SNAPSHOT_DRIVES and letter in present:
            return base
    return None


def _present_snapshot_drives() -> set[str]:
    return {letter for letter in _SNAPSHOT_DRIVES if Path(f"{letter}:\\").exists()}


def pkg_native_temp_root() -> Path:
    """A writable directory on C: or V:, ignoring a TEMP that lives elsewhere."""
    bases: list[Path] = []
    for key in ("LOCALAPPDATA", "USERPROFILE"):
        raw = (os.environ.get(key) or "").strip()
        if raw:
            bases.append(Path(raw))
    for letter in ("C", "V"):
        bases.append(Path(f"{letter}:\\"))
    chosen = choose_pkg_temp_base(bases, _present_snapshot_drives())
    if chosen is None:
        raise RuntimeError("导演工作目录需要放在 C: 或 V: 上，当前系统没有这些盘。")
    root = chosen / "AINews" / "premium-tmp"
    root.mkdir(parents=True, exist_ok=True)
    return root
