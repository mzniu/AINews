"""PATCH UpdateService release notes with UTF-8 JSON."""
from __future__ import annotations

import json
import os
import sys
import urllib.request
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent


def load_admin_token() -> str:
    token = os.environ.get("AINEWS_UPDATE_ADMIN_TOKEN", "").strip()
    if token:
        return token
    env_path = SCRIPT_DIR / "oss-upload.local.env"
    if not env_path.is_file():
        raise SystemExit("Missing AINEWS_UPDATE_ADMIN_TOKEN")
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, val = line.split("=", 1)
        if name.strip() == "AINEWS_UPDATE_ADMIN_TOKEN":
            return val.strip().strip('"')
    raise SystemExit("AINEWS_UPDATE_ADMIN_TOKEN not in oss-upload.local.env")


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit("Usage: patch-release-notes.py <release_id> <notes.md>")
    release_id = sys.argv[1]
    notes_path = Path(sys.argv[2])
    notes = notes_path.read_text(encoding="utf-8")
    token = load_admin_token()
    body = json.dumps({"notes": notes}, ensure_ascii=False).encode("utf-8")
    url = f"https://update.jiamenkou.online/v1/admin/releases/{release_id}"
    req = urllib.request.Request(
        url,
        data=body,
        method="PATCH",
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json; charset=utf-8",
        },
    )
    with urllib.request.urlopen(req) as resp:
        print(resp.read().decode("utf-8"))


if __name__ == "__main__":
    main()
