from datetime import timedelta

from app.jobs import queue
from app.models import Report, utcnow


def new_report(session, name: str = "repo") -> Report:
    report = Report(slug=f"slug-{name}", owner="o", repo=name, repo_key=f"o/{name}", estimator="x")
    session.add(report)
    session.flush()
    return report


def test_jobs_are_claimed_oldest_first_and_only_once(session_factory):
    with session_factory() as session:
        first = queue.enqueue(session, new_report(session, "a").id)
        second = queue.enqueue(session, new_report(session, "b").id)
        session.commit()

        claimed = queue.claim_next(session, "w1")
        assert claimed.id == first.id
        assert (claimed.status, claimed.attempts, claimed.locked_by) == ("running", 1, "w1")
        assert queue.claim_next(session, "w2").id == second.id
        assert queue.claim_next(session, "w3") is None


def test_failed_job_waits_before_its_retry_then_gives_up(session_factory):
    with session_factory() as session:
        job = queue.enqueue(session, new_report(session).id)
        session.commit()

        queue.claim_next(session, "w")
        assert queue.fail(session, job, "boom", retry_in_seconds=60) is True
        assert job.status == "queued"
        assert queue.claim_next(session, "w") is None  # not ready yet

        job.run_after = utcnow() - timedelta(seconds=1)
        session.commit()
        for _ in range(job.max_attempts - 1):
            assert queue.claim_next(session, "w") is not None
            retried = queue.fail(session, job, "boom", retry_in_seconds=0)
        assert retried is False
        assert (job.status, job.attempts) == ("failed", job.max_attempts)


def test_stale_running_jobs_are_put_back(session_factory):
    with session_factory() as session:
        job = queue.enqueue(session, new_report(session).id)
        session.commit()
        queue.claim_next(session, "crashed-worker")
        job.locked_at = utcnow() - timedelta(minutes=10)
        session.commit()

        assert queue.requeue_stale(session, timeout_seconds=60) == 1
        session.refresh(job)
        assert job.status == "queued"
        assert queue.claim_next(session, "w").id == job.id
