"""Bundle and session setup for ainews-premium DSH native tools."""
from __future__ import annotations

import os
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path

from src.utils.paths import get_resource_dir

PROFILE_NAME = "ainews-premium"
_TEMPLATE_PROFILE = "sdk-minimal"


@lru_cache(maxsize=1)
def bundled_dsh_root() -> Path | None:
    """`bundle-resources/dsh` next to packaged app, or repo `desktop/bundle-resources/dsh`."""
    resource = get_resource_dir()
    candidates = [
        resource.parent / "dsh",
        Path(__file__).resolve().parents[2] / "desktop" / "bundle-resources" / "dsh",
    ]
    for path in candidates:
        if (path / "patches" / "ainews-premium-tools.patch.yml").is_file():
            return path.resolve()
    return None


def native_tools_available() -> bool:
    root = bundled_dsh_root()
    if root is None:
        return False
    return (root / "patches" / "ainews-premium-tools.mjs").is_file()


def premium_tools_patch() -> Path | None:
    root = bundled_dsh_root()
    if root is None:
        return None
    patch = root / "patches" / "ainews-premium-tools.patch.yml"
    return patch if patch.is_file() else None


def resolve_director_profile() -> str:
    if os.environ.get("PREMIUM_DSH_PROFILE", "").strip():
        return os.environ["PREMIUM_DSH_PROFILE"].strip()
    if native_tools_available():
        return PROFILE_NAME
    return "sdk-minimal"


def _bundled_profile_template() -> Path | None:
    root = bundled_dsh_root()
    if root is None:
        return None
    template = root / "profiles" / PROFILE_NAME
    if (template / "cordis.yml").is_file():
        return template
    return None


def _materialize_from_runtime(dsh_home: Path) -> None:
    from deepseek_harness_runtime import resolve_bundled_launch_args

    dest = dsh_home / "profiles" / PROFILE_NAME
    if (dest / "cordis.yml").is_file():
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    exe = resolve_bundled_launch_args()[0]
    env = os.environ.copy()
    env["DSH_HOME"] = str(dsh_home.resolve())
    subprocess.run(
        [
            exe,
            "--profile",
            PROFILE_NAME,
            "--from-default-profile",
            _TEMPLATE_PROFILE,
        ],
        env=env,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )


def materialize_premium_profile(session_root: Path) -> None:
    """Ensure profiles/ainews-premium exists under this turn's DSH_HOME."""
    if not native_tools_available():
        return
    dest = session_root / "profiles" / PROFILE_NAME
    if (dest / "cordis.yml").is_file():
        return
    template = _bundled_profile_template()
    if template is not None:
        shutil.copytree(template, dest, dirs_exist_ok=True)
        return
    _materialize_from_runtime(session_root)


def director_patches() -> tuple[str, ...]:
    patch = premium_tools_patch()
    if patch is None or resolve_director_profile() != PROFILE_NAME:
        return ()
    return (str(patch.resolve()),)
