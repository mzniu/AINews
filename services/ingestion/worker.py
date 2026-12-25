"""Ingestion worker: scheduler + job consumer (embedded or separate process)."""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.schedulers.blocking import BlockingScheduler
from loguru import logger
from sqlalchemy.orm import Session

from services.ingestion.db_retry import run_with_sqlite_retry, serialized_sqlite_write
from services.ingestion.job_recovery import recover_stale_jobs
from services.ingestion.orchestrator import IngestionOrchestrator
from services.ingestion.registry import sync_sources_to_db
from services.ingestion.settings import crawl_concurrency_limit, load_merged_ingestion_config
from src.db.engine import get_session_factory, init_db
from src.db.models.ingestion import IngestionJob, IngestionSource
from src.utils.config import Config

HEARTBEAT_PATH = Config.DATA_DIR / "ingestion" / "worker_heartbeat"
SCHEDULE_RELOAD_FLAG = Config.DATA_DIR / "ingestion" / "schedule_reload_requested"


def request_ingestion_schedule_reload() -> None:
    """Ask a separate-process ingestion worker to rebuild cron jobs on next poll."""
    SCHEDULE_RELOAD_FLAG.parent.mkdir(parents=True, exist_ok=True)
    SCHEDULE_RELOAD_FLAG.write_text(datetime.utcnow().isoformat(), encoding="utf-8")


_embedded_instance: "IngestionWorker | None" = None


def get_ingestion_worker_mode() -> str:
    mode = os.getenv("INGESTION_WORKER_MODE", "embedded").strip().lower()
    return mode if mode in {"embedded", "separate"} else "embedded"


def is_embedded_ingestion_worker_running() -> bool:
    worker = _embedded_instance
    return worker is not None and worker.scheduler.running


def read_heartbeat_age_seconds() -> float | None:
    if not HEARTBEAT_PATH.is_file():
        return None
    try:
        raw = HEARTBEAT_PATH.read_text(encoding="utf-8").strip()
        beat = datetime.fromisoformat(raw)
        if beat.tzinfo is not None:
            beat = beat.astimezone(timezone.utc).replace(tzinfo=None)
        return max(0.0, (datetime.utcnow() - beat).total_seconds())
    except (ValueError, OSError):
        return None


def worker_reachable_from_heartbeat(max_age_sec: float = 90.0) -> bool:
    age = read_heartbeat_age_seconds()
    return age is not None and age < max_age_sec


def build_ingestion_worker_status(
    *,
    embedded_worker: "IngestionWorker | None",
    media_pending_count: int | None = None,
    media_running_count: int | None = None,
    crawl_pending_count: int | None = None,
    crawl_running_count: int | None = None,
) -> dict:
    mode = get_ingestion_worker_mode()
    heartbeat_age_sec = read_heartbeat_age_seconds()
    worker_reachable = False
    if mode == "embedded":
        if embedded_worker is not None and embedded_worker.scheduler.running:
            worker_reachable = True
        elif worker_reachable_from_heartbeat():
            worker_reachable = True
    elif worker_reachable_from_heartbeat():
        worker_reachable = True

    embedded_running = is_embedded_ingestion_worker_running()
    poll_interval_sec = None
    if embedded_worker is not None:
        try:
            poll_interval_sec = embedded_worker._poll_interval()
        except Exception:
            poll_interval_sec = None

    payload: dict = {
        "success": True,
        "worker_mode": mode,
        "worker_reachable": worker_reachable,
        "embedded_running": embedded_running,
        "heartbeat_age_sec": heartbeat_age_sec,
        "poll_interval_sec": poll_interval_sec,
        "restart_supported": mode == "embedded",
        "crawl_concurrency": crawl_concurrency_limit(load_merged_ingestion_config()),
    }
    if media_pending_count is not None:
        payload["media_pending_count"] = media_pending_count
    if media_running_count is not None:
        payload["media_running_count"] = media_running_count
    if crawl_pending_count is not None:
        payload["crawl_pending_count"] = crawl_pending_count
    if crawl_running_count is not None:
        payload["crawl_running_count"] = crawl_running_count
    return payload


def restart_embedded_ingestion_worker(app) -> dict:
    """Stop and start the in-process ingestion worker (出片/爬取队列消费)."""
    if get_ingestion_worker_mode() != "embedded":
        return {
            "success": False,
            "restarted": False,
            "message": "当前为 separate 模式，请结束并重新运行 python -m services.ingestion.worker",
        }

    existing = getattr(app.state, "ingestion_worker", None)
    if existing is not None:
        try:
            existing.shutdown()
        except Exception as exc:
            logger.warning(f"Ingestion worker shutdown before restart: {exc}")
        app.state.ingestion_worker = None

    from services.ingestion.job_recovery import recover_stale_media_jobs

    worker = IngestionWorker(embedded=True)
    with worker.session_factory() as session:
        recover_stale_media_jobs(session)
    worker.start_embedded()
    app.state.ingestion_worker = worker
    status = build_ingestion_worker_status(embedded_worker=worker)
    return {
        "success": True,
        "restarted": True,
        "message": "抓取与出片 Worker 已重启",
        **status,
    }


class IngestionWorker:
    def __init__(self, *, embedded: bool) -> None:
        self.embedded = embedded
        if not embedded:
            init_db()
        self.session_factory = get_session_factory()
        self._media_lock = threading.Lock()
        self._crawl_slots_lock = threading.Lock()
        self._crawl_slots: set[object] = set()
        self._crawl_threads: set[threading.Thread] = set()
        self._next_slot = 0
        self._last_stale_recover_at = 0.0
        scheduler_cls = BackgroundScheduler if embedded else BlockingScheduler
        self.scheduler = scheduler_cls(timezone="Asia/Shanghai")

    def _poll_interval(self) -> int:
        cfg = load_merged_ingestion_config()
        return max(3, int((cfg.get("worker") or {}).get("poll_interval_sec", 5)))

    def _register_poll_job(self) -> None:
        interval = self._poll_interval()
        self.scheduler.add_job(
            self.poll_jobs,
            "interval",
            seconds=interval,
            id="poll_ingestion",
            max_instances=1,
            replace_existing=True,
        )

    def _register_schedules(self, session: Session) -> None:
        from apscheduler.triggers.cron import CronTrigger

        for source in session.query(IngestionSource).filter_by(enabled=True).all():
            cron = source.schedule_cron or "0 * * * *"
            self.scheduler.add_job(
                self._enqueue_scheduled,
                CronTrigger.from_crontab(cron, timezone="Asia/Shanghai"),
                args=[source.id],
                id=f"schedule_{source.id}",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
                misfire_grace_time=None,
            )
            logger.info(f"Registered ingestion schedule for {source.id}: {cron}")

    def _register_hot_radar_schedule(self) -> None:
        from apscheduler.triggers.cron import CronTrigger

        from services.ingestion.hot_radar_settings import load_hot_radar_config

        cfg = load_hot_radar_config()
        if not cfg.get("enabled", True):
            return
        cron = str(cfg.get("refresh_cron") or "0 8 * * *")
        self.scheduler.add_job(
            self._refresh_hot_radar,
            CronTrigger.from_crontab(cron),
            id="hot_radar_refresh",
            replace_existing=True,
            max_instances=1,
        )
        logger.info(f"Registered hot radar refresh: {cron}")

    def _register_image_intake_backfill(self) -> None:
        from apscheduler.triggers.interval import IntervalTrigger

        self.scheduler.add_job(
            self._backfill_image_intake,
            IntervalTrigger(seconds=10),
            id="image_intake_backfill",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        logger.info("Registered image intake backfill: 10s")

    def _backfill_image_intake(self) -> None:
        from services.ingestion.image_intake_backfill import backfill_unscored_images

        try:
            with self.session_factory() as session:
                screened = backfill_unscored_images(session, limit=40)
                if not screened:
                    return
                session.commit()
                logger.info(f"Image intake backfill screened {screened} image(s)")
        except Exception as exc:
            logger.warning(f"Image intake backfill failed: {exc}")

    def _register_knowledge_graph_schedule(self) -> None:
        from apscheduler.triggers.interval import IntervalTrigger

        self.scheduler.add_job(
            self._tick_knowledge_graph,
            IntervalTrigger(seconds=30),
            id="knowledge_graph_tick",
            replace_existing=True,
            max_instances=1,
        )
        logger.info("Registered knowledge graph tick: 30s")

    def _register_channel_radar_jobs(self) -> None:
        from apscheduler.triggers.cron import CronTrigger
        from apscheduler.triggers.interval import IntervalTrigger

        from services.channel_radar.settings import load_config

        cfg = load_config()
        if cfg.get("enabled"):
            cron = str(cfg.get("schedule_cron") or "0 8,14,20 * * *")
            self.scheduler.add_job(
                self._schedule_channel_radar,
                CronTrigger.from_crontab(cron, timezone="Asia/Shanghai"),
                id="channel_radar_schedule",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
        self.scheduler.add_job(
            self._process_channel_radar_queue,
            IntervalTrigger(seconds=5),
            id="channel_radar_queue",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )

    def _schedule_channel_radar(self) -> None:
        from services.channel_radar.service import enqueue_scheduled_runs

        try:
            with self.session_factory() as session:
                result = enqueue_scheduled_runs(session)
                session.commit()
            logger.info("Channel radar scheduled {} probe(s)", result.get("queued_count", 0))
        except Exception as exc:
            logger.warning("Channel radar schedule failed: {}", exc)

    def _process_channel_radar_queue(self) -> None:
        from services.channel_radar.service import process_one_pending_run, purge_expired

        try:
            processed = process_one_pending_run(self.session_factory)
            if processed:
                logger.info("Processed one channel radar probe")
            now = time.monotonic()
            if now - getattr(self, "_last_channel_radar_cleanup_at", 0.0) >= 86400:
                with self.session_factory() as session:
                    removed = purge_expired(session)
                removed_files = 0
                try:
                    from services.wechat_channels_download.service import purge_expired_cache_files

                    removed_files = purge_expired_cache_files()
                except Exception as exc:
                    logger.warning("WeChat Channels cache cleanup failed: {}", exc)
                self._last_channel_radar_cleanup_at = now
                if removed:
                    logger.info("Removed {} expired channel radar run(s)", removed)
                if removed_files:
                    logger.info("Removed {} expired WeChat Channels cache file(s)", removed_files)
        except Exception as exc:
            logger.warning("Channel radar queue processing failed: {}", exc)

    def _tick_knowledge_graph(self) -> None:
        from services.knowledge_graph.jobs import process_one_extraction, production_extract_complete

        try:
            with self.session_factory() as session:
                process_one_extraction(session, complete=production_extract_complete)
                session.commit()
        except Exception as exc:
            logger.warning(f"Knowledge graph tick failed: {exc}")

    def _refresh_hot_radar(self) -> None:
        from services.ingestion.hot_radar_service import refresh_hot_radar

        try:
            with self.session_factory() as session:
                result = refresh_hot_radar(session, force=True)
                if result.get("status") == "refreshed":
                    logger.info(f"Hot radar refresh ok: {result.get('item_count')} items")
        except Exception as exc:
            logger.warning(f"Hot radar refresh job failed: {exc}")

    def _consume_schedule_reload_flag(self) -> None:
        if not SCHEDULE_RELOAD_FLAG.is_file():
            return
        try:
            SCHEDULE_RELOAD_FLAG.unlink(missing_ok=True)
        except OSError:
            pass
        if self.scheduler.running:
            self.refresh_schedules()

    def refresh_schedules(self) -> None:
        if not self.scheduler.running:
            return
        for job in list(self.scheduler.get_jobs()):
            if job.id.startswith("schedule_") or job.id in {
                "hot_radar_refresh",
                "knowledge_graph_tick",
                "image_intake_backfill",
            } or job.id.startswith("channel_radar_"):
                self.scheduler.remove_job(job.id)
        with self.session_factory() as session:
            sync_sources_to_db(session)
            self._register_schedules(session)
        self._register_hot_radar_schedule()
        self._register_knowledge_graph_schedule()
        self._register_image_intake_backfill()
        self._register_channel_radar_jobs()
        self._register_poll_job()
        self._touch_heartbeat()
        logger.info("Ingestion worker schedules refreshed")

    def start_embedded(self) -> None:
        global _embedded_instance
        if self.scheduler.running:
            return
        with self.session_factory() as session:
            sync_sources_to_db(session)
            recovered = recover_stale_jobs(session)
            if recovered:
                logger.warning(f"Recovered {recovered} stale ingestion job(s)")
            self._register_schedules(session)
        self._register_hot_radar_schedule()
        self._register_knowledge_graph_schedule()
        self._register_image_intake_backfill()
        self._register_channel_radar_jobs()
        self._register_poll_job()
        self.scheduler.start()
        _embedded_instance = self
        self._touch_heartbeat()
        self._enqueue_due_sources()
        logger.info("Ingestion worker started (embedded in web_server)")

    def shutdown(self) -> None:
        global _embedded_instance
        if self.scheduler.running:
            self.scheduler.shutdown(wait=False)
            logger.info("Ingestion worker stopped (embedded)")
        if _embedded_instance is self:
            _embedded_instance = None

    def start(self) -> None:
        """Blocking: for `python -m services.ingestion.worker`."""
        with self.session_factory() as session:
            sync_sources_to_db(session)
            recovered = recover_stale_jobs(session)
            if recovered:
                logger.warning(f"Recovered {recovered} stale ingestion job(s)")
            self._register_schedules(session)
        self._register_hot_radar_schedule()
        self._register_knowledge_graph_schedule()
        self._register_image_intake_backfill()
        self._register_channel_radar_jobs()
        self._register_poll_job()
        logger.info("Ingestion worker started (separate process)")
        try:
            self.scheduler.start()
        except (KeyboardInterrupt, SystemExit):
            logger.info("Ingestion worker stopped")

    def _touch_heartbeat(self) -> None:
        HEARTBEAT_PATH.parent.mkdir(parents=True, exist_ok=True)
        HEARTBEAT_PATH.write_text(datetime.utcnow().isoformat(), encoding="utf-8")

    def _source_is_due(self, source: IngestionSource, *, now: datetime) -> bool:
        if source.last_run_at is None:
            return True
        from apscheduler.triggers.cron import CronTrigger
        from src.utils.beijing_time import BEIJING_TZ

        cron = source.schedule_cron or "0 * * * *"
        try:
            trigger = CronTrigger.from_crontab(cron, timezone="Asia/Shanghai")
        except Exception:
            return False
        last = source.last_run_at
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        aware_now = now if now.tzinfo else now.replace(tzinfo=BEIJING_TZ)
        nxt = trigger.get_next_fire_time(last, last)
        return nxt is not None and nxt <= aware_now

    def _enqueue_due_sources(self) -> None:
        """Catch up sources the cron trigger missed (busy process / new sources)."""
        from services.ingestion.job_enqueue import enqueue_ingestion_job

        now = datetime.now()
        try:
            with self.session_factory() as session:
                sources = session.query(IngestionSource).filter_by(enabled=True).all()
                due_ids = [source.id for source in sources if self._source_is_due(source, now=now)]
            for source_id in due_ids:
                try:
                    with self.session_factory() as session:
                        job, created = enqueue_ingestion_job(
                            session,
                            source_id=source_id,
                            job_type="scheduled",
                        )
                    if created and job is not None:
                        logger.info(f"Enqueued due ingestion job for {source_id}")
                except Exception as exc:
                    logger.warning(f"Due enqueue failed for {source_id}: {exc}")
        except Exception as exc:
            logger.warning(f"Due source scan failed: {exc}")

    def _enqueue_scheduled(self, source_id: str) -> None:
        from services.ingestion.job_enqueue import enqueue_ingestion_job

        try:
            with self.session_factory() as session:
                job, created = enqueue_ingestion_job(
                    session,
                    source_id=source_id,
                    job_type="scheduled",
                )
                if created and job is not None:
                    logger.info(f"Enqueued scheduled job for {source_id}")
        except Exception as exc:
            logger.warning(f"Scheduled enqueue failed for {source_id}: {exc}")

    def poll_jobs(self) -> None:
        """Scheduler tick: enqueue due sources, then top up media and crawl pumps."""
        self._touch_heartbeat()
        self._consume_schedule_reload_flag()
        self._enqueue_due_sources()
        self._ensure_media_pump()
        self._ensure_crawl_pumps()

    def _crawl_limit(self) -> int:
        return crawl_concurrency_limit(load_merged_ingestion_config())

    def _pending_crawl_count(self) -> int:
        with self.session_factory() as session:
            return int(session.query(IngestionJob).filter(IngestionJob.status == "pending").count())

    def _ensure_media_pump(self) -> None:
        if not self._media_lock.acquire(blocking=False):
            return

        def _run() -> None:
            try:
                self._poll_media_jobs()
            finally:
                self._media_lock.release()

        threading.Thread(target=_run, daemon=True, name="ingestion-media").start()

    def _ensure_crawl_pumps(self) -> None:
        pending = self._pending_crawl_count()
        limit = self._crawl_limit()
        with self._crawl_slots_lock:
            room = max(0, limit - len(self._crawl_slots))
        to_start = min(room, pending)
        for _ in range(to_start):
            self._start_crawl_slot()

    def _start_crawl_slot(self) -> None:
        with self._crawl_slots_lock:
            if len(self._crawl_slots) >= self._crawl_limit():
                return
            self._next_slot += 1
            slot = self._next_slot
            self._crawl_slots.add(slot)

        def _run() -> None:
            try:
                self._process_next_ingestion_job()
            finally:
                with self._crawl_slots_lock:
                    self._crawl_slots.discard(slot)
                    self._crawl_threads.discard(threading.current_thread())

        thread = threading.Thread(target=_run, daemon=True, name=f"ingestion-crawl-{slot}")
        with self._crawl_slots_lock:
            self._crawl_threads.add(thread)
        thread.start()

    def _maybe_recover_stale_jobs(self, session: Session) -> None:
        """Avoid stale recovery writes on every poll tick (reduces SQLite lock storms)."""
        now = time.monotonic()
        if now - self._last_stale_recover_at < 30.0:
            return
        from services.ingestion.job_recovery import recover_stale_media_jobs

        recover_stale_jobs(session)
        recover_stale_media_jobs(session)
        self._last_stale_recover_at = now

    def _process_next_ingestion_job(self) -> None:
        job_id: str | None = None
        source_id: str | None = None

        def claim_job() -> tuple[str, str, str, str] | None:
            from services.ingestion.job_enqueue import claim_next_ingestion_job

            with self.session_factory() as session:
                self._maybe_recover_stale_jobs(session)
                job = claim_next_ingestion_job(session)
                if not job:
                    return None
                return job.id, job.source_id, job.job_type, job.payload_json

        claimed = serialized_sqlite_write(claim_job)
        if not claimed:
            return
        job_id, source_id, job_type, payload_json = claimed

        try:
            with self.session_factory() as session:
                if job_type == "hot_radar_discovery":
                    payload = json.loads(payload_json or "{}")
                    stats = IngestionOrchestrator(session).ingest_url(
                        payload.get("source_id") or source_id,
                        payload.get("url") or "",
                        title=payload.get("title"),
                        job_id=job_id,
                    )
                elif job_type == "article_recrawl":
                    payload = json.loads(payload_json or "{}")
                    stats = IngestionOrchestrator(session).recrawl_article(
                        payload.get("article_id") or "",
                        job_id=job_id,
                    )
                else:
                    stats = IngestionOrchestrator(session).run_source(source_id, job_id=job_id)

            def mark_finished() -> None:
                with self.session_factory() as session:
                    job = session.get(IngestionJob, job_id)
                    if job:
                        failed = job_type in ("hot_radar_discovery", "article_recrawl") and bool(
                            stats.get("failed")
                        )
                        job.status = "failed" if failed else "succeeded"
                        job.finished_at = datetime.utcnow()
                        if not failed:
                            job.error_message = None
                        if failed:
                            errors = stats.get("errors") or []
                            if errors and isinstance(errors[0], dict):
                                job.error_message = str(errors[0].get("error") or errors[0])
                            elif errors:
                                job.error_message = str(errors[0])
                        try:
                            original = json.loads(payload_json or "{}")
                        except json.JSONDecodeError:
                            original = {}
                        if isinstance(original, dict):
                            original["result"] = stats
                            job.payload_json = json.dumps(original, ensure_ascii=False)
                        else:
                            job.payload_json = json.dumps(stats, ensure_ascii=False)
                        session.commit()

            run_with_sqlite_retry(mark_finished)
            logger.info(f"Ingestion job {job_id} done: {stats}")
        except Exception as exc:
            logger.exception(f"Ingestion job {job_id} failed: {exc}")

            def mark_failed() -> None:
                with self.session_factory() as session:
                    job = session.get(IngestionJob, job_id)
                    if job:
                        job.status = "failed"
                        job.finished_at = datetime.utcnow()
                        job.error_message = str(exc)
                        session.commit()

            try:
                run_with_sqlite_retry(mark_failed)
            except Exception as mark_exc:
                logger.exception(f"Failed to mark ingestion job {job_id} as failed: {mark_exc}")

    def _poll_media_jobs(self) -> None:
        from services.ingestion.media_job_service import process_next_media_job

        def run_one() -> dict | None:
            with self.session_factory() as session:
                return process_next_media_job(session)

        try:
            while True:
                result = run_with_sqlite_retry(run_one)
                if not result:
                    break
                logger.info(f"Media job finished: {result}")
        except Exception as exc:
            logger.exception(f"Media job poll failed: {exc}")


def main() -> None:
    from src.utils.logger import configure_logging

    configure_logging()
    IngestionWorker(embedded=False).start()


if __name__ == "__main__":
    main()
