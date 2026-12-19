# Plan

Status: Phases 0 to 5 are built (section 9). Nothing has been deployed. This
file holds the verified loading rules, the data model, and the decisions taken;
update it when any of them change.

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

What the app does: it stores exact facts for every file (bytes, characters,
lines) and one estimate, `est_tokens`, computed offline with `tiktoken` and
`o200k_base`. The encoding file is baked into the Docker image, so nothing is
downloaded at run time. The estimator name is stored with the report and shown
on the report page, and every token number is displayed with a `~`.

## 4. Data model

Four tables.

### `reports`

| Column | Type | Notes |
| --- | --- | --- |
| `id` | uuid, primary key | Internal. |
| `slug` | text, unique | Random, URL safe, about 12 characters. The share link is `/r/{slug}`. |
| `owner`, `repo` | text | Validated before anything is stored. |
| `repo_key` | text | `owner/repo` in lower case, to find a recent report for the same repository. |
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
| `est_tokens` | int | Estimate for the file as written. |
| `effective_chars`, `effective_est_tokens` | int | The same after the stripping in section 2.3: what an agent actually loads. |
| `symlink_target` | text, null | Set when the path is a symlink to another file in the repository. |
| `rule_paths` | jsonb, null | Globs from a rule's `paths` frontmatter. |
| `imports` | jsonb | One entry per `@` import: raw text, resolved path, and `ok`, `missing`, `external`, `too_deep`, or `too_large`. |
| `content` | text, null | The file's text, within the size caps. Used by the report page and the suggestion step. |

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

### `rate_limit_hits`

Fixed-window counters: one row per `(bucket, subject, window_start)` with a
`count`. `subject` is a keyed hash (HMAC-SHA256) of the visitor's IP address,
or of its /64 block for IPv6, so the table never holds an address. Rows are
deleted two hours after their window.

## 5. API endpoints

JSON over HTTP. Errors share one shape: `{"error": {"code": "...", "message": "..."}}`.

| Method and path | Phase | Purpose |
| --- | --- | --- |
| `GET /healthz` | 1 | Process is up. |
| `GET /readyz` | 1 | Database is reachable. |
| `POST /api/reports` | 1 | Body `{"repo": "owner/name"}` (a `https://github.com/owner/name` URL is also accepted). Validates, creates a report and a job, returns `202` with the slug. |
| `GET /api/reports/{slug}` | 1 | Status while running. When done: summary, per-folder weights, findings, file list (no file bodies). |
| `GET /api/reports/{slug}/files/{id}` | 1 | One file's stored text, for the report page. |
| `POST /api/reports/{slug}/suggestions` | 2 | Headers `X-LLM-Provider` (`anthropic` or `openai`) and `X-LLM-Api-Key`. Returns the checked proposal. The key is used for this call only, and the proposal is not stored. |

Status codes: `400` invalid repository input or unknown provider, `404` unknown
slug, `409` report not finished, `413` request body too large, `422` malformed
request, `429` rate limited (with `Retry-After`). A repository that cannot be
analysed is not an HTTP error: the report itself ends as `failed` with a code
and a message.

The suggestion endpoint is the one exception to "errors have an error status".
An LLM call can take minutes, and CloudFront drops an origin that is silent for
30 seconds (its default response timeout, checked 2026-12-13). So the endpoint
starts a `200` response at once, sends a space every 10 seconds, then the JSON.
A provider failure after that point is `{"error": {...}}` in the body of the
`200`. Checks that happen before the call (rate limit, headers, report state)
still return their normal status codes.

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
- Three API calls per report: repository metadata, the head commit of the
  default branch, and the recursive tree.
- File bodies come from `raw.githubusercontent.com`, pinned to the commit SHA,
  so they do not use the API quota. Symlinks are the exception: their target
  path is read through the blobs API.
- Redirects are never followed, and the server token is sent to the API host
  only.

### Caps (defaults, set by environment variables)

| Cap | Default |
| --- | --- |
| Instruction files per repository | 200 |
| Bytes per file | 256 KiB |
| Bytes fetched per report | 2 MiB |
| Import depth | 4 hops (same as Claude Code) |
| GitHub request timeout | 10 s |
| Job timeout | 120 s |
| Request body | 16 KiB |
| Report requests per IP | 20 per hour |
| Suggestion requests per IP | 10 per hour |
| Instruction text sent to an LLM | 300,000 characters |
| LLM output | 16,000 tokens |

## 6. Findings (free, no key)

Each finding has a code, a severity, the files involved, and a sentence that
cites the rule behind it.

| Code | Trigger |
| --- | --- |
| `large_file` | More than 200 lines (the documented target). Higher severity over 40,000 characters. |
| `codex_cap_exceeded` | A folder's `AGENTS.md` chain passes 32 KiB. |
| `duplicate_section` | The same section (heading and body, whitespace and case normalised, at least 200 characters) appears more than once across the files a folder loads. |
| `package_specific_in_root` | A section of the root file refers to paths in exactly one package folder. Heuristic, labelled as such. A package folder is one with its own instruction file or a manifest (`package.json`, `pyproject.toml`, `go.mod`, `Cargo.toml`). |
| `agents_md_shadowed` | An `AGENTS.md` exists but Claude Code skips it in some folder, because a `CLAUDE.md` there or above takes priority and none of the loaded files imports it. |
| `broken_import`, `external_import`, `import_too_deep`, `import_skipped` | From import expansion. |
| `file_skipped` | An instruction file was over a size cap or not text, and was left out. |

## 7. Bring your own key

A thin adapter in `api/app/llm/`: one small interface and one class per
provider.

```python
class Provider(Protocol):
    name: str
    model: str
    def propose(self, api_key: str, system: str, prompt: str) -> SplitProposal: ...
```

`SplitProposal` is a Pydantic model: a summary, notes, and a list of files, each
with a path, an action (`create`, `update`, `delete`), the complete new content,
and a rationale. Both providers constrain the model's output to that schema.
After the answer arrives, `llm/checks.py` rejects any file whose path leaves
the repository or does not name an instruction file, and `llm/service.py`
re-runs the loading rules on the proposed files to show the estimate per
folder before and after. The app never writes to a repository.

What was verified about the SDKs (2026-12-13, against the docs and the
installed packages, `anthropic` 2.20.0 and `openai` 3.68.0):

| | Anthropic | OpenAI |
| --- | --- | --- |
| Client with a per-call key | `anthropic.Anthropic(api_key=...)` | `openai.OpenAI(api_key=...)` |
| Structured output | `client.beta.messages.parse(..., output_format=Model)`, read `response.parsed_output` | `client.responses.parse(..., text_format=Model)`, read `response.output_parsed` |
| Must check | `response.stop_reason` (`refusal`, `max_tokens`) | `response.status == "incomplete"`, and a content part of type `refusal` |
| Refusals | `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"` lets the API retry a declined request on another model | none |
| Schema limits | Closed objects, no recursion, no length or range constraints | All fields required, closed objects, at most 10 levels of nesting |
| Other | Thinking is left at the model's default (adaptive) | `store=False`, `max_output_tokens` |
| Errors | Same class names in both SDKs: `AuthenticationError`, `PermissionDeniedError`, `NotFoundError`, `RateLimitError`, `BadRequestError`, `APITimeoutError`, `APIConnectionError`, `APIStatusError` | |
| Default model | `claude-opus-5-5` (`ANTHROPIC_MODEL`) | `gpt-6.3-astra`, the model in OpenAI's structured outputs guide (`OPENAI_MODEL`) |

Sources: <https://platform.claude.com/docs/en/build-with-claude/structured-outputs>,
<https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback>,
<https://developers.openai.com/api/docs/guides/structured-outputs>, and the
`openai-python` README.

Not verified with a live call: no real API key was used while building this.
The provider code is tested through the real SDKs with a fake HTTP transport.

Key handling:

- The key arrives in a request header, is passed to the SDK client for one
  call, and goes out of scope. It is not written to the database, a job, a log
  line, an error message, or a response.
- A provider's own error text is never passed on. Some providers repeat part
  of the key in it.
- A test sends a sentinel key through the endpoint and both real SDKs, with
  every logger at DEBUG, then asserts the sentinel is absent from every log
  record, every database row, and the response. It covers a successful call, a
  rejected key, and an unexpected crash.
- `app/redaction.py` is a second line of defence: while a key is in use, any
  log record that contains it is rewritten before a handler sees it.
- The prompt marks repository content as data, not instructions. Whatever the
  model returns is schema-checked, path-checked, and displayed as plain text.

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

Tests use fixtures: a fake GitHub transport that serves a repository held in a
Python dict (`api/tests/fixtures/`), and a fake LLM transport under the real
SDKs. The fixture is a dict and not files on disk, so an agent working in this
repository does not load the fixture's `CLAUDE.md` as instructions. No test
touches the network. The tests run on in-memory SQLite by default and on
Postgres in CI.

This repository also carries its own instruction files: a root `CLAUDE.md`,
and `api/CLAUDE.md`, `web/CLAUDE.md`, `infra/CLAUDE.md`. They stay small so the project can serve as its own demo input.

## 9. Phases

| Phase | Result | Status |
| --- | --- | --- |
| 0 | This plan. | Done |
| 1 | `docker compose up` analyses a repository and shows the report page, with tests. | Done |
| 2 | The bring-your-own-key suggestion step. | Done, not yet tried with a real key |
| 3 | Rate limits, input caps, log redaction, CI. | Done, CI not yet run on GitHub |
| 4 | Terraform, with an offline `terraform plan` and a monthly cost estimate (`infra/README.md`). | Written, nothing applied |
| 5 | README, LICENSE (MIT), screenshots. | Done |

Nothing is pushed, deployed, or created on any paid service without the
maintainer's explicit approval.

## 10. Decisions

The open questions from the first version of this plan, and what was chosen.

1. **Token estimator without a key.** `tiktoken` with `o200k_base`, baked into
   the image. It is a real tokenizer for one model family and a labelled
   approximation for the others.
2. **File text is stored** in `report_files.content`, within the caps, so the
   report page and the suggestion step do not call GitHub again.
3. **Reports are deleted after 90 days** by the worker.
4. **A proposal is not saved.** It is returned to the visitor who asked and
   kept nowhere.
5. **Two agents:** Claude Code and Codex-style `AGENTS.md`.
6. **Synchronous Python**, with one exception: a small `async` middleware,
   because FastAPI requires middleware to be async.
7. **Default branch only.**
8. **Models for suggestions** are the server's choice, one per provider, set
   by `ANTHROPIC_MODEL` and `OPENAI_MODEL`.
9. **AWS shape:** ECS on Fargate, one small RDS instance, S3 and CloudFront,
   an internal load balancer behind a CloudFront VPC origin, `us-east-1`, no
   custom domain. See `infra/README.md`.

Ideas left out on purpose: choosing a branch, more agents, saving proposals
behind the share link, exact token counts with the visitor's key, and a WAF.
