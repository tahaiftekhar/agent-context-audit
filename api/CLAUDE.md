# api

FastAPI app, the worker, and the analysis code. Python 3.13, managed with `uv`.

## Commands (run from `api/`)

- `uv sync` installs dependencies from `uv.lock`.
- `uv run pytest` runs the tests. They need no database server and no network.
- `uv run ruff check . && uv run ruff format --check .` must pass before a commit.
- `uv run python -m app.analysis.cli <folder>` analyses a local folder.
- `uv run alembic revision --autogenerate -m "..."` after changing `app/models.py`.

## Conventions

- `app/analysis/` is pure: no database, no HTTP. It takes a `RepoSource` and
  returns data. Keep it that way so the loading rules stay easy to test.
- Synchronous code throughout: plain `def` endpoints and a blocking worker loop.
- Fixtures are Python dicts in `tests/fixtures/`, not real `CLAUDE.md` files on
  disk, so agents working here do not load them as instructions.
- Anything shown to a visitor about a failure comes from an error `code` and a
  message written for them. Never return exception text from GitHub or an LLM
  provider.
