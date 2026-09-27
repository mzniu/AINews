"""Launch Nuitka-compiled backend (web_server.bin) with bundled runtime env."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _bundled_python_home(app_dir: Path) -> Path:
    return app_dir.resolve().parent.parent / "python"


def _nuitka_pythonpath(python_home: Path) -> str:
    parts = [
        python_home / "Lib" / "site-packages",
        python_home / "Lib",
        python_home / "DLLs",
    ]
    return ";".join(str(p) for p in parts if p.is_dir())


def main() -> int:
    app_dir = Path(__file__).resolve().parent
    backend = app_dir / "web_server.bin"
    if not backend.is_file():
        backend = app_dir / "web_server.exe"
    if not backend.is_file():
        print(f"Missing compiled backend next to launcher: {app_dir}", file=sys.stderr)
        return 1

    python_home = _bundled_python_home(app_dir)
    env = os.environ.copy()
    env["PYTHONHOME"] = str(python_home)
    env["NUITKA_PYTHONPATH"] = _nuitka_pythonpath(python_home)
    env.pop("PYTHONPATH", None)
    env.setdefault("AINEWS_RESOURCE_DIR", str(app_dir))
    if sys.platform == "win32":
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUTF8", "1")

    return subprocess.call([str(backend)], cwd=str(app_dir), env=env)


if __name__ == "__main__":
    raise SystemExit(main())
