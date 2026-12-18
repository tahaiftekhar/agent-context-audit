"""The bring-your-own-key suggestion step, with both provider SDKs on a fake transport."""

import json
import logging

import pytest
from sqlalchemy import text

from app import redaction
from app.llm import checks
from app.llm.providers import AnthropicProvider
from app.llm.schema import ProposedFile, SplitProposal

# A value that cannot appear anywhere by coincidence.
SENTINEL_KEY = "sk-test-SENTINEL-7f3e9a1c5b2d4e6f8a0b"


def make_report(client, run_worker) -> str:
    slug = client.post("/api/reports", json={"repo": "acme/shop"}).json()["slug"]
    run_worker()
    return slug


def suggest(client, slug: str, provider: str = "anthropic", key: str = SENTINEL_KEY):
    return client.post(
        f"/api/reports/{slug}/suggestions",
        headers={"X-LLM-Provider": provider, "X-LLM-Api-Key": key},
    )


def test_anthropic_proposal(client, run_worker, llm):
    response = suggest(client, make_report(client, run_worker))
    assert response.status_code == 200
    body = response.json()
    assert (body["provider"], body["model"]) == ("anthropic", "claude-opus-5-5")
    assert [f["path"] for f in body["files"]] == ["CLAUDE.md", "api/CLAUDE.md"]
    assert body["files"][0]["est_tokens"] > 0
    assert body["rejected"] == []
    root = next(f for f in body["folders"] if f["path"] == "")
    assert root["after"]["claude"] < root["before"]["claude"]

    sent = llm.requests[0]
    assert sent.url.path == "/v1/messages"
    assert SENTINEL_KEY in sent.headers["authorization"]  # the key reached the provider
    assert "server-side-fallback-2026-07-01" in sent.headers["anthropic-beta"]
    payload = json.loads(sent.content)
    assert payload["model"] == "claude-opus-5-5"
    assert payload["fallbacks"] == "default"
    assert '<file path="api/CLAUDE.md"' in payload["messages"][0]["content"]
    assert "Package folders: api, web" in payload["messages"][0]["content"]
    schema = payload["output_config"]["format"]["schema"]
    assert set(schema["properties"]) == {"summary", "files", "notes"}


def test_openai_proposal(client, run_worker, llm):
    response = suggest(client, make_report(client, run_worker), provider="openai")
    assert response.status_code == 200
    assert response.json()["provider"] == "openai"
    sent = llm.requests[0]
    assert sent.url.path == "/v1/responses"
    assert sent.headers["authorization"] == f"Bearer {SENTINEL_KEY}"
    payload = json.loads(sent.content)
    assert payload["store"] is False
    assert payload["text"]["format"]["type"] == "json_schema"


def dump_database(session_factory) -> str:
    """Every row of every table, as one string."""
    with session_factory() as session:
        return "".join(
            str(session.execute(text(f"SELECT * FROM {table}")).all())  # noqa: S608
            for table in ("reports", "report_files", "jobs")
        )


@pytest.mark.parametrize("provider", ["anthropic", "openai"])
@pytest.mark.parametrize("outcome", ["success", "rejected_key", "crash"])
def test_visitor_key_is_never_stored_logged_or_returned(
    client, run_worker, llm, session_factory, caplog, monkeypatch, provider, outcome
):
    """The proof behind the promise on the home page.

    Every logger is turned up to DEBUG, including the SDKs' own, which is more
    than production ever logs. The key must still not appear in the logs, the
    database, or the response, whether the call works or fails.
    """
    redaction.install()
    caplog.set_level(logging.DEBUG)
    for name in ("anthropic", "openai", "httpx2", "httpcore", "app"):
        caplog.set_level(logging.DEBUG, logger=name)
    slug = make_report(client, run_worker)

    if outcome == "rejected_key":
        # Some providers repeat part of the key in their error message.
        llm.status = 401
        llm.error_message = f"Incorrect API key provided: {SENTINEL_KEY}"
    if outcome == "crash":

        def explode(self, api_key, system, prompt):
            raise RuntimeError(f"unexpected failure while using {api_key}")

        monkeypatch.setattr(AnthropicProvider, "propose", explode)
        provider = "anthropic"

    response = suggest(client, slug, provider=provider)

    expected = {"success": None, "rejected_key": "llm_auth_failed", "crash": "llm_error"}[outcome]
    assert response.status_code == 200
    assert response.json().get("error", {}).get("code") == expected
    if outcome != "crash":
        # Not a vacuous test: the provider really did receive the key.
        assert any(SENTINEL_KEY in r.headers["authorization"] for r in llm.requests)
    assert len(caplog.records) > 0
    assert SENTINEL_KEY not in caplog.text
    assert SENTINEL_KEY not in response.text
    assert SENTINEL_KEY not in str(response.headers)
    assert SENTINEL_KEY not in dump_database(session_factory)


def test_malformed_key_is_not_echoed(client, run_worker):
    slug = make_report(client, run_worker)
    response = suggest(client, slug, key="short-secret")
    assert response.status_code == 422
    assert "short-secret" not in response.text
    assert client.post(f"/api/reports/{slug}/suggestions").status_code == 422


def test_unknown_provider_and_unfinished_report(client, run_worker):
    slug = client.post("/api/reports", json={"repo": "acme/shop"}).json()["slug"]
    assert suggest(client, slug).json()["error"]["code"] == "report_not_ready"
    run_worker()
    assert suggest(client, slug, provider="other").json()["error"]["code"] == "unknown_provider"


@pytest.mark.parametrize(
    ("change", "provider", "code"),
    [
        ({"stop_reason": "refusal"}, "anthropic", "llm_refused"),
        ({"stop_reason": "max_tokens"}, "anthropic", "llm_output_truncated"),
        ({"refusal": True}, "openai", "llm_refused"),
        ({"openai_status": "incomplete"}, "openai", "llm_output_truncated"),
        ({"status": 429}, "anthropic", "llm_rate_limited"),
        ({"status": 500}, "openai", "llm_error"),
        ({"proposal": {"unexpected": "shape"}}, "anthropic", "llm_invalid_output"),
    ],
)
def test_provider_failures_become_clear_errors(client, run_worker, llm, change, provider, code):
    for name, value in change.items():
        setattr(llm, name, value)
    response = suggest(client, make_report(client, run_worker), provider=provider)
    # The response has already started when the provider answers, so the
    # failure is reported in the body of a 200.
    assert response.status_code == 200
    assert response.json() == {
        "error": {"code": code, "message": response.json()["error"]["message"]}
    }


def test_oversized_report_is_refused_before_calling_the_provider(client, run_worker, llm, settings):
    settings.llm_max_input_chars = 100
    response = suggest(client, make_report(client, run_worker))
    assert response.json()["error"]["code"] == "too_large_for_llm"
    assert llm.requests == []


def test_slow_answer_is_preceded_by_keep_alive_bytes(client, run_worker, llm, settings):
    settings.llm_keepalive_seconds = 0.01
    llm.delay_seconds = 0.1
    response = suggest(client, make_report(client, run_worker))
    assert response.text.startswith("   ")  # spaces sent while waiting
    assert response.json()["files"]  # and still one valid JSON document


def test_unsafe_paths_in_a_proposal_are_rejected(client, run_worker, llm):
    llm.proposal["files"] += [
        {"path": "../outside/CLAUDE.md", "action": "create", "content": "x", "rationale": "r"},
        {"path": "web/src/App.tsx", "action": "update", "content": "x", "rationale": "r"},
        {"path": "ghost/AGENTS.md", "action": "delete", "content": "", "rationale": "r"},
    ]
    body = suggest(client, make_report(client, run_worker)).json()
    assert [f["path"] for f in body["files"]] == ["CLAUDE.md", "api/CLAUDE.md"]
    assert [r["path"] for r in body["rejected"]] == [
        "../outside/CLAUDE.md",
        "web/src/App.tsx",
        "ghost/AGENTS.md",
    ]


@pytest.mark.parametrize(
    "path",
    ["CLAUDE.md", "api/AGENTS.md", "web/.claude/rules/components.md", "docs/style.md"],
)
def test_acceptable_paths(path):
    assert checks.path_problem(path, existing={"docs/style.md"}) is None


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/etc/CLAUDE.md",
        "../CLAUDE.md",
        "api/../../CLAUDE.md",
        "api//CLAUDE.md",
        "./CLAUDE.md",
        "api\\CLAUDE.md",
        "api/CLAUDE.md\n",
        ".git/CLAUDE.md",
        "README.md",
        "api/main.py",
        ".claude/settings.json",
        ".claude/other/rules.md",
        "a/" * 200 + "CLAUDE.md",
    ],
)
def test_unacceptable_paths(path):
    assert checks.path_problem(path, existing=set()) is not None


def test_action_is_corrected_to_match_the_repository():
    proposal = SplitProposal(
        summary="s",
        notes=[],
        files=[
            ProposedFile(path="CLAUDE.md", action="create", content="a", rationale="r"),
            ProposedFile(path="new/CLAUDE.md", action="update", content="b", rationale="r"),
            ProposedFile(path="old/CLAUDE.md", action="delete", content="ignored", rationale="r"),
            ProposedFile(path="CLAUDE.md", action="update", content="again", rationale="r"),
        ],
    )
    accepted, rejected = checks.check(proposal, {"CLAUDE.md", "old/CLAUDE.md"}, 1000)
    assert [(f.path, f.action, f.content) for f in accepted] == [
        ("CLAUDE.md", "update", "a"),
        ("new/CLAUDE.md", "create", "b"),
        ("old/CLAUDE.md", "delete", ""),
    ]
    assert [r.reason for r in rejected] == ["the path appears twice"]


def test_redaction_of_the_key_in_use_and_of_key_shaped_text(caplog):
    redaction.install()
    log = logging.getLogger("test.redaction")
    with caplog.at_level(logging.INFO), redaction.secret_in_use("hunter2-hunter2-hunter2"):
        log.info("calling with %s", "hunter2-hunter2-hunter2")
        try:
            raise ValueError("bad key hunter2-hunter2-hunter2")
        except ValueError:
            log.exception("failed")
    with caplog.at_level(logging.INFO):
        log.info("leaked sk-ant-REDACTME0123456789abcdef by mistake")
    assert "hunter2" not in caplog.text
    assert "REDACTME" not in caplog.text
    assert "calling with [redacted]" in caplog.text
    assert "leaked [redacted] by mistake" in caplog.text
