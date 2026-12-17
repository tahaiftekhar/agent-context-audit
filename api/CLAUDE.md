# api

FastAPI app, the worker, and the analysis code. Python 3.13, managed with `uv`.

## Commands (run from `api/`)

- `uv sync` installs dependencies from `uv.lock`.
- `uv run pytest` runs the tests. They need no database server and no network.
- `uv run ruff check . && uv run ruff format --check .` must pass before a commit.
- `uv run python -m app.analysis.cli <folder>` analyses a local folder.
- `uv run alembic revision --autogenerate -m "..."` after changing `app/models.py`.
- `uv run python -m tests.demo_server` runs the API on port 8010 with a fake
  GitHub and a fake LLM. No Docker, no network, no key.

## Conventions

- `app/analysis/` is pure: no database, no HTTP. It takes a `RepoSource` and
  returns data. Keep it that way so the loading rules stay easy to test.
- Synchronous code throughout: plain `def` endpoints and a blocking worker loop.
- Fixtures are Python dicts in `tests/fixtures/`, not real `CLAUDE.md` files on
  disk, so agents working here do not load them as instructions.
- Anything shown to a visitor about a failure comes from an error `code` and a
  message written for them. Never return exception text from GitHub or an LLM
  provider.

## The visitor's LLM key

- It exists in three places only: the `X-LLM-Api-Key` header, the `api_key`
  argument passed down to `app/llm/providers.py`, and the SDK client built
  inside `propose()`. Do not add a fourth.
- Never log, store, or return it, and never pass a provider's error text on.
  `tests/test_suggestions.py::test_visitor_key_is_never_stored_logged_or_returned`
  must keep passing. Run it after touching `app/llm/`, `app/main.py`,
  `app/redaction.py`, or `app/logging_setup.py`.
- Provider SDK calls were checked against the installed packages. Check the SDK
  again before changing a call; do not write one from memory.
