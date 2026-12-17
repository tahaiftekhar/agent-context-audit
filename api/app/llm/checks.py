"""Checks on a proposal after the LLM returns it.

The schema guarantees the shape. These checks cover what a schema cannot: that
each path stays inside the repository and names an instruction file, and that
the sizes are sane. Nothing here writes anywhere; a proposal is only displayed.
"""

import posixpath
from dataclasses import dataclass

from app.llm.schema import ProposedFile, SplitProposal

MAX_PATH_CHARS = 300
MAX_PROPOSED_FILES = 100
INSTRUCTION_NAMES = frozenset({"CLAUDE.md", "AGENTS.md"})


@dataclass
class Rejected:
    path: str
    reason: str


def path_problem(path: str, existing: set[str]) -> str | None:
    """Why `path` is not acceptable, or None if it is."""
    if not path or len(path) > MAX_PATH_CHARS:
        return "the path is empty or too long"
    if path.startswith("/") or "\\" in path or any(ord(ch) < 32 for ch in path):
        return "the path is not a plain relative path"
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return "the path leaves the repository or is not normalised"
    if parts[0] == ".git":
        return "the path is inside .git"
    if path in existing or parts[-1] in INSTRUCTION_NAMES:
        return None
    is_rule = ".claude" in parts and "rules" in parts[parts.index(".claude") + 1 :][:1]
    if is_rule and path.endswith(".md"):
        return None
    return "the path is not an instruction file"


def check(
    proposal: SplitProposal, existing: set[str], max_file_bytes: int
) -> tuple[list[ProposedFile], list[Rejected]]:
    """Split the proposed files into accepted and rejected."""
    accepted: list[ProposedFile] = []
    rejected: list[Rejected] = []
    seen: set[str] = set()
    for file in proposal.files:
        shown = file.path[:MAX_PATH_CHARS]
        problem = path_problem(file.path, existing)
        if problem is None and file.path in seen:
            problem = "the path appears twice"
        if problem is None and len(accepted) >= MAX_PROPOSED_FILES:
            problem = "the proposal has too many files"
        if problem is None and len(file.content.encode()) > max_file_bytes:
            problem = "the file is too large"
        if problem is None and file.action == "delete" and file.path not in existing:
            problem = "it deletes a file that does not exist"
        if problem is not None:
            rejected.append(Rejected(shown, problem))
            continue
        seen.add(file.path)
        # Make the action agree with the facts, whatever the model called it.
        action = file.action
        if action != "delete":
            action = "update" if file.path in existing else "create"
        content = "" if action == "delete" else file.content
        accepted.append(file.model_copy(update={"action": action, "content": content}))
    return accepted, rejected


def apply(current: dict[str, str], accepted: list[ProposedFile]) -> dict[str, str]:
    """The instruction files as they would be if the proposal were applied."""
    after = dict(current)
    for file in accepted:
        if file.action == "delete":
            after.pop(file.path, None)
        else:
            after[file.path] = file.content
    return after


def relative_link(link_path: str, target: str) -> str:
    """The text a symlink at `link_path` holds to point at `target`."""
    return posixpath.relpath(target, posixpath.dirname(link_path) or ".")
