"""Fill content_sha256 and image_dhash on article images that already passed intake."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from services.ingestion.image_content_dedupe import backfill_image_hashes
from src.db.engine import get_session_factory, init_db


def main() -> None:
    init_db()
    session = get_session_factory()()
    try:
        print(json.dumps(backfill_image_hashes(session), ensure_ascii=False))
    finally:
        session.close()


if __name__ == "__main__":
    main()
