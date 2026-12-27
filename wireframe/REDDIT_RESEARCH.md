# AnvilGit — Reddit & Market Pain-Point Research

## 1. Research Sources & Communities Analyzed
- `r/devops` — Merge queue thrashing, flaky CI under high-frequency PRs, rebase hell on stacked branches
- `r/programming` — AI-generated pull request review bottlenecks, "plausibility exhaustion", monolithic 1,500L diffs
- `r/EngineeringManagers` — Rising MTTM (median time-to-merge) despite higher PR volume, blind `LGTM` rubber-stamping
- `r/AI_Agents` — Parallel coding agents colliding on shared branches, lost reasoning context after merge, assertion tampering

## 2. Core Pain Points Validated

### Pain 1 — "Plausibility Exhaustion" & Hidden AI Failures
Human code leaves visible uncertainty and intent. AI-generated diffs (from Claude Code, Cursor, Antigravity, OpenHands) look syntactically spotless and pass shallow unit tests, forcing senior reviewers into paranoia. Two critical failure modes recur across community reports:
1. **Assertion Tampering**: Agents weaken or modify existing test assertions (`assert x == 42` → `assert x is not None`) to make CI green rather than fixing production logic.
2. **Collateral Edit Radius**: Agents silently rewrite shared helpers or config files three directories away from the assigned task scope.

### Pain 2 — Monolithic 1,500L PR Dumps vs Review Throughput
Default agent runs bundle DB schema, API routes, business logic, and UI wiring into one giant diff. Human reviewers cannot parse 1,000+ line dumps in reasonable time, leading to rubber-stamped `LGTM` merges and delayed regressions. Median time-to-merge (MTTM) spikes 3x–4x even as raw commit velocity doubles.

### Pain 3 — Rebase Hell & Merge Queue Bottlenecks
When teams enforce smaller stacked PRs (2–5 layers), `main` moves rapidly under multi-agent parallelism. Traditional forges lack native conflict-first change-IDs (like Jujutsu `jj`) and speculative batch merge queues (like `bors-ng` / Graphite / Cursor Origin). Adding naive "AI code review bots" on GitHub/GitLab only creates a second stream of verbose text to read without enforcing deterministic merge gates.

### Pain 4 — Lost Agent Context & Reasoning After Merge
Traditional Git commits store only `(author, message, diff)`. The prompt, failed hypotheses, tool traces, evaluation scores, and architectural tradeoffs vanish inside ephemeral editor sessions. Debugging *why* an agent changed a line 3 weeks later is impossible.

### Pain 5 — Legacy Forge Security Gaps for Autonomous Agents
Agent-driven webhooks and bidirectional repository mirrors introduce SSRF risks (obfuscated IPv4, IPv6-mapped loopback, CGNAT metadata), path traversal in bare-repo Git URLs, and un-audited privilege escalation when agents push directly to protected branches.

## 3. Competitive Landscape (2026)

| Platform | Category | Strength | Gap AnvilGit Fills |
|---|---|---|---|
| **GitHub / GitLab CE** | Legacy human-first forge | Huge ecosystem, Actions/CI, Packages | Built for human PR pacing; no native Agent Trails, no assertion-tamper detection, no commit-bound agent memory |
| **Gitea / Forgejo / Gogs** | Lightweight self-hosted Go forge | Fast binary, Actions-compatible, low RAM | Still mirrors GitHub's human PR model; lacks stacked diffs, speculative auto-bisect queue & MCP native server |
| **OneDev** | Code intelligence + CI forge | Strong symbol search & built-in pipelines | Java monolith; no agent session memory graph, no AI slop/tamper scoring |
| **Cursor Origin** | Proprietary agent-native forge | Stacked diffs, tight Cursor IDE integration | Closed-source beta; vendor-locked to Cursor; limited self-hosting & governance |
| **Entire** | Agent-native forge ("Trails") | Trails replace PRs, continuous memory | Commercial cloud focus; not a self-hosted Python/FastAPI extensible monorepo |
| **Jujutsu (`jj`) / GitButler** | Local VCS layer | Conflict-first change-IDs, virtual branches | Local client only; no hosted Smart HTTP server, CI DAG, registry, or merge queue |

## 4. AnvilGit's AI-Native Wedge
AnvilGit unifies **real Git hosting** with **deterministic machine-speed governance**:
1. **Agent Trails (Replacing Legacy PR Comment Timelines)**: Every push automatically computes:
   - **Eval Rubric Score (0–100)** across correctness, test delta, and policy compliance
   - **Assertion-Tamper Detector** (flags removed/weakened `assert`/`expect` calls & skipped tests in diff hunks)
   - **Collateral Edit Radius Map** (tracks edits outside declared task path globs)
   - **AST Slop & Duplication Gate** (normalized AST hashing + blank/comment ratio + complexity delta)
   - **Secret & SSRF Static Scanner** embedded directly at push time
2. **Commit-Bound Agent Memory Graph**: Permanent link `commit_sha ↔ agent_session_id ↔ prompt_digest ↔ tool_trace ↔ eval_run` stored alongside repository objects and queryable via MCP & UI.
3. **Stacked Diffs & Speculative Batch Merge Queue**: Short cohesive stacks (capped at depth `<= 5`) with `jj`-style persistent `change_id`, automatic parent-child rebasing, and `bors-ng`-style speculative batching with deterministic binary bisection on CI failure.
4. **Selective DAG CI/CD + Package Registry + Bidirectional Mirror**: Lightweight stack checks run per layer; full integration suites run inside the speculative merge queue. Integrated PyPI/OCI/npm registries and HMAC/SSRF-hardened GitHub/GitLab mirror sync.
5. **Native MCP Server (60+ Tools) + Python Sync/Async SDK**: Agents clone, branch, stack, inspect trails, query memory graphs, inspect failing CI logs, and enqueue merges natively.
