import threading
from unittest.mock import MagicMock

from services.publishing.worker import get_publish_worker_mode


def test_default_mode_is_embedded(monkeypatch):
    monkeypatch.delenv("PUBLISH_WORKER_MODE", raising=False)
    assert get_publish_worker_mode() == "embedded"


def test_separate_mode(monkeypatch):
    monkeypatch.setenv("PUBLISH_WORKER_MODE", "separate")
    assert get_publish_worker_mode() == "separate"


def test_invalid_mode_falls_back_to_embedded(monkeypatch):
    monkeypatch.setenv("PUBLISH_WORKER_MODE", "invalid")
    assert get_publish_worker_mode() == "embedded"


def test_comment_scan_skips_when_publish_job_is_due_soon(monkeypatch):
    from services.publishing import worker

    publish_worker = worker.PublishWorker.__new__(worker.PublishWorker)
    publish_worker._poll_lock = threading.Lock()
    session_factory = MagicMock()
    session_factory.return_value.__enter__.return_value = MagicMock()
    publish_worker.session_factory = session_factory
    monkeypatch.setattr(worker, "has_active_publish_job", lambda session: False)
    monkeypatch.setattr(worker, "has_publish_job_due_within", lambda session, minutes: True)
    run_cycle = MagicMock()
    monkeypatch.setattr(
        "services.publishing.comment_reply.orchestrator.CommentReplyOrchestrator.run_scheduled_cycle",
        run_cycle,
    )

    publish_worker._run_comment_reply_scan()

    assert publish_worker._poll_lock.acquire(timeout=1)
    publish_worker._poll_lock.release()
    run_cycle.assert_not_called()
