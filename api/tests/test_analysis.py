"""The loading rules, checked against the fixture monorepo and small in-memory repos."""

import pytest

from app.analysis.pipeline import Limits, analyze
from app.analysis.sources import DictSource
from app.analysis.tokens import CharEstimator
from app.analysis.types import AnalysisError


def run(files: dict, symlinks: dict | None = None, limits: Limits | None = None):
    return analyze(DictSource(files, symlinks), CharEstimator(), limits)


def folder(result, path: str):
    return next(f for f in result.folders if f.path == path)


def codes(result) -> list[str]:
    return sorted(f.code for f in result.findings)


# --- the fixture monorepo -------------------------------------------------


def test_discovery_finds_nested_files_and_skips_vendored_code(monorepo):
    kinds = {f.path: f.kind for f in monorepo.files}
    assert kinds == {
        ".claude/rules/testing.md": "rule",
        "AGENTS.md": "agents_md",
        "CLAUDE.md": "claude_md",
        "api/CLAUDE.md": "claude_md",
        "docs/conventions.md": "import",
        "docs/style.md": "import",
        "web/.claude/rules/components.md": "rule",
        "web/CLAUDE.md": "claude_md",
    }


def test_root_session_loads_root_file_its_imports_and_unconditional_rules(monorepo):
    root = folder(monorepo, "")
    assert [(f.path, f.via) for f in root.claude.files] == [
        ("CLAUDE.md", "walk"),
        ("docs/conventions.md", "import"),
        ("docs/style.md", "import"),
        (".claude/rules/testing.md", "rule"),
    ]
    assert root.claude.source == "claude_md"


def test_package_session_adds_its_own_file_and_not_its_siblings(monorepo):
    api = folder(monorepo, "api")
    paths = [f.path for f in api.claude.files]
    assert paths[-1] == "api/CLAUDE.md"
    assert "web/CLAUDE.md" not in paths
    assert api.claude.est_tokens > folder(monorepo, "").claude.est_tokens


def test_path_scoped_rule_is_conditional_only_where_it_can_match(monorepo):
    web = folder(monorepo, "web")
    assert [r.path for r in web.claude.conditional_rules] == ["web/.claude/rules/components.md"]
    assert "web/.claude/rules/components.md" not in [f.path for f in web.claude.files]
    assert folder(monorepo, "api").claude.conditional_rules == []


def test_html_comment_does_not_count_toward_context(monorepo):
    root_file = next(f for f in monorepo.files if f.path == "CLAUDE.md")
    assert "Maintainer note" in root_file.text
    assert "Maintainer note" not in root_file.effective_text
    assert root_file.effective_est_tokens < root_file.est_tokens


def test_codex_profile_takes_agents_md_from_the_walk(monorepo):
    assert [f.path for f in folder(monorepo, "api").codex.files] == ["AGENTS.md"]
    assert not folder(monorepo, "api").codex.over_cap


def test_fixture_findings(monorepo):
    assert codes(monorepo) == [
        "agents_md_shadowed",
        "broken_import",
        "duplicate_section",
        "external_import",
        "package_specific_in_root",
    ]
    duplicate = next(f for f in monorepo.findings if f.code == "duplicate_section")
    assert duplicate.paths == ["CLAUDE.md", "api/CLAUDE.md"]
    assert duplicate.detail["loaded_together"] is True
    specific = next(f for f in monorepo.findings if f.code == "package_specific_in_root")
    assert specific.detail["package"] == "api"
    assert specific.detail["heading"] == "API database migrations"


# --- AGENTS.md handling -----------------------------------------------------


def test_claude_reads_agents_md_only_when_no_claude_md_is_on_the_path():
    result = run({"AGENTS.md": "root rules", "svc/AGENTS.md": "svc rules"})
    svc = folder(result, "svc")
    assert svc.claude.source == "agents_md"
    assert [f.path for f in svc.claude.files] == ["AGENTS.md", "svc/AGENTS.md"]
    assert "agents_md_shadowed" not in codes(result)


def test_nested_claude_md_shadows_the_root_agents_md_in_that_folder_only():
    result = run({"AGENTS.md": "root rules for everyone", "pkg/CLAUDE.md": "pkg only"})
    assert folder(result, "").claude.source == "agents_md"
    assert [f.path for f in folder(result, "pkg").claude.files] == ["pkg/CLAUDE.md"]
    shadowed = next(f for f in result.findings if f.code == "agents_md_shadowed")
    assert shadowed.paths == ["AGENTS.md"]
    assert shadowed.detail["folders"] == ["pkg"]


def test_agents_md_imported_by_claude_md_is_not_reported_as_shadowed():
    result = run({"AGENTS.md": "shared rules", "CLAUDE.md": "@AGENTS.md\n\nClaude only."})
    assert [f.path for f in folder(result, "").claude.files] == ["CLAUDE.md", "AGENTS.md"]
    assert "agents_md_shadowed" not in codes(result)


def test_claude_md_symlinked_to_agents_md_counts_once():
    result = run({"AGENTS.md": "shared rules"}, symlinks={"CLAUDE.md": "AGENTS.md"})
    root = folder(result, "")
    assert [f.path for f in root.claude.files] == ["CLAUDE.md"]
    assert "agents_md_shadowed" not in codes(result)


def test_codex_prefers_override_and_skips_empty_files():
    result = run(
        {
            "AGENTS.md": "root",
            "a/AGENTS.override.md": "override",
            "a/AGENTS.md": "ignored",
            "a/b/AGENTS.override.md": "   \n",
            "a/b/AGENTS.md": "used because the override is empty",
        }
    )
    assert [f.path for f in folder(result, "a/b").codex.files] == [
        "AGENTS.md",
        "a/AGENTS.override.md",
        "a/b/AGENTS.md",
    ]


def test_codex_cap_finding():
    result = run({"AGENTS.md": "x" * 20_000, "pkg/AGENTS.md": "y" * 20_000})
    assert folder(result, "pkg").codex.over_cap
    assert not folder(result, "").codex.over_cap
    assert "codex_cap_exceeded" in codes(result)


# --- imports ----------------------------------------------------------------


def test_imports_stop_after_four_hops():
    files = {"CLAUDE.md": "@1.md"} | {f"{n}.md": f"@{n + 1}.md" for n in range(1, 6)}
    result = run(files)
    loaded = [f.path for f in folder(result, "").claude.files]
    assert loaded == ["CLAUDE.md", "1.md", "2.md", "3.md", "4.md"]
    assert "import_too_deep" in codes(result)


def test_import_cycles_terminate_and_count_once():
    result = run({"CLAUDE.md": "@a.md", "a.md": "@b.md", "b.md": "@a.md @CLAUDE.md"})
    assert [f.path for f in folder(result, "").claude.files] == ["CLAUDE.md", "a.md", "b.md"]


# --- size findings and caps -------------------------------------------------


def test_large_file_findings():
    result = run({"CLAUDE.md": "line\n" * 250, "pkg/CLAUDE.md": "x" * 45_000})
    severities = {f.paths[0]: f.severity for f in result.findings if f.code == "large_file"}
    assert severities == {"CLAUDE.md": "warning", "pkg/CLAUDE.md": "high"}


def test_too_many_files_is_an_error():
    files = {f"p{n}/CLAUDE.md": "x" for n in range(5)}
    with pytest.raises(AnalysisError) as error:
        run(files, limits=Limits(max_files=3))
    assert error.value.code == "too_many_files"


def test_oversized_file_is_skipped_and_reported():
    result = run(
        {"CLAUDE.md": "ok", "big/CLAUDE.md": "x" * 2000}, limits=Limits(max_file_bytes=1000)
    )
    assert [f.path for f in result.files] == ["CLAUDE.md"]
    assert "file_skipped" in codes(result)


def test_repository_without_instruction_files():
    result = run({"README.md": "hello"})
    assert result.files == []
    assert [f.path for f in result.folders] == [""]
    assert folder(result, "").claude.source == "none"
    assert result.summary["total_est_tokens"] == 0
