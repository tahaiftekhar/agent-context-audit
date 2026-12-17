"""Turn a stored report into a split proposal, using the visitor's key once."""

import logging
from dataclasses import asdict

from app.analysis.pipeline import Limits, analyze
from app.analysis.sources import DictSource
from app.analysis.tokens import Estimator
from app.analysis.types import AnalysisError
from app.config import Settings
from app.llm import checks
from app.llm.prompt import SYSTEM_PROMPT, build_prompt
from app.llm.providers import LLMError, Provider
from app.models import Report
from app.redaction import secret_in_use

log = logging.getLogger(__name__)


def _weights(files: dict[str, str], symlinks: dict[str, str], estimator: Estimator) -> dict:
    """Estimated tokens per folder for a set of instruction files."""
    result = analyze(DictSource(files, symlinks), estimator, Limits(max_files=1000))
    return {
        folder.path: {"claude": folder.claude.est_tokens, "codex": folder.codex.est_tokens}
        for folder in result.folders
    }


def suggest(
    report: Report,
    provider: Provider,
    api_key: str,
    settings: Settings,
    estimator: Estimator,
) -> dict:
    result = report.result or {}
    stored = {file.path: file for file in report.files}
    total_chars = sum(len(file.content or "") for file in stored.values())
    if total_chars > settings.llm_max_input_chars:
        raise LLMError(
            413,
            "too_large_for_llm",
            f"These instruction files total {total_chars:,} characters. "
            f"The limit for a suggestion is {settings.llm_max_input_chars:,}.",
        )

    prompt = build_prompt(
        repo=f"{report.owner}/{report.repo}",
        package_dirs=(result.get("summary") or {}).get("package_dirs", []),
        folders=result.get("folders") or [],
        findings=result.get("findings") or [],
        files=[(f.path, f.kind, f.content or "") for f in report.files],
    )

    # While the call runs, any log record that contains the key is redacted.
    # The broad `except` is deliberate: nothing raised in here may travel up to
    # code that logs tracebacks, because an exception message could hold the key.
    with secret_in_use(api_key):
        try:
            proposal = provider.propose(api_key, SYSTEM_PROMPT, prompt)
        except LLMError:
            raise
        except Exception as error:
            log.warning("suggestion failed: %s", type(error).__name__)
            raise LLMError(502, "llm_error", "The suggestion request failed.") from None

    accepted, rejected = checks.check(proposal, set(stored), settings.max_file_bytes)

    # A symlinked file is rebuilt as a symlink, so it is not counted twice.
    symlinks = {
        f.path: checks.relative_link(f.path, f.symlink_target)
        for f in stored.values()
        if f.symlink_target in stored
    }
    current = {f.path: f.content or "" for f in stored.values() if f.path not in symlinks}
    before = _weights(current, symlinks, estimator)
    proposed = checks.apply(current, accepted)
    kept_links = {p: t for p, t in symlinks.items() if p not in proposed}
    try:
        after = _weights(proposed, kept_links, estimator)
    except AnalysisError:
        after = {}

    return {
        "provider": provider.name,
        "model": provider.model,
        "estimator": estimator.name,
        "summary": proposal.summary,
        "notes": proposal.notes,
        "files": [
            {**file.model_dump(), "est_tokens": estimator.count(file.content)} for file in accepted
        ],
        "rejected": [asdict(item) for item in rejected],
        "folders": [
            {
                "path": path,
                "before": before.get(path),
                "after": after.get(path),
            }
            for path in sorted(set(before) | set(after))
        ],
    }
