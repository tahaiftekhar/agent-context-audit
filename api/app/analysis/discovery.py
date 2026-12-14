"""Find instruction files in a repository's file listing.

Only file names are needed here, so discovery costs one GitHub request (the
tree) no matter how large the repository is.
"""

import posixpath
from dataclasses import dataclass

from app.analysis.types import (
    AGENTS_MD,
    AGENTS_OVERRIDE_MD,
    CLAUDE_LOCAL_MD,
    CLAUDE_MD,
    RULE,
    TreeEntry,
)

# Folders whose contents are other people's code or build output. An agent
# working on the project does not treat instruction files in them as its own.
SKIP_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        "vendor",
        "third_party",
        "dist",
        "build",
        "target",
        ".venv",
        "venv",
        "__pycache__",
        ".next",
        ".terraform",
    }
)

_BY_NAME = {
    "CLAUDE.md": CLAUDE_MD,
    "CLAUDE.local.md": CLAUDE_LOCAL_MD,
    "AGENTS.md": AGENTS_MD,
    "AGENTS.override.md": AGENTS_OVERRIDE_MD,
}


@dataclass(frozen=True)
class Discovered:
    path: str
    kind: str
    scope_dir: str  # the folder the file applies to; "" is the repository root


def is_skipped(path: str) -> bool:
    return any(part in SKIP_DIRS for part in path.split("/"))


def classify(path: str) -> Discovered | None:
    """Return what kind of instruction file `path` is, or None."""
    if is_skipped(path):
        return None
    parts = path.split("/")
    name = parts[-1]

    # <dir>/.claude/rules/**/*.md applies to <dir>.
    if ".claude" in parts[:-1]:
        index = parts.index(".claude")
        inside = parts[index + 1 :]
        scope = "/".join(parts[:index])
        if len(inside) >= 2 and inside[0] == "rules" and name.endswith(".md"):
            return Discovered(path, RULE, scope)
        # <dir>/.claude/CLAUDE.md and <dir>/.claude/AGENTS.md also apply to <dir>.
        if len(inside) == 1 and name in ("CLAUDE.md", "AGENTS.md"):
            return Discovered(path, _BY_NAME[name], scope)
        return None

    kind = _BY_NAME.get(name)
    if kind is None:
        return None
    return Discovered(path, kind, posixpath.dirname(path))


def discover(entries: list[TreeEntry]) -> list[Discovered]:
    found = [d for e in entries if e.type == "blob" and (d := classify(e.path))]
    return sorted(found, key=lambda d: d.path)
