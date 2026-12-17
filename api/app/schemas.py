"""Shapes of the JSON the API accepts and returns.

Pydantic models validate data at the edge of the app: a request that does not
fit `CreateReportRequest` is rejected before any of our code runs.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CreateReportRequest(BaseModel):
    repo: str = Field(min_length=1, max_length=300)


class ErrorOut(BaseModel):
    code: str
    message: str


class FileOut(BaseModel):
    # from_attributes lets Pydantic read these fields straight off a database row.
    model_config = ConfigDict(from_attributes=True)

    id: int
    path: str
    kind: str
    size_bytes: int
    char_count: int
    line_count: int
    est_tokens: int
    effective_chars: int
    effective_est_tokens: int
    rule_paths: list[str] | None
    imports: list[dict]
    symlink_target: str | None


class FileContentOut(BaseModel):
    id: int
    path: str
    content: str


class ReportOut(BaseModel):
    slug: str
    status: str
    owner: str
    repo: str
    ref: str | None
    commit_sha: str | None
    estimator: str
    analysis_version: int
    created_at: datetime
    completed_at: datetime | None
    error: ErrorOut | None
    summary: dict | None
    folders: list[dict] | None
    findings: list[dict] | None
    files: list[FileOut]
    # What this report cannot see, so the numbers are not over-trusted.
    not_counted: list[str]


class ProposedFileOut(BaseModel):
    path: str
    action: str
    content: str
    rationale: str
    est_tokens: int


class SuggestionOut(BaseModel):
    """A proposal. It is returned once and not stored."""

    provider: str
    model: str
    estimator: str
    summary: str
    notes: list[str]
    files: list[ProposedFileOut]
    rejected: list[dict]
    folders: list[dict]
