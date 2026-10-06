"""P2 bootstrap_postgres CLI tests."""
from __future__ import annotations

import pytest

from scripts import bootstrap_postgres


def test_bootstrap_rejects_sqlite_url():
    with pytest.raises(SystemExit) as exc:
        bootstrap_postgres.main(["--database-url", "sqlite:///tmp/x.db", "--check-only"])
    assert exc.value.code != 0


def test_bootstrap_requires_url(monkeypatch):
    monkeypatch.delenv("INGESTION_DATABASE_URL", raising=False)
    with pytest.raises(SystemExit):
        bootstrap_postgres.main([])
