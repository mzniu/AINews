#!/usr/bin/env python3
"""
Compile AINews first-party Python via Nuitka accelerated mode for desktop releases.

Third-party packages stay in bundled site-packages; the Tauri shell sets NUITKA_PYTHONPATH.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

FIRST_PARTY_PACKAGES = ("api", "services", "src", "utils")
DEV_TREE_DIRS = ("tests", "scripts", "docs", "build")
DEFAULT_OUTPUT = Path("build/nuitka-pilot")
# Isolated Fun-ASR venv must exec these as real .py (not inside web_server.exe).
KEEP_STANDALONE_SCRIPTS = (
    Path("services") / "funasr_worker.py",
    Path("services") / "funasr_bootstrap.py",
)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def strip_bundled_dev_artifacts(app_dir: Path) -> int:
    """Remove dev/test trees only; keep first-party .py for bundled interpreter backend."""
    removed = 0
    for name in DEV_TREE_DIRS:
        root = app_dir / name
        if root.is_dir():
            shutil.rmtree(root)
            removed += 1
    cmd = app_dir / "web_server.cmd"
    if cmd.is_file():
        cmd.unlink(missing_ok=True)
        removed += 1
    for legacy in (app_dir / "web_server.bin", app_dir / "web_server.exe"):
        if legacy.is_file():
            legacy.unlink(missing_ok=True)
            removed += 1
    return removed


def strip_bundled_app_sources(app_dir: Path) -> int:
    """Remove application Python sources after Nuitka install."""
    removed = 0
    for name in DEV_TREE_DIRS:
        root = app_dir / name
        if root.is_dir():
            shutil.rmtree(root)
            removed += 1
    keep = {p.as_posix() for p in KEEP_STANDALONE_SCRIPTS}
    for path in list(app_dir.rglob("*.py")):
        rel = path.relative_to(app_dir).as_posix()
        if rel in keep:
            continue
        path.unlink(missing_ok=True)
        removed += 1
    cmd = app_dir / "web_server.cmd"
    if cmd.is_file():
        cmd.unlink(missing_ok=True)
        removed += 1
    return removed


LAUNCHER_TEMPLATE = Path(__file__).resolve().parents[1] / "desktop" / "templates" / "web_server_launcher.py"


def install_launcher(app_dir: Path) -> None:
    if not LAUNCHER_TEMPLATE.is_file():
        raise FileNotFoundError(f"Missing launcher template: {LAUNCHER_TEMPLATE}")
    shutil.copy2(LAUNCHER_TEMPLATE, app_dir / "web_server.py")


def install_interpreter_entry(app_dir: Path, entry: Path) -> None:
    if not entry.is_file():
        raise FileNotFoundError(f"Backend entry not found: {entry}")
    shutil.copy2(entry, app_dir / "web_server_entry.py")


def verify_interpreter_backend(app_dir: Path) -> None:
    if not (app_dir / "web_server.bin").is_file() and not (app_dir / "web_server.exe").is_file():
        pass
    else:
        raise SystemExit(
            "Interpreter backend must not ship web_server.bin/.exe (Nuitka accelerated is not portable)"
        )
    if not (app_dir / "web_server.py").is_file():
        raise SystemExit(f"Missing web_server.py launcher under {app_dir}")
    if not (app_dir / "web_server_entry.py").is_file():
        raise SystemExit(f"Missing web_server_entry.py under {app_dir}")
    if not (app_dir / "api").is_dir():
        raise SystemExit(f"Missing first-party api/ under {app_dir}")


def verify_bundled_backend(app_dir: Path) -> None:
    if not (app_dir / "web_server.bin").is_file():
        raise SystemExit(f"Missing web_server.bin under {app_dir}")
    if not (app_dir / "web_server.py").is_file():
        raise SystemExit(f"Missing web_server.py launcher under {app_dir}")
    keep = {p.as_posix() for p in KEEP_STANDALONE_SCRIPTS} | {"web_server.py"}
    extra = [p for p in app_dir.rglob("*.py") if p.relative_to(app_dir).as_posix() not in keep]
    if extra:
        raise SystemExit(f"Bundled app still contains extra .py; first: {extra[0]}")


def run_nuitka(*, entry: Path, output_dir: Path, python: Path, compile_cwd: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    cmd: list[str] = [
        str(python),
        "-m",
        "nuitka",
        "--mode=accelerated",
        "--assume-yes-for-downloads",
        "--remove-output",
        f"--output-dir={output_dir}",
    ]
    for pkg in FIRST_PARTY_PACKAGES:
        cmd.append(f"--follow-import-to={pkg}")
        cmd.append(f"--include-package={pkg}")
    cmd.append(str(entry))
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=compile_cwd, check=True)


def install_artifacts(output_dir: Path, app_dir: Path) -> None:
    app_dir.mkdir(parents=True, exist_ok=True)
    src = output_dir / "web_server.exe"
    if not src.is_file():
        raise FileNotFoundError(f"Expected Nuitka output missing: {src}")
    bin_dst = app_dir / "web_server.bin"
    shutil.copy2(src, bin_dst)
    legacy = app_dir / "web_server.exe"
    if legacy.is_file():
        legacy.unlink(missing_ok=True)
    install_launcher(app_dir)


def main(argv: list[str] | None = None) -> int:
    root = repo_root()
    parser = argparse.ArgumentParser(description="Nuitka release build for AINews first-party code")
    parser.add_argument(
        "--entry",
        type=Path,
        default=root / "web_server.py",
        help="Entry script (default: repo web_server.py)",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Nuitka output directory",
    )
    parser.add_argument(
        "--python",
        type=Path,
        default=Path(sys.executable),
        help="Python interpreter used to run Nuitka (match bundled runtime)",
    )
    parser.add_argument(
        "--install-to",
        type=Path,
        default=None,
        help="Copy web_server.exe into this app directory",
    )
    parser.add_argument(
        "--strip-sources",
        action="store_true",
        help="Delete all application .py under install app dir",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="After strip, fail if any .py remains under install app dir",
    )
    parser.add_argument(
        "--compile-cwd",
        type=Path,
        default=None,
        help="Working directory for Nuitka (default: repo root)",
    )
    parser.add_argument(
        "--interpreter-backend",
        action="store_true",
        help="Ship bundled CPython + web_server_entry.py (no Nuitka accelerated binary)",
    )
    args = parser.parse_args(argv)

    entry = args.entry.resolve()
    if not entry.is_file():
        print(f"Entry not found: {entry}", file=sys.stderr)
        return 1

    compile_cwd = (args.compile_cwd or root).resolve()

    if args.interpreter_backend:
        if args.install_to:
            target = args.install_to.resolve()
            install_interpreter_entry(target, entry)
            install_launcher(target)
            if args.strip_sources:
                n = strip_bundled_dev_artifacts(target)
                print(f"Removed {n} dev artifact(s) from {target}")
            for rel in KEEP_STANDALONE_SCRIPTS:
                src = repo_root() / rel
                dst = target / rel
                if src.is_file():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dst)
            if args.verify:
                verify_interpreter_backend(target)
            print(f"Installed interpreter backend to {target}")
    else:
        try:
            import nuitka  # noqa: F401
        except ImportError:
            print(
                "Nuitka not installed. Run: pip install -r requirements-nuitka-build.txt",
                file=sys.stderr,
            )
            return 1

        run_nuitka(
            entry=entry,
            output_dir=args.output_dir.resolve(),
            python=args.python.resolve(),
            compile_cwd=compile_cwd,
        )

        if args.install_to:
            target = args.install_to.resolve()
            install_artifacts(args.output_dir.resolve(), target)
            print(f"Installed Nuitka backend to {target}")
            if args.strip_sources:
                n = strip_bundled_app_sources(target)
                print(f"Removed {n} application source artifact(s) from {target}")
                install_launcher(target)
                for rel in KEEP_STANDALONE_SCRIPTS:
                    src = repo_root() / rel
                    dst = target / rel
                    if src.is_file():
                        dst.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(src, dst)
            if args.verify:
                verify_bundled_backend(target)

    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
