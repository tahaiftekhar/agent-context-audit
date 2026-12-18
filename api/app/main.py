"""The HTTP API.

Endpoints are plain `def` functions. FastAPI runs those in a thread pool, so
ordinary blocking code (a database query) is fine here and nothing needs
`async`/`await`.
"""

import json
import secrets
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, FastAPI, Header, Path, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import SecretStr
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app import ratelimit
from app.analysis.tokens import CharEstimator, TiktokenEstimator, get_estimator
from app.config import Settings, get_settings
from app.db import get_session
from app.errors import AppError, error_body, install_error_handlers
from app.github.validation import InvalidRepo, parse_repo_input
from app.jobs import queue
from app.llm import service
from app.llm.providers import LLMError, ProviderLookup, get_provider_lookup
from app.logging_setup import configure_logging
from app.models import Report, ReportFile, utcnow
from app.schemas import (
    CreateReportRequest,
    FileContentOut,
    FileOut,
    ReportOut,
    SuggestionOut,
)

NOT_COUNTED = [
    "Your personal files, such as ~/.claude/CLAUDE.md, user-level rules, and ~/.codex/AGENTS.md.",
    "An organisation's managed instructions.",
    "Claude Code auto memory (the first 200 lines or 25 KB of MEMORY.md).",
    "The agent's own system prompt and tool definitions.",
]

# Annotated[...] bundles a type with how FastAPI should supply it. These aliases
# keep the endpoint signatures short.
SessionDep = Annotated[Session, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
Slug = Annotated[str, Path(pattern=r"^[A-Za-z0-9_-]{8,32}$")]


def provider_lookup(settings: SettingsDep) -> ProviderLookup:
    return get_provider_lookup(settings)


ProvidersDep = Annotated[ProviderLookup, Depends(provider_lookup)]

app = FastAPI(title="agent-context-audit", docs_url="/api/docs", openapi_url="/api/openapi.json")
install_error_handlers(app)
configure_logging(get_settings().log_level)


# Middleware wraps every request. FastAPI requires it to be `async`; it is the
# only async function in the app, and it does no blocking work itself.
@app.middleware("http")
async def guard(request: Request, call_next):
    # Every body this API accepts is tiny, so refuse large ones before reading
    # them. A body must state its size up front.
    if request.method in ("POST", "PUT", "PATCH"):
        declared = request.headers.get("content-length")
        if declared is None and "transfer-encoding" in request.headers:
            return JSONResponse(error_body("length_required", "Send a Content-Length."), 411)
        if declared is not None and (
            not declared.isdigit() or int(declared) > get_settings().max_request_bytes
        ):
            return JSONResponse(error_body("request_too_large", "The request is too large."), 413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith("/api/"):
        # Reports change while they are being built, and a proposal is private
        # to the visitor who paid for it: no cache may keep either.
        response.headers["Cache-Control"] = "no-store"
    return response


def rate_limit(bucket: str, setting: str):
    """Build a dependency that counts the request against one limit."""

    def dependency(request: Request, session: SessionDep, settings: SettingsDep) -> None:
        rule = ratelimit.Rule(bucket, getattr(settings, setting))
        wait = ratelimit.check(request, session, settings, rule)
        if wait is not None:
            raise AppError(
                429,
                "rate_limited",
                "Too many requests from your address. Try again later.",
                headers={"Retry-After": str(wait)},
            )

    return Depends(dependency)


def estimator_name(settings: Settings) -> str:
    return TiktokenEstimator.name if settings.token_estimator == "tiktoken" else CharEstimator.name


def load_report(session: Session, slug: str) -> Report:
    report = session.scalars(select(Report).where(Report.slug == slug)).first()
    if report is None:
        raise AppError(404, "report_not_found", "No report with that link exists.")
    return report


def to_report_out(report: Report) -> ReportOut:
    result = report.result or {}
    error = None
    if report.status == "failed":
        error = {"code": report.error_code or "failed", "message": report.error_message or ""}
    return ReportOut(
        slug=report.slug,
        status=report.status,
        owner=report.owner,
        repo=report.repo,
        ref=report.ref,
        commit_sha=report.commit_sha,
        estimator=report.estimator,
        analysis_version=report.analysis_version,
        created_at=report.created_at,
        completed_at=report.completed_at,
        error=error,
        summary=result.get("summary"),
        folders=result.get("folders"),
        findings=result.get("findings"),
        files=[FileOut.model_validate(f) for f in report.files],
        not_counted=NOT_COUNTED,
    )


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}


@app.get("/readyz")
def readyz(session: SessionDep) -> dict:
    session.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.post(
    "/api/reports",
    status_code=202,
    dependencies=[rate_limit("reports", "rate_limit_reports_per_hour")],
)
def create_report(
    body: CreateReportRequest, response: Response, session: SessionDep, settings: SettingsDep
) -> ReportOut:
    try:
        ref = parse_repo_input(body.repo)
    except InvalidRepo as error:
        raise AppError(400, "invalid_repo", str(error)) from error

    # Asking for the same repository again within a few minutes returns the
    # report that already exists. It saves GitHub quota and work.
    recent = session.scalars(
        select(Report)
        .where(
            Report.repo_key == ref.key,
            Report.status != "failed",
            Report.created_at >= utcnow() - timedelta(minutes=settings.report_reuse_minutes),
        )
        .order_by(Report.created_at.desc())
        .limit(1)
    ).first()
    if recent is not None:
        response.status_code = 200
        return to_report_out(recent)

    report = Report(
        # 9 random bytes become 12 URL-safe characters: unguessable, short to share.
        slug=secrets.token_urlsafe(9),
        owner=ref.owner,
        repo=ref.repo,
        repo_key=ref.key,
        estimator=estimator_name(settings),
    )
    session.add(report)
    session.flush()  # sends the INSERT so report.id exists for the job below
    queue.enqueue(session, report.id)
    session.commit()  # report and job are saved together, or not at all
    return to_report_out(report)


@app.get("/api/reports/{slug}")
def get_report(slug: Slug, session: SessionDep) -> ReportOut:
    return to_report_out(load_report(session, slug))


@app.get("/api/reports/{slug}/files/{file_id}")
def get_report_file(slug: Slug, file_id: int, session: SessionDep) -> FileContentOut:
    report = load_report(session, slug)
    file = session.get(ReportFile, file_id)
    # Checking report_id stops one report's link from reading another report's file.
    if file is None or file.report_id != report.id:
        raise AppError(404, "file_not_found", "No such file in this report.")
    return FileContentOut(id=file.id, path=file.path, content=file.content or "")


@app.post(
    "/api/reports/{slug}/suggestions",
    response_model=SuggestionOut,
    dependencies=[rate_limit("suggestions", "rate_limit_suggestions_per_hour")],
)
def create_suggestion(
    slug: Slug,
    session: SessionDep,
    settings: SettingsDep,
    providers: ProvidersDep,
    provider_name: Annotated[str, Header(alias="X-LLM-Provider", max_length=20)],
    # SecretStr shows as '**********' if it is ever printed or logged by
    # accident. The real value is only read at the one place that needs it.
    api_key: Annotated[SecretStr, Header(alias="X-LLM-Api-Key", min_length=20, max_length=300)],
) -> StreamingResponse:
    """Ask an LLM for a split proposal, with the visitor's own key.

    The key arrives in a header, is passed to the provider for this one call,
    and is gone when the function returns. Nothing here stores or logs it, and
    the proposal itself is returned without being saved.
    """
    provider = providers(provider_name.lower())
    if provider is None:
        raise AppError(400, "unknown_provider", "Provider must be 'anthropic' or 'openai'.")
    report = load_report(session, slug)
    if report.status != "succeeded":
        raise AppError(409, "report_not_ready", "This report has not finished.")
    if not report.files:
        raise AppError(400, "nothing_to_split", "This report has no instruction files.")
    key = api_key.get_secret_value()
    estimator = get_estimator(settings.token_estimator)

    def answer() -> dict:
        try:
            result = service.suggest(report, provider, key, settings, estimator)
        except LLMError as error:
            return error_body(error.code, error.message)
        return SuggestionOut(**result).model_dump()

    # From here on the status is 200 whatever happens: see `keep_alive`.
    return StreamingResponse(
        keep_alive(answer, settings.llm_keepalive_seconds), media_type="application/json"
    )


def keep_alive(work: Callable[[], dict], interval: float) -> Iterator[bytes]:
    """Run `work` and stream its JSON result, sending a space every few seconds first.

    An LLM call can take minutes. The proxies in front of the API (CloudFront,
    the load balancer) drop a connection that stays silent for about 30 seconds,
    so the response starts at once and stays busy. JSON allows spaces before the
    value, so the browser still reads one ordinary JSON document.

    The price: the status line is sent before the result is known, so a failed
    call is a 200 whose body is {"error": {...}}. The web client checks for it.
    """
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(work)
        while True:
            try:
                result = future.result(timeout=interval)
                break
            except FutureTimeout:
                yield b" "
            except Exception:
                # `work` handles its own errors, so this is a bug. The exception
                # is not logged or passed on: it could carry the visitor's key.
                result = error_body("internal_error", "Something went wrong.")
                break
    yield json.dumps(result).encode()
