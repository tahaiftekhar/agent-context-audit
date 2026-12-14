"""Which files an agent loads when a session starts in a given folder.

This is the heart of the app. It encodes the rules in PLAN.md section 2 for two
profiles:

- Claude Code: walk from the repository root down to the folder, load
  CLAUDE.md files (or AGENTS.md when there is no CLAUDE.md on the path),
  unconditional rules, and everything those files import.
- Codex: walk the same folders and take one AGENTS file per folder.
"""

import posixpath
from dataclasses import dataclass, field

from app.analysis.globs import compile_globs, matches
from app.analysis.imports import MAX_IMPORT_DEPTH
from app.analysis.types import (
    AGENTS_MD,
    AGENTS_OVERRIDE_MD,
    CLAUDE_LOCAL_MD,
    CLAUDE_MD,
    RULE,
    InstructionFile,
)

CODEX_MAX_BYTES = 32 * 1024  # Codex's default project_doc_max_bytes


@dataclass
class LoadedFile:
    path: str
    via: str  # walk | rule | import
    est_tokens: int
    chars: int
    lines: int


@dataclass
class ConditionalRule:
    path: str
    globs: list[str]
    est_tokens: int


@dataclass
class ClaudeContext:
    source: str  # claude_md | agents_md | none
    files: list[LoadedFile] = field(default_factory=list)
    conditional_rules: list[ConditionalRule] = field(default_factory=list)
    est_tokens: int = 0
    chars: int = 0
    lines: int = 0
    conditional_est_tokens: int = 0


@dataclass
class CodexContext:
    files: list[LoadedFile] = field(default_factory=list)
    est_tokens: int = 0
    total_bytes: int = 0
    over_cap: bool = False


@dataclass
class FolderContext:
    path: str  # "" is the repository root
    claude: ClaudeContext
    codex: CodexContext


def chain(folder: str) -> list[str]:
    """`a/b` -> ["", "a", "a/b"]: the folders from the root down to `folder`."""
    if not folder:
        return [""]
    parts = folder.split("/")
    return [""] + ["/".join(parts[: i + 1]) for i in range(len(parts))]


def _is_under(path: str, folder: str) -> bool:
    return not folder or path.startswith(folder + "/")


class RuleMatcher:
    """Finds the repository files a path-scoped rule applies to.

    Matching a glob against every path in a large repository is the slow part
    of the analysis, so each rule is matched once and the answer is kept.
    """

    def __init__(self, repo_paths: list[str]):
        self._repo_paths = repo_paths
        self._cache: dict[str, list[str]] = {}

    def __call__(self, rule: InstructionFile, base_dir: str) -> list[str]:
        if rule.path not in self._cache:
            compiled = compile_globs(rule.rule_paths or [])
            # Globs are relative to the folder that contains `.claude`.
            prefix = base_dir + "/" if base_dir else ""
            self._cache[rule.path] = [
                p
                for p in self._repo_paths
                if p.startswith(prefix) and matches(compiled, p[len(prefix) :])
            ]
        return self._cache[rule.path]


def _walk_order(file: InstructionFile) -> tuple[int, str]:
    """Within one folder: CLAUDE.md, then .claude/CLAUDE.md, then CLAUDE.local.md."""
    in_dot_claude = "/.claude/" in "/" + file.path
    rank = 2 if file.kind == CLAUDE_LOCAL_MD else (1 if in_dot_claude else 0)
    return rank, file.path


def _claude_context(
    folder: str,
    by_scope: dict[str, list[InstructionFile]],
    files: dict[str, InstructionFile],
    rule_matches: "RuleMatcher",
) -> ClaudeContext:
    folders = chain(folder)
    scoped = [f for d in folders for f in by_scope.get(d, [])]

    # AGENTS.md is read only when no CLAUDE.md file exists on the path.
    has_claude = any(f.kind in (CLAUDE_MD, CLAUDE_LOCAL_MD) for f in scoped)
    wanted = (CLAUDE_MD, CLAUDE_LOCAL_MD) if has_claude else (AGENTS_MD,)
    has_any = any(f.kind in wanted for f in scoped)
    context = ClaudeContext(
        source="claude_md" if has_claude else ("agents_md" if has_any else "none")
    )
    seen: set[str] = set()  # real paths already loaded, so nothing counts twice

    def add(file: InstructionFile, via: str, depth: int) -> None:
        if file.real_path in seen:
            return
        seen.add(file.real_path)
        context.files.append(
            LoadedFile(
                path=file.path,
                via=via,
                est_tokens=file.effective_est_tokens,
                chars=file.effective_chars,
                lines=file.effective_text.count("\n") + 1 if file.effective_text else 0,
            )
        )
        if depth >= MAX_IMPORT_DEPTH:
            return
        for ref in file.imports:
            if ref.status == "ok" and ref.target in files:
                add(files[ref.target], "import", depth + 1)

    for directory in folders:
        here = by_scope.get(directory, [])
        for file in sorted((f for f in here if f.kind in wanted), key=_walk_order):
            add(file, "walk", 0)
        for rule in sorted((f for f in here if f.kind == RULE), key=lambda f: f.path):
            if rule.rule_paths is None:
                add(rule, "rule", 0)
                continue
            # A path-scoped rule loads when Claude reads a matching file. It is
            # listed as conditional when some file under this folder matches.
            if any(_is_under(p, folder) for p in rule_matches(rule, directory)):
                context.conditional_rules.append(
                    ConditionalRule(rule.path, rule.rule_paths, rule.effective_est_tokens)
                )

    context.est_tokens = sum(f.est_tokens for f in context.files)
    context.chars = sum(f.chars for f in context.files)
    context.lines = sum(f.lines for f in context.files)
    context.conditional_est_tokens = sum(r.est_tokens for r in context.conditional_rules)
    return context


def _codex_context(folder: str, by_scope: dict[str, list[InstructionFile]]) -> CodexContext:
    context = CodexContext()
    for directory in chain(folder):
        here = {
            f.kind: f
            for f in by_scope.get(directory, [])
            # Codex looks for the file in the folder itself, not in .claude/.
            if posixpath.dirname(f.path) == directory
        }
        # First non-empty of AGENTS.override.md, then AGENTS.md. One file per folder.
        for kind in (AGENTS_OVERRIDE_MD, AGENTS_MD):
            file = here.get(kind)
            if file is not None and file.text.strip():
                context.files.append(
                    LoadedFile(file.path, "walk", file.est_tokens, file.char_count, file.line_count)
                )
                context.total_bytes += file.size_bytes
                break
    # Files are joined with a blank line: two bytes per join.
    context.total_bytes += 2 * max(0, len(context.files) - 1)
    context.est_tokens = sum(f.est_tokens for f in context.files)
    context.over_cap = context.total_bytes > CODEX_MAX_BYTES
    return context


def compute_folders(
    files: dict[str, InstructionFile], repo_paths: list[str]
) -> list[FolderContext]:
    """One result per folder that has its own instruction file, plus the root."""
    by_scope: dict[str, list[InstructionFile]] = {}
    for file in files.values():
        if file.scope_dir is not None:
            by_scope.setdefault(file.scope_dir, []).append(file)

    rule_matches = RuleMatcher(repo_paths)
    return [
        FolderContext(
            path=folder,
            claude=_claude_context(folder, by_scope, files, rule_matches),
            codex=_codex_context(folder, by_scope),
        )
        for folder in sorted({""} | set(by_scope))
    ]
