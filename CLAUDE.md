# agent-context-audit

Web app that measures how much instruction text (`CLAUDE.md`, `AGENTS.md`) a
coding agent loads in each folder of a public GitHub repository. Read
`PLAN.md` first: it holds the verified loading rules, the data model, and the
phase the project is in.

## Layout

- `api/` Python: FastAPI, SQLAlchemy, Alembic, the worker.
- `web/` React, TypeScript, Vite.
- `infra/` Terraform.

Each package has its own `CLAUDE.md` with its commands and conventions. Keep
package details there, not here.

## Rules for every change

- This repository is public. No secrets, tokens, or personal details in any
  file or commit message. `.env` is ignored; update `.env.example` instead.
- A visitor's LLM key is used for one call and never stored or logged. Do not
  add logging near that code path without checking the redaction test.
- Tests use fixtures. No test calls GitHub or an LLM provider.
- The loading rules in `PLAN.md` section 2 come from official docs. Check the
  docs again before changing them, and update the date.
- Small commits with clear messages. Do not push, deploy, or run
  `terraform apply` without the maintainer's explicit approval.
