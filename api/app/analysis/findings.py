"""Findings that need no LLM: each is a rule applied to the measured files."""

import hashlib
import posixpath
import re

from app.analysis.loading import FolderContext, chain
from app.analysis.markdown import split_sections
from app.analysis.types import (
    AGENTS_MD,
    CLAUDE_MD,
    IMPORT,
    Finding,
    InstructionFile,
)

LARGE_FILE_LINES = 200  # the documented target for a CLAUDE.md
LARGE_FILE_CHARS = 40_000  # where Claude Code starts warning and truncating
MIN_DUPLICATE_CHARS = 200
MIN_PACKAGE_SECTION_CHARS = 150
MANIFESTS = frozenset({"package.json", "pyproject.toml", "go.mod", "Cargo.toml"})


def run(
    files: dict[str, InstructionFile], folders: list[FolderContext], repo_paths: list[str]
) -> list[Finding]:
    found: list[Finding] = []
    found += _large_files(files)
    found += _codex_cap(folders)
    found += _duplicate_sections(files, folders)
    found += _package_specific_in_root(files, repo_paths)
    found += _agents_md_shadowed(files, folders)
    found += _import_problems(files)
    return found


def _large_files(files: dict[str, InstructionFile]) -> list[Finding]:
    found = []
    for file in files.values():
        if file.effective_chars > LARGE_FILE_CHARS:
            found.append(
                Finding(
                    code="large_file",
                    severity="high",
                    message=(
                        f"`{file.path}` is {file.effective_chars:,} characters. Claude Code warns "
                        f"at {LARGE_FILE_CHARS:,} characters per file and, with a 200K context "
                        "window, cuts off a file that loads on demand at that size."
                    ),
                    paths=[file.path],
                    detail={"chars": file.effective_chars, "lines": file.line_count},
                )
            )
        elif file.line_count > LARGE_FILE_LINES and file.kind != IMPORT:
            found.append(
                Finding(
                    code="large_file",
                    severity="warning",
                    message=(
                        f"`{file.path}` is {file.line_count} lines. The Claude Code docs suggest "
                        f"keeping each instruction file under {LARGE_FILE_LINES} lines."
                    ),
                    paths=[file.path],
                    detail={"chars": file.effective_chars, "lines": file.line_count},
                )
            )
    return found


def _codex_cap(folders: list[FolderContext]) -> list[Finding]:
    over = [f for f in folders if f.codex.over_cap]
    if not over:
        return []
    worst = max(over, key=lambda f: f.codex.total_bytes)
    return [
        Finding(
            code="codex_cap_exceeded",
            severity="high",
            message=(
                f"In {len(over)} folder(s) the AGENTS.md files add up to more than 32 KiB, "
                "Codex's default limit. Codex stops adding files once the limit is reached, "
                f"so the most specific instructions are the ones dropped. Largest: "
                f"`{worst.path or '(root)'}` at {worst.codex.total_bytes:,} bytes."
            ),
            paths=[f.path or "." for f in over],
            detail={"max_bytes": worst.codex.total_bytes},
        )
    ]


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _duplicate_sections(
    files: dict[str, InstructionFile], folders: list[FolderContext]
) -> list[Finding]:
    # Group identical sections by a hash of their normalised text.
    groups: dict[str, list[tuple[str, str, int, int]]] = {}
    for file in files.values():
        if not file.path.lower().endswith((".md", ".mdx", ".markdown")):
            continue
        for section in split_sections(file.effective_text):
            body = _normalise(section.body)
            if len(body) < MIN_DUPLICATE_CHARS:
                continue
            digest = hashlib.sha256(body.encode()).hexdigest()
            groups.setdefault(digest, []).append(
                (file.path, section.heading, section.line, len(section.body))
            )

    loaded_sets = [{f.path for f in folder.claude.files} for folder in folders]
    found = []
    for occurrences in groups.values():
        paths = sorted({path for path, *_ in occurrences})
        if len(occurrences) < 2:
            continue
        # Worse when both copies land in the same session's context.
        together = len(paths) == 1 or any(
            len(loaded.intersection(paths)) >= 2 for loaded in loaded_sets
        )
        heading = next((h for _, h, *_ in occurrences if h), "(no heading)")
        chars = occurrences[0][3]
        where = ", ".join(f"`{p}` line {line}" for p, _, line, _ in occurrences)
        found.append(
            Finding(
                code="duplicate_section",
                severity="warning" if together else "info",
                message=(
                    f'The section "{heading}" ({chars:,} characters) appears {len(occurrences)} '
                    f"times: {where}."
                    + (
                        " Both copies load in the same session, so the text is paid for twice."
                        if together
                        else " The copies load in different folders, so they can drift apart."
                    )
                ),
                paths=paths,
                detail={"heading": heading, "chars": chars, "loaded_together": together},
            )
        )
    return found


def _package_dirs(files: dict[str, InstructionFile], repo_paths: list[str]) -> set[str]:
    """Folders that look like packages: they have a manifest or their own instruction file."""
    dirs = {f.scope_dir for f in files.values() if f.scope_dir}
    for path in repo_paths:
        directory, name = posixpath.split(path)
        if directory and name in MANIFESTS:
            dirs.add(directory)
    return dirs


def _package_specific_in_root(
    files: dict[str, InstructionFile], repo_paths: list[str]
) -> list[Finding]:
    """Heuristic: a root section that only talks about paths in one package."""
    packages = sorted(_package_dirs(files, repo_paths), key=len, reverse=True)
    if not packages:
        return []
    # Longest package name first, so `packages/api/src` counts for `packages/api`
    # and not also for a shorter folder.
    mention = re.compile(
        r"(?<![\w./-])(?:\./)?(" + "|".join(re.escape(p) for p in packages) + r")/"
    )
    found = []
    for file in files.values():
        if file.scope_dir != "" or file.kind not in (CLAUDE_MD, AGENTS_MD):
            continue
        for section in split_sections(file.effective_text):
            if len(section.body) < MIN_PACKAGE_SECTION_CHARS:
                continue
            counts: dict[str, int] = {}
            for match in mention.finditer(section.heading + "\n" + section.body):
                counts[match.group(1)] = counts.get(match.group(1), 0) + 1
            if len(counts) != 1:
                continue
            package, count = next(iter(counts.items()))
            if count < 2:
                continue
            found.append(
                Finding(
                    code="package_specific_in_root",
                    severity="info",
                    message=(
                        f'The section "{section.heading or "(no heading)"}" in `{file.path}` '
                        f"(line {section.line}) refers only to `{package}/`. Every session loads "
                        f"it, including work in other folders. It may belong in "
                        f"`{package}/{posixpath.basename(file.path)}`. (Heuristic.)"
                    ),
                    paths=[file.path],
                    detail={
                        "package": package,
                        "heading": section.heading,
                        "line": section.line,
                        "chars": len(section.body),
                    },
                )
            )
    return found


def _agents_md_shadowed(
    files: dict[str, InstructionFile], folders: list[FolderContext]
) -> list[Finding]:
    """AGENTS.md files that Claude Code skips because a CLAUDE.md is on the path."""
    found = []
    for file in files.values():
        if file.kind != AGENTS_MD or file.scope_dir is None:
            continue
        skipped_in = []
        for folder in folders:
            if folder.claude.source != "claude_md" or file.scope_dir not in chain(folder.path):
                continue
            loaded = {files[f.path].real_path for f in folder.claude.files if f.path in files}
            if file.real_path not in loaded:  # not imported, and no symlink points to it
                skipped_in.append(folder.path)
        if not skipped_in:
            continue
        names = ", ".join(f"`{p or '(root)'}`" for p in skipped_in[:3])
        more = f" and {len(skipped_in) - 3} more" if len(skipped_in) > 3 else ""
        found.append(
            Finding(
                code="agents_md_shadowed",
                severity="warning",
                message=(
                    f"Claude Code does not load `{file.path}` in {len(skipped_in)} folder(s): "
                    f"{names}{more}. By default it reads AGENTS.md only when there is no "
                    "CLAUDE.md in the working folder or above it. Add an `@` import of the "
                    "AGENTS.md to the CLAUDE.md there if both agents should see the same "
                    "instructions."
                ),
                paths=[file.path],
                detail={"folders": skipped_in},
            )
        )
    return found


def _import_problems(files: dict[str, InstructionFile]) -> list[Finding]:
    messages = {
        "missing": ("broken_import", "warning", "points to a file that does not exist"),
        "external": (
            "external_import",
            "info",
            "points outside the repository, so it only works on machines that have that file "
            "and Claude Code asks for approval before loading it",
        ),
        "too_deep": (
            "import_too_deep",
            "warning",
            "is more than four imports deep, so Claude Code does not load it",
        ),
        "too_large": ("import_skipped", "info", "was not analysed because of the size limits"),
        "not_text": ("import_skipped", "info", "is not a text file"),
    }
    found = []
    for file in files.values():
        for ref in file.imports:
            if ref.status not in messages:
                continue
            code, severity, text = messages[ref.status]
            found.append(
                Finding(
                    code=code,
                    severity=severity,
                    message=f"`@{ref.raw}` in `{file.path}` {text}.",
                    paths=[file.path],
                    detail={"import": ref.raw},
                )
            )
    return found
