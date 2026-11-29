# ArthAI web app

React 18 + TypeScript + Vite frontend for the ArthAI tax audit workbench. Plan: `../tax_audit_platform/docs/plans/FRONTEND_PLAN.md`;
API: `../tax_audit_platform/docs/plans/FRONTEND_API_CONTRACT.md`; deviations: `CONTRACT_NOTES.md`.

## Run

1. Backend (from `tax_audit_platform`, PowerShell):
   ```powershell
   $env:AUDIT_DATABASE_URL="postgresql+asyncpg://audit:audit@localhost:55432/arthai_dev"
   $env:AUDIT_DATABASE_URL_SYNC="postgresql+psycopg://audit:audit@localhost:55432/arthai_dev"
   .venv\Scripts\python scripts\dev_server.py
   ```
   A new database needs `alembic upgrade head` and `python scripts/seed_dev.py --fy 2025-26` first.
2. Frontend: `npm install` once, then `npm run dev` → http://localhost:5173 (the dev server proxies `/api` to port 8000).
3. Sign in with a seeded user's e-mail, e.g. `auditor@dev.local`.

## Scripts
`dev`, `build`, `preview`, `typecheck`, `lint` (eslint + raw-colour check + prettier), `test` (vitest),
`e2e` (Playwright against the running backend), `gen:api` (regenerate `src/api/schema.d.ts`).

## Themes
All colours and fonts live in one preset file per theme: `src/styles/themes/<preset>.css` plus `index.ts`.
Components only use semantic token classes (`bg-paper`, `text-ink`, `border-rule`…); `scripts/check-tokens.mjs`
fails the lint on any hex value or raw Tailwind colour outside `src/styles/themes`.

## Layout
`src/api` client, errors, types, query keys · `src/app` router, shell, providers, theme · `src/components`
ui primitives, data display, feedback, overlays · `src/features/<area>` pages and hooks · `src/lib` formatting,
enums, stages, gate fixes.
