"""A job queue in one Postgres table.

Why not Redis: the app already needs Postgres, the volume is tiny, and a table
gives durable jobs, retries, and an easy way to see what happened (`SELECT *
FROM jobs`).
"""

import uuid
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Job, utcnow


def enqueue(session: Session, report_id: uuid.UUID, kind: str = "analyze") -> Job:
    """Add a job. The caller commits, so the job and its report appear together."""
    job = Job(kind=kind, report_id=report_id)
    session.add(job)
    return job


def claim_next(session: Session, worker_id: str) -> Job | None:
    """Take the oldest job that is ready, or return None.

    `FOR UPDATE` locks the selected row until this transaction ends.
    `SKIP LOCKED` makes another worker running the same query skip that row
    instead of waiting for it. Together they guarantee a job is handed to
    exactly one worker, without any extra coordination.
    """
    statement = (
        select(Job)
        .where(Job.status == "queued", Job.run_after <= utcnow())
        .order_by(Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    job = session.scalars(statement).first()
    if job is None:
        session.rollback()  # end the transaction so the next poll sees new rows
        return None
    job.status = "running"
    job.attempts += 1
    job.locked_at = utcnow()
    job.locked_by = worker_id
    session.commit()  # releases the row lock; the job is now marked as taken
    return job


def complete(session: Session, job: Job) -> None:
    job.status = "succeeded"
    job.finished_at = utcnow()
    job.last_error = None
    session.commit()


def fail(session: Session, job: Job, error: str, retry_in_seconds: float | None = None) -> bool:
    """Record a failure. Returns True when the job was put back for another attempt."""
    job.last_error = error[:2000]
    if retry_in_seconds is not None and job.attempts < job.max_attempts:
        job.status = "queued"
        job.run_after = utcnow() + timedelta(seconds=retry_in_seconds)
        job.locked_at = None
        job.locked_by = None
        session.commit()
        return True
    job.status = "failed"
    job.finished_at = utcnow()
    session.commit()
    return False


def requeue_stale(session: Session, timeout_seconds: float) -> int:
    """Put back jobs whose worker disappeared (crash, deploy) while running them."""
    cutoff = utcnow() - timedelta(seconds=timeout_seconds)
    result = session.execute(
        update(Job)
        .where(Job.status == "running", Job.locked_at < cutoff)
        .values(status="queued", locked_at=None, locked_by=None, run_after=utcnow())
    )
    session.commit()
    return result.rowcount or 0
