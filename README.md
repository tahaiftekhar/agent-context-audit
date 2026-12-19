# Agent Context Audit

Paste a public GitHub repository and see how much instruction text a coding
agent loads in each folder of it.

Agents such as Claude Code and Codex read `CLAUDE.md` and `AGENTS.md` files
before they start work. In a monorepo those files pile up: the root file, the
package file, everything they import. This app finds them all, works out what
loads where, and reports what could be trimmed.

![The report page](docs/screenshots/report.png)

## What it does

**Free, no key needed**

- Finds every `CLAUDE.md`, `AGENTS.md` and `.claude/rules` file on the default
  branch, including nested ones and the files they import with `@path`.
- Shows the estimated tokens loaded when a session starts in each folder, for
  Claude Code and for Codex, with the list of files behind each number.
- Reports findings: very large files, sections duplicated between files that
  load together, package-specific text sitting in the root file, an
  `AGENTS.md` that Claude Code skips, broken imports.
- Gives every report a link you can share.

**With your own API key**

- An LLM (Anthropic or OpenAI) proposes a per-package split of the instruction
  files, with the estimate per folder before and after.
- The proposal is something to read. The app never writes to a repository.

![A split proposal](docs/screenshots/suggestion.png)

The proposal in this screenshot is a canned answer from the offline demo, not
real model output.

## Things to know before you trust a number

- **Token counts are estimates.** They come from `tiktoken` with the
  `o200k_base` encoding, which is an OpenAI tokenizer. Claude models count the
  same text differently, and usually higher. Every number is shown with a `~`.
- **The loading rules come from the official docs**, read on 2026-12-13. They
  are written down with sources in [PLAN.md](PLAN.md), section 2. Agents
  change; check the date.
- **Only the repository is counted.** Your personal instruction files,
  organisation policies, auto memory and the agent's own system prompt also
  load, and the app cannot see them.
- **Only public `github.com` repositories, default branch.**

## Your API key

The suggestion step uses your key, and your provider bills you for the call.

- The key is sent in a request header, used for that one call, and dropped.
  It is not stored, not logged, and not returned.
- A test proves it: it sends a marker key through the endpoint and both
  provider SDKs with all logging turned up, then checks the marker is in no
  log line, no database row and no response
  (`api/tests/test_suggestions.py`).
- The proposal is not stored either.

If you run your own copy, the key only ever travels between your browser,
your server and the provider.

## Run it locally

You need Docker.

```
docker compose up --build
```

Open <http://localhost:8080>. No `.env` file is needed. To raise the GitHub
rate limit from 60 to 5,000 requests an hour, copy `.env.example` to `.env`
and set `GITHUB_TOKEN` (a token with no scopes is enough).

Without Docker, and without any network or key, there is an offline demo with
a made-up repository and a canned proposal:

```
cd api && uv sync && uv run python -m tests.demo_server
```

```
cd web && npm install && API_PROXY_TARGET=http://localhost:8010 npm run dev
```

Then open <http://localhost:5173>.

## How it is built

```
browser --> web (React) --> /api --> api (FastAPI) --> Postgres <-- worker
                                                                      |
                                                                      +--> GitHub
```

| Folder | What is in it |
| --- | --- |
| `api/` | Python 3.13. FastAPI, SQLAlchemy, Alembic, and the worker. |
| `api/app/analysis/` | The loading rules as plain functions. No database, no HTTP. |
| `api/app/llm/` | The provider adapter for Anthropic and OpenAI, and the checks on a proposal. |
| `web/` | React, TypeScript and Vite. |
| `infra/` | Terraform for AWS. See [infra/README.md](infra/README.md) for the design and cost. |

- A report request puts a row in a `jobs` table. The worker takes jobs with
  `SELECT ... FOR UPDATE SKIP LOCKED`, so there is no Redis.
- The worker asks GitHub for the file tree at one commit, downloads only the
  instruction files, and stores the result.
- Input is validated strictly: the server builds its own GitHub URLs from an
  `owner` and a `repo` and never fetches a URL a visitor typed. File count,
  file size and total size are capped, and requests are rate limited per IP.

[PLAN.md](PLAN.md) explains the design and the decisions in more detail.

## Development

```
cd api && uv sync
uv run pytest                                           # no database or network needed
uv run ruff check . && uv run ruff format --check .
uv run python -m app.analysis.cli /path/to/a/checkout   # audit a local folder
```

```
cd web && npm install && npm run build
```

Tests use fixtures. None of them calls GitHub or an LLM provider.

This repository has its own small `CLAUDE.md` files, one at the root and one
per package, so it follows its own advice and works as a demo input.

## License

MIT. See [LICENSE](LICENSE).
