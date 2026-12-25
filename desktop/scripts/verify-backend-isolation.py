"""Start a packaged web_server.bin in isolation and assert it loads only bundled runtime files.

Usage (run with the bundled python):
  <bundle>/python/python.exe desktop/scripts/verify-backend-isolation.py --app-dir <bundle>/app

Uses a throwaway data dir and port; strips system Python from PATH. Exits non-zero if any
loaded .dll/.pyd lives outside the bundle root (other than Windows system dirs).
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ALLOWED_SYSTEM_PREFIXES = (
    os.environ.get("SystemRoot", r"C:\Windows").lower(),
)


def _load_launcher(app_dir: Path):
    template = Path(__file__).resolve().parents[1] / "templates" / "web_server_launcher.py"
    spec = importlib.util.spec_from_file_location("ainews_launcher", template)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _clean_path(raw: str) -> str:
    keep = []
    for part in raw.split(os.pathsep):
        low = part.lower()
        if "python" in low or "\\venv" in low or "conda" in low:
            continue
        keep.append(part)
    return os.pathsep.join(keep)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-dir", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18799)
    parser.add_argument("--wait-sec", type=int, default=90)
    args = parser.parse_args()

    try:
        import psutil
    except ImportError:
        print("psutil is required: python -m pip install psutil")
        return 2

    app_dir = args.app_dir.resolve()
    bundle_root = app_dir.parent.resolve()
    launcher = _load_launcher(app_dir)
    backend = app_dir / "web_server.bin"
    interpreter_cmd: list[str] | None = None
    if not backend.is_file():
        entry = app_dir / "web_server_entry.py"
        if entry.is_file():
            python_home = launcher._bundled_python_home(app_dir)
            python_exe = launcher._bundled_python_exe(app_dir, python_home)
            interpreter_cmd = [str(python_exe), str(entry)]
            print(f"verify interpreter backend: {' '.join(interpreter_cmd)}")
        else:
            print(f"missing {backend} or {entry}")
            return 2
    base = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "NUITKA", "VIRTUAL_ENV"))}
    base["PATH"] = _clean_path(base.get("PATH", ""))
    env = launcher.build_backend_env(app_dir, base)
    data_dir = Path(tempfile.mkdtemp(prefix="ainews_isolation_"))
    env.update(
        {
            "AINEWS_DATA_DIR": str(data_dir),
            "AINEWS_RESOURCE_DIR": str(app_dir),
            "PORT": str(args.port),
            "PLAYWRIGHT_BROWSERS_PATH": str(bundle_root / "playwright-browsers"),
        }
    )
    env.pop("INGESTION_DATABASE_URL", None)
    print("PYTHONHOME", env["PYTHONHOME"])

    log = data_dir / "backend.log"
    cmd = interpreter_cmd if interpreter_cmd is not None else [str(backend)]
    proc = subprocess.Popen(
        cmd, cwd=str(app_dir), env=env, stdout=log.open("wb"), stderr=subprocess.STDOUT
    )
    healthy = False
    try:
        deadline = time.time() + args.wait_sec
        while time.time() < deadline and proc.poll() is None:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{args.port}/api/health", timeout=3) as r:
                    healthy = r.status == 200
                    if healthy:
                        break
            except Exception:
                time.sleep(2)
        if proc.poll() is not None:
            print(f"backend exited early code={proc.returncode}")
            print(log.read_text(encoding="utf-8", errors="replace")[-3000:])
            return 1
        time.sleep(3)

        root_low = str(bundle_root).lower()
        offenders = set()
        loaded = 0
        for p in [psutil.Process(proc.pid)] + psutil.Process(proc.pid).children(recursive=True):
            try:
                maps = p.memory_maps()
            except Exception:
                continue
            for m in maps:
                path = m.path.lower()
                if not path.endswith((".dll", ".pyd")):
                    continue
                loaded += 1
                if path.startswith(root_low) or path.startswith(ALLOWED_SYSTEM_PREFIXES):
                    continue
                offenders.add(m.path)
        print(f"healthy={healthy} loaded_modules={loaded}")
        for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
            if "dropped non-bundled sys.path" in line:
                print(line[:600])
        for o in sorted(offenders):
            print("OUTSIDE BUNDLE:", o)
        if not healthy:
            print(log.read_text(encoding="utf-8", errors="replace")[-3000:])
            return 1
        return 1 if offenders else 0
    finally:
        for child in psutil.Process(proc.pid).children(recursive=True) if proc.poll() is None else []:
            child.kill()
        proc.kill()
        proc.wait(timeout=20)
        shutil.rmtree(data_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
