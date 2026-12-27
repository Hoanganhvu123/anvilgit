<div align="center">

# AnvilGit

**The Open-Source, Agent-Native GitHub & GitLab Alternative for AI Coding Agents**

Self-hosted Git Smart HTTP · Git LFS & Locks · Pull Requests · GitHub Actions · GitLab Merge Trains & Duo · Deterministic Agent Trails · 100-Tool MCP Hub · 25-Resource Python SDK

<p>
  <a href="https://github.com/Hoanganhvu123/anvilgit/releases/tag/v3.0.0"><img src="https://img.shields.io/badge/Release-v3.0.0-0F172A.svg" alt="Release v3.0.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-1D4ED8.svg" alt="License Apache-2.0" /></a>
  <a href="docs/openapi.json"><img src="https://img.shields.io/badge/OpenAPI_3.1-1%2C405_Paths_%7C_1%2C605_Ops-059669.svg" alt="OpenAPI 3.1" /></a>
  <a href="src/backend/base/src/anvilgit_base/api/mcp/tools.py"><img src="https://img.shields.io/badge/MCP_Hub-100_Tools-7C3AED.svg" alt="100 MCP Tools" /></a>
  <a href=".github/workflows/ci.yml"><img src="https://img.shields.io/badge/Tests-528_Passing-16A34A.svg" alt="528 Tests Passing" /></a>
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776AB.svg" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/React-19-61DAFB.svg" alt="React 19" />
</p>

<p>
  <a href="#product-tour">Screenshots</a> ·
  <a href="#key-features">Features</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#quickstart">Quickstart</a> ·
  <a href="#python-sdk">Python SDK</a> ·
  <a href="#mcp-hub">MCP Hub</a> ·
  <a href="#tiếng-việt">Tiếng Việt</a>
</p>

</div>

---

![AnvilGit Explore & AI Hub](docs/screenshots/01-explore-ai-hub.png)

---

## Why AnvilGit?

Traditional Git forges treat AI coding agents like human developers clicking buttons in a browser. **AnvilGit `v3.0.0`** (`Apache-2.0`) is built from the ground up so **human teams and autonomous AI agents** (Claude Code, Codex, OpenHands, Cursor) collaborate safely on real Git repositories:

- **Stop silent test tampering.** Every agent patch runs through **Deterministic Agent Trails** with an AST assertion-tamper gate that flags weakened or deleted assertions (`assert res == 108.0 → assert True`) before code ever touches your merge queue.
- **Unify GitHub & GitLab workflows in one self-hosted forge.** Pull Requests, Stars/Forks/Releases/Discussions, `.github/workflows` matrix builds, **Git LFS Batch API** with file locks, SSH keys/`SSHSIG` verification, **and** GitLab-parity Merge Trains, Kanban Issue Boards (with WIP caps), Epics/Milestones, Wiki/Snippets/OCI & Helm Registry, and 6-stage Duo Agent Flows.
- **Give agents first-class protocol access.** Native **100-Tool MCP Hub**, **25 typed sync/async Python SDK resources**, **1,405 OpenAPI 3.1 paths**, and real **Git Smart HTTP** (`git clone` / `git push`) out of the box.
- **Hardened by default.** Outermost CORS enforcement, SSRF-guarded CI/webhook URLs, ReDoS-guarded Semantic AST Code Search, strict path-traversal guards on Git/LFS storage, and SHA-256 hash-chained immutable audit logs (`PATCH`/`PUT`/`DELETE` blocked with `403`).

---

## Product Tour

All screenshots below are captured directly from a live `AnvilGit v3.0.0` instance running FastAPI (`:8930`) + React 19 Workbench (`:5173`) with seeded demo repositories.

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/03-trails-diff-gate.png" alt="Agent Trails and AST Tamper Gate" />
      <br />
      <strong>Agent Trails &amp; AST Tamper Gate</strong><br />
      Unified diff review, 4-axis eval rubric, edit-radius tracking, waiver workflow, and real-time assertion-tamper detection.
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/02-prs-github-actions.png" alt="Pull Requests, GitHub Actions and Community" />
      <br />
      <strong>Pull Requests, Actions &amp; Community</strong><br />
      Review quorum, check badges, direct Trail &amp; Merge Train cross-links, <code>.github/workflows</code> matrix runner, Releases &amp; Discussions.
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <img src="docs/screenshots/04-lfs-ssh-registry.png" alt="Git LFS, File Locks and SSH Keys" />
      <br />
      <strong>Git LFS, File Locks &amp; SSH Access</strong><br />
      Git LFS v1 pointer inspector, SHA-256 chunked storage verification, lock conflict FSM, SSH keys, and HTTPS/SSH clone switcher.
    </td>
    <td width="50%" align="center">
      <img src="docs/screenshots/05-gitlab-duo.png" alt="GitLab Suite and Duo Agent Flows" />
      <br />
      <strong>GitLab-Parity Suite &amp; Duo Flows</strong><br />
      Kanban Issue Boards with WIP caps, Epics &amp; Milestone burndown, <code>.gitlab-ci.yml</code> DAG linter, Merge Trains &amp; 6-stage Duo Flows.
    </td>
  </tr>
  <tr>
    <td colspan="2" align="center">
      <img src="docs/screenshots/06-mcp-security-100.png" alt="100-Tool MCP Hub and Security Console" width="96%" />
      <br />
      <strong>100-Tool MCP Hub &amp; Security Console</strong><br />
      Interactive JSON-RPC 2.0 playground for all 100 MCP tools, live SSRF URL guard probe, bidirectional mirrors, secret scan findings, HMAC webhook deliveries, and SHA-256 hash-chained audit log verifier.
    </td>
  </tr>
  <tr>
    <td colspan="2" align="center">
      <img src="docs/screenshots/07-mobile-workbench.png" alt="Responsive Mobile Workbench" width="320" />
      <br />
      <strong>Responsive Mobile Workbench (390×844)</strong><br />
      Clean single-column navigation for triaging Agent Trails, CI streams, and review queues on mobile.
    </td>
  </tr>
</table>

---

## Key Features

### Real Git Protocol & Large File Storage
- **Git Smart HTTP (`git clone` / `git push`)** backed by real `git-http-backend` with strict slug & traversal guards.
- **Git LFS Batch API & Transfer Routes** (`/info/lfs/objects/batch`, chunked local or MinIO/S3-compatible storage, SHA-256 verification).
- **LFS File Lock FSM** (`201` acquire → `409` conflict → `verify` → `unlock` / `force-unlock`) and expiry management.
- **SSH Keys & `SSHSIG`** parser (`ssh-ed25519`, `ssh-rsa`, `ecdsa-sha2-*`), fingerprint generator, restricted `authorized_keys` command builder, revocation, and rotation.

### GitHub-for-AI & GitLab-Parity Workflows
- **Explore & AI Hub**: Trending AI repositories ranked by star velocity, Star/Fork network management, **Agent Repo Card Grader** (`AGENTS.md` / `SKILL.md` / Model Cards scored `A+`..`F`), **Eval Leaderboard** (Wilson 95% CI & Pareto frontier), and **Semantic AST Code Search** with ReDoS protection.
- **Pull Requests & Actions**: Multi-reviewer quorum, draft/locked states, Trail & Merge Train cross-links, **`.github/workflows` matrix compiler** (`needs:` DAG, `strategy.matrix`, `if:` expression evaluator, dry-run executor), SemVer Releases with checksum manifests, and Q&A Discussions.
- **GitLab Suite**: Kanban **Issue Boards** (WIP caps & weights), Epics & Milestones with burndown, **`.gitlab-ci.yml` DAG linter**, **Merge Trains**, Wiki/Snippets/OCI & Helm Registry, and 6-stage **Duo Agent Flows**.

### Agent Governance & Security
- **Deterministic Agent Trails**: Diff eval scoring, AST assertion-tamper detection, collateral edit-radius classification, and explicit waiver approvals.
- **Stacked Diffs & Speculative Merge Queue**: Jujutsu-style `Change-Id` stack cascades (`MAX_STACK_DEPTH = 5`), `bors-ng` speculative batches, and automated binary bisection.
- **Defense in Depth**: Outermost `CORSMiddleware`, Bearer & `X-API-Key` auth, **SSRF blocking** across CI includes/actions/webhooks/MCP, **ReDoS blocking** on code search, high-entropy secret scanning, and **immutable SHA-256 hash-chained audit logs**.

---

## Architecture

AnvilGit ships as a modular **5-package monorepo** (`1,340` directories / `6,495` source files in `src/`):

```mermaid
flowchart LR
    UI["React 19 Workbench<br/>9 Top-Ribbon Views"] -->|REST / JSON| API["FastAPI Server (:8930)<br/>61 v1 Routers · 9 v2 Hubs"]
    GIT["git CLI & git-lfs"] -->|Smart HTTP + LFS Batch| PROTO["Git Smart HTTP & LFS Bridge<br/>git-http-backend + Lock FSM"]
    AGENTS["AI Coding Agents<br/>Claude · Codex · Cursor · OpenHands"] -->|JSON-RPC 2.0 / REST| MCP["100-Tool MCP Hub<br/>/api/v2/mcp/*"]
    SDK["Typed Python SDK<br/>25 Sync & Async Resources"] -->|httpx| API
    PROTO --> API
    MCP --> ENG["18 Domain Engines<br/>Trail Gate · Merge Train · GHA & GitLab CI DAG<br/>AST Search · Agent Cards · SSH · LFS"]
    API --> ENG
    ENG --> DB["SQLAlchemy 2.0 (60 Tables)<br/>SQLite / PostgreSQL 16 · Alembic 0001..0003"]
    PROTO --> STORE["Bare Git Storage & MinIO S3-Compatible LFS"]
```

```text
anvilgit/
├── src/
│   ├── backend/
│   │   ├── base/src/anvilgit_base/   # FastAPI (:8930), 60-table ORM, Alembic 0001..0003,
│   │   │                             # 61 v1 routers, 9 v2 hubs, 100 MCP tools, 18 engines, LFS HTTP
│   │   └── tests/                    # Backend unit & live integration tests
│   ├── lfx/src/anvilgit_lfx/         # Lightweight execution primitives (33 packages)
│   ├── bundles/                      # 64 curated VCS, CI, AI & sandbox provider bundles
│   ├── sdk/src/anvilgit_sdk/         # Typed sync & async Python SDK (25 resources)
│   ├── anvilgit-stepflow/            # Deterministic DAG workflow engine
│   └── frontend/                     # React 19 + TypeScript + Vite editorial workbench
├── docs/
│   ├── openapi.json                  # OpenAPI 3.1 contract (1,405 paths / 1,605 ops)
│   └── screenshots/                  # Live UI screenshots (desktop + mobile)
├── wireframe/                        # Research, design system, IA flows & 5 HTML mockups
├── reference/SOURCES.md              # 15 OSS reference repos (reference/repos/ is gitignored)
├── Dockerfile                        # Multi-stage Node 22 + Python 3.12 + git-http-backend
├── docker-compose.yml                # FastAPI (:8930) + PostgreSQL 16 + MinIO LFS
└── .github/workflows/ci.yml          # Lint, migrations, pytest, OpenAPI drift, FE & Docker CI
```

---

## Quickstart

### 1. Docker Compose (Recommended — FastAPI + PostgreSQL 16 + MinIO LFS)

```bash
git clone https://github.com/Hoanganhvu123/anvilgit.git
cd anvilgit
cp .env.example .env
# Update ANVILGIT_JWT_SECRET and DB/MinIO credentials in .env

docker compose up -d --build

# Verify services
curl http://127.0.0.1:8930/health
```

- **Workbench & API**: `http://127.0.0.1:8930`
- **Swagger / OpenAPI Docs**: `http://127.0.0.1:8930/docs`
- **MinIO LFS Console**: `http://127.0.0.1:9001`

### 2. Local Development (Python 3.12+ & Node 20+)

```bash
# Terminal 1 — Backend API + Git Smart HTTP + Git LFS (:8930)
uv sync --all-packages
alembic -c alembic.ini upgrade head
ANVILGIT_SEED_ON_STARTUP=true uvicorn anvilgit_base.main:app --host 127.0.0.1 --port 8930 --reload

# Terminal 2 — React 19 Workbench (:5173 proxies /api, /git, /health to :8930)
cd src/frontend
npm install
npm run dev
```

### 3. Real `git` & `git-lfs` Usage

```bash
# Standard Smart HTTP clone & push
git clone http://127.0.0.1:8930/git/anvil-labs/anvil-core.git
cd anvil-core

# Git LFS batch endpoint (auto-negotiated via /info/lfs)
git lfs track "*.safetensors"
git add .gitattributes && git commit -m "chore: track weights with LFS"
git push origin main
```

---

## Python SDK

AnvilGit ships a typed **sync and async Python SDK** with **25 domain resources**:

```python
from anvilgit_sdk import AnvilGitClient

with AnvilGitClient(base_url="http://127.0.0.1:8930") as client:
    # List open Pull Requests
    prs = client.pull_requests.list()

    # Grade AGENTS.md / SKILL.md readiness
    grade = client.eval_hub.grade_agent_card(
        agents_md="# AGENTS.md\n## Architecture\n## Testing\n"
    )

    # Generate a Git LFS v1 pointer
    pointer = client.lfs.build_pointer(oid="a" * 64, size_bytes=4096)

    # Lint & validate a .github/workflows YAML file (with SSRF guard)
    dag = client.github_actions.lint(
        raw_yaml="name: CI\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n"
    )
```

---

## MCP Hub

Connect any MCP-compatible AI coding agent to AnvilGit's **100-tool native MCP Hub** (`/api/v2/mcp/*`) covering Git, Pull Requests, Trails, Stacked Diffs, Merge Trains, GitHub Actions, GitLab CI, LFS, SSH Keys, Agent Cards, Eval Leaderboard, Mirrors, and Security Audits:

```json
{
  "mcpServers": {
    "anvilgit": {
      "url": "http://127.0.0.1:8930/api/v2/mcp",
      "headers": {
        "Authorization": "Bearer YOUR_ANVILGIT_API_KEY"
      }
    }
  }
}
```

---

## Platform Capabilities & Evolution

| Release | Focus | ORM Tables | v1 Routers | v2 Hubs | Domain Engines | MCP Tools | SDK Resources | UI Views | OpenAPI Paths / Ops |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`v1.0.0`** | Agent-Native Git Forge & Trails | 38 | 39 | 7 | 8 | 64 | 16 | 5 | 876 / 998 |
| **`v2.0.0`** | GitLab-Parity Suite & Duo Flows | 48 | 49 | 8 | 12 | 80 | 20 | 6 | 1,154 / 1,315 |
| **`v3.0.0`** | **Open-Source GitHub for AI Agents** | **60** | **61** | **9** | **18** | **100** | **25** | **9** | **1,405 / 1,605** |

### Running Tests

```bash
# Python lint
ruff check --no-cache --target-version py311 --select E,F,I,W --ignore E501 src

# Backend, SDK, StepFlow & Bundle tests (482 passing)
pytest -p no:cacheprovider --import-mode=importlib src/backend/tests src/sdk/tests src/anvilgit-stepflow/tests src/bundles

# Frontend typecheck, unit tests (46 passing) & production build
cd src/frontend && npx tsc --noEmit && npx vitest run && npm run build
```

---

## Tiếng Việt

**AnvilGit `v3.0.0`** là nền tảng **GitHub & GitLab mã nguồn mở dành riêng cho AI Coding Agents** (`Apache-2.0`), tự lưu trữ hoàn toàn (self-hosted):

- **Giao thức Git & LFS thực tế**: `git clone` / `git push` qua **Git Smart HTTP** (`git-http-backend`), **Git LFS Batch API** (lưu trữ phân mảnh cục bộ hoặc MinIO S3-compatible), **khóa tệp LFS FSM** và quản lý **SSH Keys / `SSHSIG`**.
- **Đầy đủ nghiệp vụ GitHub + GitLab**: **Explore & AI Hub** (chấm điểm `AGENTS.md`/`SKILL.md`, Eval Leaderboard, tìm kiếm mã ngữ nghĩa AST chống ReDoS), **Pull Requests** liên kết trực tiếp Agent Trails & Merge Trains, trình biên dịch **`.github/workflows` matrix & dry-run**, **Releases**, **Discussions**, **Issue Boards (WIP cap) / Epics / Milestones**, **`.gitlab-ci.yml` DAG**, **Wiki / Snippets / OCI & Helm Registry**, và **Duo Agent Flows 6 giai đoạn**.
- **Kiểm soát an toàn cho AI Agent**: **Agent Trails** kiểm định AST phát hiện hành vi làm yếu assertion test, **Stacked Diffs** giữ nguyên `Change-Id`, hàng đợi merge suy đoán kèm bisection, chặn **SSRF / ReDoS / path traversal**, nhật ký kiểm toán bất biến chuỗi băm **SHA-256** (`PATCH/PUT/DELETE` trả về `403`).
- **Sẵn sàng tích hợp**: **MCP Hub 100 công cụ**, **Python SDK 25 tài nguyên** (sync & async), **OpenAPI 3.1 (`1,405` paths / `1,605` ops)**, **`528` tests pass** (`482` pytest + `46` Vitest) và `docker-compose.yml` khởi chạy 1 lệnh.

---

## Open-Source Reference Provenance

Architectural patterns and protocols were studied from **15 open-source repositories** discovered via [opensourcealternatives.to](https://www.opensourcealternatives.to/) and cataloged with licenses and commit SHAs in [reference/SOURCES.md](reference/SOURCES.md): `dulwich`, `gitea`, `forgejo`, `onedev`, `gogs`, `jj`, `gitbutler`, `woodpecker`, `soft-serve`, `heartwood`, `git-town`, `bors-ng`, `gitlabhq`, `git-lfs`, and `act`. Reference clones in `reference/repos/` are gitignored and never redistributed.

## Contributing, Security & License

- **Contributing**: [CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- **Security Policy**: [SECURITY.md](SECURITY.md)
- **License**: [Apache License 2.0](LICENSE)
