"""Download Fun-ASR-Nano weights into a local folder (isolated venv)."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path


def _hook_tqdm(progress_file: Path) -> None:
    try:
        import tqdm as tqdm_mod
    except ImportError:
        return
    orig = tqdm_mod.tqdm

    class Hooked(orig):  # type: ignore[misc,valid-type]
        def update(self, n=1):
            result = super().update(n)
            try:
                total = float(self.total or 0)
                current = float(self.n or 0)
                pct = int(current * 100 / total) if total else 0
                unit = str(getattr(self, "unit", "") or "")
                payload = {
                    "n": int(current),
                    "total": int(total) if total else 0,
                    "percent": pct,
                    "desc": str(self.desc or ""),
                    "unit": unit,
                }
                progress_file.parent.mkdir(parents=True, exist_ok=True)
                progress_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
            return result

    tqdm_mod.tqdm = Hooked


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--dest", required=True)
    parser.add_argument("--cache", required=True)
    parser.add_argument("--progress-file", default="")
    args = parser.parse_args()
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    os.environ["MODELSCOPE_CACHE"] = str(args.cache)
    progress_file = Path(args.progress_file or os.environ.get("FUNASR_PROGRESS_FILE") or (dest.parent / "download_progress.json"))
    _hook_tqdm(progress_file)
    from modelscope.hub.snapshot_download import snapshot_download

    snapshot_download(args.model_id, cache_dir=str(args.cache), local_dir=str(dest))
    progress_file.write_text(
        json.dumps({"n": 1, "total": 1, "percent": 100, "desc": "done", "unit": ""}, ensure_ascii=False),
        encoding="utf-8",
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
