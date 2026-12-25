from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from services.ingestion.job_enqueue import claim_next_ingestion_job
from src.db.engine import Base
from src.db.models.ingestion import IngestionJob, IngestionSource


def _sessions(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'jobs.db'}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    with factory() as session:
        session.add(IngestionSource(id="src_a", slug="src_a", display_name="A", adapter_class="x"))
        session.add(IngestionSource(id="src_b", slug="src_b", display_name="B", adapter_class="x"))
        session.commit()
    return factory


def test_second_claim_does_not_take_the_same_job(tmp_path):
    factory = _sessions(tmp_path)
    with factory() as session:
        session.add(IngestionJob(id="job-a", job_type="scheduled", source_id="src_a", status="pending"))
        session.commit()
    with factory() as first:
        claimed = claim_next_ingestion_job(first)
        assert claimed is not None
        assert claimed.id == "job-a"
        assert claimed.status == "running"
    with factory() as second:
        assert claim_next_ingestion_job(second) is None


def test_claim_skips_source_that_is_already_running(tmp_path):
    factory = _sessions(tmp_path)
    now = datetime.utcnow()
    with factory() as session:
        session.add(
            IngestionJob(
                id="running-a",
                job_type="scheduled",
                source_id="src_a",
                status="running",
                started_at=now,
                heartbeat_at=now,
            )
        )
        session.add(
            IngestionJob(
                id="pending-a",
                job_type="manual",
                source_id="src_a",
                status="pending",
                created_at=now - timedelta(hours=2),
            )
        )
        session.add(
            IngestionJob(
                id="pending-b",
                job_type="scheduled",
                source_id="src_b",
                status="pending",
                created_at=now - timedelta(minutes=1),
            )
        )
        session.commit()
    with factory() as session:
        claimed = claim_next_ingestion_job(session)
        assert claimed is not None
        assert claimed.id == "pending-b"
    with factory() as session:
        assert session.get(IngestionJob, "pending-a").status == "pending"
