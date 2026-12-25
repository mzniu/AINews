import threading
import time

from services.ingestion.worker import IngestionWorker, build_ingestion_worker_status


def test_two_pending_jobs_open_two_crawl_slots(monkeypatch):
    worker = IngestionWorker(embedded=True)
    entered = []
    release = threading.Event()

    def fake_job() -> None:
        entered.append(threading.current_thread().name)
        release.wait(2)

    monkeypatch.setattr(worker, "_process_next_ingestion_job", fake_job)
    monkeypatch.setattr(worker, "_crawl_limit", lambda: 2)
    monkeypatch.setattr(worker, "_pending_crawl_count", lambda: 2)
    worker._ensure_crawl_pumps()
    deadline = time.time() + 2
    while len(entered) < 2 and time.time() < deadline:
        time.sleep(0.02)
    release.set()
    assert len(entered) == 2
    for thread in list(worker._crawl_threads):
        thread.join(timeout=2)
    assert worker._crawl_slots == set()


def test_concurrency_one_starts_a_single_slot(monkeypatch):
    worker = IngestionWorker(embedded=True)
    entered = []
    release = threading.Event()

    def fake_job() -> None:
        entered.append(1)
        release.wait(2)

    monkeypatch.setattr(worker, "_process_next_ingestion_job", fake_job)
    monkeypatch.setattr(worker, "_crawl_limit", lambda: 1)
    monkeypatch.setattr(worker, "_pending_crawl_count", lambda: 3)
    worker._ensure_crawl_pumps()
    worker._ensure_crawl_pumps()
    time.sleep(0.05)
    release.set()
    for thread in list(worker._crawl_threads):
        thread.join(timeout=2)
    assert len(entered) == 1


def test_story_write_lock_is_reentrant_and_blocks_other_thread():
    from services.ingestion import story_cluster

    order = []
    release = threading.Event()

    def holder():
        with story_cluster._story_write_lock:
            order.append("held")
            release.wait(2)

    thread = threading.Thread(target=holder)
    thread.start()
    deadline_ok = False
    for _ in range(50):
        if order:
            deadline_ok = True
            break
        threading.Event().wait(0.02)
    assert deadline_ok
    acquired = story_cluster._story_write_lock.acquire(blocking=False)
    assert acquired is False
    release.set()
    thread.join(timeout=2)
    assert story_cluster._story_write_lock.acquire(blocking=False) is True
    story_cluster._story_write_lock.release()


def test_media_pump_starts_while_crawl_slot_is_held(monkeypatch):
    worker = IngestionWorker(embedded=True)
    worker._crawl_slots.add(object())
    ran = threading.Event()
    monkeypatch.setattr(worker, "_poll_media_jobs", ran.set)
    worker._ensure_media_pump()
    assert ran.wait(2)
