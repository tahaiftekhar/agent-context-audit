"""Repository sources that need no network: a folder on disk, or a dict in memory.

Used by the tests and by the command line tool in `app/analysis/cli.py`.
"""

import hashlib
import os
from pathlib import Path

from app.analysis.types import SYMLINK_MODE, TreeEntry


def git_blob_sha(data: bytes) -> str:
    """The id Git gives a file: SHA-1 of a short header followed by the content."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


class DictSource:
    """A repository described as `{path: content}`. Handy for small test cases."""

    def __init__(self, files: dict[str, str | bytes], symlinks: dict[str, str] | None = None):
        self._files = {p: c.encode() if isinstance(c, str) else c for p, c in files.items()}
        self._symlinks = symlinks or {}

    def tree(self) -> list[TreeEntry]:
        entries = [
            TreeEntry(path, "blob", "100644", git_blob_sha(data), len(data))
            for path, data in self._files.items()
        ]
        entries += [
            TreeEntry(path, "blob", SYMLINK_MODE, git_blob_sha(target.encode()), len(target))
            for path, target in self._symlinks.items()
        ]
        return entries

    def read(self, path: str) -> bytes:
        if path in self._symlinks:
            return self._symlinks[path].encode()
        return self._files[path]


class LocalDirSource:
    """A folder on disk, listed the way GitHub lists a repository."""

    def __init__(self, root: str | Path):
        self.root = Path(root)

    def tree(self) -> list[TreeEntry]:
        entries = []
        for directory, dirnames, filenames in os.walk(self.root):
            dirnames[:] = sorted(d for d in dirnames if d != ".git")
            for name in sorted(filenames):
                full = Path(directory) / name
                path = full.relative_to(self.root).as_posix()
                if full.is_symlink():
                    target = os.readlink(full).encode()
                    entries.append(
                        TreeEntry(path, "blob", SYMLINK_MODE, git_blob_sha(target), len(target))
                    )
                else:
                    data = full.read_bytes()
                    entries.append(TreeEntry(path, "blob", "100644", git_blob_sha(data), len(data)))
        return entries

    def read(self, path: str) -> bytes:
        full = self.root / path
        if full.is_symlink():
            return os.readlink(full).encode()
        return full.read_bytes()
