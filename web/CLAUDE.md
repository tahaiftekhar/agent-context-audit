# web

React, TypeScript and Vite. No UI library and no router library: the app has
two pages.

## Commands

Run from `web/`.

- `npm install` once.
- `npm run dev` starts the dev server on port 5173. It proxies `/api` to
  `http://localhost:8000`, so start the API first.
- `npm run build` type-checks, then builds into `dist/`. CI runs this.

## Conventions

- All API calls go through `src/api.ts` and use the relative path `/api`. Do
  not add an API base URL setting.
- The types in `src/api.ts` mirror `api/app/schemas.py`. Change both together.
- Every token number is shown through `tokens()` in `src/format.tsx`, which
  marks it as an estimate. Do not print a raw token count.
- Repository content is untrusted. Render it as text. Never use
  `dangerouslySetInnerHTML`.
- A visitor's LLM key lives in component state only. Never write it to
  `localStorage`, `sessionStorage`, a cookie, or the URL.
