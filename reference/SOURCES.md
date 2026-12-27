# AnvilGit — Open-Source Reference Sources (`Phase 0A`)

All reference repositories below were discovered via **https://www.opensourcealternatives.to/** (GitHub/GitLab & self-hosted Git forge category) and the 2026 agent-native Git ecosystem, then cloned locally via `git clone --depth 1 --no-tags` (blobless `--filter=blob:none` for oversized monorepos) into gitignored `reference/repos/`.

> **Isolation invariant**: `reference/repos/` is listed in `.gitignore` and MUST never be committed. We study real architecture, protocols, and state machines — we do NOT copy third-party code verbatim.

## Catalog of 12 Cloned OSS Repositories (`416.98 MB` total)

| # | Repo | Remote URL | Commit SHA (HEAD) | License | Key Inspected Paths | Concrete Architectural Lessons Adopted into AnvilGit |
|---|---|---|---|---|---|---|
| 1 | `dulwich` | `https://github.com/jelmer/dulwich.git` | `be034fb6942c78d2645cd2f48aea9e51f869823b` | Apache-2.0 / GPL-2.0+ (dual) | `dulwich/web.py`, `dulwich/repo.py`, `dulwich/pack.py`, `dulwich/server.py` | Pure-Python Git Smart HTTP (`info/refs`, `git-upload-pack`, `git-receive-pack`), bare repository object/packfile negotiation, zero `shell=True` subprocess execution |
| 2 | `gitea` | `https://github.com/go-gitea/gitea.git` | `dea644e018f0314b2b8e41d820822fbe0e8ce593` | MIT | `routers/web/repo/githttp.go`, `services/mirror/`, `services/actions/`, `modules/packages/` | Repository Smart HTTP auth gates, bidirectional mirror scheduler, package registry format isolation (PyPI/OCI/npm), Actions runner dispatch model |
| 3 | `forgejo` | `https://codeberg.org/forgejo/forgejo.git` | `4fa5a3f940ba8234c370360c2888e870099bdde2` | GPL-3.0 | `routers/web/repo/githttp.go`, `services/mirror/`, `services/actions/` | Strict governance patterns, webhook delivery retry queues & SSRF isolation boundaries, immutable release signing metadata |
| 4 | `onedev` | `https://github.com/theonedev/onedev.git` | `a12d3ea7eeee4878d37ff7a022400e9434317039` | MIT | `server-core/src/main/java/io/onedev/server/search/`, `server-core/src/main/java/io/onedev/server/buildspec/` | Symbol/code search indexing abstractions, declarative CI buildspec dependency graphs, fine-grained branch protection rules |
| 5 | `gogs` | `https://github.com/gogs/gogs.git` | `43bf2190ee540967c0564fddfd9ae8168a37d0c1` | MIT | `cmd/`, `conf/`, `internal/` | Minimal self-hosted deployment ergonomics, compact webhook event payloads, fast SQLite-first local dev mode |
| 6 | `jj` (Jujutsu) | `https://github.com/jj-vcs/jj.git` | `7aa808ddc635c079ad44363596b3f58c9c9410b3` | Apache-2.0 | `lib/src/repo.rs` | Persistent `change_id` decoupled from mutable commit SHA (approvals & agent memory survive rebases), conflict-first commit metadata, append-only operation log |
| 7 | `gitbutler` | `https://github.com/gitbutlerapp/gitbutler.git` | `99be0dc17652d559c060bf2ce47da658f1070a3b` | FSL-1.1-MIT | `crates/gitbutler-oplog/` | Virtual branch lane isolation for concurrent human + parallel AI coding agent edits, operation-log undo/snapshot checkpoints |
| 8 | `woodpecker` | `https://github.com/woodpecker-ci/woodpecker.git` | `79208a585d56988dd6cc3ae10cd1078f0f127e48` | Apache-2.0 | `pipeline/frontend/yaml/`, `server/pipeline/`, `server/queue/` | Declarative DAG pipeline compilation, selective event/tier trigger routing (`stack-fast` vs `merge-queue`), worker queue leasing & cancellation |
| 9 | `soft-serve` | `https://github.com/charmbracelet/soft-serve.git` | `e87b6c01725c8f5fc3632dfc7e01c1d3f4573840` | MIT | `pkg/backend/`, `pkg/proto/`, `pkg/access/`, `pkg/webhook/` | Clean repo access control matrix (RBAC), compact bare-repo lifecycle backend, HMAC-signed webhook dispatcher interface |
| 10 | `heartwood` (Radicle) | `https://github.com/radicle-dev/heartwood.git` | `de13726b28aa524b2eab258fabf5a8d964e4f339` | Apache-2.0 / MIT | `crates/radicle/src/cob/`, `crates/radicle/src/git/` | Collaborative Objects (COBs) stored alongside Git refs — inspires AnvilGit's Commit-Bound Agent Memory Graph (`commit_sha ↔ session ↔ tool_trace ↔ eval_run`) |
| 11 | `git-town` | `https://github.com/git-town/git-town.git` | `7fd0e99f9df46e6f7f987bc1d19234be7512cb96` | MIT | `internal/vm/opcodes/`, `internal/git/`, `internal/config/` | Stacked branch lineage graph (`parent → child` sync), reversible opcode VM plan for safe automated stack rebases |
| 12 | `bors-ng` | `https://github.com/bors-ng/bors-ng.git` | `ca725797e53a88e954998de0bbb14a8a5acb13ab` | Apache-2.0 | `lib/` | Speculative batch merge queue FSM (`waiting → running → ok/err`), deterministic binary bisection (`[left, right]`) to eject culprit commits without starving healthy stacks |

## License Compatibility Summary
- **AnvilGit** repository source license: **Apache-2.0** (copied verbatim from `jj/LICENSE` into repo root `LICENSE`).
- Note on `forgejo` (`GPL-3.0`) and `gitbutler` (`FSL-1.1-MIT`): studied strictly at the architectural/conceptual level (zero source code copied).
