"""Small Markdown helpers.

These are deliberately not a full Markdown parser. The analysis needs four
things: know which lines are inside a fenced code block, remove block-level
HTML comments, hide code so `@imports` inside it are ignored, and split a file
into sections by heading.
"""

import re
from dataclasses import dataclass

import yaml

# A fence is three or more backticks or tildes, indented at most three spaces.
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_COMMENT_START = re.compile(r"^ {0,3}<!--")
_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t]*#*[ \t]*$")
# `code`, ``code``, and so on: the same number of backticks on both sides.
_CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")


def _closes(line: str, fence: tuple[str, int]) -> bool:
    """True when `line` closes the open fence (same character, at least as long)."""
    match = _FENCE.match(line)
    if not match:
        return False
    run = match.group(1)
    return run[0] == fence[0] and len(run) >= fence[1] and line.strip() == run


def code_line_flags(lines: list[str]) -> list[bool]:
    """For each line, True when it is part of a fenced code block."""
    flags: list[bool] = []
    fence: tuple[str, int] | None = None
    for line in lines:
        if fence is None:
            match = _FENCE.match(line)
            if match:
                fence = (match.group(1)[0], len(match.group(1)))
            flags.append(fence is not None)
        else:
            flags.append(True)
            if _closes(line, fence):
                fence = None
    return flags


def strip_html_comments(text: str) -> str:
    """Remove block-level `<!-- -->` comments that are outside code blocks.

    Claude Code strips these before putting a file in context, so they cost no
    tokens. A comment in the middle of a sentence is not block-level and stays.
    """
    out: list[str] = []
    fence: tuple[str, int] | None = None
    in_comment = False
    for line in text.split("\n"):
        if in_comment:
            end = line.find("-->")
            if end == -1:
                continue
            in_comment = False
            rest = line[end + 3 :]
            if rest.strip():
                out.append(rest)
            continue
        if fence is not None:
            out.append(line)
            if _closes(line, fence):
                fence = None
            continue
        fence_match = _FENCE.match(line)
        if fence_match:
            fence = (fence_match.group(1)[0], len(fence_match.group(1)))
            out.append(line)
            continue
        comment = _COMMENT_START.match(line)
        if comment:
            end = line.find("-->", comment.end())
            if end == -1:
                in_comment = True
                continue
            rest = line[end + 3 :]
            if rest.strip():
                out.append(rest)
            continue
        out.append(line)
    return "\n".join(out)


def mask_code(text: str) -> str:
    """Blank out fenced code blocks and inline code spans, keeping line numbers."""
    lines = text.split("\n")
    out: list[str] = []
    for line, in_code in zip(lines, code_line_flags(lines), strict=True):
        if in_code:
            out.append("")
        else:
            out.append(_CODE_SPAN.sub(lambda m: " " * len(m.group(0)), line))
    return "\n".join(out)


@dataclass
class Section:
    heading: str  # "" for text before the first heading
    level: int  # 0 for text before the first heading
    body: str
    line: int  # 1-based line where the section starts


def split_sections(text: str) -> list[Section]:
    """Split on `#` headings. Every heading starts a new section, whatever its level."""
    lines = text.split("\n")
    sections: list[Section] = []
    current = Section(heading="", level=0, body="", line=1)
    body: list[str] = []
    for number, (line, in_code) in enumerate(
        zip(lines, code_line_flags(lines), strict=True), start=1
    ):
        match = None if in_code else _HEADING.match(line)
        if match:
            current.body = "\n".join(body).strip()
            if current.heading or current.body:
                sections.append(current)
            current = Section(
                heading=match.group(2), level=len(match.group(1)), body="", line=number
            )
            body = []
        else:
            body.append(line)
    current.body = "\n".join(body).strip()
    if current.heading or current.body:
        sections.append(current)
    return sections


def parse_rule_frontmatter(text: str) -> tuple[list[str] | None, str]:
    """Split a rules file into its `paths` globs and its body.

    Returns `(None, body)` when the rule has no usable `paths`, which means it
    loads unconditionally. Claude Code reads only `paths` from the frontmatter
    and removes the frontmatter before loading the rule.
    """
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return None, text
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            break
    else:
        return None, text  # no closing marker, so this is not frontmatter
    body = "\n".join(lines[index + 1 :])
    try:
        # safe_load only builds plain data (dicts, lists, strings). It cannot
        # be made to run code, which matters because this text is untrusted.
        data = yaml.safe_load("\n".join(lines[1:index]))
    except yaml.YAMLError:
        return None, body
    if not isinstance(data, dict):
        return None, body
    paths = data.get("paths")
    if isinstance(paths, str):
        paths = [part.strip() for part in paths.split(",")]
    if not isinstance(paths, list):
        return None, body
    cleaned = [str(p).strip() for p in paths if str(p).strip()]
    return (cleaned or None), body
