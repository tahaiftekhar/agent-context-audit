"""Run a whole analysis: discover, read, measure, compute folders and findings."""

from dataclasses import dataclass, field

from app.analysis import findings as findings_module
from app.analysis.discovery import Discovered, discover, is_skipped
from app.analysis.imports import (
    MAX_IMPORT_DEPTH,
    find_imports,
    is_external,
    looks_like_file,
    resolve,
)
from app.analysis.loading import FolderContext, compute_folders
from app.analysis.markdown import parse_rule_frontmatter, strip_html_comments
from app.analysis.tokens import Estimator
from app.analysis.types import (
    IMPORT,
    RULE,
    SYMLINK_MODE,
    AnalysisError,
    Finding,
    ImportRef,
    InstructionFile,
    RepoSource,
    TreeEntry,
)

MAX_PACKAGE_DIRS = 300


@dataclass(frozen=True)
class Limits:
    max_files: int = 200
    max_file_bytes: int = 256 * 1024
    max_total_bytes: int = 2 * 1024 * 1024


@dataclass
class AnalysisResult:
    files: list[InstructionFile]
    folders: list[FolderContext]
    findings: list[Finding]
    summary: dict = field(default_factory=dict)


class _Reader:
    """Reads files from the source while enforcing the size caps."""

    def __init__(self, source: RepoSource, blobs: dict[str, TreeEntry], limits: Limits):
        self.source = source
        self.blobs = blobs
        self.limits = limits
        self.total_bytes = 0

    def read_text(self, path: str) -> tuple[str | None, str | None, str]:
        """Return `(text, symlink_target, status)`. `text` is None unless status is "ok"."""
        entry = self.blobs[path]
        symlink_target = None
        if entry.mode == SYMLINK_MODE:
            # A symlink's content is the path it points to. Follow it once, and
            # only to a regular file inside the repository.
            link = self.source.read(path).decode("utf-8", errors="replace").strip()
            target = resolve(path, link)
            target_entry = self.blobs.get(target) if target else None
            if target_entry is None or target_entry.mode == SYMLINK_MODE:
                return None, None, "missing"
            symlink_target, entry = target, target_entry

        # The tree listing includes each file's size, so an oversized file is
        # rejected before any of it is downloaded.
        if entry.size is not None and entry.size > self.limits.max_file_bytes:
            return None, symlink_target, "too_large"
        if self.total_bytes + (entry.size or 0) > self.limits.max_total_bytes:
            return None, symlink_target, "too_large"
        data = self.source.read(entry.path)
        if len(data) > self.limits.max_file_bytes:
            return None, symlink_target, "too_large"
        self.total_bytes += len(data)
        try:
            return data.decode("utf-8"), symlink_target, "ok"
        except UnicodeDecodeError:
            return None, symlink_target, "not_text"


def _build_file(
    path: str,
    kind: str,
    scope_dir: str | None,
    entry: TreeEntry,
    text: str,
    symlink_target: str | None,
    estimator: Estimator,
) -> InstructionFile:
    rule_paths = None
    body = text
    if kind == RULE:
        rule_paths, body = parse_rule_frontmatter(text)
    effective = strip_html_comments(body)
    return InstructionFile(
        path=path,
        kind=kind,
        scope_dir=scope_dir,
        blob_sha=entry.sha,
        text=text,
        effective_text=effective,
        size_bytes=len(text.encode("utf-8")),
        char_count=len(text),
        line_count=text.count("\n") + (0 if text.endswith("\n") or not text else 1),
        est_tokens=estimator.count(text),
        effective_chars=len(effective),
        effective_est_tokens=estimator.count(effective),
        rule_paths=rule_paths,
        symlink_target=symlink_target,
    )


def analyze(
    source: RepoSource, estimator: Estimator, limits: Limits | None = None
) -> AnalysisResult:
    limits = limits or Limits()
    entries = source.tree()
    blobs = {e.path: e for e in entries if e.type == "blob"}

    discovered: list[Discovered] = discover(entries)
    if len(discovered) > limits.max_files:
        raise AnalysisError(
            "too_many_files",
            f"This repository has {len(discovered)} instruction files; "
            f"the limit is {limits.max_files}.",
        )

    reader = _Reader(source, blobs, limits)
    files: dict[str, InstructionFile] = {}
    skipped: list[dict] = []

    for item in discovered:
        text, symlink_target, status = reader.read_text(item.path)
        if text is None:
            skipped.append({"path": item.path, "reason": status})
            continue
        files[item.path] = _build_file(
            item.path, item.kind, item.scope_dir, blobs[item.path], text, symlink_target, estimator
        )

    # Follow imports breadth first: `frontier` holds the files found at the
    # current depth, and each pass reads the files they import.
    frontier = list(files.values())
    for _depth in range(MAX_IMPORT_DEPTH):
        next_frontier: list[InstructionFile] = []
        for file in frontier:
            for raw in find_imports(file.effective_text):
                ref = _resolve_import(file, raw, blobs)
                file.imports.append(ref)
                if ref.status != "ok" or ref.target in files:
                    continue
                if len(files) >= limits.max_files:
                    ref.status = "too_large"
                    continue
                text, symlink_target, status = reader.read_text(ref.target)
                if text is None:
                    ref.status = status
                    continue
                imported = _build_file(
                    ref.target, IMPORT, None, blobs[ref.target], text, symlink_target, estimator
                )
                files[ref.target] = imported
                next_frontier.append(imported)
        frontier = next_frontier
    # Files reached at the last allowed depth may import more. Record those
    # references so they can be reported, without reading the targets.
    for file in frontier:
        for raw in find_imports(file.effective_text):
            ref = _resolve_import(file, raw, blobs)
            if ref.status == "ok" and ref.target not in files:
                ref.status = "too_deep"
            file.imports.append(ref)

    ordered = sorted(files.values(), key=lambda f: f.path)
    all_paths = [p for p in blobs if not is_skipped(p)]
    folders = compute_folders(files, all_paths)
    found = findings_module.run(files, folders, all_paths)
    for item in skipped:
        found.append(
            Finding(
                code="file_skipped",
                severity="warning",
                message=f"`{item['path']}` was not analysed ({item['reason'].replace('_', ' ')}).",
                paths=[item["path"]],
            )
        )

    heaviest = max(folders, key=lambda f: f.claude.est_tokens, default=None)
    summary = {
        "file_count": len(ordered),
        "instruction_file_count": sum(1 for f in ordered if f.kind != IMPORT),
        "total_bytes": sum(f.size_bytes for f in ordered),
        "total_est_tokens": sum(f.est_tokens for f in ordered),
        "heaviest_folder": heaviest.path if heaviest else None,
        "heaviest_folder_est_tokens": heaviest.claude.est_tokens if heaviest else 0,
        "finding_count": len(found),
        # Folders with a manifest or an instruction file. The suggestion step
        # tells the LLM about these. Capped so a huge monorepo stays small;
        # folders nearest the root are kept first.
        "package_dirs": sorted(
            findings_module.package_dirs(files, all_paths), key=lambda d: (d.count("/"), d)
        )[:MAX_PACKAGE_DIRS],
    }
    return AnalysisResult(files=ordered, folders=folders, findings=found, summary=summary)


def _resolve_import(file: InstructionFile, raw: str, blobs: dict[str, TreeEntry]) -> ImportRef:
    # Resolve from the real location, so imports in a symlinked file behave
    # like imports in its target.
    if is_external(raw, file.real_path):
        return ImportRef(raw=raw, target=None, status="external")
    target = resolve(file.real_path, raw)
    if target and target in blobs and not is_skipped(target):
        return ImportRef(raw=raw, target=target, status="ok")
    status = "missing" if looks_like_file(raw) else "ignored"
    return ImportRef(raw=raw, target=target, status=status)
