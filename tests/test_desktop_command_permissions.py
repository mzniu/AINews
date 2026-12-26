import json
import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TAURI_DIR = REPO_ROOT / "desktop" / "src-tauri"


def _allowed_commands_for_default_capability() -> set[str]:
    capability = json.loads((TAURI_DIR / "capabilities" / "default.json").read_text(encoding="utf-8"))
    permission_ids = set(capability.get("permissions", []))
    allowed: set[str] = set()
    for path in (TAURI_DIR / "permissions").glob("*.toml"):
        text = path.read_text(encoding="utf-8")
        identifier = re.search(r'identifier\s*=\s*"([^"]+)"', text)
        if not identifier or identifier.group(1) not in permission_ids:
            continue
        match = re.search(r"commands\.allow\s*=\s*\[(.*?)\]", text, re.DOTALL)
        if not match:
            continue
        allowed.update(re.findall(r'"([^"]+)"', match.group(1)))
    return allowed


def test_channel_radar_video_save_command_is_allowed_by_desktop_capability():
    assert "save_channel_radar_video" in _allowed_commands_for_default_capability()
