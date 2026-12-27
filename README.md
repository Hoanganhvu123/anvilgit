# AnvilGit `v3.0.0` — Open-Source GitHub for AI Agents

**English** | **Tiếng Việt**

[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-1D4ED8.svg)](LICENSE)
[![Release: v3.0.0](https://img.shields.io/badge/Release-v3.0.0-0F172A.svg)](https://github.com/Hoanganhvu123/anvilgit/releases/tag/v3.0.0)
[![OpenAPI 3.1](https://img.shields.io/badge/OpenAPI_3.1-1%2C405_Paths_%7C_1%2C605_Ops-059669.svg)](docs/openapi.json)
[![MCP Hub](https://img.shields.io/badge/MCP_Tools-100_Live_Tools-7C3AED.svg)](src/backend/base/src/anvilgit_base/api/mcp/tools.py)
[![Tests](https://img.shields.io/badge/Tests-482_Pytest_%2B_46_Vitest-16A34A.svg)](.github/workflows/ci.yml)

> **AnvilGit `v3.0.0`** is the **Open-Source GitHub for AI Agents** (`Apache-2.0`) — a self-hosted, agent-native Git forge unifying real **Git Smart HTTP** (`git push` / `git clone`), **Git LFS Batch API** & file locking FSM, **SSH Keys & `SSHSIG` verification**, **Pull Requests** with review quorum & Trail/Merge-Train cross-links, **`.github/workflows` Actions matrix compiler & dry-run runner**, **`.gitlab-ci.yml` DAG compiler**, **Agent Repo Cards** (`AGENTS.md` / `SKILL.md` / Model Card rubric grader), **Eval Leaderboard** (Wilson 95% CI & Pareto frontier), **Semantic AST Code Search** (ReDoS-guarded), **Deterministic Agent Trails** with AST assertion-tamper detection, Jujutsu-style `Change-Id` stacked diffs, `bors-ng` speculative merge queues + GitLab-parity Merge Trains, Issue Boards/Epics/Milestones, Wiki/Snippets/OCI & Helm Registry, **Duo Agent Flows**, SHA-256 hash-chained immutable audit logs, a **100-tool MCP Hub**, and **25 typed Python SDK resources**.
>
> **AnvilGit `v3.0.0`** là nền tảng **GitHub Mã Nguồn Mở dành cho AI Agents** (`Apache-2.0`) tự lưu trữ (self-hosted), hợp nhất đầy đủ **Git Smart HTTP thực** (`git push` / `git clone`), **Git LFS Batch API** & máy trạng thái khóa tệp (file locking FSM), quản trị **SSH Keys & chữ ký `SSHSIG`**, **Pull Requests** kèm review quorum và liên kết chéo Agent Trails / Merge Trains, trình biên dịch **`.github/workflows` Actions matrix & dry-run** song song với **`.gitlab-ci.yml` DAG**, chấm điểm **Agent Repo Cards** (`AGENTS.md` / `SKILL.md`), **Bảng xếp hạng Eval Leaderboard** (khoảng tin cậy Wilson 95% & biên Pareto), **Tìm kiếm mã ngữ nghĩa AST** (chống ReDoS), **Agent Trails** kiểm định diff bằng AST chống gian lận assertion, stacked diffs giữ nguyên `Change-Id`, hàng đợi merge suy đoán + **Merge Trains**, Issue Boards/Epics/Milestones, Wiki/Snippets/Kho OCI & Helm, **Duo Agent Flows**, nhật ký kiểm toán bất biến chuỗi băm SHA-256, **MCP Hub 100 công cụ** và **25 tài nguyên Python SDK định kiểu chặt**.

---

## Release Evolution / Lộ trình nâng cấp (`v1.0.0 -> v2.0.0 -> v3.0.0`)

| Release | Theme / Trọng tâm | ORM Tables | v1 Routers | v2 Hubs | Engines | MCP Tools | SDK Resources | UI Tabs | OpenAPI Paths / Ops |
|---|---|---|---|---|---|---|---|---|---|
| **`v1.0.0`** | **Agent-Native Git Forge** — Pure-Python Git Smart HTTP, Agent Trails & AST Tamper Gate, Stacked Diffs (`Change-Id`), Speculative Merge Queue & Bisect, Selective DAG CI, Packages, Mirrors, Immutable Audit Chain | `38` | `39` | `7` | `8` | `64` | `16` | `5` | `876` / `998` |
| **`v2.0.0`** | **GitLab-Parity + Duo Flows** — Merge Trains (`refs/merge-requests/.../train-*`), `.gitlab-ci.yml` DAG Compiler (SSRF-guarded `include:`), Issue Boards (WIP caps) / Epics / Milestones (burndown), Wiki / Snippets / OCI & Helm Registry, 6-Stage Duo Agent Flow Runner | `48` | `49` | `8` | `12` | `80` | `20` | `6` | `1,154` / `1,315` |
| **`v3.0.0`** | **Public Open-Source GitHub for AI Agents** — Pull Requests & Quorum, Stars/Forks/Releases/Discussions, **Git LFS Batch API** & Locks, SSH Keys/`SSHSIG`, **`.github/workflows` Matrix Compiler & Dry-Run**, **Agent Repo Cards** (`AGENTS.md`/`SKILL.md`), **Eval Leaderboard**, **Semantic AST Code Search**, Docker Compose + PostgreSQL + MinIO LFS + CI | **`60`** | **`61`** | **`9`** | **`18`** | **`100`** | **`25`** | **`9`** | **`1,405`** / **`1,605`** |

---

## Verified v3.0.0 Audit Scoreboard / Bảng kiểm định độc lập v3.0.0

| Dimension / Hạng mục | Verified Result / Kết quả kiểm chứng thực tế |
|---|---|
| **Monorepo Scale (`src/` & Repo)** | **`1,340`** dirs · **`6,495`** source files in `src/` (**`1,349`** dirs · **`6,518`** files repo-wide, excl. gitignored `reference/repos/`) |
| **Substantive Core Depth (`check_v2_depth.py`)** | **`168`** core files (`153` Python + `15` React/TS) · **`108,746`** LOC (`94,509` effective) · `AST_ERR=0`, `CROSS_DUP=0`, `INTRA_DUP=0`, `TS_CROSS_DUP=0`, `FAILURES=0` |
| **OpenAPI 3.1 Contract (`docs/openapi.json`)** | **`1,405`** paths · **`1,605`** operations · `info.version="3.0.0"` · `SHADOWED=0` · `PARITY=True` · `EXACT_EQUAL=True` · `DUP_OP_WARNINGS=0` |
| **Database & Reversible Migrations** | **`60`** SQLAlchemy 2.0 ORM tables (`38` core + `10` GitLab + `12` GitHub-for-AI) · Alembic 3-step round-trip verified: **`60 -> 48 -> 38 -> 0 -> 60`** (`0003_github_ai_hub_v3`) |
| **Real Git Smart HTTP + Git LFS Batch API** | Live `uvicorn` + `git-http-backend`: real `git clone` -> commit -> `git push` -> verify `git clone` PASS · Full Git LFS Batch `upload` -> `PUT` -> `verify` -> `download` byte-exact SHA-256 PASS · LFS Lock acquire (`201`) -> conflict (`409`) -> verify -> unlock (`200`) PASS · **`6/6`** raw/encoded traversal & bad-OID probes blocked (`400`) |
| **Security & Hardening** | `CORSMiddleware` outermost (**`10/10`** `401`+ACAO across `GET`/`POST`/`PUT`/`PATCH`/`DELETE` for forged Bearer & `X-API-Key`) · **`110/110`** SSRF vectors blocked (`400`) across v1, v2, MCP, `.gitlab-ci.yml` & `.github/workflows` · **`8/8`** ReDoS probes blocked (`400`) on Semantic Code Search · `audit_logs` strict immutability (`PATCH`/`PUT`/`DELETE` = **`403`**) + SHA-256 tamper detection · `ruff=0` · `0` `shell=True` · `0` true High/Critical security findings |
| **Automated Test Suites & FE↔BE Parity** | **`482/482`** `pytest` passed (backend + SDK + StepFlow + 64 bundles) · Frontend `tsc=0`, **`46/46`** `vitest` passed, `vite build=0` · **`96/96`** `anvilApi` calls verified (`MISSING=0`, `BAD_METHOD=0`, `TRAILING_SLASH=0`, `59/59` live GETs `200`, `0` `307` redirects, `0` DTO mismatches) · `0` `<aside>` · `0` external CDN |

---

## Architecture / Kiến trúc hệ thống (5-Package Monorepo)

```mermaid
flowchart LR
    UI["React 19 Editorial Workbench\n9 Top-Ribbon Tabs · Zero <aside> · Zero CDN"] -->|REST / JSON| API["FastAPI Server (:8930)\n61 v1 Routers · 9 v2 Hubs · Outermost CORS"]
    GIT["git CLI & git-lfs Client"] -->|Smart HTTP + LFS Batch| PROTOCOL["Git Smart HTTP Bridge & Git LFS Engine\ngit-http-backend + SHA-256 Chunk Store + Lock FSM"]
    AGENTS["AI Coding Agents\nClaude / Codex / OpenHands / Cursor"] -->|JSON-RPC / REST| MCP["Native 100-Tool MCP Hub\n/api/v2/mcp/*"]
    SDK["Typed Python SDK\n25 Sync & Async Resources"] -->|httpx| API
    PROTOCOL --> API
    MCP --> ENG["18 Domain Engines\nTrail Gate · Merge Train · GHA & GitLab CI DAG\nSemantic AST Search · Agent Cards · SSH · LFS"]
    API --> ENG
    ENG --> DB["SQLAlchemy 2.0 (60 Tables)\nSQLite / PostgreSQL 16 + Alembic 0001..0003"]
    PROTOCOL --> STORE["Bare Git Storage & MinIO S3-Compatible LFS"]
```

```text
anvilgit/
├── src/
│   ├── backend/
│   │   ├── base/src/anvilgit_base/   # FastAPI (:8930), 60-table ORM (models.py + models_gitlab.py + models_github_ai.py),
│   │   │                             # 3-step Alembic (0001..0003), 6 git_core engines, 8 Git LFS HTTP routes,
│   │   │                             # 61 api/v1 routers, 9 api/v2 hubs, 100 MCP tools, 18 domain engines
│   │   └── tests/                    # Backend unit & live integration tests
│   ├── lfx/src/anvilgit_lfx/         # Lightweight execution primitives (33 packages, 24 component categories)
│   ├── bundles/                      # 64 curated provider & VCS/CI/AI/sandbox bundles
│   ├── sdk/src/anvilgit_sdk/         # Sync & async typed Python SDK (25 domain resources)
│   ├── anvilgit-stepflow/            # Deterministic DAG workflow engine & StepFlow pipelines
│   └── frontend/                     # React 19 + TypeScript + Vite — "Forged Graphite & Signal Cobalt" Workbench
├── docs/openapi.json                 # Canonical OpenAPI 3.1 contract (v3.0.0 · 1,405 paths / 1,605 ops)
├── wireframe/                        # Market research, design system, IA flows & 5 standalone zero-CDN HTML screens
├── reference/SOURCES.md              # 15 cloned OSS reference repositories (reference/repos/ strictly gitignored)
├── Dockerfile                        # Multi-stage Node 22 + Python 3.12 production container with git-http-backend
├── docker-compose.yml                # FastAPI (:8930) + PostgreSQL 16 + MinIO S3-compatible LFS + healthchecks
├── .github/workflows/ci.yml          # Ruff + Alembic round-trip + Pytest + OpenAPI drift + FE build + Docker CI
├── CONTRIBUTING.md · SECURITY.md · CODE_OF_CONDUCT.md · LICENSE (Apache-2.0)
```

### 9 Editorial Top-Ribbon Workbench Views (Anti-Clone UI)
- **Layout**: `40px` Top Global Omni-Ribbon + Resizable Multi-Pane IDE Workbench + Collapsible Bottom Dock (`CI Stream`, `MCP Trace`, `Git Smart HTTP`, `Audit Chain`) + Right Slide-Over Trail Gate Drawer — strictly **zero `<aside>`** and **zero external CDN links**.
1. **Explore & AI Hub** (`g e`) — Trending AI repos, Star/Fork actions, `AGENTS.md`/`SKILL.md` Agent Card Rubric Grader (`A+`..`F`), Eval Leaderboard with Pareto scatter SVG, and ReDoS-guarded Semantic AST Code Search.
2. **Code & Memory** — Bare repo Smart HTTP clone bar, file tree, signed commits, commit-bound agent memory provenance graph, pre-receive hook simulator.
3. **PRs & Actions** (`g r`) — GitHub-style Pull Requests with review quorum & Agent Trail / Merge Train cross-links, `.github/workflows` matrix compiler & SSRF-guarded dry-run launcher, SemVer Releases, and Q&A Discussions.
4. **Trails** — Live unified diff viewer, AST assertion-tamper jump (`]`/`[`), edit-radius telemetry, review waivers, OWASP CSV export.
5. **Queue & Stacks** — `MAX_STACK_DEPTH = 5` guard, Jujutsu `Change-Id` rebase cascade, `bors-ng` speculative merge batch simulator & binary bisection DAG.
6. **LFS & SSH** (`g f`) — Git LFS v1 pointer inspector, SHA-256 object registry, File Lock FSM (`acquire`/`409`/`release`/`force-unlock`), SSH `ssh-ed25519` fingerprint manager, and HTTPS / `git@anvilgit:org/repo.git` / CLI clone switcher.
7. **CI & Registry** — Selective DAG CI (`stack-fast` vs `merge-queue`), runner fleet headroom, PyPI / npm / OCI package registry.
8. **GitLab & Duo** (`g l`) — Kanban Issue Boards with WIP caps, Epics rollup & Milestone burndown SVG, `.gitlab-ci.yml` DAG linter, Merge Trains, Wiki/Snippets/OCI & Helm Registry, and 6-stage Duo Agent Flow runner.
9. **MCP & Security** — Interactive 100-tool MCP playground, SSRF vector tester, mirrors & branch protections, secret scan probe, and SHA-256 audit chain verifier.

---

## Quickstart / Khởi chạy nhanh

### Option A: Docker Compose (Recommended Production Stack — FastAPI `:8930` + PostgreSQL 16 + MinIO LFS)
```bash
# Clone and launch AnvilGit v3.0.0 with PostgreSQL 16 & MinIO S3-compatible LFS
git clone https://github.com/Hoanganhvu123/anvilgit.git
cd anvilgit
cp .env.example .env
# Edit .env to set a strong ANVILGIT_JWT_SECRET and DB/MinIO credentials
docker compose up -d --build

# Verify health, OpenAPI & MinIO console
curl http://127.0.0.1:8930/health
# API & Swagger: http://127.0.0.1:8930/docs
# MinIO Console: http://127.0.0.1:9001
```

### Option B: Local Python & Node Development / Chạy trực tiếp trên máy cục bộ
```bash
# 1. Backend API + Real Git Smart HTTP + Git LFS (:8930)
uv sync --all-packages
alembic -c alembic.ini upgrade head
ANVILGIT_SEED_ON_STARTUP=true uvicorn anvilgit_base.main:app --host 127.0.0.1 --port 8930 --reload

# 2. Frontend React 19 Workbench (:5173 -> proxies /api, /git, /health to :8930)
cd src/frontend
npm install
npm run dev
```

### Option C: Typed Python SDK (25 Sync & Async Resources)
```python
from anvilgit_sdk import AnvilGitClient

with AnvilGitClient(base_url="http://127.0.0.1:8930") as client:
    prs = client.pull_requests.list()
    grade = client.eval_hub.grade_agent_card(agents_md="# AGENTS.md\n## Architecture\n## Testing\n")
    lfs_ptr = client.lfs.build_pointer(oid="a" * 64, size_bytes=4096)
    dag = client.github_actions.lint(raw_yaml="name: CI\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n")
```

### Run All Verification Suites / Chạy toàn bộ bộ kiểm thử
```bash
# Static Lint (ruff=0)
ruff check --no-cache --target-version py311 --select E,F,I,W --ignore E501 src

# Full Backend + SDK + StepFlow + 64 Bundles (482 tests)
pytest -p no:cacheprovider --import-mode=importlib src/backend/tests src/sdk/tests src/anvilgit-stepflow/tests src/bundles

# Frontend Typecheck, Vitest (46 tests), and Production Build
cd src/frontend && npx tsc --noEmit && npx vitest run && npm run build
```

---

## Open-Source Reference Provenance / Nguồn tham khảo mã nguồn mở

Architectural patterns and protocols were studied from **15 real open-source repositories** discovered via [opensourcealternatives.to](https://www.opensourcealternatives.to/) and cataloged with commit SHAs and licenses in [reference/SOURCES.md](reference/SOURCES.md): `dulwich`, `gitea`, `forgejo`, `onedev`, `gogs`, `jj`, `gitbutler`, `woodpecker`, `soft-serve`, `heartwood`, `git-town`, `bors-ng`, `gitlabhq`, `git-lfs`, and `act`. Cloned reference trees under `reference/repos/` are strictly gitignored and never shipped in this repository.

## Contributing, Security & License / Đóng góp, Bảo mật & Giấy phép

- **Contributing**: See [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
- **Security**: See [SECURITY.md](SECURITY.md) for vulnerability reporting and security guarantees.
- **License**: Licensed under the **Apache License 2.0** — see [LICENSE](LICENSE).
