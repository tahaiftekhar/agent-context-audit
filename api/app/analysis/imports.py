"""`@path` imports, as Claude Code defines them.

Rules encoded here (see PLAN.md section 2.1):
- `@path` must be at the start of a line or after whitespace, so an e-mail
  address or a quoted "@path" is not an import.
- The path ends at the first space unless the space has a backslash before it.
- Imports inside code spans and fenced code blocks are ignored.
- A relative path resolves against the file that contains the import.
"""

import posixpath
import re

from app.analysis.markdown import mask_code

MAX_IMPORT_DEPTH = 4

_IMPORT = re.compile(r"(?:^|\s)@((?:[^\s\\]|\\ )+)")

# `@name` is also how people write npm scopes (@types/node) and mentions
# (@alice). When such a token does not match a file, it is only reported as a
# broken import if it looks like a file path.
_TEXT_EXTENSIONS = frozenset(
    "md mdx markdown txt rst json jsonc yaml yml toml ini cfg conf xml html css "
    "js jsx ts tsx mjs cjs py rb go rs java kt swift c h cpp hpp cs php sh bash zsh "
    "sql graphql proto tf lock env example".split()
)


def find_imports(text: str) -> list[str]:
    """Return the raw import paths in `text`, in order, without repeats."""
    seen: dict[str, None] = {}  # a dict keeps insertion order; used as an ordered set
    for match in _IMPORT.finditer(mask_code(text)):
        seen.setdefault(match.group(1).replace("\\ ", " "))
    return list(seen)


def resolve(importer_path: str, raw: str) -> str | None:
    """Turn an import into a repository path, or None when it leaves the repository."""
    path = raw.split("#", 1)[0]
    if not path or path.startswith(("~", "/")):
        return None
    target = posixpath.normpath(posixpath.join(posixpath.dirname(importer_path), path))
    if target == ".." or target.startswith("../") or target == ".":
        return None
    return target


def is_external(raw: str, importer_path: str) -> bool:
    """True for imports that point outside the repository (home folder, absolute, ../..)."""
    path = raw.split("#", 1)[0]
    if path.startswith(("~/", "/")):
        return True
    target = posixpath.normpath(posixpath.join(posixpath.dirname(importer_path), path))
    return target == ".." or target.startswith("../")


def looks_like_file(raw: str) -> bool:
    path = raw.split("#", 1)[0]
    if path.startswith(("./", "../", "~/", "/")):
        return True
    name = path.rsplit("/", 1)[-1]
    if "." not in name:
        return False
    return name.rsplit(".", 1)[-1].lower() in _TEXT_EXTENSIONS
