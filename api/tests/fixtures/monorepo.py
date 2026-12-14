"""A small monorepo used across the tests.

It is kept as a dict, not as files on disk, on purpose: real `CLAUDE.md` files
under `tests/` would be picked up by any agent working in this repository (and
by this app when it analyses its own repository). The content is deliberately
imperfect so that every kind of finding shows up.
"""

MONOREPO: dict[str, str] = {
    ".claude/rules/testing.md": """\
# Testing

Every bug fix comes with a test that fails before the fix.
""",
    "AGENTS.md": """\
# Agent notes

Run the tests before you open a pull request.
""",
    "CLAUDE.md": """\
# Shop monorepo

<!-- Maintainer note: keep this file short. Claude Code strips this comment. -->

Three packages: `api/`, `web/` and shared docs. See @docs/conventions.md for style.

## Commit messages

Write commit subjects in the imperative mood, under 60 characters. Prefix the
subject with the package name, for example `api: add rate limiting`. Explain
why the change was needed in the body, not what the diff already shows.

## API database migrations

Migrations live in api/migrations/ and are applied with the script in
api/scripts/migrate.sh. Never edit a migration after it has merged; add a new
file under api/migrations/ instead and describe the change in the pull request.

## Mentions that are not imports

Install `@types/node` with npm. The scope @acme/ui is a package, not a file.

```
@docs/not-imported-because-in-code.md
```
""",
    "api/CLAUDE.md": """\
# API package

Run `uv run pytest` from this folder. Setup notes: @docs/setup.md

Personal notes: @~/.claude/api-notes.md

## Commit messages

Write commit subjects in the imperative mood, under 60 characters. Prefix the
subject with the package name, for example `api: add rate limiting`. Explain
why the change was needed in the body, not what the diff already shows.
""",
    "api/pyproject.toml": """\
[project]
name = "api"
""",
    "docs/conventions.md": """\
# Conventions

Use four spaces in Python and two in TypeScript. Details: @./style.md
""",
    "docs/style.md": """\
# Style

Prefer small functions with clear names.
""",
    "vendor/somepkg/CLAUDE.md": """\
# Vendored

This file must be ignored.
""",
    "web/.claude/rules/components.md": """\
---
paths:
  - "src/**/*.{ts,tsx}"
---

# Component rules

Components are function components with typed props.
""",
    "web/CLAUDE.md": """\
# Web package

Run `npm test` from this folder.
""",
    "web/package.json": """\
{ "name": "web" }
""",
    "web/src/App.tsx": """\
export const App = () => null;
""",
}
