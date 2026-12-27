"""API v2 GitHub-for-AI Control Hub uniting Explore/Trending, AST code search, Agent Cards, Leaderboard, PR/Trail/Train, Actions, and LFS/SSH."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import webhooks_ssrf_engine as ssrf_eng
from anvilgit_base.api.utils.engines.agent_card_leaderboard_engine import (
    RUBRIC_MAX_POINTS,
    audit_card_consistency,
    compare_leaderboard_submissions,
    parse_and_grade_agent_card,
    rank_leaderboard_entries,
)
from anvilgit_base.api.utils.engines.github_actions_engine import (
    WorkflowValidationError,
    compile_workflow_yaml,
    simulate_workflow_dry_run,
)
from anvilgit_base.api.utils.engines.gitlab_ci_parser_engine import (
    GitLabCiCycleError,
    GitLabCiParseError,
)
from anvilgit_base.api.utils.engines.pr_community_engine import (
    build_repo_trending_snapshots,
    rank_trending_repositories,
    score_discussion_activity,
)
from anvilgit_base.api.utils.engines.semantic_code_search_engine import (
    search_forge_corpus,
    validate_regex_safe,
)
from anvilgit_base.api.utils.engines.ssh_git_engine import (
    parse_and_authorize_git_ssh_command,
    summarize_key_inventory,
)
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    map_agent_card,
    map_discussion,
    map_eval_leaderboard,
    map_lfs_object,
    map_pull_request,
    map_release,
    map_ssh_key,
    resolve_gh_record_404,
    summarize_pr_trail_train_matrix,
)
from anvilgit_base.api.v1.schemas.github_ai import (
    GitHubActionLintRequest,
    LeaderboardCompareRequest,
    SshCommandAuthRequest,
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
    Repository,
    RepoStar,
    SshKeyRecord,
)
from anvilgit_base.db.models_github_ai import GITHUB_AI_STATUS_ENUMS, count_github_ai_rows
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/github-ai", tags=["v2-github-ai-hub"])

_GRADE_RANK: dict[str, int] = {"A+": 6, "A": 5, "B": 4, "C": 3, "D": 2, "F": 1}


class CodeSearchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    query: str = Field(default="def", max_length=512)
    repo_id: str | None = Field(default=None, max_length=36)
    limit: int = Field(default=20, ge=1, le=100)


class AgentCardPreviewRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    agents_md: str = Field(default="", max_length=65536)
    skill_md: str = Field(default="", max_length=65536)
    model_card_md: str = Field(default="", max_length=65536)
    max_recommended_tokens: int = Field(default=8000, ge=256, le=32000)


def _execute_code_search(db: Session, query: str, repo_id: str | None, limit: int) -> dict[str, Any]:
    if repo_id:
        resolve_gh_record_404(db, Repository, repo_id, "Repository")
    try:
        return search_forge_corpus(db, query, repo_id=repo_id, limit=limit)
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _compile_or_400(raw_yaml: str) -> Any:
    try:
        return compile_workflow_yaml(raw_yaml)
    except HTTPException:
        raise
    except (WorkflowValidationError, GitLabCiParseError, GitLabCiCycleError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


def _lb_input(row: EvalLeaderboardEntry) -> dict[str, Any]:
    return {
        "id": row.id,
        "entry_code": row.entry_code,
        "benchmark_suite": row.benchmark_suite,
        "model_name": row.model_name,
        "agent_harness": row.agent_harness,
        "version_tag": row.version_tag,
        "overall_score": row.overall_score,
        "tamper_block_rate_pct": row.tamper_block_rate_pct,
        "pass_rate_pct": row.pass_rate_pct,
        "avg_cost_usd": row.avg_cost_usd,
        "avg_latency_sec": row.avg_latency_sec,
        "tokens_per_task": row.tokens_per_task,
        "tasks_total": row.tasks_total,
        "tasks_passed": row.tasks_passed,
        "previous_rank": row.previous_rank,
        "verification_status": row.verification_status,
    }


@router.get("/overview")
def github_ai_overview(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Executive KPI snapshot spanning all 12 GitHub-for-AI v3.0.0 domain tables."""
    if repo_id:
        resolve_gh_record_404(db, Repository, repo_id, "Repository")
    table_counts = count_github_ai_rows(db)
    pr_stmt = select(PullRequestRecord)
    wf_stmt = select(GitHubActionWorkflow)
    run_stmt = select(GitHubActionRun)
    card_stmt = select(AgentRepoCard)
    lb_stmt = select(EvalLeaderboardEntry)
    if org_id:
        pr_stmt = pr_stmt.where(PullRequestRecord.org_id == org_id)
        wf_stmt = wf_stmt.where(GitHubActionWorkflow.org_id == org_id)
        run_stmt = run_stmt.where(GitHubActionRun.org_id == org_id)
        card_stmt = card_stmt.where(AgentRepoCard.org_id == org_id)
        lb_stmt = lb_stmt.where(EvalLeaderboardEntry.org_id == org_id)
    if repo_id:
        pr_stmt = pr_stmt.where(PullRequestRecord.repo_id == repo_id)
        wf_stmt = wf_stmt.where(GitHubActionWorkflow.repo_id == repo_id)
        run_stmt = run_stmt.where(GitHubActionRun.repo_id == repo_id)
        card_stmt = card_stmt.where(AgentRepoCard.repo_id == repo_id)
        lb_stmt = lb_stmt.where(EvalLeaderboardEntry.repo_id == repo_id)
    prs = list(db.execute(pr_stmt).scalars().all())
    wfs = list(db.execute(wf_stmt).scalars().all())
    runs = list(db.execute(run_stmt).scalars().all())
    cards = list(db.execute(card_stmt).scalars().all())
    lbs = list(db.execute(lb_stmt).scalars().all())
    avg_readiness = round(sum(float(c.ai_readiness_score or 0.0) for c in cards) / len(cards), 2) if cards else 0.0
    top_lb = max((float(e.overall_score or 0.0) for e in lbs), default=0.0)
    return {
        "surface": "github_ai_hub_v3",
        "version": "3.0.0",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "table_counts": table_counts,
        "total_v3_rows": sum(table_counts.values()),
        "enum_groups": len(GITHUB_AI_STATUS_ENUMS),
        "pr_states": dict(Counter(p.state for p in prs)),
        "workflow_validation": dict(Counter(w.validation_status for w in wfs)),
        "run_conclusions": dict(Counter(r.conclusion for r in runs)),
        "avg_ai_readiness_score": avg_readiness,
        "top_leaderboard_score": top_lb,
    }


@router.get("/enums")
def get_github_ai_enums() -> dict[str, Any]:
    """Expose all 16 canonical v3.0.0 GitHub-for-AI status enums."""
    return {"count": len(GITHUB_AI_STATUS_ENUMS), "enums": {k: list(v) for k, v in GITHUB_AI_STATUS_ENUMS.items()}}


@router.get("/explore/trending")
def explore_trending_ai_repos(
    language: str | None = Query(default=None),
    min_grade: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Rank public AI repositories using star velocity, forks, PRs, releases, and Agent Card grades."""
    snapshots = build_repo_trending_snapshots(db)
    cards = {c.repo_id: c for c in db.execute(select(AgentRepoCard)).scalars().all()}
    lbs = list(db.execute(select(EvalLeaderboardEntry)).scalars().all())
    best_lb: dict[str, float] = {}
    for entry in lbs:
        cur = best_lb.get(entry.repo_id, 0.0)
        best_lb[entry.repo_id] = max(cur, float(entry.overall_score or 0.0))
    ranked = rank_trending_repositories(snapshots, language=language, limit=limit * 2)
    min_rank = _GRADE_RANK.get((min_grade or "").strip().upper(), 0)
    enriched: list[dict[str, Any]] = []
    for item in ranked:
        card = cards.get(item["repo_id"])
        grade = card.readiness_grade if card else "F"
        if min_rank > 0 and _GRADE_RANK.get(grade, 0) < min_rank:
            continue
        enriched.append(
            {
                **item,
                "readiness_grade": grade,
                "ai_readiness_score": round(float(card.ai_readiness_score), 2) if card else 0.0,
                "has_agents_md": bool(card.has_agents_md) if card else False,
                "top_eval_score": round(best_lb.get(item["repo_id"], 0.0), 2),
                "clone_https": f"https://anvilgit.local/git/anvil-labs/{item['slug']}.git",
                "clone_ssh": f"git@anvilgit:anvil-labs/{item['slug']}.git",
            }
        )
    final = enriched[:limit]
    for pos, row in enumerate(final, start=1):
        row["rank"] = pos
    return {"language": language, "min_grade": min_grade, "count": len(final), "items": final}


@router.get("/explore/repo/{repo_id}")
def explore_repo_hub_card(repo_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return full public Explore profile card for a single repository."""
    repo = resolve_gh_record_404(db, Repository, repo_id, "Repository")
    star_cnt = len(db.execute(select(RepoStar.id).where(RepoStar.repo_id == repo.id, RepoStar.is_active.is_(True))).scalars().all())
    fork_cnt = len(db.execute(select(RepoFork.id).where(RepoFork.source_repo_id == repo.id)).scalars().all())
    open_prs = len(db.execute(select(PullRequestRecord.id).where(PullRequestRecord.repo_id == repo.id, PullRequestRecord.state.notin_(("merged", "closed")))).scalars().all())
    latest_rel = db.execute(select(ReleaseRecord).where(ReleaseRecord.repo_id == repo.id, ReleaseRecord.status == "published").order_by(desc(ReleaseRecord.published_at))).scalars().first()
    discussions = list(db.execute(select(DiscussionThread).where(DiscussionThread.repo_id == repo.id).order_by(desc(DiscussionThread.upvote_count)).limit(5)).scalars().all())
    card = db.execute(select(AgentRepoCard).where(AgentRepoCard.repo_id == repo.id)).scalars().first()
    lb_rows = list(db.execute(select(EvalLeaderboardEntry).where(EvalLeaderboardEntry.repo_id == repo.id).order_by(asc(EvalLeaderboardEntry.rank_position)).limit(5)).scalars().all())
    return {
        "repo": {
            "id": repo.id,
            "slug": repo.slug,
            "name": repo.name,
            "description": repo.description,
            "language": repo.language,
            "default_branch": repo.default_branch,
            "clone_https": f"https://anvilgit.local/git/anvil-labs/{repo.slug}.git",
            "clone_ssh": f"git@anvilgit:anvil-labs/{repo.slug}.git",
        },
        "stars": star_cnt,
        "forks": fork_cnt,
        "open_pull_requests": open_prs,
        "latest_release": map_release(latest_rel) if latest_rel else None,
        "agent_card": map_agent_card(card, include_markdown=False) if card else None,
        "top_evals": [map_eval_leaderboard(e) for e in lb_rows],
        "hot_discussions": [map_discussion(d) for d in discussions],
    }


@router.get("/search/code")
def search_code_get(
    q: str = Query(default="def", max_length=512),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run semantic AST trigram code search (blocks ReDoS regexes with HTTP 400)."""
    return _execute_code_search(db, q, repo_id, limit)


@router.post("/search/code")
def search_code_post(
    payload: CodeSearchRequest = Body(default_factory=CodeSearchRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Structured POST semantic AST code search with strict ReDoS HTTP 400 defense."""
    return _execute_code_search(db, payload.query, payload.repo_id, payload.limit)


@router.post("/agent-cards/grade-preview")
def preview_agent_card_grade(
    payload: AgentCardPreviewRequest = Body(default_factory=AgentCardPreviewRequest),
) -> dict[str, Any]:
    """Parse, grade, and audit AGENTS.md / SKILL.md / MODEL_CARD.md without database mutation."""
    bundle = parse_and_grade_agent_card(
        agents_md=payload.agents_md,
        skill_md=payload.skill_md,
        model_card_md=payload.model_card_md,
    )
    audit = audit_card_consistency(bundle, max_recommended_tokens=payload.max_recommended_tokens)
    return {**bundle, "audit": audit, "rubric_max_points": dict(RUBRIC_MAX_POINTS)}


@router.get("/leaderboard/summary")
def leaderboard_hub_summary(
    benchmark_suite: str | None = Query(default=None),
    verified_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return ranked eval leaderboard, Wilson 95% CI, Pareto frontier, and suite metadata."""
    stmt = select(EvalLeaderboardEntry)
    if benchmark_suite:
        stmt = stmt.where(EvalLeaderboardEntry.benchmark_suite == benchmark_suite.strip())
    rows = list(db.execute(stmt).scalars().all())
    all_suites = sorted({r.benchmark_suite for r in db.execute(select(EvalLeaderboardEntry)).scalars().all()})
    ranking = rank_leaderboard_entries([_lb_input(r) for r in rows], benchmark_suite=benchmark_suite, verified_only=verified_only)
    return {**ranking, "available_suites": all_suites}


@router.post("/leaderboard/compare")
def compare_hub_leaderboard_entries(
    payload: LeaderboardCompareRequest = Body(default_factory=LeaderboardCompareRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compare two benchmark submissions side-by-side by UUID or inline metric dictionaries."""
    if payload.left_id and payload.right_id:
        left = resolve_gh_record_404(db, EvalLeaderboardEntry, payload.left_id, "EvalLeaderboardEntry")
        right = resolve_gh_record_404(db, EvalLeaderboardEntry, payload.right_id, "EvalLeaderboardEntry")
        return compare_leaderboard_submissions(_lb_input(left), _lb_input(right))
    return compare_leaderboard_submissions(
        payload.left or {"entry_code": "A", "overall_score": 88.0, "avg_cost_usd": 0.14},
        payload.right or {"entry_code": "B", "overall_score": 85.0, "avg_cost_usd": 0.08},
    )


@router.get("/pr-trail-train/rollup")
def pr_trail_train_rollup(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cross-link health rollup connecting Pull Requests, Agent Trails, and Merge Train Cars."""
    if repo_id:
        resolve_gh_record_404(db, Repository, repo_id, "Repository")
    summary = summarize_pr_trail_train_matrix(db, repo_id=repo_id)
    stmt = select(PullRequestRecord).order_by(desc(PullRequestRecord.updated_at)).limit(25)
    if repo_id:
        stmt = stmt.where(PullRequestRecord.repo_id == repo_id)
    prs = list(db.execute(stmt).scalars().all())
    links: list[dict[str, Any]] = []
    for pr in prs:
        trail = db.execute(select(AgentTrail).where(AgentTrail.id == pr.linked_trail_id)).scalars().first() if pr.linked_trail_id else None
        car = db.execute(select(MergeTrainCar).where(MergeTrainCar.id == pr.linked_merge_train_car_id)).scalars().first() if pr.linked_merge_train_car_id else None
        links.append(
            {
                "pr_id": pr.id,
                "pr_code": pr.pr_code,
                "title": pr.title,
                "pr_state": pr.state,
                "review_decision": pr.review_decision,
                "trail_code": trail.trail_code if trail else None,
                "trail_gate": trail.gate_decision if trail else None,
                "trail_tampers": trail.tamper_count if trail else 0,
                "train_car_code": car.car_code if car else None,
                "train_status": car.status if car else None,
            }
        )
    return {**summary, "links": links}


@router.post("/actions/lint")
def hub_actions_lint(
    payload: GitHubActionLintRequest = Body(default_factory=GitHubActionLintRequest),
) -> dict[str, Any]:
    """Compile .github/workflows YAML through the v2 hub with strict SSRF HTTP 400 validation."""
    return _compile_or_400(payload.raw_yaml).to_dict()


@router.post("/actions/dry-run")
def hub_actions_dry_run(
    payload: GitHubActionLintRequest = Body(default_factory=GitHubActionLintRequest),
) -> dict[str, Any]:
    """Simulate a .github/workflows matrix run with fail-fast cancellation and SSRF HTTP 400 guards."""
    try:
        return simulate_workflow_dry_run(
            payload.raw_yaml,
            event_name=payload.event_name,
            ref_name=payload.ref_name,
            actor=payload.actor,
            repository=payload.repository,
            inputs=payload.inputs,
            fail_job_ids=tuple(payload.fail_job_ids),
        )
    except HTTPException:
        raise
    except (WorkflowValidationError, GitLabCiParseError, GitLabCiCycleError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/actions/health")
def hub_actions_health(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize GitHub Actions workflow health, warnings, and run conclusions."""
    wf_stmt = select(GitHubActionWorkflow)
    run_stmt = select(GitHubActionRun)
    if repo_id:
        resolve_gh_record_404(db, Repository, repo_id, "Repository")
        wf_stmt = wf_stmt.where(GitHubActionWorkflow.repo_id == repo_id)
        run_stmt = run_stmt.where(GitHubActionRun.repo_id == repo_id)
    wfs = list(db.execute(wf_stmt).scalars().all())
    runs = list(db.execute(run_stmt).scalars().all())
    conclusions = Counter(r.conclusion for r in runs)
    finished = conclusions.get("success", 0) + conclusions.get("failure", 0) + conclusions.get("timed_out", 0)
    return {
        "workflow_count": len(wfs),
        "active_workflows": sum(1 for w in wfs if w.is_active),
        "by_validation_status": dict(Counter(w.validation_status for w in wfs)),
        "run_count": len(runs),
        "pass_rate_pct": round((conclusions.get("success", 0) / finished) * 100.0, 2) if finished else 0.0,
        "by_conclusion": dict(conclusions),
        "avg_duration_seconds": round(sum(float(r.duration_seconds or 0.0) for r in runs) / len(runs), 2) if runs else 0.0,
    }


@router.get("/lfs-ssh/health")
def hub_lfs_ssh_health(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Unified infrastructure health summary across Git LFS storage, locks, and SSH key fleet."""
    obj_stmt = select(LfsObject)
    lock_stmt = select(LfsLock)
    key_stmt = select(SshKeyRecord)
    if org_id:
        obj_stmt = obj_stmt.where(LfsObject.org_id == org_id)
        lock_stmt = lock_stmt.where(LfsLock.org_id == org_id)
        key_stmt = key_stmt.where(SshKeyRecord.org_id == org_id)
    if repo_id:
        resolve_gh_record_404(db, Repository, repo_id, "Repository")
        obj_stmt = obj_stmt.where(LfsObject.repo_id == repo_id)
        lock_stmt = lock_stmt.where(LfsLock.repo_id == repo_id)
    objs = list(db.execute(obj_stmt).scalars().all())
    locks = list(db.execute(lock_stmt).scalars().all())
    keys = list(db.execute(key_stmt).scalars().all())
    now = datetime.now(timezone.utc)
    expired_locks = 0
    for lk in locks:
        if lk.state == "active" and lk.expires_at is not None:
            exp = lk.expires_at if lk.expires_at.tzinfo is not None else lk.expires_at.replace(tzinfo=timezone.utc)
            if exp <= now:
                expired_locks += 1
    inv = summarize_key_inventory(
        [{"key_type": k.key_type, "state": k.state, "is_agent_key": k.is_agent_key, "is_signing_key": k.is_signing_key} for k in keys]
    )
    total_bytes = sum(int(o.size_bytes or 0) for o in objs)
    return {
        "lfs": {
            "total_objects": len(objs),
            "verified_objects": sum(1 for o in objs if o.verified),
            "corrupt_objects": sum(1 for o in objs if o.state == "corrupt"),
            "total_bytes": total_bytes,
            "total_mb": round(total_bytes / 1048576.0, 2),
            "active_locks": sum(1 for lk in locks if lk.state == "active"),
            "expired_active_locks": expired_locks,
        },
        "ssh": inv,
    }


@router.post("/ssh/authorize-command")
def hub_authorize_ssh_command(
    payload: SshCommandAuthRequest = Body(default_factory=SshCommandAuthRequest),
) -> dict[str, Any]:
    """Validate an incoming SSH_ORIGINAL_COMMAND through the v2 security hub."""
    return parse_and_authorize_git_ssh_command(
        payload.ssh_original_command,
        scopes=payload.scopes or ["git:read"],
        allowed_orgs=payload.allowed_orgs or None,
    )


@router.get("/community/pulse")
def hub_community_pulse(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Aggregate hot discussions, fork divergence, and recent published releases."""
    disc_stmt = select(DiscussionThread)
    fork_stmt = select(RepoFork)
    rel_stmt = select(ReleaseRecord).where(ReleaseRecord.is_draft.is_(False))
    if repo_id:
        resolve_gh_record_404(db, Repository, repo_id, "Repository")
        disc_stmt = disc_stmt.where(DiscussionThread.repo_id == repo_id)
        fork_stmt = fork_stmt.where(RepoFork.source_repo_id == repo_id)
        rel_stmt = rel_stmt.where(ReleaseRecord.repo_id == repo_id)
    discs = list(db.execute(disc_stmt).scalars().all())
    forks = list(db.execute(fork_stmt).scalars().all())
    rels = list(db.execute(rel_stmt.order_by(desc(ReleaseRecord.published_at)).limit(8)).scalars().all())
    hot = sorted(
        discs,
        key=lambda d: -score_discussion_activity(
            upvotes=int(d.upvote_count or 0),
            reply_count=len(d.replies_json or []),
            is_answered=bool(d.is_answered),
            is_pinned=bool(d.is_pinned),
        ),
    )[:8]
    return {
        "hot_discussions": [map_discussion(d) for d in hot],
        "fork_status_counts": dict(Counter(f.sync_status for f in forks)),
        "recent_releases": [map_release(r) for r in rels],
    }


@router.get("/exports/csv", response_model=None)
def hub_export_github_ai_csv(
    dataset: str = Query(default="pull_requests"),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export any v3.0.0 GitHub-for-AI dataset as OWASP formula-neutralized CSV."""
    key = dataset.strip().lower()
    if key == "pull_requests":
        stmt = select(PullRequestRecord).where(PullRequestRecord.repo_id == repo_id) if repo_id else select(PullRequestRecord)
        rows = list(db.execute(stmt.limit(limit)).scalars().all())
        cols = ("id", "pr_code", "title", "state", "review_decision", "source_branch", "target_branch")
        return build_gh_export_response(rows, map_pull_request, cols, fmt="csv", basename="hub_pull_requests")
    if key == "releases":
        stmt = select(ReleaseRecord).where(ReleaseRecord.repo_id == repo_id) if repo_id else select(ReleaseRecord)
        rows = list(db.execute(stmt.limit(limit)).scalars().all())
        cols = ("id", "release_code", "tag_name", "name", "status", "download_count")
        return build_gh_export_response(rows, map_release, cols, fmt="csv", basename="hub_releases")
    if key == "discussions":
        stmt = select(DiscussionThread).where(DiscussionThread.repo_id == repo_id) if repo_id else select(DiscussionThread)
        rows = list(db.execute(stmt.limit(limit)).scalars().all())
        cols = ("id", "discussion_code", "category", "title", "state", "upvote_count", "comment_count")
        return build_gh_export_response(rows, map_discussion, cols, fmt="csv", basename="hub_discussions")
    if key == "lfs_objects":
        stmt = select(LfsObject).where(LfsObject.repo_id == repo_id) if repo_id else select(LfsObject)
        rows = list(db.execute(stmt.limit(limit)).scalars().all())
        cols = ("id", "oid", "size_bytes", "storage_backend", "verified", "state")
        return build_gh_export_response(rows, map_lfs_object, cols, fmt="csv", basename="hub_lfs_objects")
    if key == "ssh_keys":
        rows = list(db.execute(select(SshKeyRecord).limit(limit)).scalars().all())
        cols = ("id", "key_code", "title", "key_type", "fingerprint_display", "state")
        return build_gh_export_response(rows, lambda r: map_ssh_key(r, include_public_key=False), cols, fmt="csv", basename="hub_ssh_keys")
    if key == "agent_cards":
        stmt = select(AgentRepoCard).where(AgentRepoCard.repo_id == repo_id) if repo_id else select(AgentRepoCard)
        rows = list(db.execute(stmt.limit(limit)).scalars().all())
        cols = ("id", "card_code", "source_file", "ai_readiness_score", "readiness_grade", "license_spdx")
        return build_gh_export_response(rows, lambda r: map_agent_card(r, include_markdown=False), cols, fmt="csv", basename="hub_agent_cards")
    if key == "eval_leaderboard":
        stmt = select(EvalLeaderboardEntry).where(EvalLeaderboardEntry.repo_id == repo_id) if repo_id else select(EvalLeaderboardEntry)
        rows = list(db.execute(stmt.limit(limit)).scalars().all())
        cols = ("id", "entry_code", "benchmark_suite", "model_name", "overall_score", "pass_rate_pct", "rank_position")
        return build_gh_export_response(rows, map_eval_leaderboard, cols, fmt="csv", basename="hub_eval_leaderboard")
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Unsupported dataset '{dataset}'. Expected pull_requests, releases, discussions, lfs_objects, ssh_keys, agent_cards, or eval_leaderboard",
    )


@router.get("/health")
def hub_github_ai_health(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Verify all 12 v3 tables are queryable and both SSRF and ReDoS guards actively reject attacks."""
    counts = count_github_ai_rows(db)
    ssrf_blocked = not ssrf_eng.audit_outbound_url("http://169.254.169.254/latest/meta-data/").allowed
    redos_blocked = False
    try:
        validate_regex_safe("(a+)+$")
    except HTTPException as exc:
        redos_blocked = exc.status_code == 400
    except ValueError:
        redos_blocked = True
    ok = ssrf_blocked and redos_blocked and len(counts) == 12
    total_repos = int(db.execute(select(func.count()).select_from(Repository)).scalar_one() or 0)
    return {
        "status": "ok" if ok else "degraded",
        "v3_table_count": len(counts),
        "repository_count": total_repos,
        "ssrf_guard_active": ssrf_blocked,
        "redos_guard_active": redos_blocked,
    }
