"""Launch Nuitka-compiled backend (web_server.bin) with bundled runtime env."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _strip_long_prefix(raw: str) -> str:
    return raw[4:] if raw.startswith("\\\\?\\") else raw


def _is_python_home(path: Path) -> bool:
    return (path / "Lib" / "site-packages").is_dir()


def _bundled_python_home(app_dir: Path) -> Path:
    candidates = [
        app_dir.resolve().parent / "python",
        Path(_strip_long_prefix(sys.executable)).parent,
        Path(_strip_long_prefix(sys.prefix)),
    ]
    env_home = os.environ.get("PYTHONHOME", "").strip()
    if env_home:
        candidates.insert(0, Path(_strip_long_prefix(env_home)))
    for candidate in candidates:
        if _is_python_home(candidate):
            return candidate.resolve()
    raise SystemExit(f"Bundled Python runtime not found near {app_dir}; tried {candidates}")


def _nuitka_pythonpath(python_home: Path) -> str:
    parts = [
        python_home / "Lib" / "site-packages",
        python_home / "Lib",
        python_home / "DLLs",
    ]
    return os.pathsep.join(str(p) for p in parts if p.is_dir())


def build_backend_env(app_dir: Path, base_env: dict[str, str]) -> dict[str, str]:
    python_home = _bundled_python_home(app_dir)
    env = dict(base_env)
    env["PYTHONHOME"] = str(python_home)
    env["NUITKA_PYTHONPATH"] = _nuitka_pythonpath(python_home)
    env.pop("PYTHONPATH", None)
    # Never pick up per-user site-packages or a system Python from PATH.
    env["PYTHONNOUSERSITE"] = "1"
    path_parts = [str(python_home), str(python_home / "DLLs")]
    existing = env.get("PATH", "")
    env["PATH"] = os.pathsep.join(path_parts + ([existing] if existing else []))
    env.setdefault("AINEWS_RESOURCE_DIR", str(app_dir))
    if sys.platform == "win32":
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUTF8", "1")
    return env


def main() -> int:
    app_dir = Path(__file__).resolve().parent
    backend = app_dir / "web_server.bin"
    if not backend.is_file():
        backend = app_dir / "web_server.exe"
    if not backend.is_file():
        print(f"Missing compiled backend next to launcher: {app_dir}", file=sys.stderr)
        return 1

    env = build_backend_env(app_dir, os.environ.copy())
    return subprocess.call([str(backend)], cwd=str(app_dir), env=env)


if __name__ == "__main__":
    raise SystemExit(main())
