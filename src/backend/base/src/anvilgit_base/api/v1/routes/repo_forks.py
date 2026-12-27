"""API v1 router for repository forks, upstream sync planning, divergence analytics, and fork network graphs."""

from __future__ import annotations

import hashlib
from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.pr_community_engine import plan_fork_sync
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    make_gh_code,
    map_repo_fork,
    resolve_gh_record_404,
    resolve_scope_pair,
    resolve_secondary_repo,
    verify_gh_fk,
)
from anvilgit_base.api.v1.schemas.github_ai import ForkSyncPlanRequest, RepoForkCreate, RepoForkUpdate
from anvilgit_base.db.models import RepoFork, Repository, User
from anvilgit_base.db.models_github_ai import GITHUB_AI_STATUS_ENUMS
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/repo-forks", tags=["repo-forks"])

_FORK_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "org_id",
    "source_repo_id",
    "fork_repo_id",
    "fork_code",
    "default_branch",
    "sync_status",
    "ahead_by",
    "behind_by",
    "auto_sync_enabled",
    "last_synced_at",
)


def _fork_filter_stmt(
    *,
    org_id: str | None = None,
    source_repo_id: str | None = None,
    fork_repo_id: str | None = None,
    sync_status: str | None = None,
    auto_sync_enabled: bool | None = None,
) -> Any:
    stmt = select(RepoFork)
    if org_id:
        stmt = stmt.where(RepoFork.org_id == org_id)
    if source_repo_id:
        stmt = stmt.where(RepoFork.source_repo_id == source_repo_id)
    if fork_repo_id:
        stmt = stmt.where(RepoFork.fork_repo_id == fork_repo_id)
    if sync_status:
        stmt = stmt.where(RepoFork.sync_status == sync_status.strip().lower())
    if auto_sync_enabled is not None:
        stmt = stmt.where(RepoFork.auto_sync_enabled.is_(auto_sync_enabled))
    return stmt


def _derive_sync_status(ahead_by: int, behind_by: int, current: str = "in_sync") -> str:
    if current == "conflict":
        return "conflict"
    if ahead_by == 0 and behind_by == 0:
        return "in_sync"
    if behind_by > 0 and ahead_by == 0:
        return "behind"
    if ahead_by > 0 and behind_by == 0:
        return "ahead"
    return "diverged"


def _synthesize_fork_shadow_repo(db: Session, source_repo: Repository, org_id: str, suffix: str) -> Repository:
    slug = f"{source_repo.slug[:42]}-fk-{suffix.lower()}"
    existing = db.execute(select(Repository).where(Repository.org_id == org_id, Repository.slug == slug)).scalars().first()
    if existing is not None:
        return existing
    fork_repo = Repository(
        org_id=org_id,
        slug=slug,
        name=f"{source_repo.name} (Fork {suffix})",
        description=f"Fork of {source_repo.slug} for AI agent experiments.",
        default_branch=source_repo.default_branch,
        language=source_repo.language,
        visibility=source_repo.visibility,
        object_format=source_repo.object_format,
        max_stack_depth=source_repo.max_stack_depth,
    )
    db.add(fork_repo)
    db.flush()
    return fork_repo


def _load_repo_labels(db: Session, repo_ids: set[str]) -> dict[str, dict[str, str]]:
    if not repo_ids:
        return {}
    rows = db.execute(select(Repository).where(Repository.id.in_(sorted(repo_ids)))).scalars().all()
    return {r.id: {"slug": r.slug, "name": r.name, "language": r.language} for r in rows}


@router.get("")
def list_repo_forks(
    org_id: str | None = Query(default=None),
    source_repo_id: str | None = Query(default=None),
    fork_repo_id: str | None = Query(default=None),
    sync_status: str | None = Query(default=None),
    auto_sync_enabled: bool | None = Query(default=None),
    min_behind: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List repository forks with upstream divergence and auto-sync filters."""
    stmt = _fork_filter_stmt(
        org_id=org_id,
        source_repo_id=source_repo_id,
        fork_repo_id=fork_repo_id,
        sync_status=sync_status,
        auto_sync_enabled=auto_sync_enabled,
    ).order_by(desc(RepoFork.updated_at))
    if min_behind > 0:
        stmt = stmt.where(RepoFork.behind_by >= min_behind)
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_repo_fork)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_repo_fork(
    payload: RepoForkCreate = Body(default_factory=RepoForkCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Register a fork relationship (empty {} provisions a fresh fork repository row)."""
    org, source_repo = resolve_scope_pair(db, payload.org_id, payload.source_repo_id)
    forked_by_id = verify_gh_fk(db, User, payload.forked_by_id, "User")
    code = (payload.fork_code or make_gh_code("FRK")).strip().upper()
    if payload.fork_repo_id:
        fork_repo = resolve_secondary_repo(db, payload.fork_repo_id)
        if fork_repo.id == source_repo.id:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A repository cannot fork itself")
    else:
        fork_repo = _synthesize_fork_shadow_repo(db, source_repo, org.id, code[-6:])
    dup = db.execute(
        select(RepoFork).where(RepoFork.source_repo_id == source_repo.id, RepoFork.fork_repo_id == fork_repo.id)
    ).scalars().first()
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Fork link already exists between '{source_repo.id}' and '{fork_repo.id}'",
        )
    derived_status = payload.sync_status if "sync_status" in payload.model_fields_set else _derive_sync_status(payload.ahead_by, payload.behind_by)
    row = RepoFork(
        org_id=org.id,
        source_repo_id=source_repo.id,
        fork_repo_id=fork_repo.id,
        forked_by_id=forked_by_id,
        fork_code=code,
        default_branch=payload.default_branch or source_repo.default_branch,
        sync_status=derived_status,
        ahead_by=payload.ahead_by,
        behind_by=payload.behind_by,
        last_synced_sha=payload.last_synced_sha,
        upstream_head_sha=payload.upstream_head_sha,
        auto_sync_enabled=payload.auto_sync_enabled,
        last_synced_at=datetime.now(timezone.utc) if derived_status == "in_sync" else None,
    )
    db.add(row)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="repo_fork.create",
        resource_type="repo_fork",
        resource_id=row.id,
        payload={"fork_code": row.fork_code, "source_repo_id": source_repo.id, "fork_repo_id": fork_repo.id},
    )
    db.commit()
    db.refresh(row)
    return map_repo_fork(row)


@router.get("/stats")
def get_repo_fork_stats(
    org_id: str | None = Query(default=None),
    source_repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize fork graph counts, divergence averages, auto-sync adoption, and conflicts."""
    rows = list(db.execute(_fork_filter_stmt(org_id=org_id, source_repo_id=source_repo_id)).scalars().all())
    by_status = Counter(r.sync_status for r in rows)
    total_ahead = sum(int(r.ahead_by or 0) for r in rows)
    total_behind = sum(int(r.behind_by or 0) for r in rows)
    auto_sync = sum(1 for r in rows if r.auto_sync_enabled)
    conflict_cnt = by_status.get("conflict", 0)
    return {
        "total_forks": len(rows),
        "in_sync_count": by_status.get("in_sync", 0),
        "diverged_count": by_status.get("diverged", 0) + by_status.get("behind", 0) + by_status.get("ahead", 0),
        "conflict_count": conflict_cnt,
        "auto_sync_enabled_count": auto_sync,
        "avg_ahead_by": round(total_ahead / len(rows), 2) if rows else 0.0,
        "avg_behind_by": round(total_behind / len(rows), 2) if rows else 0.0,
        "max_behind_by": max((int(r.behind_by or 0) for r in rows), default=0),
        "by_sync_status": dict(by_status),
    }


@router.get("/export", response_model=None)
def export_repo_forks(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    source_repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export fork records as OWASP formula-neutralized CSV, JSONL, or JSON."""
    rows = list(db.execute(_fork_filter_stmt(org_id=org_id, source_repo_id=source_repo_id).order_by(desc(RepoFork.updated_at))).scalars().all())
    return build_gh_export_response(rows, map_repo_fork, _FORK_EXPORT_COLS, fmt=fmt, basename="repo_forks_export")


@router.get("/diverged")
def list_diverged_forks(
    source_repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List forks that are behind, ahead, diverged, or conflicted relative to upstream."""
    stmt = select(RepoFork).where(RepoFork.sync_status.in_(("behind", "ahead", "diverged", "conflict")))
    if source_repo_id:
        stmt = stmt.where(RepoFork.source_repo_id == source_repo_id)
    rows = list(db.execute(stmt.order_by(desc(RepoFork.behind_by), desc(RepoFork.ahead_by))).scalars().all())
    return {"count": len(rows), "items": [map_repo_fork(r) for r in rows]}


@router.get("/network/{repo_id}")
def get_fork_network_graph(repo_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return upstream parent and downstream fork topology centered around a repository."""
    center = resolve_gh_record_404(db, Repository, repo_id, "Repository")
    downstream = list(db.execute(select(RepoFork).where(RepoFork.source_repo_id == center.id)).scalars().all())
    upstream = list(db.execute(select(RepoFork).where(RepoFork.fork_repo_id == center.id)).scalars().all())
    all_ids = {center.id} | {f.fork_repo_id for f in downstream} | {f.source_repo_id for f in upstream}
    labels = _load_repo_labels(db, all_ids)
    nodes = [
        {"repo_id": rid, "slug": info["slug"], "name": info["name"], "is_center": rid == center.id}
        for rid, info in sorted(labels.items())
    ]
    edges = [
        {
            "fork_id": f.id,
            "fork_code": f.fork_code,
            "source_repo_id": f.source_repo_id,
            "fork_repo_id": f.fork_repo_id,
            "sync_status": f.sync_status,
            "ahead_by": f.ahead_by,
            "behind_by": f.behind_by,
        }
        for f in (upstream + downstream)
    ]
    return {"center_repo_id": center.id, "upstream_count": len(upstream), "downstream_count": len(downstream), "nodes": nodes, "edges": edges}


@router.get("/stale/summary")
def list_stale_forks_summary(
    min_behind_commits: int = Query(default=3, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Identify forks lagging upstream beyond a configurable commit threshold."""
    rows = list(db.execute(select(RepoFork).where(RepoFork.behind_by >= min_behind_commits)).scalars().all())
    rows.sort(key=lambda r: (-int(r.behind_by or 0), r.fork_code))
    return {
        "threshold_behind_by": min_behind_commits,
        "stale_count": len(rows),
        "auto_sync_candidates": [r.fork_code for r in rows if r.auto_sync_enabled],
        "items": [map_repo_fork(r) for r in rows],
    }


@router.get("/auto-sync")
def list_auto_sync_forks(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return forks configured with scheduled upstream auto-sync enabled."""
    rows = list(db.execute(_fork_filter_stmt(auto_sync_enabled=True)).scalars().all())
    return {"count": len(rows), "items": [map_repo_fork(r) for r in rows]}


@router.get("/in-sync")
def list_in_sync_forks(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return forks currently matching upstream head commit."""
    rows = list(db.execute(_fork_filter_stmt(sync_status="in_sync")).scalars().all())
    return {"count": len(rows), "items": [map_repo_fork(r) for r in rows]}


@router.get("/behind")
def list_behind_forks(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return forks trailing upstream requiring fast-forward or rebase sync."""
    rows = list(db.execute(select(RepoFork).where(RepoFork.behind_by > 0).order_by(desc(RepoFork.behind_by))).scalars().all())
    return {"count": len(rows), "items": [map_repo_fork(r) for r in rows]}


@router.get("/{fork_id}")
def get_repo_fork(fork_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single RepoFork record enriched with source and fork repo slugs."""
    row = resolve_gh_record_404(db, RepoFork, fork_id, "RepoFork")
    data = map_repo_fork(row)
    labels = _load_repo_labels(db, {row.source_repo_id, row.fork_repo_id})
    data["source_repo"] = labels.get(row.source_repo_id)
    data["fork_repo"] = labels.get(row.fork_repo_id)
    return data


@router.patch("/{fork_id}")
def update_repo_fork(
    fork_id: str,
    payload: RepoForkUpdate = Body(default_factory=RepoForkUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update fork branch, divergence counters, auto-sync toggle, or sync status."""
    row = resolve_gh_record_404(db, RepoFork, fork_id, "RepoFork")
    fields = payload.model_fields_set
    for attr in ("default_branch", "ahead_by", "behind_by", "last_synced_sha", "upstream_head_sha", "auto_sync_enabled"):
        if attr in fields and getattr(payload, attr) is not None:
            setattr(row, attr, getattr(payload, attr))
    if "sync_status" in fields and payload.sync_status is not None:
        row.sync_status = payload.sync_status
    elif "ahead_by" in fields or "behind_by" in fields:
        row.sync_status = _derive_sync_status(int(row.ahead_by or 0), int(row.behind_by or 0), row.sync_status)
    db.commit()
    db.refresh(row)
    return map_repo_fork(row)


@router.delete("/{fork_id}")
def delete_repo_fork(fork_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a fork link record and emit an append-only audit entry."""
    return delete_gh_row_with_audit(
        db,
        model=RepoFork,
        obj_id=fork_id,
        label="RepoFork",
        action="repo_fork.delete",
        resource_type="repo_fork",
        code_attr="fork_code",
    )


@router.post("/{fork_id}/plan-sync")
def plan_single_fork_sync(
    fork_id: str,
    payload: ForkSyncPlanRequest = Body(default_factory=ForkSyncPlanRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute exact fast-forward/rebase/conflict sync plan against upstream commits."""
    row = resolve_gh_record_404(db, RepoFork, fork_id, "RepoFork")
    upstream_commits = payload.upstream_commits or [f"up-{i}" for i in range(int(row.behind_by or 0))]
    fork_commits = payload.fork_commits or [f"fk-{i}" for i in range(int(row.ahead_by or 0))]
    plan = plan_fork_sync(
        upstream_commits=upstream_commits,
        fork_commits=fork_commits,
        upstream_changed_files=payload.upstream_changed_files,
        fork_changed_files=payload.fork_changed_files,
        default_branch=row.default_branch,
    )
    row.sync_status = plan["sync_status"]
    row.ahead_by = plan["ahead_by"]
    row.behind_by = plan["behind_by"]
    db.commit()
    db.refresh(row)
    return {"fork_id": row.id, "fork_code": row.fork_code, "plan": plan, "fork": map_repo_fork(row)}


@router.post("/{fork_id}/mark-synced")
def mark_fork_synced(
    fork_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark a fork synchronized with upstream head SHA, resetting behind_by to zero."""
    row = resolve_gh_record_404(db, RepoFork, fork_id, "RepoFork")
    sha = str(body.get("head_sha") or row.upstream_head_sha or "").strip()
    if not sha:
        sha = hashlib.sha1(f"{row.fork_code}:{datetime.now(timezone.utc).isoformat()}".encode("utf-8"), usedforsecurity=False).hexdigest()
    row.last_synced_sha = sha
    row.upstream_head_sha = sha
    row.behind_by = 0
    row.ahead_by = max(0, int(body.get("ahead_by", 0)))
    row.sync_status = "ahead" if row.ahead_by > 0 else "in_sync"
    row.last_synced_at = datetime.now(timezone.utc)
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="repo_fork.synced",
        resource_type="repo_fork",
        resource_id=row.id,
        payload={"fork_code": row.fork_code, "sha": sha[:12], "sync_status": row.sync_status},
    )
    db.commit()
    db.refresh(row)
    return {"synced": True, "fork": map_repo_fork(row)}


@router.post("/{fork_id}/sync-status")
def override_fork_sync_status(
    fork_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update a fork's sync_status explicitly after validating enum membership."""
    row = resolve_gh_record_404(db, RepoFork, fork_id, "RepoFork")
    target = str(body.get("sync_status") or "").strip().lower()
    if target not in GITHUB_AI_STATUS_ENUMS["fork_sync_status"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid sync_status '{target}'; expected {GITHUB_AI_STATUS_ENUMS['fork_sync_status']}",
        )
    row.sync_status = target
    db.commit()
    db.refresh(row)
    return {"fork_id": row.id, "sync_status": row.sync_status, "fork": map_repo_fork(row)}


@router.post("/{fork_id}/toggle-auto-sync")
def toggle_fork_auto_sync(fork_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Toggle scheduled upstream auto-sync for a fork."""
    row = resolve_gh_record_404(db, RepoFork, fork_id, "RepoFork")
    row.auto_sync_enabled = not bool(row.auto_sync_enabled)
    db.commit()
    db.refresh(row)
    return {"fork_id": row.id, "auto_sync_enabled": row.auto_sync_enabled}


@router.get("/compare/{fork_id}/commands")
def get_fork_git_cli_commands(fork_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Emit safe copy-paste Git CLI commands for configuring upstream and syncing a fork."""
    row = resolve_gh_record_404(db, RepoFork, fork_id, "RepoFork")
    labels = _load_repo_labels(db, {row.source_repo_id, row.fork_repo_id})
    src_slug = labels.get(row.source_repo_id, {}).get("slug", "upstream-repo")
    fk_slug = labels.get(row.fork_repo_id, {}).get("slug", "fork-repo")
    branch = row.default_branch
    return {
        "fork_code": row.fork_code,
        "upstream_slug": src_slug,
        "fork_slug": fk_slug,
        "branch": branch,
        "commands": [
            f"git remote add upstream git@anvilgit:anvil-labs/{src_slug}.git",
            f"git fetch upstream {branch}",
            f"git rebase upstream/{branch}" if row.ahead_by > 0 else f"git merge --ff-only upstream/{branch}",
            f"git push --force-with-lease origin {branch}" if row.ahead_by > 0 else f"git push origin {branch}",
        ],
    }


@router.get("/health/conflicts")
def list_fork_conflict_hotspots(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize forks flagged with conflict status requiring manual maintainer review."""
    rows = list(db.execute(select(RepoFork).where(RepoFork.sync_status == "conflict")).scalars().all())
    by_source = Counter(r.source_repo_id for r in rows)
    return {
        "conflict_count": len(rows),
        "impacted_source_repos": dict(by_source),
        "forks": [map_repo_fork(r) for r in rows],
    }


@router.post("/batch-plan-sync")
def batch_plan_fork_sync(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute sync strategy recommendations across multiple forks in one request."""
    source_repo_id = body.get("source_repo_id")
    stmt = _fork_filter_stmt(source_repo_id=str(source_repo_id) if source_repo_id else None)
    rows = list(db.execute(stmt).scalars().all())
    plans: list[dict[str, Any]] = []
    strategy_counts: Counter[str] = Counter()
    for row in rows:
        plan = plan_fork_sync(
            upstream_commits=[f"up-{i}" for i in range(int(row.behind_by or 0))],
            fork_commits=[f"fk-{i}" for i in range(int(row.ahead_by or 0))],
            default_branch=row.default_branch,
        )
        strategy_counts[plan["strategy"]] += 1
        plans.append(
            {
                "fork_id": row.id,
                "fork_code": row.fork_code,
                "sync_status": plan["sync_status"],
                "strategy": plan["strategy"],
                "ahead_by": plan["ahead_by"],
                "behind_by": plan["behind_by"],
            }
        )
    return {"evaluated_forks": len(plans), "by_strategy": dict(strategy_counts), "plans": plans}


@router.get("/{fork_id}/pr-draft")
def build_upstream_pr_draft_from_fork(fork_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Build a ready-to-submit Pull Request creation payload targeting a fork's upstream repository."""
    row = resolve_gh_record_404(db, RepoFork, fork_id, "RepoFork")
    labels = _load_repo_labels(db, {row.source_repo_id, row.fork_repo_id})
    src_info = labels.get(row.source_repo_id, {"slug": "upstream", "name": "Upstream"})
    fk_info = labels.get(row.fork_repo_id, {"slug": "fork", "name": "Fork"})
    eligible = int(row.ahead_by or 0) > 0 and row.sync_status != "conflict"
    return {
        "eligible_for_pr": eligible,
        "blocker": None if eligible else ("conflict_detected" if row.sync_status == "conflict" else "no_ahead_commits"),
        "draft_payload": {
            "repo_id": row.source_repo_id,
            "source_repo_id": row.fork_repo_id,
            "is_cross_fork": True,
            "source_branch": row.default_branch,
            "target_branch": row.default_branch,
            "title": f"feat: contribute {row.ahead_by} commit(s) from {fk_info['slug']}",
            "body": f"Cross-fork PR from `{fk_info['slug']}` into `{src_info['slug']}` ({row.ahead_by} ahead, {row.behind_by} behind).",
        },
    }


@router.get("/policy/divergence-budget")
def evaluate_fork_divergence_budget(
    max_behind: int = Query(default=10, ge=1, le=500),
    max_ahead: int = Query(default=25, ge=1, le=500),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Audit active forks against organizational divergence SLA thresholds."""
    rows = list(db.execute(select(RepoFork)).scalars().all())
    breaches: list[dict[str, Any]] = []
    for row in rows:
        reasons: list[str] = []
        if int(row.behind_by or 0) > max_behind:
            reasons.append(f"behind_by={row.behind_by}>{max_behind}")
        if int(row.ahead_by or 0) > max_ahead:
            reasons.append(f"ahead_by={row.ahead_by}>{max_ahead}")
        if row.sync_status == "conflict":
            reasons.append("conflict_state")
        if reasons:
            breaches.append({"fork_code": row.fork_code, "reasons": reasons, "auto_sync_enabled": row.auto_sync_enabled})
    return {
        "total_forks": len(rows),
        "compliant_count": len(rows) - len(breaches),
        "breach_count": len(breaches),
        "thresholds": {"max_behind": max_behind, "max_ahead": max_ahead},
        "breaches": breaches,
    }

