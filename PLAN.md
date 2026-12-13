# Plan

Status: Phase 0 (plan). Nothing is built yet. This file is the agreement on
what gets built and in what order; it is updated at the end of each phase.

## 1. What the app does

A visitor pastes a public GitHub repository. The app:

1. finds the agent instruction files in it (`CLAUDE.md`, `AGENTS.md`, nested
   ones, rules files, and the files they import),
2. works out how much instruction text an agent loads when it works in each
   folder,
3. shows a report with findings and a shareable link.

With the visitor's own LLM key, the app can also propose a per-package split of
the instruction files. The proposal is only displayed. The app never writes to
anyone's repository.

## 2. Loading rules (verified 2026-12-13)

These are the rules the analysis encodes. Each one was read from the official
page on the date above, not recalled. If a page changes, this section and the
code in `api/app/analysis/` change together.

### 2.1 Claude Code

Sources: <https://code.claude.com/docs/en/memory> and
<https://code.claude.com/docs/en/large-codebases>.

| Rule | What the docs say |
| --- | --- |
| Launch walk | `CLAUDE.md` and `CLAUDE.local.md` load from the working directory and every directory above it. The filesystem root is skipped. |
| Project file location | A project file can be `./CLAUDE.md` or `./.claude/CLAUDE.md`. |
| Order | Files are concatenated, not overridden. Highest directory first, working directory last. Within a directory `CLAUDE.local.md` comes after `CLAUDE.md`. |
| Subdirectories | Files below the working directory are not loaded at launch. Each loads once Claude reads, writes, or edits a file in that subdirectory. |
| Imports | `@path/to/file` anywhere in the text. Relative paths resolve against the importing file. Absolute and `~` paths are allowed. Recursion stops at four hops. Imports inside code spans and fenced code blocks are ignored. A path in quotes is not imported; a space needs a backslash. |
| Imports cost | Imported files load together with the file that imports them, so splitting by import does not reduce context. |
| External imports | An import that resolves outside the working directory needs the user's approval. |
| Rules | Every `.md` under `.claude/rules/` (recursive). Without `paths` frontmatter a rule loads at launch. With `paths` it loads when Claude reads a matching file. Globs are relative to the folder that holds `.claude`. Frontmatter is removed before loading. |
| HTML comments | Block-level `<!-- -->` comments are stripped before injection. Comments inside code blocks are kept. |
| Size | Target under 200 lines per file. A file over 4 MiB is skipped. A startup warning begins at 40,000 characters per file (200K context window). An on-demand file over 40,000 characters (200K window) or 150,000 characters (1M window, current models) is cut off. |
| `AGENTS.md` | Read only when there is no `CLAUDE.md`, `.claude/CLAUDE.md`, or `CLAUDE.local.md` in the working directory or above (the default setting, `claude-md-or-agents-md`, Claude Code v2.1.277+). Then every `AGENTS.md` and `.claude/AGENTS.md` on that path loads, and `@` imports inside them are expanded. |
| Never read | `AGENTS.local.md`, `AGENTS.override.md`, anything under `.agents/`. |
| Delivery | The content arrives as a user message after the system prompt. |

Outside a repository, so not measurable from a repo URL: the user file
`~/.claude/CLAUDE.md`, user rules, an organization's managed file, and auto
memory (the first 200 lines or 25 KB of `MEMORY.md`). The report says these
exist and are not counted.

### 2.2 Codex and the AGENTS.md format

Sources: <https://learn.chatgpt.com/docs/agent-configuration/agents-md> (the
address `developers.openai.com/codex/guides/agents-md` redirects there) and
<https://agents.md/>.

| Rule | What the docs say |
| --- | --- |
| Walk | From the project root (usually the Git root) down to the working directory. Directories off that path are not read. |
| Per directory | First non-empty of `AGENTS.override.md`, then `AGENTS.md`, then any configured fallback names. At most one file per directory. |
| Combining | Concatenated root first, joined with blank lines. Later (closer) text wins by position. |
| Cap | `project_doc_max_bytes`, default 32 KiB, across the combined files. Codex stops adding files at the cap. The page does not say whether the file that crosses the cap is cut partway. |
| Imports | None documented, in Codex or in the open format. |
| Open format | Plain Markdown, no required fields. The nearest file to the edited file takes precedence. |

Also outside a repository: the global file in `~/.codex`.

### 2.3 How the app turns these rules into "context per folder"

For a folder `F`, the app models **a session started in `F`**. That case is
fully determined by the rules above. Two profiles are computed:

**Claude Code profile**

1. `chain` = the directories from the repository root down to `F`.
2. If any directory in `chain` has `CLAUDE.md`, `.claude/CLAUDE.md`, or a
   committed `CLAUDE.local.md`, load those files for every directory in
   `chain`. Otherwise load `AGENTS.md` and `.claude/AGENTS.md`.
3. Expand `@` imports: up to four hops, skipping code, relative to the
   importing file, each file counted once. An import that leaves the
   repository is listed as external and not counted.
4. Add rules from `.claude/rules/` in the directories of `chain`. Rules
   without `paths` always count. Rules with `paths` are shown separately as
   "conditional" and counted only when a glob can match a file under `F`.
5. Strip block-level HTML comments and rule frontmatter, then measure.

**Codex profile**

1. For each directory in `chain`, take the first non-empty of
   `AGENTS.override.md`, `AGENTS.md`.
2. Concatenate and measure. Flag the folder when the total passes 32 KiB.

One assumption to confirm in Phase 1: when a Claude Code session starts at the
repository root and later touches a file in `a/b/`, the docs say `a/b/CLAUDE.md`
loads. They do not say explicitly whether `a/CLAUDE.md` loads too. The app
reports the "started in `F`" number, where the answer is certain, and says so
in the report.

## 3. Token counts

Without a key every token number is an estimate and is labelled as one.

What was verified:

- Anthropic's count endpoint (`client.messages.count_tokens(model=...,
  messages=[...])`, result in `.input_tokens`) is free but needs an API key,
  has its own rate limit, is model specific, and is itself described as an
  estimate. Claude models from Opus 4.7 on use a tokenizer that produces
  roughly 30 percent more tokens for the same text than earlier models.
  Source: <https://platform.claude.com/docs/en/build-with-claude/token-counting>.
- `tiktoken` is OpenAI's tokenizer. Current encoding in its README:
  `o200k_base`. It downloads the encoding file on first use and caches it
  (`TIKTOKEN_CACHE_DIR`). It is not a Claude tokenizer and undercounts Claude.
  Sources: <https://github.com/openai/tiktoken> README and `tiktoken/load.py`.

Proposal: store exact facts for every file (bytes, characters, lines) and one
estimate, `est_tokens`, computed offline. The estimator name is stored with the
report and shown next to every number, for example "about 1,240 tokens
(estimate, o200k_base)". See open question 1 for the choice of estimator.

## 4. Data model

Three tables in Phase 1. A fourth arrives in Phase 3.

### `reports`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid, primary key | Internal. |
| `slug` | text, unique | Random, URL safe, about 12 characters. The share link is `/r/{slug}`. |
| `owner`, `repo` | text | Validated before anything is stored. |
| `ref` | text | Branch that was analysed (the default branch in Phase 1). |
| `commit_sha` | text, null | The exact commit, so a report can be reproduced. |
| `status` | text | `queued`, `running`, `succeeded`, `failed`. |
| `error_code`, `error_message` | text, null | Set when `failed`. Safe to show to a visitor. |
| `estimator` | text | Name of the token estimator used. |
| `analysis_version` | int | Bumped when the rules in section 2 change. |
| `result` | jsonb, null | Per-folder weights and findings. Derived data, always read as a whole. |
| `created_at`, `completed_at` | timestamptz | |

### `report_files`

One row per instruction file found, including imported files.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | bigint, primary key | |
| `report_id` | uuid, foreign key | Deleted with the report. |
| `path` | text | Unique per report. |
| `kind` | text | `claude_md`, `claude_local_md`, `agents_md`, `agents_override_md`, `rule`, `import`. |
| `blob_sha` | text | Git blob id from the tree listing. |
| `size_bytes`, `char_count`, `line_count` | int | Exact. |
| `est_tokens` | int | Estimate, after the stripping in section 2.3. |
| `rule_paths` | jsonb, null | Globs from a rule's `paths` frontmatter. |
| `imports` | jsonb | One entry per `@` import: raw text, resolved path, and `ok`, `missing`, `external`, `too_deep`, or `too_large`. |
| `content` | text, null | Capped. See open question 2. |

### `jobs`

The queue. One worker process polls this table. No Redis.

| Column | Type | Notes |
| --- | --- | --- |
| `id` | bigint, primary key | Jobs run in id order. |
| `kind` | text | `analyze` (the only kind). |
| `report_id` | uuid, foreign key | |
| `status` | text | `queued`, `running`, `succeeded`, `failed`. |
| `attempts`, `max_attempts` | int | Retry on GitHub errors, give up after 3. |
| `run_after` | timestamptz | Lets a retry wait. |
| `locked_at`, `locked_by` | timestamptz, text | Which worker has it, and since when. |
| `last_error` | text, null | |
| `created_at`, `finished_at` | timestamptz | |

How a worker takes a job, in one transaction:

```sql
SELECT id FROM jobs
WHERE status = 'queued' AND run_after <= now()
ORDER BY id
FOR UPDATE SKIP LOCKED
LIMIT 1;
```

`FOR UPDATE` locks the row. `SKIP LOCKED` makes a second worker skip a row the
first has locked instead of waiting for it, so two workers never take the same
job. A job that stays `running` past a timeout is put back in the queue.

A visitor's LLM key never appears in `jobs`. The suggestion step is a direct
request (section 5) so that the key is never written anywhere.

### `rate_limit_hits` (Phase 3)

Fixed-window counters per client and endpoint. The client is stored as a keyed
hash of the IP address, not the address itself.

## 5. API endpoints

JSON over HTTP. Errors share one shape: `{"error": {"code": "...", "message": "..."}}`.

| Method and path | Phase | Purpose |
| --- | --- | --- |
| `GET /healthz` | 1 | Process is up. |
| `GET /readyz` | 1 | Database is reachable. |
| `POST /api/reports` | 1 | Body `{"repo": "owner/name"}` (a `https://github.com/owner/name` URL is also accepted). Validates, creates a report and a job, returns `202` with the slug. |
| `GET /api/reports/{slug}` | 1 | Status while running. When done: summary, per-folder weights, findings, file list (no file bodies). |
| `GET /api/reports/{slug}/files/{id}` | 1 | One file's stored text, for the report page. |
| `POST /api/reports/{slug}/suggestions` | 2 | Headers `X-LLM-Provider` (`anthropic` or `openai`) and `X-LLM-Api-Key`. Returns the validated proposal. The key is used for this call only. |

Status codes: `400` invalid repository input, `404` unknown slug or repository,
`422` over a cap, `429` rate limited (with `Retry-After`), `502` GitHub or
provider failure.

### Input rules

- Only `github.com`. The server never fetches a URL the visitor typed. It
  parses the input, validates `owner` and `repo` against strict patterns, and
  builds its own request URLs from those two values.
- `owner`: 1 to 39 characters, letters, digits, single hyphens, not at the
  start or end. `repo`: 1 to 100 characters from letters, digits, `.`, `_`,
  `-`, not `.` or `..`, a trailing `.git` removed.
- The repository must be public. A private or missing repository returns the
  same `404`.

### GitHub usage

Verified at <https://docs.github.com/en/rest/git/trees> and
<https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api>.

- One call for repository metadata (default branch, visibility) and one for
  the recursive tree. A recursive tree is limited to 100,000 entries or 7 MB
  and reports `truncated: true` beyond that; the app then fails the report
  with a clear message.
- Unauthenticated requests are limited to 60 per hour per IP. With a token,
  5,000 per hour. The optional `GITHUB_TOKEN` comes from the environment only.
- File bodies: to confirm in Phase 1 whether to fetch through the blobs API
  (counts against the limit above) or from `raw.githubusercontent.com` pinned
  to the commit.

### Caps (defaults, set by environment variables)

| Cap | Default |
| --- | --- |
| Instruction files per repository | 200 |
| Bytes per file | 256 KiB |
| Bytes fetched per report | 2 MiB |
| Import depth | 4 hops (same as Claude Code) |
| GitHub request timeout | 10 s |
| Job timeout | 60 s |

## 6. Findings (free, no key)

Each finding has a code, a severity, the files involved, and a sentence that
cites the rule behind it.

| Code | Trigger |
| --- | --- |
| `large_file` | More than 200 lines (the documented target). Higher severity over 40,000 characters. |
| `codex_cap_exceeded` | A folder's `AGENTS.md` chain passes 32 KiB. |
| `duplicate_section` | The same section (heading and body, whitespace and case normalised, at least 200 characters) appears more than once across the files a folder loads. |
| `package_specific_in_root` | A section of the root file refers to paths in exactly one package folder. Heuristic, labelled as such. A package folder is one with its own instruction file or a manifest (`package.json`, `pyproject.toml`, `go.mod`, `Cargo.toml`). |
| `agents_md_shadowed` | An `AGENTS.md` exists but Claude Code skips it by default because a `CLAUDE.md` on the path does not import it. |
| `broken_import`, `external_import`, `import_too_deep` | From import expansion. |

## 7. Bring your own key (Phase 2)

A thin adapter: one small interface, one class per provider, and a fake for
tests.

```python
class Provider(Protocol):
    def propose_split(self, api_key: str, model: str, prompt: SplitPrompt) -> SplitProposal: ...
```

`SplitProposal` is a Pydantic model: a list of proposed files, each with a
target path, the text to put there, and the sections it was moved from. The
server validates it and also checks that every target path stays inside the
repository tree before showing it.

What was verified about the SDKs:

| | Anthropic | OpenAI |
| --- | --- | --- |
| Package (PyPI, 2026-12-13) | `anthropic` 2.20.0, Python 3.10+ | `openai` 3.68.0, Python 3.10+ |
| Client with a per-call key | `anthropic.Anthropic(api_key=...)` | `OpenAI(api_key=...)` |
| Structured output | `client.messages.parse(..., output_format=Model)`, read `response.parsed_output` | `client.responses.parse(..., text_format=Model)`, read `response.output_parsed` |
| Must check | `response.stop_reason` (`refusal`, `max_tokens`) before reading the result | `output_parsed` is `None` when nothing parsed |
| Schema limits | Objects closed (`additionalProperties: false`), no recursive schemas, nested values must be models not `dict` | Not yet verified (the platform docs page could not be read); to check before Phase 2 code |
| Errors | `AuthenticationError`, `PermissionDeniedError`, `RateLimitError`, `APIStatusError`, `APIConnectionError` | `AuthenticationError`, `RateLimitError`, `APIStatusError`, `APIConnectionError`, `APITimeoutError` |
| Defaults | 2 retries, 10 minute timeout | 2 retries, 10 minute timeout |

Sources: <https://platform.claude.com/docs/en/build-with-claude/structured-outputs>,
the `openai-python` README and `helpers.md` on GitHub.

Key handling:

- The key arrives in a request header, is passed to the SDK client for one
  call, and goes out of scope. It is not written to the database, a job, a log
  line, an error message, or a response.
- A test sends a sentinel key through the endpoint with a fake provider, then
  asserts the sentinel is absent from every log record, every database row,
  and the response body.
- Phase 3 adds log redaction for the header as a second line of defence.

The suggestion call is synchronous and can take a while, so the load balancer
timeout is raised for this path in Phase 4.

## 8. Stack and layout

```
/api      FastAPI app, worker, Alembic migrations, tests
/web      React + TypeScript + Vite
/infra    Terraform (Phase 4)
docker-compose.yml      api, worker, db, web
.github/workflows       ruff, pytest, web build, image build
```

Choices inside the agreed stack:

- Python 3.13 in the images. FastAPI 0.168 and SQLAlchemy 2.1 both need 3.11
  or newer.
- Dependencies managed with `uv` and a committed lock file.
- Plain synchronous Python: normal `def` endpoints, a synchronous SQLAlchemy
  session, a worker that is a simple loop. FastAPI runs such endpoints in a
  thread pool. This is easier to read and debug than `async` everywhere, and
  the load is small. See open question 6.
- `psycopg` 3 as the Postgres driver, `httpx` for GitHub calls.
- The API and the worker are the same image with a different start command.
- The web app is static files. In production CloudFront serves them and
  forwards `/api/*` to the API, so the browser sees one origin.

Tests use recorded fixtures: a fake GitHub transport that serves files from
`api/tests/fixtures/`, and a fake LLM provider. No test touches the network.

This repository also carries its own instruction files: a root `CLAUDE.md` now,
and `api/CLAUDE.md`, `web/CLAUDE.md`, `infra/CLAUDE.md` added with each
package. They stay small so the project can serve as its own demo input.

## 9. Phases

| Phase | Result | Stops for review |
| --- | --- | --- |
| 0 | This plan. | Yes |
| 1 | `docker compose up` analyses a repository and shows the report page, with tests. | Yes |
| 2 | The bring-your-own-key suggestion step. | Yes |
| 3 | Rate limits, input caps, log redaction, CI. | |
| 4 | Terraform. `terraform plan` and a monthly cost estimate are shown; nothing is applied. | Yes |
| 5 | README, LICENSE (MIT), screenshots, and a proposal for creating the repository and the first push. | Yes |

Nothing is pushed, deployed, or created on any paid service without the
maintainer's explicit approval.

## 10. Open questions

Each has a recommendation, so "go with the recommendations" is a valid answer.

1. **Token estimator without a key.** (a) `tiktoken` with `o200k_base`, with the
   encoding file baked into the image so nothing is downloaded at run time, or
   (b) a characters-divided-by-four rule with no dependency. Recommended: (a).
   It is a real tokenizer for one model family and a labelled approximation
   for the others.
2. **Store file text?** Keep each instruction file's text in `report_files`
   (capped) so the report page and the suggestion step do not call GitHub
   again, or store only metadata and fetch again by commit. Recommended:
   store, within the caps.
3. **How long do reports live?** Forever, or deleted after a period.
   Recommended: 90 days, then deleted by the worker.
4. **Is an LLM proposal saved?** Shown only to the visitor who asked, or saved
   with the report and visible through the share link. Recommended: not saved
   in the first version.
5. **Which agents.** Recommended: the two profiles in section 2.3 (Claude Code
   and Codex-style `AGENTS.md`). Others later.
6. **Sync or async Python.** Recommended: sync, as described in section 8.
7. **Branch.** Default branch only, or let the visitor name a branch or tag.
   Recommended: default branch only in Phase 1.
8. **Default models for suggestions.** The visitor picks from a short list.
   Recommended defaults: `claude-opus-5-5` for Anthropic, and for OpenAI the
   model its SDK README uses in examples at the time Phase 2 is built.
9. **AWS shape (decided in Phase 4).** Recommended: ECS on Fargate for the API
   and worker, one small RDS instance, S3 and CloudFront for the web app. The
   region and whether there is a custom domain are yours to choose.
