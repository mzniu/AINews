import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_tab_session_node():
    subprocess.check_call(["node", "tests/js/tab_session.test.js"], cwd=ROOT)
