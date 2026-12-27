# AnvilGit — Agent-Native GitLab-Parity Git Forge (`v2.0.0`)

**English** | **Tiếng Việt**

> **AnvilGit `v2.0.0`** is an agent-native, self-hosted **GitLab-parity Git Forge** engineered for high-velocity human + AI coding swarms: real pure-Python Git Smart HTTP (`git push` / `git clone`), Deterministic Agent Trails with AST assertion-tamper detection, Jujutsu-style persistent `Change-Id` stacked diffs (`MAX_STACK_DEPTH = 5`), `bors-ng` speculative merge queues + **GitLab-parity Merge Trains** (`refs/merge-requests/.../train-*` speculative SHA chains & cascade rebase), zero-dependency **`.gitlab-ci.yml` DAG Compiler** (`stages`, `needs`, `extends`, `rules`, `parallel:matrix`, SSRF-guarded remote `include:`), **Issue Boards / Epics / Milestones** (WIP caps, Decimal rollup, burndown, blocker cycle checks, AI auto-triage), **Wiki / Code Snippets / OCI & Helm Registry**, **Duo Agent Flow Runner** (`Issue → Plan → Worktree → Patch → Trail Gate → Merge Train` with Decimal budget/token/step circuit breakers), SHA-256 hash-chained immutable audit logs, and a native **80-tool MCP Hub**.
>
> **AnvilGit `v2.0.0`** là nền tảng **Git Forge tương đương GitLab hướng tác nhân AI (Agent-Native GitLab-Parity Git Forge)** tự lưu trữ (self-hosted), tích hợp Git Smart HTTP thực (`git push`/`git clone`), hệ thống **Agent Trails** kiểm định diff bằng AST chống sửa gian lận assertion, stacked diffs giữ nguyên `Change-Id` khi rebase (tối đa `5` tầng), hàng đợi merge suy đoán (`bors-ng`) kèm **Merge Trains** (`refs/merge-requests/.../train-*` chuỗi SHA suy đoán & cascade rebase), trình biên dịch **`.gitlab-ci.yml` DAG** không phụ thuộc ngoài (`stages`, `needs`, `extends`, `rules`, `parallel:matrix`, chống SSRF `400` cho remote `include:`), quản trị **Issue Boards / Epics / Milestones** (giới hạn WIP, rollup Decimal, burndown, phát hiện vòng lặp blocker, tự phân loại AI), **Wiki / Code Snippets / Kho OCI & Helm**, **Duo Agent Flow Runner** (`Issue → Plan → Worktree → Patch → Trail Gate → Merge Train` kèm cầu chì ngân sách/token/bước), nhật ký kiểm toán bất biến chuỗi băm SHA-256 và **MCP Hub 80 công cụ**.

---

## Verified v2.0.0 Release Metrics / Chỉ số kiểm định v2.0.0

| Dimension / Hạng mục | Verified Result / Kết quả thực tế |
|---|---|
| **Monorepo Scale (`src/`)** | **1,339** directories · **6,451** source files (`1,346` dirs / `6,467` files repo-wide) |
| **Substantive Core Depth (`check_v2_depth.py`)** | **151** core files (`139` Python + `12` React/TS) · **96,422** LOC (`83,352` effective) · `AST_ERR=0`, `CROSS_DUP=0`, `INTRA_DUP=0`, `TS_CROSS_DUP=0` |
| **OpenAPI Specification (`docs/openapi.json`)** | **1,154** paths · **1,315** operations · `version=2.0.0` · `SHADOWED=0` · `PARITY=True` · `EXACT_EQUAL=True` · `0` duplicate operation warnings |
| **Database & Migrations** | **48** SQLAlchemy 2.0 ORM tables (`38` core + `10` GitLab-parity) · Alembic 2-step round-trip verified (`0001 (38) → 0002 (48) → 0001 (38) → base (0) → head (48)` + `alembic_version`) |
| **API & Python SDK Surface** | **49** `api/v1` domain routers · **8** `api/v2` enterprise hubs (incl. `/api/v2/gitlab`) · **12** domain engines · **20** synchronous + async typed SDK resources |
| **Native MCP Hub** | **80** live AnvilGit MCP tools (`64` forge + `16` GitLab-parity & Duo Flow tools) across `/api/v2/mcp/tools`, `/search`, `/invoke`, `/resources`, `/validate-url`, `/rpc` |
| **Security & Hardening** | `CORSMiddleware` outermost (`401`+ACAO on forged Bearer/`X-API-Key` across all 5 HTTP verbs) · **160/160** SSRF vectors blocked (`400`) across v1, v2, MCP & `.gitlab-ci.yml` remote `include:` · `audit_logs` strict immutability (`403`) + SHA-256 tamper detection · OWASP CSV formula neutralization · `ruff=0` · `0` true High/Critical security findings |
| **Git Smart HTTP** | Real `git push` + `git clone` over live `uvicorn` + `git-http-backend` · `5/5` raw & encoded path traversal attempts blocked (`400`) · Zero `dulwich` dependency |
| **Automated Verification** | **467/467** `pytest` passed (backend + SDK + StepFlow + 64 bundles) · Frontend `tsc=0`, **32/32** `vitest` passed, `vite build=0` · `0` FE↔BE endpoint/DTO mismatches · `0` `307` redirects · `0` `<aside>` · `0` external CDN |

---

## Architecture / Kiến trúc 5 gói (Langflow-Parity Monorepo)

```text
anvilgit/
├── src/
│   ├── backend/
│   │   ├── base/src/anvilgit_base/   # FastAPI app (port 8930), 48-table DB (models.py + models_gitlab.py),
│   │   │                             # 2-step Alembic (0001 + 0002), 6 pure-Python git_core engines,
│   │   │                             # 49 api/v1 routers, 8 api/v2 enterprise hubs, 3 MCP modules (80 tools),
│   │   │                             # 12 domain engines, 10 hardened helpers, 26 sub-packages, 33 services/*
│   │   └── tests/                    # Unit & live integration test suites (467 tests)
│   ├── lfx/src/anvilgit_lfx/         # Lightweight execution primitives (33 packages, 24 component categories, 5 deep helpers)
│   ├── bundles/                      # 64 curated provider & VCS/CI/AI bundles with catalog & tests
│   ├── sdk/src/anvilgit_sdk/         # Sync & async typed Python SDK (20 domain resources, zero trailing slashes)
│   ├── anvilgit-stepflow/            # DAG workflow engine & 6 domain StepFlow pipelines
│   └── frontend/                     # React 19 + TypeScript + Vite — "Forged Graphite & Signal Cobalt" IDE Workbench
├── docs/openapi.json                 # Canonical OpenAPI 3.1 contract (v2.0.0 · 1,154 paths / 1,315 ops)
├── wireframe/                        # Reddit research, design system, IA flows & 5 standalone zero-CDN HTML screens
├── reference/SOURCES.md              # 13 cloned OSS forge/VCS/CI reference repositories incl. gitlabhq (gitignored)
├── pyproject.toml                    # uv workspace & pytest/ruff config (v2.0.0)
├── alembic.ini                       # SQLite/PostgreSQL Alembic migration config
└── LICENSE                           # Apache-2.0
```

### Anti-Clone UI Topology ("Forged Graphite & Signal Cobalt")
- **Layout**: `40px` Top Global Omni-Ribbon + Resizable Dual/Triple Split IDE Workbench + Collapsible Bottom Dock (`CI Stream`, `MCP Trace`, `Git Smart HTTP`, `Audit Chain`) + Right Slide-Over Trail Gate Drawer.
- **Strict Structural Invariants**: **Zero `<aside>` elements**, **zero 220px left navigation sidebar**, **zero external CDN links** (system & local monospace font stacks, crisp daylight paper `#F8F9FB` / `#FFFFFF` with Signal Cobalt `#1D4ED8`).
- **6 Domain-Native Workbench Views**:
  1. **Trails Workbench** — Live unified diff viewer, AST assertion-tamper jump (`]`/`[`), edit-radius scope telemetry, waiver approvals, OWASP CSV export.
  2. **Stacked Diffs & Speculative Merge Queue** — `MAX_STACK_DEPTH = 5` guard, `Change-Id` rebase cascade, `bors-ng` batch simulator, binary bisection DAG SVG.
  3. **Code Explorer & Commit-Bound Agent Memory** — Bare repo Smart HTTP clone bar (`http://127.0.0.1:8930/git/...`), file tree, signed commit ledger, Mermaid provenance graph, pre-receive hook guard simulator.
  4. **Selective DAG CI & Package Registry** — Kahn topological DAG graph, `stack-fast` vs `merge-queue` stage pruner, runner fleet headroom, PyPI / npm / OCI registry inspector.
  5. **MCP Hub & Security Console** — 80-tool interactive MCP playground, live obfuscated SSRF vector tester, repo mirrors & branch protections, Shannon-entropy secret probe, SHA-256 audit chain tamper verifier.
  6. **GitLab & Duo** (`g l` shortcut) — Issue Board Kanban with WIP limit warnings & override, Epics rollup & Milestone burndown SVG, live `.gitlab-ci.yml` DAG linter & SSRF remote `include:` tester, Merge Train speculative queue (`refs/merge-requests/.../train-*`) with cascade eject/advance, Wiki canonical slugs / Code Snippets / OCI & Helm Registry, and 6-stage Duo Agent Flow runner with budget/token/step circuit-breaker bars.

---

## Quickstart / Khởi chạy nhanh

### 1. Backend API & Git Smart HTTP (Port `8930`)
```bash
# Install workspace dependencies (Python >= 3.11)
uv sync --all-packages

# Apply Alembic database migrations (0001_initial_schema -> 0002_gitlab_parity_v2)
alembic -c alembic.ini upgrade head

# Start AnvilGit v2.0.0 FastAPI + Git Smart HTTP server on http://127.0.0.1:8930
uvicorn anvilgit_base.main:app --host 127.0.0.1 --port 8930 --reload
```

### 2. Frontend Workbench UI (Port `5173` → proxies `/api`, `/git`, `/health` to `8930`)
```bash
cd src/frontend
npm install
npm run dev
```

### 3. Run Verification Suites / Chạy bộ kiểm thử
```bash
# Backend + SDK + StepFlow + 64 Bundles (467 tests)
pytest -p no:cacheprovider --import-mode=importlib src/backend/tests src/sdk/tests src/anvilgit-stepflow/tests src/bundles

# Static Lint
ruff check --no-cache --target-version py311 --select E,F,I,W --ignore E501 src

# Frontend Typecheck, Unit Tests (32 tests), and Production Build
cd src/frontend && npx tsc --noEmit && npx vitest run && npm run build
```

---

## Open-Source Reference Provenance / Nguồn tham khảo mã nguồn mở

Architectural patterns were studied from **13 real open-source repositories** discovered via [opensourcealternatives.to](https://www.opensourcealternatives.to/) and cataloged in [reference/SOURCES.md](reference/SOURCES.md) (`dulwich`, `gitea`, `forgejo`, `onedev`, `gogs`, `jj`, `gitbutler`, `woodpecker`, `soft-serve`, `heartwood`, `git-town`, `bors-ng`, `gitlabhq`). Cloned reference trees under `reference/repos/` are strictly gitignored.

## License / Giấy phép

Source code is licensed under the **Apache License 2.0** — see [LICENSE](LICENSE).
