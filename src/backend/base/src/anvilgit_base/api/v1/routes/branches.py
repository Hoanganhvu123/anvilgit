"""Branches API router: CRUD, DAG compare, protect/unprotect sync, rename, FF simulation, and cleanup."""

from __future__ import annotations

import fnmatch
import hashlib
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.db.models import (
    AgentTrail,
    AuditLog,
    Branch,
    BranchProtectionRule,
    CommitRecord,
    Repository,
    Worktree,
    compute_audit_log_hash,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.object_store import RefUpdateError, validate_ref_name

router = APIRouter(prefix="/branches", tags=["branches"])

BRANCH_CATEGORIES = ("default", "release", "stack", "feature", "hotfix", "other")
CLEANUP_MODES = ("merged", "stale", "unprotected_non_default")
SORT_FIELDS = {
    "name": Branch.name,
    "updated_at": Branch.updated_at,
    "created_at": Branch.created_at,
    "ahead_count": Branch.ahead_count,
    "behind_count": Branch.behind_count,
}


class BranchCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    name: str | None = None
    head_sha: str | None = None
    is_default: bool = False
    is_protected: bool | None = None
    ahead_count: int = Field(default=0, ge=0)
    behind_count: int = Field(default=0, ge=0)
    last_commit_message: str = ""

    @model_validator(mode="after")
    def _validate_branch_create(self) -> BranchCreatePayload:
        if "name" in self.model_fields_set and self.name is not None:
            try:
                validate_ref_name(f"refs/heads/{self.name.strip()}")
            except RefUpdateError as exc:
                raise ValueError(str(exc)) from exc
        if "head_sha" in self.model_fields_set and self.head_sha is not None:
            clean = self.head_sha.strip().lower()
            if len(clean) not in (40, 64) or not all(ch in "0123456789abcdef" for ch in clean):
                raise ValueError("head_sha must be a 40-char SHA-1 or 64-char SHA-256 hex string")
        return self


class BranchUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    head_sha: str | None = None
    is_default: bool | None = None
    is_protected: bool | None = None
    ahead_count: int | None = Field(default=None, ge=0)
    behind_count: int | None = Field(default=None, ge=0)
    last_commit_message: str | None = None

    @model_validator(mode="after")
    def _validate_branch_update(self) -> BranchUpdatePayload:
        if "head_sha" in self.model_fields_set and self.head_sha is not None:
            clean = self.head_sha.strip().lower()
            if len(clean) not in (40, 64) or not all(ch in "0123456789abcdef" for ch in clean):
                raise ValueError("Invalid head_sha hex digest")
        return self


class BranchRenamePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    new_name: str
    migrate_worktrees: bool = True


class BranchProtectPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    sync_rule: bool = True
    block_force_push: bool = True
    block_delete: bool = True
    require_trail_gate: bool = True
    min_eval_score: float = Field(default=80.0, ge=0.0, le=100.0)


class BranchUnprotectPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    disable_exact_rule: bool = True
    force: bool = False


class FastForwardSimPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    source_branch: str
    target_branch: str | None = None


class BulkCleanupPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    mode: str = "stale"
    min_age_days: int = Field(default=14, ge=0, le=3650)
    pattern: str = "*"
    exclude_patterns: list[str] = Field(default_factory=lambda: ["main", "master", "release/*"])
    dry_run: bool = True


class BulkProtectSyncPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    dry_run: bool = False


class BulkBranchCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    items: list[BranchCreatePayload] = Field(default_factory=list, max_length=50)
    dry_run: bool = False


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _classify_branch(name: str, is_default: bool) -> str:
    if is_default or name in ("main", "master"):
        return "default"
    if name.startswith("release/"):
        return "release"
    if name.startswith("stack/"):
        return "stack"
    if name.startswith("hotfix/"):
        return "hotfix"
    if name.startswith(("feat/", "feature/", "fix/", "chore/")):
        return "feature"
    return "other"


def _matching_rules_for_branch(db: Session, repo_id: str, branch_name: str, *, only_enabled: bool = True) -> list[BranchProtectionRule]:
    stmt = select(BranchProtectionRule).where(BranchProtectionRule.repo_id == repo_id)
    if only_enabled:
        stmt = stmt.where(BranchProtectionRule.is_enabled.is_(True))
    rules = list(db.execute(stmt).scalars().all())
    return [r for r in rules if fnmatch.fnmatch(branch_name, r.pattern)]


def _branch_row_dict(branch: Branch, matched_patterns: list[str] | None = None) -> dict[str, Any]:
    return {
        "id": branch.id,
        "repo_id": branch.repo_id,
        "name": branch.name,
        "head_sha": branch.head_sha,
        "short_sha": branch.head_sha[:10],
        "category": _classify_branch(branch.name, branch.is_default),
        "is_default": branch.is_default,
        "is_protected": branch.is_protected,
        "ahead_count": branch.ahead_count,
        "behind_count": branch.behind_count,
        "last_commit_message": branch.last_commit_message,
        "matched_protection_patterns": matched_patterns if matched_patterns is not None else [],
        "created_at": branch.created_at.isoformat() if branch.created_at else None,
        "updated_at": branch.updated_at.isoformat() if branch.updated_at else None,
    }


def _resolve_repo(db: Session, repo_id: str | None) -> Repository:
    if repo_id is None:
        first_repo = db.execute(select(Repository).order_by(Repository.created_at.asc()).limit(1)).scalars().first()
        if first_repo is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No repository available for branch operation")
        return first_repo
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    return repo


def _append_branch_event(db: Session, repo: Repository, event_action: str, branch_id: str, meta: dict[str, Any]) -> int:
    tail = db.execute(select(AuditLog).where(AuditLog.org_id == repo.org_id).order_by(AuditLog.sequence.desc()).limit(1)).scalars().first()
    next_seq = 1 if tail is None else tail.sequence + 1
    prior = "0" * 64 if tail is None else tail.entry_hash
    body = {**meta, "default_branch": repo.default_branch}
    digest = compute_audit_log_hash(prior, next_seq, "api:branches", event_action, "branch", branch_id, body)
    entry = AuditLog(org_id=repo.org_id, sequence=next_seq, actor_label="api:branches", action=event_action, resource_type="branch", resource_id=branch_id, payload_json=body, prev_hash=prior, entry_hash=digest)
    db.add(entry)
    return next_seq


def _commit_ancestor_set(parent_map: dict[str, list[str]], start_sha: str, max_nodes: int = 200) -> set[str]:
    seen: set[str] = set()
    queue: deque[str] = deque([start_sha])
    while queue and len(seen) < max_nodes:
        sha = queue.popleft()
        if not sha or sha in seen:
            continue
        seen.add(sha)
        for p_sha in parent_map.get(sha, []):
            if p_sha not in seen:
                queue.append(p_sha)
    return seen


def _compare_pair(db: Session, repo_id: str, base_br: Branch, head_br: Branch) -> dict[str, Any]:
    commits = list(db.execute(select(CommitRecord).where(CommitRecord.repo_id == repo_id)).scalars().all())
    parent_map = {c.sha: list(c.parent_shas_json or []) for c in commits}
    base_anc = _commit_ancestor_set(parent_map, base_br.head_sha)
    head_anc = _commit_ancestor_set(parent_map, head_br.head_sha)
    only_head = sorted(head_anc - base_anc)
    only_base = sorted(base_anc - head_anc)
    common = base_anc & head_anc
    identical = base_br.head_sha == head_br.head_sha
    can_ff = identical or (base_br.head_sha in head_anc)
    if identical:
        relation = "identical"
    elif can_ff:
        relation = "ahead"
    elif head_br.head_sha in base_anc:
        relation = "behind"
    else:
        relation = "diverged"
    ahead = len(only_head) if commits else head_br.ahead_count
    behind = len(only_base) if commits else head_br.behind_count
    risk = min(100, ahead * 8 + behind * 12 + (25 if relation == "diverged" else 0))
    return {
        "repo_id": repo_id,
        "base": base_br.name,
        "base_sha": base_br.head_sha,
        "head": head_br.name,
        "head_sha": head_br.head_sha,
        "relation": relation,
        "can_fast_forward": can_ff,
        "ahead_by": ahead,
        "behind_by": behind,
        "common_ancestor_count": len(common),
        "head_only_shas": only_head[:20],
        "base_only_shas": only_base[:20],
        "divergence_risk_score": risk,
    }


def _collect_export_branches(db: Session, repo_id: str | None) -> list[dict[str, Any]]:
    stmt = select(Branch).order_by(Branch.repo_id.asc(), Branch.name.asc())
    if repo_id:
        stmt = stmt.where(Branch.repo_id == repo_id)
    items = list(db.execute(stmt).scalars().all())
    return [
        {
            "id": b.id,
            "repo_id": b.repo_id,
            "name": b.name,
            "category": _classify_branch(b.name, b.is_default),
            "head_sha": b.head_sha,
            "is_default": b.is_default,
            "is_protected": b.is_protected,
            "ahead_count": b.ahead_count,
            "behind_count": b.behind_count,
            "last_commit_message": b.last_commit_message,
        }
        for b in items
    ]


@router.get("/enums")
def get_branch_enums() -> dict[str, Any]:
    return {"categories": list(BRANCH_CATEGORIES), "cleanup_modes": list(CLEANUP_MODES), "sort_fields": sorted(SORT_FIELDS.keys())}


@router.get("/stats")
def get_branch_stats(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(Branch)
    if repo_id:
        stmt = stmt.where(Branch.repo_id == repo_id)
    branches = list(db.execute(stmt).scalars().all())
    by_category: dict[str, int] = {}
    by_repo: dict[str, int] = {}
    protected_cnt = 0
    default_cnt = 0
    ahead_sum = 0
    behind_sum = 0
    diverged_cnt = 0
    for br in branches:
        cat = _classify_branch(br.name, br.is_default)
        by_category[cat] = by_category.get(cat, 0) + 1
        by_repo[br.repo_id] = by_repo.get(br.repo_id, 0) + 1
        protected_cnt += int(br.is_protected)
        default_cnt += int(br.is_default)
        ahead_sum += br.ahead_count
        behind_sum += br.behind_count
        if br.ahead_count > 0 and br.behind_count > 0:
            diverged_cnt += 1
    total = len(branches)
    return {
        "total_branches": total,
        "protected_count": protected_cnt,
        "unprotected_count": total - protected_cnt,
        "default_count": default_cnt,
        "diverged_count": diverged_cnt,
        "protection_ratio": round(protected_cnt / total, 4) if total else 0.0,
        "total_ahead_commits": ahead_sum,
        "total_behind_commits": behind_sum,
        "by_category": by_category,
        "by_repo": by_repo,
    }


@router.get("/summary")
def get_branch_summary(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    repo_stmt = select(Repository)
    if repo_id:
        repo_stmt = repo_stmt.where(Repository.id == repo_id)
    repos = list(db.execute(repo_stmt).scalars().all())
    summaries: list[dict[str, Any]] = []
    for repo in repos:
        rows = list(db.execute(select(Branch).where(Branch.repo_id == repo.id)).scalars().all())
        prot = sum(1 for b in rows if b.is_protected)
        max_ahead = max((b.ahead_count for b in rows), default=0)
        max_behind = max((b.behind_count for b in rows), default=0)
        summaries.append(
            {
                "repo_id": repo.id,
                "repo_slug": repo.slug,
                "default_branch": repo.default_branch,
                "branch_count": len(rows),
                "protected_count": prot,
                "coverage_pct": round((prot / len(rows)) * 100.0, 2) if rows else 0.0,
                "max_ahead": max_ahead,
                "max_behind": max_behind,
            }
        )
    return {"repo_count": len(summaries), "summaries": summaries}


@router.get("/compare")
def compare_branches(
    base: str = Query(...),
    head: str = Query(...),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = _resolve_repo(db, repo_id)
    base_br = db.execute(select(Branch).where(Branch.repo_id == repo.id, Branch.name == base)).scalars().first()
    head_br = db.execute(select(Branch).where(Branch.repo_id == repo.id, Branch.name == head)).scalars().first()
    if base_br is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Base branch '{base}' not found")
    if head_br is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Head branch '{head}' not found")
    return _compare_pair(db, repo.id, base_br, head_br)


@router.get("/export")
@router.get("/export/csv")
def export_branches_csv(
    repo_id: str | None = Query(default=None),
    protected_only: bool = Query(default=False),
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    rows = _collect_export_branches(db, repo_id)
    if protected_only:
        rows = [b for b in rows if b["is_protected"]]
    if category:
        rows = [b for b in rows if b["category"] == category]
    headers = ("id", "repo_id", "name", "category", "head_sha", "is_default", "is_protected", "ahead_count", "behind_count", "last_commit_message")
    fname = sanitize_export_filename("anvilgit_branches.csv", default_ext=".csv")
    return Response(content=rows_to_csv_bytes(rows, fieldnames=headers), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-Branch-Export-Rows": str(len(rows)), "X-Branch-Category": category or "all"})


@router.get("/export/json", response_model=None)
def export_branches_json(
    repo_id: str | None = Query(default=None),
    protected_only: bool = Query(default=False),
    as_jsonl: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Any:
    rows = _collect_export_branches(db, repo_id)
    if protected_only:
        rows = [b for b in rows if b["is_protected"]]
    if as_jsonl:
        fname = sanitize_export_filename("anvilgit_branches.jsonl", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(rows), media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return {"count": len(rows), "protected_count": sum(1 for r in rows if r["is_protected"]), "items": rows}


@router.post("/simulate-ff")
def simulate_fast_forward(payload: FastForwardSimPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = _resolve_repo(db, payload.repo_id)
    target_name = payload.target_branch or repo.default_branch
    src = db.execute(select(Branch).where(Branch.repo_id == repo.id, Branch.name == payload.source_branch)).scalars().first()
    dst = db.execute(select(Branch).where(Branch.repo_id == repo.id, Branch.name == target_name)).scalars().first()
    if src is None or dst is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source or target branch does not exist in repo")
    cmp_res = _compare_pair(db, repo.id, dst, src)
    open_trails = db.execute(
        select(AgentTrail).where(AgentTrail.repo_id == repo.id, AgentTrail.source_branch == src.name, AgentTrail.target_branch == dst.name)
    ).scalars().all()
    rules = _matching_rules_for_branch(db, repo.id, dst.name)
    blockers: list[str] = []
    if not cmp_res["can_fast_forward"]:
        blockers.append("Branches have diverged; rebase required before fast-forward")
    if any(r.require_trail_gate for r in rules) and not any(t.gate_decision in ("pass", "waived") for t in open_trails):
        blockers.append("Target branch requires a passing or waived Agent Trail Gate")
    return {
        "eligible": len(blockers) == 0,
        "blockers": blockers,
        "comparison": cmp_res,
        "matching_rules": [r.pattern for r in rules],
        "trail_count": len(open_trails),
    }


@router.post("/bulk-cleanup")
def bulk_cleanup_branches(payload: BulkCleanupPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    if payload.mode not in CLEANUP_MODES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"mode must be one of {CLEANUP_MODES}")
    stmt = select(Branch)
    if payload.repo_id:
        stmt = stmt.where(Branch.repo_id == payload.repo_id)
    branches = list(db.execute(stmt).scalars().all())
    cutoff = _now_utc() - timedelta(days=payload.min_age_days)
    candidates: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    deleted_ids: list[str] = []
    for br in branches:
        if br.is_default or br.is_protected:
            skipped.append({"id": br.id, "name": br.name, "reason": "default_or_protected"})
            continue
        if not fnmatch.fnmatch(br.name, payload.pattern) or any(fnmatch.fnmatch(br.name, ex) for ex in payload.exclude_patterns):
            continue
        updated = br.updated_at if br.updated_at and br.updated_at.tzinfo else (br.updated_at.replace(tzinfo=timezone.utc) if br.updated_at else _now_utc())
        qualifies = (
            (payload.mode == "merged" and br.ahead_count == 0)
            or (payload.mode == "stale" and updated <= cutoff)
            or (payload.mode == "unprotected_non_default")
        )
        if not qualifies:
            continue
        wt = db.execute(select(Worktree.id).where(Worktree.repo_id == br.repo_id, Worktree.branch_name == br.name, Worktree.status != "removed")).scalars().first()
        if wt is not None:
            skipped.append({"id": br.id, "name": br.name, "reason": "checked_out_in_worktree"})
            continue
        candidates.append({"id": br.id, "repo_id": br.repo_id, "name": br.name, "ahead_count": br.ahead_count})
        if not payload.dry_run:
            db.delete(br)
            deleted_ids.append(br.id)
    if not payload.dry_run and deleted_ids:
        db.commit()
    return {"dry_run": payload.dry_run, "mode": payload.mode, "candidate_count": len(candidates), "candidates": candidates, "deleted_ids": deleted_ids, "skipped": skipped}


@router.post("/bulk-protect")
def sync_branch_protection_flags(payload: BulkProtectSyncPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(Branch)
    if payload.repo_id:
        stmt = stmt.where(Branch.repo_id == payload.repo_id)
    branches = list(db.execute(stmt).scalars().all())
    changes: list[dict[str, Any]] = []
    for br in branches:
        should_protect = len(_matching_rules_for_branch(db, br.repo_id, br.name, only_enabled=True)) > 0
        if br.is_protected != should_protect:
            changes.append({"id": br.id, "name": br.name, "was_protected": br.is_protected, "now_protected": should_protect})
            if not payload.dry_run:
                br.is_protected = should_protect
    if not payload.dry_run and changes:
        db.commit()
    return {"dry_run": payload.dry_run, "scanned": len(branches), "updated_count": len(changes), "changes": changes}


@router.post("/bulk-create", status_code=status.HTTP_201_CREATED)
def bulk_create_branches(payload: BulkBranchCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    default_repo = _resolve_repo(db, payload.repo_id)
    created: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for idx, item in enumerate(payload.items):
        repo = _resolve_repo(db, item.repo_id) if item.repo_id else default_repo
        b_name = (item.name or f"feature/auto-{uuid.uuid4().hex[:6]}").strip()
        try:
            validate_ref_name(f"refs/heads/{b_name}")
        except RefUpdateError as exc:
            rejected.append({"index": idx, "name": b_name, "error": str(exc)})
            continue
        exists = db.execute(select(Branch.id).where(Branch.repo_id == repo.id, Branch.name == b_name)).scalars().first()
        if exists is not None:
            rejected.append({"index": idx, "name": b_name, "error": "branch_exists"})
            continue
        head_sha = item.head_sha or hashlib.sha1(f"{repo.id}:{b_name}".encode("utf-8"), usedforsecurity=False).hexdigest()
        if payload.dry_run:
            created.append({"index": idx, "name": b_name, "head_sha": head_sha})
            continue
        br = Branch(
            repo_id=repo.id,
            name=b_name,
            head_sha=head_sha,
            is_default=item.is_default,
            is_protected=bool(item.is_protected) if item.is_protected is not None else bool(_matching_rules_for_branch(db, repo.id, b_name)),
            ahead_count=item.ahead_count,
            behind_count=item.behind_count,
            last_commit_message=item.last_commit_message,
        )
        db.add(br)
        db.flush()
        created.append(_branch_row_dict(br))
    if not payload.dry_run and created:
        db.commit()
    return {"dry_run": payload.dry_run, "created_count": len(created), "created": created, "rejected": rejected}


@router.get("")
def list_branches(
    repo_id: str | None = Query(default=None),
    is_default: bool | None = Query(default=None),
    is_protected: bool | None = Query(default=None),
    prefix: str | None = Query(default=None),
    min_ahead: int | None = Query(default=None, ge=0),
    search: str | None = Query(default=None),
    sort_by: str = Query(default="updated_at"),
    sort_dir: str = Query(default="desc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Branch)
    if repo_id:
        stmt = stmt.where(Branch.repo_id == repo_id)
    if is_default is not None:
        stmt = stmt.where(Branch.is_default.is_(is_default))
    if is_protected is not None:
        stmt = stmt.where(Branch.is_protected.is_(is_protected))
    if prefix:
        stmt = stmt.where(Branch.name.like(f"{prefix}%"))
    if min_ahead is not None:
        stmt = stmt.where(Branch.ahead_count >= min_ahead)
    if search:
        stmt = stmt.where(Branch.name.ilike(f"%{search.strip()}%"))
    order_col = SORT_FIELDS.get(sort_by, Branch.updated_at)
    stmt = stmt.order_by(asc(order_col) if sort_dir.lower() == "asc" else desc(order_col))
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return page.to_dict(serializer=lambda row: _branch_row_dict(row))


@router.post("", status_code=status.HTTP_201_CREATED)
def create_branch(payload: BranchCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = _resolve_repo(db, payload.repo_id)
    branch_name = (payload.name or f"branch-{uuid.uuid4().hex[:8]}").strip()
    try:
        validate_ref_name(f"refs/heads/{branch_name}")
    except RefUpdateError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    if payload.head_sha:
        head_sha = payload.head_sha.strip().lower()
    else:
        latest_commit = db.execute(select(CommitRecord).where(CommitRecord.repo_id == repo.id).order_by(CommitRecord.authored_at.desc()).limit(1)).scalars().first()
        head_sha = latest_commit.sha if latest_commit is not None else hashlib.sha1(f"{repo.slug}:{branch_name}".encode("utf-8"), usedforsecurity=False).hexdigest()
    matched = _matching_rules_for_branch(db, repo.id, branch_name)
    is_prot = payload.is_protected if payload.is_protected is not None else (len(matched) > 0)
    if payload.is_default:
        for other in db.execute(select(Branch).where(Branch.repo_id == repo.id, Branch.is_default.is_(True))).scalars().all():
            other.is_default = False
    branch = Branch(
        repo_id=repo.id,
        name=branch_name,
        head_sha=head_sha,
        is_default=payload.is_default,
        is_protected=is_prot,
        ahead_count=payload.ahead_count,
        behind_count=payload.behind_count,
        last_commit_message=payload.last_commit_message or f"Branch {branch_name} created",
    )
    db.add(branch)
    try:
        db.flush()
        _append_branch_event(db, repo, "branch.created", branch.id, {"name": branch_name, "head_sha": head_sha})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Branch '{branch_name}' already exists") from exc
    return _branch_row_dict(branch, [r.pattern for r in matched])


@router.get("/{branch_id}")
def get_branch(branch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Branch '{branch_id}' not found")
    rules = _matching_rules_for_branch(db, branch.repo_id, branch.name)
    data = _branch_row_dict(branch, [r.pattern for r in rules])
    commit = db.execute(select(CommitRecord).where(CommitRecord.repo_id == branch.repo_id, CommitRecord.sha == branch.head_sha)).scalars().first()
    wt_rows = db.execute(select(Worktree.id, Worktree.worktree_key, Worktree.agent_id).where(Worktree.repo_id == branch.repo_id, Worktree.branch_name == branch.name)).all()
    data["head_commit"] = {"sha": commit.sha, "subject": commit.subject, "author_name": commit.author_name} if commit else None
    data["active_worktrees"] = [{"id": w[0], "worktree_key": w[1], "agent_id": w[2]} for w in wt_rows]
    return data


@router.patch("/{branch_id}")
def update_branch(branch_id: str, payload: BranchUpdatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Branch '{branch_id}' not found")
    if payload.is_default is True and not branch.is_default:
        for sibling in db.execute(select(Branch).where(Branch.repo_id == branch.repo_id, Branch.is_default.is_(True))).scalars().all():
            sibling.is_default = False
    for key in payload.model_fields_set:
        val = getattr(payload, key)
        if val is not None:
            setattr(branch, key, val)
    branch.updated_at = _now_utc()
    db.commit()
    db.refresh(branch)
    return _branch_row_dict(branch, [r.pattern for r in _matching_rules_for_branch(db, branch.repo_id, branch.name)])


@router.delete("/{branch_id}")
def delete_branch(branch_id: str, force: bool = Query(default=False), db: Session = Depends(get_db)) -> dict[str, Any]:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Branch '{branch_id}' not found")
    if branch.is_default:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Cannot delete repository default branch")
    if branch.is_protected and not force:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Protected branch deletion blocked; pass force=true to override")
    locked_wt = db.execute(select(Worktree.id).where(Worktree.repo_id == branch.repo_id, Worktree.branch_name == branch.name, Worktree.is_locked.is_(True))).scalars().first()
    if locked_wt is not None and not force:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Branch is checked out in a locked worktree")
    repo = db.get(Repository, branch.repo_id)
    if repo is not None:
        _append_branch_event(db, repo, "branch.deleted", branch.id, {"name": branch.name, "forced": force})
    db.delete(branch)
    db.commit()
    return {"deleted": True, "id": branch_id, "name": branch.name}


@router.post("/{branch_id}/rename")
def rename_branch(branch_id: str, payload: BranchRenamePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Branch '{branch_id}' not found")
    new_name = payload.new_name.strip()
    try:
        validate_ref_name(f"refs/heads/{new_name}")
    except RefUpdateError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    collision = db.execute(select(Branch.id).where(Branch.repo_id == branch.repo_id, Branch.name == new_name, Branch.id != branch.id)).scalars().first()
    if collision is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Branch '{new_name}' already exists")
    old_name = branch.name
    branch.name = new_name
    matched = _matching_rules_for_branch(db, branch.repo_id, new_name)
    branch.is_protected = len(matched) > 0
    migrated = 0
    if payload.migrate_worktrees:
        for wt in db.execute(select(Worktree).where(Worktree.repo_id == branch.repo_id, Worktree.branch_name == old_name)).scalars().all():
            wt.branch_name = new_name
            migrated += 1
    if branch.is_default:
        repo = db.get(Repository, branch.repo_id)
        if repo is not None:
            repo.default_branch = new_name
    db.commit()
    out = _branch_row_dict(branch, [r.pattern for r in matched])
    out["previous_name"] = old_name
    out["migrated_worktrees"] = migrated
    return out


@router.post("/{branch_id}/protect")
def protect_branch(branch_id: str, payload: BranchProtectPayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Branch '{branch_id}' not found")
    cfg = payload or BranchProtectPayload()
    branch.is_protected = True
    rule_synced = False
    if cfg.sync_rule:
        existing_rule = db.execute(select(BranchProtectionRule).where(BranchProtectionRule.repo_id == branch.repo_id, BranchProtectionRule.pattern == branch.name)).scalars().first()
        if existing_rule is None:
            db.add(
                BranchProtectionRule(
                    repo_id=branch.repo_id,
                    pattern=branch.name,
                    block_force_push=cfg.block_force_push,
                    block_delete=cfg.block_delete,
                    require_trail_gate=cfg.require_trail_gate,
                    min_eval_score=cfg.min_eval_score,
                    is_enabled=True,
                )
            )
        else:
            existing_rule.is_enabled = True
            existing_rule.block_force_push = cfg.block_force_push
            existing_rule.block_delete = cfg.block_delete
            existing_rule.require_trail_gate = cfg.require_trail_gate
            existing_rule.min_eval_score = cfg.min_eval_score
        rule_synced = True
    db.commit()
    data = _branch_row_dict(branch, [r.pattern for r in _matching_rules_for_branch(db, branch.repo_id, branch.name)])
    data["rule_synced"] = rule_synced
    return data


@router.post("/{branch_id}/unprotect")
def unprotect_branch(branch_id: str, payload: BranchUnprotectPayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Branch '{branch_id}' not found")
    cfg = payload or BranchUnprotectPayload()
    wildcards = [r.pattern for r in _matching_rules_for_branch(db, branch.repo_id, branch.name) if r.pattern != branch.name]
    if wildcards and not cfg.force:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Branch still matched by wildcard rules {wildcards}; pass force=true")
    branch.is_protected = False
    disabled_rule = False
    if cfg.disable_exact_rule:
        exact = db.execute(select(BranchProtectionRule).where(BranchProtectionRule.repo_id == branch.repo_id, BranchProtectionRule.pattern == branch.name)).scalars().first()
        if exact is not None:
            exact.is_enabled = False
            disabled_rule = True
    db.commit()
    data = _branch_row_dict(branch, wildcards)
    data["disabled_exact_rule"] = disabled_rule
    return data


@router.post("/{branch_id}/set-default")
def set_default_branch(branch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Branch '{branch_id}' not found")
    repo = db.get(Repository, branch.repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent repository not found")
    previous = repo.default_branch
    for row in db.execute(select(Branch).where(Branch.repo_id == repo.id)).scalars().all():
        row.is_default = row.id == branch.id
    repo.default_branch = branch.name
    _append_branch_event(db, repo, "branch.default_changed", branch.id, {"previous": previous, "current": branch.name})
    db.commit()
    return {"repo_id": repo.id, "previous_default": previous, "new_default": branch.name, "branch_id": branch.id}


@router.post("/{branch_id}/fast-forward-check")
def check_branch_fast_forward(branch_id: str, target_branch: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    branch = db.get(Branch, branch_id)
    if branch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Branch '{branch_id}' not found")
    repo = db.get(Repository, branch.repo_id)
    target_name = target_branch or (repo.default_branch if repo else "main")
    target = db.execute(select(Branch).where(Branch.repo_id == branch.repo_id, Branch.name == target_name)).scalars().first()
    if target is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Target branch '{target_name}' not found")
    return _compare_pair(db, branch.repo_id, target, branch)
