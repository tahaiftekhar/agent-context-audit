from app.analysis.globs import compile_globs, expand_braces, matches
from app.analysis.imports import find_imports, is_external, looks_like_file, resolve
from app.analysis.markdown import (
    mask_code,
    parse_rule_frontmatter,
    split_sections,
    strip_html_comments,
)


def test_block_comments_are_removed_but_code_is_kept():
    text = (
        "intro\n<!-- note -->\n<!--\nmulti\nline\n-->\n"
        "keep <!-- inline --> this\n```\n<!-- in code -->\n```\n"
    )
    out = strip_html_comments(text)
    assert "note" not in out
    assert "multi" not in out
    assert "keep <!-- inline --> this" in out
    assert "<!-- in code -->" in out


def test_imports_skip_code_and_need_leading_whitespace():
    text = (
        "See @README.md and @docs/git.md for details.\n"
        'Not an import: `@package.json`, mail me at a@b.com, or "@quoted.md".\n'
        "```\n@inside/fence.md\n```\n"
        "Spaces: @Design\\ Docs/api.md\n"
    )
    assert find_imports(text) == ["README.md", "docs/git.md", "Design Docs/api.md"]


def test_import_paths_resolve_against_the_importing_file():
    assert resolve("api/CLAUDE.md", "docs/setup.md") == "api/docs/setup.md"
    assert resolve("api/CLAUDE.md", "../README.md") == "README.md"
    assert resolve("docs/a.md", "./b.md#section") == "docs/b.md"
    assert is_external("~/.claude/notes.md", "CLAUDE.md")
    assert is_external("/etc/hosts", "CLAUDE.md")
    assert is_external("../outside.md", "CLAUDE.md")
    assert not is_external("../README.md", "api/CLAUDE.md")


def test_only_file_like_tokens_count_as_broken_imports():
    assert looks_like_file("docs/setup.md")
    assert looks_like_file("./anything")
    assert not looks_like_file("types/node")
    assert not looks_like_file("alice")


def test_sections_split_on_headings_outside_code():
    text = "preamble\n# One\nbody one\n```\n# not a heading\n```\n## Two\nbody two\n"
    sections = split_sections(text)
    assert [(s.heading, s.level, s.line) for s in sections] == [
        ("", 0, 1),
        ("One", 1, 2),
        ("Two", 2, 7),
    ]
    assert "# not a heading" in sections[1].body


def test_rule_frontmatter_paths_as_list_or_comma_string():
    paths, body = parse_rule_frontmatter('---\npaths:\n  - "src/**/*.ts"\n---\n# Rule\n')
    assert paths == ["src/**/*.ts"]
    assert body.strip() == "# Rule"
    assert parse_rule_frontmatter("---\npaths: a/*.md, b/*.md\n---\nx")[0] == ["a/*.md", "b/*.md"]
    # No frontmatter, and frontmatter that is not valid YAML, both mean "no paths".
    assert parse_rule_frontmatter("# Rule\n") == (None, "# Rule\n")
    assert parse_rule_frontmatter("---\npaths: [unclosed\n---\nbody")[0] is None


def test_mask_code_keeps_line_count():
    text = "a `b` c\n```\ncode\n```\nd"
    assert mask_code(text).count("\n") == text.count("\n")


def test_globs_follow_the_documented_table():
    def match(pattern: str, path: str) -> bool:
        return matches(compile_globs([pattern]), path)

    assert match("**/*.ts", "a/b/c.ts") and match("**/*.ts", "c.ts")
    assert match("src/**/*", "src/a/b.py") and not match("src/**/*", "lib/a.py")
    assert match("*.md", "docs/deep/x.md")  # no slash: matches at any depth
    assert match("/*.md", "x.md") and not match("/*.md", "docs/x.md")
    assert match("src/components/*.tsx", "src/components/A.tsx")
    assert not match("src/components/*.tsx", "src/components/deep/A.tsx")
    assert match("src/**/*.{ts,tsx}", "src/a/B.tsx")
    assert not match("photos [2024/**", "photos [2024/a.jpg")  # invalid bracket matches nothing


def test_brace_expansion_multiplies():
    assert sorted(expand_braces("{a,b}/{c,d}.x")) == ["a/c.x", "a/d.x", "b/c.x", "b/d.x"]
