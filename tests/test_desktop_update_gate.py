"""Desktop UpdateGate: run Rust unit/integration tests (TDD suite)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path


def test_update_gate_rust_suite() -> None:
    tauri_dir = Path(__file__).resolve().parents[1] / "desktop" / "src-tauri"
    proc = subprocess.run(
        ["cargo", "test", "update::", "--quiet"],
        cwd=tauri_dir,
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
