# AnvilGit — Information Architecture & System Flows

## 1. End-to-End Agent-Native Git Lifecycle

```mermaid
flowchart LR
    A["AI Agent / Developer (git push / MCP)"] --> B["Git Smart HTTP Server (dulwich + bare repos)"]
    B --> C["Pre-Receive Guard (Slug, Size, Secret, Branch Protect)"]
    C --> D["Agent Trail Engine (AST Slop, Assertion Tamper, Edit Radius)"]
    D --> E["Commit-Bound Memory Graph (SHA <-> Session <-> Trace)"]
    D --> F["Stacked Diffs Manager (jj change_id, depth <= 5)"]
    F --> G["Selective DAG CI (Layer Checks)"]
    G --> H{"Trail Gate Decision"}
    H -- "PASS + Approved" --> I["Speculative Batch Merge Queue (bors-ng bisect)"]
    H -- "Tamper / Fail" --> J["Blocked + Waiver / Agent Fix Loop"]
    I --> K["Full Integration DAG CI"]
    K -- "Green" --> L["Atomic Fast-Forward -> main + Package Registry Publish"]
    K -- "Red" --> M["Deterministic Binary Bisect -> Eject Culprit"]
    L --> N["Bidirectional GitHub/GitLab Mirror Sync + HMAC Webhooks"]
```

## 2. Information Architecture (5 Primary Workbench Modes)

| # | Route / Mode | Wireframe File | Primary Purpose | Core Widgets |
|---|---|---|---|---|
| 1 | `/trails` | `wireframe/screens/01_trails_workbench.html` | Replace legacy PR reviews with deterministic Agent Trails | Trail filter queue, Eval Rubric bar, Assertion-Tamper hunk highlighter, Collateral Edit Radius gauge, Trail Gate Slide-Over Drawer |
| 2 | `/queue` | `wireframe/screens/02_stacked_merge_queue.html` | Manage stacked diffs & speculative batch merge queue | SVG Stack DAG (depth `<= 5`), `change_id` lineage, speculative batch lane, auto-bisect tree, rebase conflict preview |
| 3 | `/repos/:org/:repo` | `wireframe/screens/03_repo_git_explorer.html` | Real Git bare-repo browsing & commit-bound memory | Live `git clone http://127.0.0.1:8930/git/...` bar, file tree, syntax diff, Commit-Bound Agent Session / Prompt / Tool Trace inspector |
| 4 | `/ci-registry` | `wireframe/screens/04_ci_dag_registry.html` | Selective DAG CI/CD pipelines & package registry | SVG DAG stage graph, stack-vs-queue policy badge, ephemeral runner health, live log dock, PyPI / OCI / npm artifact table |
| 5 | `/mcp-security` | `wireframe/screens/05_mcp_mirror_security.html` | Native MCP tools, mirrors, protections & audit chain | 60+ tool MCP live tester, GitHub/GitLab bidirectional mirror sync status, branch protection rules, SSRF-hardened webhooks, SHA-256 audit ledger |

## 3. Stacked Diff & Speculative Bisect Flow

```mermaid
sequenceDiagram
    participant Agent as Coding Agent (MCP/Git)
    participant Forge as AnvilGit Core
    participant Gate as Trail Gate Engine
    participant Queue as Merge Queue (bors-ng)
    participant CI as DAG CI Runner

    Agent->>Forge: Push stack [S1: Schema, S2: Engine, S3: API]
    Forge->>Gate: Analyze each layer (AST, tamper, radius, secret)
    Gate-->>Forge: S1=PASS(94), S2=PASS(91), S3=WARN(tamper=0, radius=high)
    Forge->>CI: Run selective stack CI (unit + lint only)
    CI-->>Forge: S1/S2/S3 green
    Agent->>Queue: Enqueue approved stack + sibling Trail T-412
    Queue->>CI: Build speculative batch B-19 (main + S1 + S2 + S3 + T-412)
    CI-->>Queue: FAIL (integration test timeout)
    Queue->>CI: Bisect B-19 -> Left [S1+S2], Right [S3+T-412]
    CI-->>Queue: Left PASS, Right FAIL
    Queue->>Forge: Fast-forward main with [S1+S2], isolate culprit T-412
    Forge->>Agent: Emit MCP notification + signed webhook with failing trace
```

## 4. Screen-to-API Contract Matrix

| Screen | `api/v1/` Endpoints | `api/v2/` & Protocol Endpoints |
|---|---|---|
| **01 — Trails Workbench** | `/api/v1/trails`, `/api/v1/trail-evals`, `/api/v1/tamper-findings`, `/api/v1/edit-radius`, `/api/v1/review-waivers`, `/api/v1/trail-comments` | `/api/v2/trails/evaluate-batch`, `/api/v2/analytics/slop-trends`, `/api/v2/exports/trails.csv` |
| **02 — Stacked Merge Queue** | `/api/v1/stacks`, `/api/v1/stack-layers`, `/api/v1/change-ids`, `/api/v1/merge-queue`, `/api/v1/merge-batches`, `/api/v1/bisect-runs`, `/api/v1/conflict-resolutions` | `/api/v2/queue/simulate-batch`, `/api/v2/queue/bisect-auto`, `/api/v2/search/changes` |
| **03 — Code & Memory** | `/api/v1/repositories`, `/api/v1/branches`, `/api/v1/commits`, `/api/v1/blobs`, `/api/v1/tags`, `/api/v1/agent-sessions`, `/api/v1/memory-edges`, `/api/v1/worktrees` | `/git/{org}/{repo}.git/*` (Smart HTTP `info/refs`, `git-upload-pack`, `git-receive-pack`), `/api/v2/memory/graph` |
| **04 — CI DAG & Registry** | `/api/v1/pipelines`, `/api/v1/pipeline-stages`, `/api/v1/pipeline-jobs`, `/api/v1/runners`, `/api/v1/artifacts`, `/api/v1/packages`, `/api/v1/package-versions` | `/api/v2/ci/trigger-selective`, `/api/v2/registry/pypi/*`, `/api/v2/registry/npm/*`, `/api/v2/registry/oci/*` |
| **05 — MCP, Mirrors & Security** | `/api/v1/mcp-servers`, `/api/v1/mcp-tools`, `/api/v1/mirrors`, `/api/v1/branch-protections`, `/api/v1/secret-scans`, `/api/v1/webhooks`, `/api/v1/webhook-deliveries`, `/api/v1/audit-events`, `/api/v1/api-keys`, `/api/v1/roles` | `/api/v2/mcp/invoke`, `/api/v2/mirrors/sync-bidirectional`, `/api/v2/security/ssrf-check`, `/api/v2/audit/verify-chain` |
