"""Glob matching for the `paths` field of a rules file.

The semantics follow the table in the Claude Code docs:

    **/*.ts               .ts files anywhere under the base folder
    src/**/*              everything under src/
    *.md                  .md files anywhere (a pattern without a slash is not anchored)
    /*.md                 .md files directly in the base folder
    src/components/*.tsx  directly in that folder, not deeper
    src/**/*.{ts,tsx}     braces expand to several patterns
"""

import re

MAX_EXPANSIONS = 1000


def expand_braces(pattern: str) -> list[str]:
    """`a.{ts,tsx}` -> [`a.ts`, `a.tsx`]. Gives up (returns the pattern as is) past the cap."""
    results = [pattern]
    while True:
        expanded: list[str] = []
        changed = False
        for item in results:
            match = re.search(r"\{([^{}]*,[^{}]*)\}", item)
            if not match:
                expanded.append(item)
                continue
            changed = True
            for option in match.group(1).split(","):
                expanded.append(item[: match.start()] + option + item[match.end() :])
        if len(expanded) > MAX_EXPANSIONS:
            return [pattern]
        results = expanded
        if not changed:
            return results


def glob_to_regex(pattern: str) -> re.Pattern[str] | None:
    """Compile one glob (already brace-expanded). None means "matches nothing"."""
    if pattern.startswith("./"):
        pattern = pattern[2:]
    if pattern.startswith("/"):
        pattern = pattern[1:]
    elif "/" not in pattern:
        pattern = "**/" + pattern

    out: list[str] = []
    i = 0
    while i < len(pattern):
        char = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")  # any number of folders, including none
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif char == "*":
            out.append("[^/]*")  # anything except a folder separator
            i += 1
        elif char == "?":
            out.append("[^/]")
            i += 1
        elif char == "[":
            end = pattern.find("]", i + 2)
            if end == -1:
                return None  # an unclosed bracket makes the pattern invalid
            inner = pattern[i + 1 : end]
            if inner.startswith("!"):
                inner = "^" + inner[1:]
            out.append("[" + inner.replace("\\", "\\\\") + "]")
            i = end + 1
        else:
            out.append(re.escape(char))
            i += 1
    try:
        return re.compile("".join(out))
    except re.error:
        return None


def compile_globs(patterns: list[str]) -> list[re.Pattern[str]]:
    compiled = []
    for pattern in patterns:
        for expanded in expand_braces(pattern):
            regex = glob_to_regex(expanded)
            if regex is not None:
                compiled.append(regex)
    return compiled


def matches(compiled: list[re.Pattern[str]], relative_path: str) -> bool:
    return any(regex.fullmatch(relative_path) for regex in compiled)
