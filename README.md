# AnvilGit — Agent-Native Git Forge (`v1.0.0`)

**English** | **Tiếng Việt**

> **AnvilGit** is an agent-native, self-hosted Git Forge engineered for high-velocity human + AI coding swarms: real pure-Python Git Smart HTTP (`git push` / `git clone`), Deterministic Agent Trails with AST assertion-tamper detection, Jujutsu-style persistent `Change-Id` stacked diffs (`MAX_STACK_DEPTH = 5`), `bors-ng` speculative merge queues with binary bisection, selective DAG CI (`stack-fast` vs `merge-queue`), multi-ecosystem package registry (PyPI / npm / OCI / Cargo), zero-egress SSRF-hardened mirrors & webhooks, SHA-256 hash-chained immutable audit logs, and a native **64-tool MCP Hub**.
>
> **AnvilGit** là nền tảng **Git Forge hướng tác nhân AI (Agent-Native Git Forge)** tự lưu trữ (self-hosted), tích hợp Git Smart HTTP thực (`git push`/`git clone`), hệ thống **Agent Trails** kiểm định diff bằng AST chống sửa gian lận assertion, stacked diffs giữ nguyên `Change-Id` khi rebase (tối đa `5` tầng), hàng đợi merge suy đoán (`bors-ng`) kèm chia đôi nhị phân tìm commit lỗi, CI DAG chọn lọc, kho gói đa hệ sinh thái, kiểm soát SSRF nghiêm ngặt, nhật ký kiểm toán bất biến chuỗi băm SHA-256 và **MCP Hub 64 công cụ**.

---

## Verified v1.0.0 Release Metrics / Chỉ số kiểm định v1.0.0

| Dimension / Hạng mục | Verified Result / Kết quả thực tế |
|---|---|
| **Monorepo Scale (`src/`)** | **1,322** directories · **6,380** source files (`1,327` dirs / `6,395` files repo-wide) |
| **Substantive Core Depth (`check_v2_depth.py`)** | **125** core files (`115` Python + `10` React/TS) · **78,569** LOC (`67,852` effective) · `AST_ERR=0`, `CROSS_DUP=0`, `INTRA_DUP=0`, `TS_CROSS_DUP=0` |
| **OpenAPI Specification (`docs/openapi.json`)** | **948** paths · **1,078** operations · `SHADOWED=0` · `PARITY=True` · `EXACT_EQUAL=True` · `0` duplicate operation warnings |
| **Database & Migrations** | **38** SQLAlchemy 2.0 ORM tables · Alembic round-trip `[0, 0, 0, 0]` (`upgrade head → downgrade base → upgrade head`) |
| **Native MCP Hub** | **64** live AnvilGit MCP tools (`/api/v2/mcp/tools`, `/search`, `/invoke`, `/resources`, `/validate-url`, `/rpc`) |
| **Security & Hardening** | `CORSMiddleware` outermost (`401`+ACAO on forged Bearer/`X-API-Key` across all 5 HTTP verbs) · `85/85` obfuscated SSRF vectors blocked (`400`) · `audit_logs` strict immutability (`403`) + SHA-256 tamper detection · OWASP CSV formula neutralization · `ruff=0` · `0` true High/Critical security findings |
| **Git Smart HTTP** | Real `git push` + `git clone` over live `uvicorn` + `git-http-backend` · `5/5` raw & encoded path traversal attempts blocked (`400`) · Zero `dulwich` dependency |
| **Automated Verification** | **438/438** `pytest` passed (backend + SDK + StepFlow + 64 bundles) · Frontend `tsc=0`, **22/22** `vitest` passed, `vite build=0` · **36/36** live FE↔BE DTO hydration parity · `0` `<aside>` · `0` external CDN |

---

## Architecture / Kiến trúc 5 gói (Langflow-Parity Monorepo)

```text
anvilgit/
├── src/
│   ├── backend/
│   │   ├── base/src/anvilgit_base/   # FastAPI app (port 8930), 38-table DB, Alembic, 6 pure-Python git_core engines,
│   │   │                             # 39 api/v1 routers, 9 api/v2 enterprise routers, 3 MCP modules, 8 engines,
│   │   │                             # 10 hardened helpers, 26 domain sub-packages, 33 services/*
│   │   └── tests/                    # Unit & live integration test suites
│   ├── lfx/src/anvilgit_lfx/         # Lightweight execution primitives (33 packages, 24 component categories, 5 deep helpers)
│   ├── bundles/                      # 64 curated provider & VCS/CI/AI bundles with catalog & tests
│   ├── sdk/src/anvilgit_sdk/         # Sync & async typed Python SDK (15 domain resources + 38 async resources)
│   ├── anvilgit-stepflow/            # DAG workflow engine & 6 domain StepFlow pipelines
│   └── frontend/                     # React 19 + TypeScript + Vite — "Forged Graphite & Signal Cobalt" IDE Workbench
├── docs/openapi.json                 # Canonical OpenAPI 3.1 contract (948 paths / 1,078 ops)
├── wireframe/                        # Reddit research, design system, IA flows & 5 standalone zero-CDN HTML screens
├── reference/SOURCES.md              # 12 cloned OSS forge/VCS/CI reference repositories (reference/repos/ gitignored)
├── pyproject.toml                    # uv workspace & pytest/ruff config
├── alembic.ini                       # SQLite/PostgreSQL Alembic migration config
└── LICENSE                           # Apache-2.0
```

### Anti-Clone UI Topology ("Forged Graphite & Signal Cobalt")
- **Layout**: `40px` Top Global Omni-Ribbon + Resizable Dual/Triple Split IDE Workbench + Collapsible Bottom Dock (`CI Stream`, `MCP Trace`, `Git Smart HTTP`, `Audit Chain`) + Right Slide-Over Trail Gate Drawer.
- **Strict Structural Invariants**: **Zero `<aside>` elements**, **zero 220px left navigation sidebar**, **zero external CDN links** (system & local monospace font stacks, crisp daylight paper `#F8F9FB` / `#FFFFFF` with Signal Cobalt `#1D4ED8`).
- **5 Domain-Native Workbench Views**:
  1. **Trails Workbench** — Live unified diff viewer, AST assertion-tamper jump (`]`/`[`), edit-radius scope telemetry, waiver approvals, OWASP CSV export.
  2. **Stacked Diffs & Speculative Merge Queue** — `MAX_STACK_DEPTH = 5` guard, `Change-Id` rebase cascade, `bors-ng` batch simulator, binary bisection DAG SVG.
  3. **Code Explorer & Commit-Bound Agent Memory** — Bare repo Smart HTTP clone bar (`http://127.0.0.1:8930/git/...`), file tree, signed commit ledger, Mermaid provenance graph, pre-receive hook guard simulator.
  4. **Selective DAG CI & Package Registry** — Kahn topological DAG graph, `stack-fast` vs `merge-queue` stage pruner, runner fleet headroom, PyPI / npm / OCI registry inspector.
  5. **MCP Hub & Security Console** — 64-tool interactive MCP playground, live obfuscated SSRF vector tester, repo mirrors & branch protections, Shannon-entropy secret probe, SHA-256 audit chain tamper verifier.

---

## Quickstart / Khởi chạy nhanh

### 1. Backend API & Git Smart HTTP (Port `8930`)
```bash
# Install workspace dependencies (Python >= 3.11)
uv sync --all-packages

# Apply Alembic database migrations
alembic -c alembic.ini upgrade head

# Start AnvilGit FastAPI + Git Smart HTTP server on http://127.0.0.1:8930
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
# Backend + SDK + StepFlow + 64 Bundles (438 tests)
pytest -p no:cacheprovider --import-mode=importlib src/backend/tests src/sdk/tests src/anvilgit-stepflow/tests src/bundles

# Static Lint
ruff check --no-cache --target-version py311 --select E,F,I,W --ignore E501 src

# Frontend Typecheck, Unit Tests (22 tests), and Production Build
cd src/frontend && npx tsc --noEmit && npx vitest run && npm run build
```

---

## Open-Source Reference Provenance / Nguồn tham khảo mã nguồn mở

Architectural patterns were studied from **12 real open-source repositories** discovered via [opensourcealternatives.to](https://www.opensourcealternatives.to/) and cataloged in [reference/SOURCES.md](reference/SOURCES.md) (`dulwich`, `gitea`, `forgejo`, `onedev`, `gogs`, `jj`, `gitbutler`, `woodpecker`, `soft-serve`, `heartwood`, `git-town`, `bors-ng`). Cloned reference trees under `reference/repos/` are strictly gitignored.

## License / Giấy phép

Source code is licensed under the **Apache License 2.0** — see [LICENSE](LICENSE).
