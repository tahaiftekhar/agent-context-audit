"""Data shapes shared by the analysis modules."""

from dataclasses import dataclass, field
from typing import Protocol

# Kinds of instruction file. Stored as plain strings in the database.
CLAUDE_MD = "claude_md"
CLAUDE_LOCAL_MD = "claude_local_md"
AGENTS_MD = "agents_md"
AGENTS_OVERRIDE_MD = "agents_override_md"
RULE = "rule"
IMPORT = "import"

# Git's file mode for a symbolic link.
SYMLINK_MODE = "120000"


@dataclass(frozen=True)
class TreeEntry:
    """One row of a repository's file listing."""

    path: str
    type: str  # "blob" (a file), "tree" (a folder) or "commit" (a submodule)
    mode: str
    sha: str
    size: int | None = None


class RepoSource(Protocol):
    """Anything that can list a repository and read a file from it.

    A Protocol describes behaviour without inheritance: the GitHub client and
    the local-folder reader used in tests both satisfy it just by having these
    two methods.
    """

    def tree(self) -> list[TreeEntry]: ...

    def read(self, path: str) -> bytes: ...


@dataclass
class ImportRef:
    """One `@path` reference found in a file."""

    raw: str
    target: str | None  # repository path it resolves to, when it stays inside the repo
    status: str  # ok | missing | external | ignored | too_large | not_text


@dataclass
class InstructionFile:
    """An instruction file (or a file one of them imports) with its measurements."""

    path: str
    kind: str
    # The folder this file applies to. "" is the repository root. None for a
    # file that is only reachable through an import.
    scope_dir: str | None
    blob_sha: str
    text: str
    # What Claude Code puts in context: block HTML comments removed, and for
    # rules the frontmatter removed too.
    effective_text: str
    size_bytes: int
    char_count: int
    line_count: int
    est_tokens: int
    effective_chars: int
    effective_est_tokens: int
    rule_paths: list[str] | None = None
    imports: list[ImportRef] = field(default_factory=list)
    symlink_target: str | None = None

    @property
    def real_path(self) -> str:
        """Path of the content itself, so a symlink and its target count once."""
        return self.symlink_target or self.path


@dataclass
class Finding:
    code: str
    severity: str  # info | warning | high
    message: str
    paths: list[str] = field(default_factory=list)
    detail: dict = field(default_factory=dict)


class AnalysisError(Exception):
    """The repository cannot be analysed. `code` is safe to show to a visitor."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
