"""Additional 20 GitHub-for-AI MCP tools expanding AnvilGit MCP catalog from 80 to 100 exact tools."""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Callable
from typing import Any

from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import webhooks_ssrf_engine as ssrf_eng
from anvilgit_base.api.utils.engines.agent_card_leaderboard_engine import (
    audit_card_consistency,
    compare_leaderboard_submissions,
    parse_and_grade_agent_card,
    rank_leaderboard_entries,
)
from anvilgit_base.api.utils.engines.git_lfs_engine import (
    build_lfs_pointer,
    parse_lfs_pointer,
    partition_locks_for_verify,
    plan_chunks,
)
from anvilgit_base.api.utils.engines.github_actions_engine import (
    compile_workflow_yaml,
    expand_strategy_matrix,
    simulate_workflow_dry_run,
)
from anvilgit_base.api.utils.engines.pr_community_engine import (
    build_repo_trending_snapshots,
    classify_commits_for_release,
    evaluate_review_quorum,
    plan_fork_sync,
    rank_trending_repositories,
    score_discussion_activity,
)
from anvilgit_base.api.utils.engines.semantic_code_search_engine import search_forge_corpus
from anvilgit_base.api.utils.engines.ssh_git_engine import (
    make_synthetic_ed25519_key,
    parse_and_authorize_git_ssh_command,
    parse_ssh_public_key,
    summarize_key_inventory,
)
from anvilgit_base.db.models import (
    AgentRepoCard,
    AgentTrail,
    DiscussionThread,
    EvalLeaderboardEntry,
    GitHubActionRun,
    GitHubActionWorkflow,
    LfsLock,
    LfsObject,
    MergeTrainCar,
    PullRequestRecord,
    ReleaseRecord,
    RepoFork,
    SshKeyRecord,
)


def _schema(props: dict[str, Any], required: tuple[str, ...] = ()) -> dict[str, Any]:
    out: dict[str, Any] = {"type": "object", "properties": props}
    if required:
        out["required"] = list(required)
    return out


def build_github_ai_mcp_specs(spec_factory: Callable[..., Any]) -> tuple[Any, ...]:
    """Declare the 20 AnvilGit v3.0.0 GitHub-for-AI MCP tool specifications."""
    return (
        spec_factory(
            "list_pull_requests",
            "github_prs",
            "List pull requests filtered by repository or lifecycle state",
            "low",
            True,
            _schema({"repo_id": {"type": "string"}, "state": {"type": "string"}, "limit": {"type": "integer"}}),
        ),
        spec_factory(
            "evaluate_pr_quorum",
            "github_prs",
            "Evaluate PR review quorum, status checks, and AgentTrail tamper veto",
            "medium",
            True,
            _schema({"pr_id": {"type": "string"}, "author_login": {"type": "string"}}),
        ),
        spec_factory(
            "explore_trending_repos",
            "github_community",
            "Rank trending AI repositories by time-decayed stars, forks, PRs, and readiness grade",
            "low",
            True,
            _schema({"language": {"type": "string"}, "limit": {"type": "integer"}}),
        ),
        spec_factory(
            "list_repo_forks",
            "github_community",
            "List repository forks and upstream divergence counts",
            "low",
            True,
            _schema({"source_repo_id": {"type": "string"}, "sync_status": {"type": "string"}}),
        ),
        spec_factory(
            "plan_fork_sync_strategy",
            "github_community",
            "Plan fast-forward, rebase, or conflict resolution strategy for a fork",
            "low",
            True,
            _schema(
                {
                    "upstream_commits": {"type": "array"},
                    "fork_commits": {"type": "array"},
                    "upstream_changed_files": {"type": "array"},
                    "fork_changed_files": {"type": "array"},
                }
            ),
        ),
        spec_factory(
            "list_releases",
            "github_community",
            "List SemVer releases with draft/prerelease/latest indicators",
            "low",
            True,
            _schema({"repo_id": {"type": "string"}, "limit": {"type": "integer"}}),
        ),
        spec_factory(
            "generate_release_notes",
            "github_community",
            "Classify Conventional Commits and suggest next SemVer tag",
            "low",
            True,
            _schema({"current_tag": {"type": "string"}, "commit_subjects": {"type": "array"}}),
        ),
        spec_factory(
            "list_discussions",
            "github_community",
            "List community discussions ranked by hotness and Q&A answer status",
            "low",
            True,
            _schema({"repo_id": {"type": "string"}, "category": {"type": "string"}, "limit": {"type": "integer"}}),
        ),
        spec_factory(
            "list_lfs_objects",
            "github_lfs_ssh",
            "List tracked Git LFS objects with SHA-256 OID and verification flags",
            "low",
            True,
            _schema({"repo_id": {"type": "string"}, "limit": {"type": "integer"}}),
        ),
        spec_factory(
            "inspect_lfs_pointer",
            "github_lfs_ssh",
            "Parse or synthesize a canonical Git LFS v1 pointer and chunk plan",
            "low",
            True,
            _schema({"pointer_text": {"type": "string"}, "size_bytes": {"type": "integer"}}),
        ),
        spec_factory(
            "verify_lfs_locks",
            "github_lfs_ssh",
            "Partition active repository LFS locks into ours and theirs buckets",
            "low",
            True,
            _schema({"repo_id": {"type": "string"}, "actor_name": {"type": "string"}}),
        ),
        spec_factory(
            "list_github_actions",
            "github_actions",
            "List .github/workflows YAML definitions and validation posture",
            "low",
            True,
            _schema({"repo_id": {"type": "string"}, "limit": {"type": "integer"}}),
        ),
        spec_factory(
            "lint_github_action_yaml",
            "github_actions",
            "Compile .github/workflows YAML with matrix expansion and strict SSRF HTTP 400 validation",
            "high",
            True,
            _schema({"raw_yaml": {"type": "string"}}),
        ),
        spec_factory(
            "dry_run_github_action",
            "github_actions",
            "Simulate GitHub Actions matrix dry-run honoring if: expressions and fail-fast rules",
            "medium",
            True,
            _schema({"raw_yaml": {"type": "string"}, "event_name": {"type": "string"}, "ref_name": {"type": "string"}}),
        ),
        spec_factory(
            "list_action_runs",
            "github_actions",
            "List recent GitHub Actions workflow runs and conclusions",
            "low",
            True,
            _schema({"repo_id": {"type": "string"}, "conclusion": {"type": "string"}, "limit": {"type": "integer"}}),
        ),
        spec_factory(
            "list_ssh_keys",
            "github_lfs_ssh",
            "Summarize registered OpenSSH keys, algorithms, scopes, and states",
            "medium",
            True,
            _schema({"org_id": {"type": "string"}, "state": {"type": "string"}}),
        ),
        spec_factory(
            "authorize_ssh_command",
            "github_lfs_ssh",
            "Validate SSH_ORIGINAL_COMMAND against strict git-shell verbs and scopes",
            "high",
            True,
            _schema({"ssh_original_command": {"type": "string"}, "scopes": {"type": "array"}}),
        ),
        spec_factory(
            "grade_agent_repo_card",
            "github_ai_hub",
            "Parse, grade, and audit AGENTS.md / SKILL.md / MODEL_CARD.md bundles",
            "low",
            True,
            _schema({"agents_md": {"type": "string"}, "skill_md": {"type": "string"}, "model_card_md": {"type": "string"}}),
        ),
        spec_factory(
            "get_eval_leaderboard",
            "github_ai_hub",
            "Fetch ranked benchmark leaderboard with Wilson 95% CI and Pareto frontier",
            "low",
            True,
            _schema({"benchmark_suite": {"type": "string"}, "verified_only": {"type": "boolean"}}),
        ),
        spec_factory(
            "search_semantic_code",
            "github_ai_hub",
            "Execute trigram AST semantic code search with strict ReDoS protection",
            "medium",
            True,
            _schema({"query": {"type": "string"}, "repo_id": {"type": "string"}, "limit": {"type": "integer"}}),
        ),
    )


def _h_list_prs(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(PullRequestRecord)
    if args.get("repo_id"):
        stmt = stmt.where(PullRequestRecord.repo_id == str(args["repo_id"]))
    if args.get("state"):
        stmt = stmt.where(PullRequestRecord.state == str(args["state"]).strip().lower())
    lim = min(100, max(1, int(args.get("limit", 25))))
    rows = list(db.execute(stmt.order_by(desc(PullRequestRecord.updated_at)).limit(lim)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "pr_code": r.pr_code,
                "pr_number": r.pr_number,
                "title": r.title,
                "state": r.state,
                "review_decision": r.review_decision,
                "linked_trail_id": r.linked_trail_id,
                "linked_merge_train_car_id": r.linked_merge_train_car_id,
            }
            for r in rows
        ],
    }


def _h_pr_quorum(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    pr_id = args.get("pr_id")
    pr = db.execute(select(PullRequestRecord).where(PullRequestRecord.id == str(pr_id))).scalars().first() if pr_id else db.execute(select(PullRequestRecord)).scalars().first()
    if pr is None:
        return {"found": False, "mergeable": False}
    trail = db.execute(select(AgentTrail).where(AgentTrail.id == pr.linked_trail_id)).scalars().first() if pr.linked_trail_id else None
    car = db.execute(select(MergeTrainCar).where(MergeTrainCar.id == pr.linked_merge_train_car_id)).scalars().first() if pr.linked_merge_train_car_id else None
    quorum = evaluate_review_quorum(
        author_login=str(args.get("author_login") or pr.author_id or "author"),
        reviews=pr.reviews_json or [],
        required_approvals=pr.required_approvals,
        is_draft=pr.is_draft,
        status_checks=pr.status_checks_json or [],
        trail_gate_decision=trail.gate_decision if trail else None,
        trail_tamper_count=trail.tamper_count if trail else 0,
        merge_train_status=car.status if car else None,
        merge_method=pr.merge_method,
    )
    return {"found": True, "pr_code": pr.pr_code, **quorum}


def _h_trending(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    snaps = build_repo_trending_snapshots(db)
    ranked = rank_trending_repositories(snaps, language=args.get("language"), limit=int(args.get("limit", 10)))
    return {"count": len(ranked), "items": ranked}


def _h_list_forks(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(RepoFork)
    if args.get("source_repo_id"):
        stmt = stmt.where(RepoFork.source_repo_id == str(args["source_repo_id"]))
    if args.get("sync_status"):
        stmt = stmt.where(RepoFork.sync_status == str(args["sync_status"]).strip().lower())
    rows = list(db.execute(stmt.limit(40)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {"id": f.id, "fork_code": f.fork_code, "sync_status": f.sync_status, "ahead_by": f.ahead_by, "behind_by": f.behind_by}
            for f in rows
        ],
    }


def _h_plan_fork_sync(_db: Session, args: dict[str, Any]) -> dict[str, Any]:
    return plan_fork_sync(
        upstream_commits=list(args.get("upstream_commits") or ["u1", "u2"]),
        fork_commits=list(args.get("fork_commits") or ["f1"]),
        upstream_changed_files=list(args.get("upstream_changed_files") or []),
        fork_changed_files=list(args.get("fork_changed_files") or []),
    )


def _h_list_releases(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(ReleaseRecord)
    if args.get("repo_id"):
        stmt = stmt.where(ReleaseRecord.repo_id == str(args["repo_id"]))
    lim = min(100, max(1, int(args.get("limit", 25))))
    rows = list(db.execute(stmt.order_by(desc(ReleaseRecord.created_at)).limit(lim)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {"id": r.id, "release_code": r.release_code, "tag_name": r.tag_name, "status": r.status, "is_latest": r.is_latest}
            for r in rows
        ],
    }


def _h_gen_release_notes(_db: Session, args: dict[str, Any]) -> dict[str, Any]:
    subjects = list(args.get("commit_subjects") or ["feat(hub): launch v3 explore tab", "fix(lfs): verify chunk hash"])
    return classify_commits_for_release(subjects, current_tag=str(args.get("current_tag") or "v3.0.0"))


def _h_list_discussions(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(DiscussionThread)
    if args.get("repo_id"):
        stmt = stmt.where(DiscussionThread.repo_id == str(args["repo_id"]))
    if args.get("category"):
        stmt = stmt.where(DiscussionThread.category == str(args["category"]).strip().lower())
    lim = min(100, max(1, int(args.get("limit", 25))))
    rows = list(db.execute(stmt.limit(lim)).scalars().all())
    items = [
        {
            "id": d.id,
            "discussion_code": d.discussion_code,
            "category": d.category,
            "title": d.title,
            "state": d.state,
            "hotness": score_discussion_activity(
                upvotes=int(d.upvote_count or 0),
                reply_count=len(d.replies_json or []),
                is_answered=bool(d.is_answered),
                is_pinned=bool(d.is_pinned),
            ),
        }
        for d in rows
    ]
    items.sort(key=lambda x: -x["hotness"])
    return {"count": len(items), "items": items}


def _h_list_lfs_objects(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(LfsObject)
    if args.get("repo_id"):
        stmt = stmt.where(LfsObject.repo_id == str(args["repo_id"]))
    lim = min(100, max(1, int(args.get("limit", 30))))
    rows = list(db.execute(stmt.limit(lim)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {"id": o.id, "oid": o.oid, "size_bytes": o.size_bytes, "verified": o.verified, "state": o.state}
            for o in rows
        ],
    }


def _h_inspect_lfs_pointer(_db: Session, args: dict[str, Any]) -> dict[str, Any]:
    raw_ptr = str(args.get("pointer_text") or "").strip()
    if raw_ptr:
        parsed = parse_lfs_pointer(raw_ptr)
        manifest = plan_chunks(parsed.oid, parsed.size)
        return {"oid": parsed.oid, "size": parsed.size, "canonical": parsed.canonical, "chunk_count": len(manifest.chunks)}
    size = max(0, int(args.get("size_bytes", 8_388_608)))
    oid = hashlib.sha256(f"mcp-lfs-{size}".encode("utf-8")).hexdigest()
    ptr = build_lfs_pointer(oid, size)
    manifest = plan_chunks(oid, size)
    return {"oid": oid, "size": size, "pointer_text": ptr.encode(), "chunk_count": len(manifest.chunks)}


def _h_verify_lfs_locks(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(LfsLock).where(LfsLock.state == "active")
    if args.get("repo_id"):
        stmt = stmt.where(LfsLock.repo_id == str(args["repo_id"]))
    rows = list(db.execute(stmt).scalars().all())
    dicts = [
        {"id": lk.id, "path": lk.path, "refspec": lk.refspec, "owner_name": lk.owner_name, "state": lk.state, "locked_at": lk.locked_at}
        for lk in rows
    ]
    return partition_locks_for_verify(dicts, actor_name=str(args.get("actor_name") or "anvil-agent"))


def _h_list_actions(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(GitHubActionWorkflow)
    if args.get("repo_id"):
        stmt = stmt.where(GitHubActionWorkflow.repo_id == str(args["repo_id"]))
    lim = min(100, max(1, int(args.get("limit", 25))))
    rows = list(db.execute(stmt.limit(lim)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {"id": w.id, "workflow_code": w.workflow_code, "name": w.name, "file_path": w.file_path, "validation_status": w.validation_status, "job_count": w.job_count}
            for w in rows
        ],
    }


def _h_lint_action(_db: Session, args: dict[str, Any]) -> dict[str, Any]:
    raw_yaml = str(args.get("raw_yaml") or "name: CI\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n")
    compiled = compile_workflow_yaml(raw_yaml)
    return compiled.to_dict()


def _h_dry_run_action(_db: Session, args: dict[str, Any]) -> dict[str, Any]:
    raw_yaml = str(args.get("raw_yaml") or "name: CI\non: push\njobs:\n  test:\n    runs-on: ubuntu-latest\n    steps:\n      - run: pytest\n")
    return simulate_workflow_dry_run(
        raw_yaml,
        event_name=str(args.get("event_name") or "push"),
        ref_name=str(args.get("ref_name") or "refs/heads/main"),
    )


def _h_list_action_runs(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(GitHubActionRun)
    if args.get("repo_id"):
        stmt = stmt.where(GitHubActionRun.repo_id == str(args["repo_id"]))
    if args.get("conclusion"):
        stmt = stmt.where(GitHubActionRun.conclusion == str(args["conclusion"]).strip().lower())
    lim = min(100, max(1, int(args.get("limit", 25))))
    rows = list(db.execute(stmt.order_by(desc(GitHubActionRun.created_at)).limit(lim)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {"id": r.id, "run_code": r.run_code, "status": r.status, "conclusion": r.conclusion, "duration_seconds": r.duration_seconds}
            for r in rows
        ],
    }


def _h_list_ssh_keys(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(SshKeyRecord)
    if args.get("org_id"):
        stmt = stmt.where(SshKeyRecord.org_id == str(args["org_id"]))
    if args.get("state"):
        stmt = stmt.where(SshKeyRecord.state == str(args["state"]).strip().lower())
    rows = list(db.execute(stmt.limit(50)).scalars().all())
    inv = summarize_key_inventory(
        [{"key_type": k.key_type, "state": k.state, "is_agent_key": k.is_agent_key, "is_signing_key": k.is_signing_key} for k in rows]
    )
    sample_fp = parse_ssh_public_key(make_synthetic_ed25519_key("mcp-probe")).fingerprint_sha256
    return {
        **inv,
        "items": [{"id": k.id, "key_code": k.key_code, "key_type": k.key_type, "state": k.state, "scopes": k.scopes_json} for k in rows],
        "probe_fingerprint_format": sample_fp[:12],
    }


def _h_auth_ssh_cmd(_db: Session, args: dict[str, Any]) -> dict[str, Any]:
    cmd = str(args.get("ssh_original_command") or "git-upload-pack 'anvil-labs/anvil-core.git'")
    scopes = list(args.get("scopes") or ["git:read"])
    return parse_and_authorize_git_ssh_command(cmd, scopes=scopes)


def _h_grade_card(_db: Session, args: dict[str, Any]) -> dict[str, Any]:
    agents_md = str(args.get("agents_md") or "# AGENTS.md\nLicense: Apache-2.0\n## Verification\n```bash\npytest -q\n```\n")
    bundle = parse_and_grade_agent_card(
        agents_md=agents_md,
        skill_md=str(args.get("skill_md") or ""),
        model_card_md=str(args.get("model_card_md") or ""),
    )
    audit = audit_card_consistency(bundle)
    return {"grade": bundle["readiness_grade"], "score": bundle["ai_readiness_score"], "audit": audit, "missing": bundle["missing_sections"]}


def _h_eval_leaderboard(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    stmt = select(EvalLeaderboardEntry)
    if args.get("benchmark_suite"):
        stmt = stmt.where(EvalLeaderboardEntry.benchmark_suite == str(args["benchmark_suite"]))
    rows = list(db.execute(stmt.order_by(asc(EvalLeaderboardEntry.rank_position))).scalars().all())
    payloads = [
        {
            "entry_code": r.entry_code,
            "benchmark_suite": r.benchmark_suite,
            "model_name": r.model_name,
            "agent_harness": r.agent_harness,
            "overall_score": r.overall_score,
            "tamper_block_rate_pct": r.tamper_block_rate_pct,
            "pass_rate_pct": r.pass_rate_pct,
            "avg_cost_usd": r.avg_cost_usd,
            "avg_latency_sec": r.avg_latency_sec,
            "tasks_total": r.tasks_total,
            "tasks_passed": r.tasks_passed,
            "previous_rank": r.previous_rank,
            "verification_status": r.verification_status,
        }
        for r in rows
    ]
    ranking = rank_leaderboard_entries(payloads, benchmark_suite=args.get("benchmark_suite"), verified_only=bool(args.get("verified_only", False)))
    if len(payloads) >= 2:
        ranking["top_two_comparison"] = compare_leaderboard_submissions(payloads[0], payloads[1])
    return ranking


def _h_semantic_search(db: Session, args: dict[str, Any]) -> dict[str, Any]:
    query = str(args.get("query") or "def")
    repo_id = str(args["repo_id"]) if args.get("repo_id") else None
    lim = min(50, max(1, int(args.get("limit", 10))))
    return search_forge_corpus(db, query, repo_id=repo_id, limit=lim)


def build_github_ai_mcp_handlers() -> dict[str, Callable[[Session, dict[str, Any]], dict[str, Any]]]:
    """Return dispatch map for all 20 GitHub-for-AI MCP tools."""
    return {
        "list_pull_requests": _h_list_prs,
        "evaluate_pr_quorum": _h_pr_quorum,
        "explore_trending_repos": _h_trending,
        "list_repo_forks": _h_list_forks,
        "plan_fork_sync_strategy": _h_plan_fork_sync,
        "list_releases": _h_list_releases,
        "generate_release_notes": _h_gen_release_notes,
        "list_discussions": _h_list_discussions,
        "list_lfs_objects": _h_list_lfs_objects,
        "inspect_lfs_pointer": _h_inspect_lfs_pointer,
        "verify_lfs_locks": _h_verify_lfs_locks,
        "list_github_actions": _h_list_actions,
        "lint_github_action_yaml": _h_lint_action,
        "dry_run_github_action": _h_dry_run_action,
        "list_action_runs": _h_list_action_runs,
        "list_ssh_keys": _h_list_ssh_keys,
        "authorize_ssh_command": _h_auth_ssh_cmd,
        "grade_agent_repo_card": _h_grade_card,
        "get_eval_leaderboard": _h_eval_leaderboard,
        "search_semantic_code": _h_semantic_search,
    }


def summarize_github_ai_tool_matrix(db: Session) -> dict[str, Any]:
    """Summarize live backing table counts alongside MCP v3 domain coverage."""
    counts = Counter(
        {
            "pull_requests": len(db.execute(select(PullRequestRecord.id)).scalars().all()),
            "releases": len(db.execute(select(ReleaseRecord.id)).scalars().all()),
            "discussions": len(db.execute(select(DiscussionThread.id)).scalars().all()),
            "lfs_objects": len(db.execute(select(LfsObject.id)).scalars().all()),
            "agent_cards": len(db.execute(select(AgentRepoCard.id)).scalars().all()),
        }
    )
    ssrf_ok = not ssrf_eng.audit_outbound_url("http://127.0.0.1/").allowed
    combos, _, _ = expand_strategy_matrix("probe", {"matrix": {"py": ["3.11", "3.12"]}})
    return {"counts": dict(counts), "ssrf_guard": ssrf_ok, "matrix_probe_count": len(combos)}
