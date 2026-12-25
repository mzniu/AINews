import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SCRIPT = ROOT / "desktop" / "scripts" / "verify-bundled-python-deps.py"


def _load_verify():
    spec = importlib.util.spec_from_file_location("verify_bundled_python_deps", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


def test_repair_packages_from_pip_check_fire_termcolor():
    mod = _load_verify()
    errors = ["pip check: fire 0.5.0 requires termcolor, which is not installed."]
    assert mod._repair_packages(errors) == ["termcolor"]


def test_repair_packages_from_missing_dist():
    mod = _load_verify()
    errors = ["pip package not installed: uvicorn"]
    assert mod._repair_packages(errors) == ["uvicorn"]