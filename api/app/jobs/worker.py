"""The worker process: take a job, analyse the repository, save the report.

Run with `python -m app.jobs.worker`. It is the same code and image as the API,
started with a different command.
"""

import dataclasses
import logging
import signal
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta

import httpx
from sqlalchemy import delete
from sqlalchemy.orm import Session, sessionmaker

from app import ratelimit
from app.analysis.pipeline import AnalysisResult, Limits, analyze
from app.analysis.tokens import Estimator, get_estimator
from app.analysis.types import AnalysisError, RepoSource
from app.config import Settings, get_settings
from app.db import get_session_factory
from app.github.client import GitHubClient, GitHubError, GitHubRepoSource
from app.jobs import queue
from app.logging_setup import configure_logging
from app.models import Job, Report, ReportFile, utcnow

log = logging.getLogger("worker")

RETRY_DELAY_SECONDS = 30.0


@dataclass
class Snapshot:
    """A repository pinned to one commit, ready to analyse."""

    owner: str
    repo: str
    ref: str
    commit_sha: str
    source: RepoSource


# A function that turns (owner, repo) into a Snapshot. The real one calls
# GitHub; tests pass one that returns an in-memory repository.
OpenRepo = Callable[[str, str], Snapshot]


def github_opener(settings: Settings, transport: httpx.BaseTransport | None = None) -> OpenRepo:
    """Build the real opener. `transport` is only passed by tests (a fake GitHub)."""
    token = settings.github_token.get_secret_value() if settings.github_token else None

    def open_repo(owner: str, repo: str) -> Snapshot:
        client = GitHubClient(
            token,
            api_url=settings.github_api_url,
            raw_url=settings.github_raw_url,
            timeout=settings.github_timeout_seconds,
            transport=transport,
        )
        info = client.get_repo(owner, repo)
        head = client.get_head(info)
        source = GitHubRepoSource(
            client,
            info,
            head,
            max_file_bytes=settings.max_file_bytes,
            deadline=time.monotonic() + settings.job_timeout_seconds,
        )
        return Snapshot(info.owner, info.repo, info.default_branch, head.commit_sha, source)

    return open_repo


def save_result(
    session: Session, report: Report, snapshot: Snapshot, result: AnalysisResult
) -> None:
    report.owner = snapshot.owner  # GitHub's own spelling of the names
    report.repo = snapshot.repo
    report.ref = snapshot.ref
    report.commit_sha = snapshot.commit_sha
    report.result = {
        "summary": result.summary,
        # asdict turns nested dataclasses into plain dicts and lists for JSON.
        "folders": [dataclasses.asdict(folder) for folder in result.folders],
        "findings": [dataclasses.asdict(finding) for finding in result.findings],
    }
    report.files = [
        ReportFile(
            path=file.path,
            kind=file.kind,
            blob_sha=file.blob_sha,
            size_bytes=file.size_bytes,
            char_count=file.char_count,
            line_count=file.line_count,
            est_tokens=file.est_tokens,
            effective_chars=file.effective_chars,
            effective_est_tokens=file.effective_est_tokens,
            rule_paths=file.rule_paths,
            imports=[dataclasses.asdict(ref) for ref in file.imports],
            symlink_target=file.symlink_target,
            # Postgres text cannot hold NUL characters.
            content=file.text.replace("\x00", ""),
        )
        for file in result.files
    ]
    report.status = "succeeded"
    report.error_code = None
    report.error_message = None
    report.completed_at = utcnow()


def _fail_report(report: Report, code: str, message: str) -> None:
    report.status = "failed"
    report.error_code = code
    report.error_message = message
    report.completed_at = utcnow()


def process(
    session: Session, job: Job, open_repo: OpenRepo, estimator: Estimator, limits: Limits
) -> None:
    """Run one job to completion. Every outcome is written to the database."""
    report = session.get(Report, job.report_id)
    if report is None:
        queue.fail(session, job, "report no longer exists")
        return
    report.status = "running"
    session.commit()

    try:
        snapshot = open_repo(report.owner, report.repo)
        result = analyze(snapshot.source, estimator, limits)
    except AnalysisError as error:
        _fail_report(report, error.code, error.message)
        queue.fail(session, job, error.code)
    except GitHubError as error:
        retried = error.retryable and queue.fail(session, job, error.code, RETRY_DELAY_SECONDS)
        if retried:
            report.status = "queued"
            session.commit()
        else:
            _fail_report(report, error.code, error.message)
            queue.fail(session, job, error.code)
    except Exception:
        # Unknown failure: log the details for the operator, show the visitor
        # only a generic message.
        log.exception("job %s failed", job.id)
        _fail_report(
            report, "internal_error", "Something went wrong while analysing this repository."
        )
        queue.fail(session, job, "internal_error")
    else:
        save_result(session, report, snapshot, result)
        queue.complete(session, job)
        log.info(
            "job %s done: %s/%s, %d files", job.id, report.owner, report.repo, len(result.files)
        )


def run_once(
    session_factory: sessionmaker[Session],
    worker_id: str,
    open_repo: OpenRepo,
    estimator: Estimator,
    limits: Limits,
) -> bool:
    """Process at most one job. Returns False when the queue was empty."""
    with session_factory() as session:
        job = queue.claim_next(session, worker_id)
        if job is None:
            return False
        process(session, job, open_repo, estimator, limits)
        return True


def delete_expired_reports(session: Session, ttl_days: int) -> int:
    cutoff = utcnow() - timedelta(days=ttl_days)
    # report_files and jobs go with their report (ON DELETE CASCADE).
    result = session.execute(delete(Report).where(Report.created_at < cutoff))
    session.commit()
    return result.rowcount or 0


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    session_factory = get_session_factory()
    worker_id = f"{socket.gethostname()}-{int(time.time())}"
    estimator = get_estimator(settings.token_estimator)
    limits = Limits(
        max_files=settings.max_instruction_files,
        max_file_bytes=settings.max_file_bytes,
        max_total_bytes=settings.max_total_bytes,
    )
    open_repo = github_opener(settings)

    # Stop cleanly on SIGTERM (what Docker and ECS send): finish the current
    # job, then exit, instead of being killed half way through one.
    stopping = False

    def stop(_signum, _frame) -> None:
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    log.info("worker %s started (estimator: %s)", worker_id, estimator.name)
    last_housekeeping = 0.0
    while not stopping:
        if time.monotonic() - last_housekeeping > 60:
            last_housekeeping = time.monotonic()
            with session_factory() as session:
                queue.requeue_stale(session, settings.job_timeout_seconds * 2)
                delete_expired_reports(session, settings.report_ttl_days)
                ratelimit.delete_old(session)
        if not run_once(session_factory, worker_id, open_repo, estimator, limits):
            time.sleep(settings.worker_poll_seconds)
    log.info("worker %s stopped", worker_id)


if __name__ == "__main__":
    main()
