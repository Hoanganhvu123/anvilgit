# Contributing to AnvilGit

Thank you for contributing to **AnvilGit** — the open-source, self-hosted **GitHub for AI Agents** (`Apache-2.0`).

## Architecture Overview

AnvilGit is a 5-package monorepo:

- `src/backend/base/src/anvilgit_base/` — FastAPI server (`:8930`), SQLAlchemy 2.0 ORM (`60` tables), 3-step Alembic migrations (`0001 -> 0002 -> 0003`), pure-Python Git Smart HTTP & Git LFS engine, `61` v1 routers, `9` v2 enterprise hubs, `100` MCP tools, and `18` domain engines.
- `src/lfx/src/anvilgit_lfx/` — Lightweight workflow, graph, and component runtime (`33` packages).
- `src/sdk/src/anvilgit_sdk/` — Synchronous & asynchronous typed Python SDK (`25` domain resources).
- `src/anvilgit-stepflow/` — Deterministic DAG CI, Trail Gate, and speculative bisect pipeline engine.
- `src/bundles/` — `64` curated provider, VCS, CI, security, and sandbox bundles.
- `src/frontend/` — React 19 + TypeScript + Vite workbench (`9` editorial top-ribbon tabs, zero `<aside>`, zero external CDN links).

## Local Development Setup

### Prerequisites
- **Python**: `>= 3.11` (`3.12` recommended) + `uv` (`>= 0.4`) or `pip`
- **Node.js**: `>= 20.19` (`22 LTS` recommended)
- **Git**: `>= 2.40` (with `git-http-backend` available for Smart HTTP tests)

### Install & Run
```bash
# 1. Install workspace packages
uv sync --all-packages

# 2. Apply migrations (SQLite default or PostgreSQL via ANVILGIT_DATABASE_URL)
alembic -c alembic.ini upgrade head

# 3. Run FastAPI backend + Git Smart HTTP + Git LFS on :8930
uvicorn anvilgit_base.main:app --host 127.0.0.1 --port 8930 --reload

# 4. Run React 19 frontend on :5173
cd src/frontend
npm install
npm run dev
```

## Non-Negotiable Quality Gates

Every Pull Request must pass all checks before merge:

1. **Python Lint (`ruff = 0`)**:
   ```bash
   ruff check --no-cache --target-version py311 --select E,F,I,W --ignore E501 src
   ```
2. **Backend, SDK, StepFlow & Bundle Tests (`100% PASS`)**:
   ```bash
   pytest -p no:cacheprovider --import-mode=importlib src/backend/tests src/sdk/tests src/anvilgit-stepflow/tests src/bundles
   ```
3. **Alembic Reversibility**:
   Any ORM schema change requires a reversible Alembic migration under `src/backend/base/src/anvilgit_base/db/migrations/versions/` verified via `upgrade head -> downgrade -> upgrade head`.
4. **OpenAPI Contract Parity (`EXACT_EQUAL=True`)**:
   If you add or modify any FastAPI route or schema, re-export `docs/openapi.json` from `anvilgit_base.main.app.openapi()` and ensure zero shadowed routes, zero duplicate `operation_id`s, and zero trailing slashes on new collection routes.
5. **Security Invariants**:
   - Never use `shell=True` in subprocess calls.
   - All user-supplied outbound URLs (webhooks, mirrors, `.gitlab-ci.yml` `include:`, `.github/workflows` actions, MCP tools) MUST pass through AnvilGit's SSRF validator (`HTTP 400`).
   - All user-supplied regex patterns MUST pass ReDoS safety checks (`HTTP 400`).
   - `audit_logs` MUST remain strictly append-only (`PATCH`/`PUT`/`DELETE` return `HTTP 403`).
   - Keep `CORSMiddleware` registered outermost so `401` responses include CORS headers.
6. **Frontend Checks**:
   ```bash
   cd src/frontend && npx tsc --noEmit && npx vitest run && npm run build
   ```
   Preserve AnvilGit's zero-`<aside>`, zero-CDN visual invariants and ensure `src/lib/api.ts` stays in 1:1 parity with `docs/openapi.json`.

## Commit & PR Guidelines

- Use [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`).
- Keep PRs focused, include runnable regression tests, and never commit `.env`, `*.db`, `__pycache__`, `node_modules`, or `reference/repos/`.
- By submitting a contribution, you agree that your work is licensed under the **Apache License 2.0** ([LICENSE](LICENSE)).
