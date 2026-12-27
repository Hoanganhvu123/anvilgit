"""Domain mappers, FK resolvers, protection evaluators, and CSV projectors for identity and git_core entities."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from anvilgit_base.api.v1.schemas.auth import compute_org_stack_budget, expand_role_permissions, mask_key_material
from anvilgit_base.api.v1.schemas.git_ops import (
    classify_commit_churn,
    match_branch_protection_pattern,
)
from anvilgit_base.config import get_settings
from anvilgit_base.db.models import (
    ApiKey,
    Branch,
    BranchProtectionRule,
    CommitRecord,
    GitTag,
    Organization,
    Repository,
    RoleAssignment,
    User,
    Worktree,
)


def _iso(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_org_or_404(db: Session, org_id: str | None, *, auto_create_label: str = "anvil-default") -> Organization:
    """Resolve explicit org_id (404 if missing) or return/bootstrap a default organization."""
    if org_id:
        row = db.execute(select(Organization).where(Organization.id == org_id)).scalars().first()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization '{org_id}' not found")
        return row
    existing = db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()
    if existing is not None:
        return existing
    slug = f"{auto_create_label}-{secrets.token_hex(2)}"
    fallback = Organization(
        slug=slug,
        name="AnvilGit Default Org",
        description="Auto-initialized organization for minimal API bootstrap",
        plan_tier="enterprise",
        max_stack_depth=5,
        default_branch="main",
        is_active=True,
    )
    db.add(fallback)
    db.flush()
    return fallback


def ensure_repo_or_404(db: Session, repo_id: str | None) -> Repository:
    """Resolve explicit repo_id (404 if missing) or return/bootstrap a default repository."""
    if repo_id:
        repo = db.execute(select(Repository).where(Repository.id == repo_id)).scalars().first()
        if repo is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
        return repo
    existing = db.execute(select(Repository).order_by(Repository.created_at.asc())).scalars().first()
    if existing is not None:
        return existing
    org = ensure_org_or_404(db, None)
    slug = f"repo-{secrets.token_hex(3)}"
    repo = Repository(
        org_id=org.id,
        slug=slug,
        name=f"Bootstrap Repository {slug}",
        description="Auto-created default repository for minimal API payloads",
        visibility="private",
        default_branch="main",
        object_format="sha1",
        disk_path="",
        language="python",
        max_stack_depth=5,
    )
    db.add(repo)
    db.flush()
    return repo


def ensure_user_or_none(db: Session, user_id: str | None) -> User | None:
    """Validate optional user FK reference, raising 404 when an explicit ID does not exist."""
    if not user_id:
        return None
    user = db.execute(select(User).where(User.id == user_id)).scalars().first()
    if user is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"User '{user_id}' not found")
    return user


def resolve_branch_or_404(db: Session, branch_id: str) -> Branch:
    """Fetch Branch by primary key or raise HTTP 404."""
    row = db.execute(select(Branch).where(Branch.id == branch_id)).scalars().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Branch '{branch_id}' not found")
    return row


def map_org_record(org: Organization) -> dict[str, Any]:
    """Serialize Organization ORM entity with derived quota snapshot."""
    return {
        "id": org.id,
        "slug": org.slug,
        "name": org.name,
        "description": org.description,
        "plan_tier": org.plan_tier,
        "max_stack_depth": org.max_stack_depth,
        "default_branch": org.default_branch,
        "is_active": org.is_active,
        "quota": compute_org_stack_budget(org.max_stack_depth, org.plan_tier),
        "created_at": _iso(org.created_at),
        "updated_at": _iso(org.updated_at),
    }


def map_user_public(user: User, *, include_permissions: bool = False) -> dict[str, Any]:
    """Serialize User safely, strictly omitting password_hash."""
    payload: dict[str, Any] = {
        "id": user.id,
        "org_id": user.org_id,
        "username": user.username,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "is_agent_account": user.is_agent_account,
        "is_active": user.is_active,
        "is_superuser": user.is_superuser,
        "last_login_at": _iso(user.last_login_at),
        "created_at": _iso(user.created_at),
        "updated_at": _iso(user.updated_at),
    }
    if include_permissions:
        payload["permissions"] = expand_role_permissions(user.role)
    return payload


def map_api_key_public(api_key: ApiKey) -> dict[str, Any]:
    """Serialize ApiKey safely, never exposing key_hash."""
    now = _utc_now()
    exp = api_key.expires_at
    if exp is not None and exp.tzinfo is None:
        exp = exp.replace(tzinfo=timezone.utc)
    is_expired = bool(exp is not None and exp <= now)
    return {
        "id": api_key.id,
        "org_id": api_key.org_id,
        "user_id": api_key.user_id,
        "name": api_key.name,
        "key_prefix": api_key.key_prefix,
        "key_prefix_masked": mask_key_material(api_key.key_prefix),
        "scopes_json": list(api_key.scopes_json or []),
        "is_active": api_key.is_active,
        "is_expired": is_expired,
        "is_revoked": api_key.revoked_at is not None,
        "expires_at": _iso(api_key.expires_at),
        "revoked_at": _iso(api_key.revoked_at),
        "last_used_at": _iso(api_key.last_used_at),
        "created_at": _iso(api_key.created_at),
    }


def map_role_assignment_record(role_row: RoleAssignment) -> dict[str, Any]:
    """Serialize RoleAssignment ORM row with normalized permission list."""
    perms = list(role_row.permissions_json or [])
    if not perms:
        perms = expand_role_permissions(role_row.role_name)
    return {
        "id": role_row.id,
        "org_id": role_row.org_id,
        "user_id": role_row.user_id,
        "scope_type": role_row.scope_type,
        "scope_id": role_row.scope_id,
        "role_name": role_row.role_name,
        "permissions_json": perms,
        "granted_by": role_row.granted_by,
        "expires_at": _iso(role_row.expires_at),
        "created_at": _iso(role_row.created_at),
    }


def build_clone_url(org_slug: str, repo_slug: str) -> str:
    """Build canonical local Git Smart HTTP clone URL for a repository."""
    settings = get_settings()
    return f"http://{settings.host}:{settings.port}/git/{org_slug}/{repo_slug}.git"


def map_repository_record(repo: Repository, *, org_slug: str | None = None) -> dict[str, Any]:
    """Serialize Repository ORM row including Smart HTTP clone URL when org slug is available."""
    clone_url = build_clone_url(org_slug, repo.slug) if org_slug else None
    disk_exists = bool(repo.disk_path and Path(repo.disk_path).exists())
    return {
        "id": repo.id,
        "org_id": repo.org_id,
        "slug": repo.slug,
        "name": repo.name,
        "description": repo.description,
        "visibility": repo.visibility,
        "default_branch": repo.default_branch,
        "object_format": repo.object_format,
        "disk_path": repo.disk_path,
        "disk_exists": disk_exists,
        "language": repo.language,
        "size_kb": repo.size_kb,
        "is_archived": repo.is_archived,
        "max_stack_depth": repo.max_stack_depth,
        "created_by": repo.created_by,
        "clone_url": clone_url,
        "created_at": _iso(repo.created_at),
        "updated_at": _iso(repo.updated_at),
    }


def map_branch_record(branch: Branch) -> dict[str, Any]:
    """Serialize Branch row with divergence flags."""
    diverged = branch.ahead_count > 0 and branch.behind_count > 0
    return {
        "id": branch.id,
        "repo_id": branch.repo_id,
        "name": branch.name,
        "head_sha": branch.head_sha,
        "is_default": branch.is_default,
        "is_protected": branch.is_protected,
        "ahead_count": branch.ahead_count,
        "behind_count": branch.behind_count,
        "is_diverged": diverged,
        "last_commit_message": branch.last_commit_message,
        "updated_at": _iso(branch.updated_at),
        "created_at": _iso(branch.created_at),
    }


def map_commit_record(commit: CommitRecord) -> dict[str, Any]:
    """Serialize CommitRecord with derived churn classification and short SHA."""
    parents = list(commit.parent_shas_json or [])
    return {
        "id": commit.id,
        "repo_id": commit.repo_id,
        "sha": commit.sha,
        "short_sha": commit.sha[:8],
        "tree_sha": commit.tree_sha,
        "parent_shas_json": parents,
        "is_merge_commit": len(parents) > 1,
        "change_id": commit.change_id,
        "author_name": commit.author_name,
        "author_email": commit.author_email,
        "subject": commit.subject,
        "body": commit.body,
        "additions": commit.additions,
        "deletions": commit.deletions,
        "files_changed": commit.files_changed,
        "churn_band": classify_commit_churn(commit.additions, commit.deletions, commit.files_changed),
        "is_signed": commit.is_signed,
        "authored_at": _iso(commit.authored_at),
        "created_at": _iso(commit.created_at),
    }


def map_git_tag_record(tag: GitTag) -> dict[str, Any]:
    """Serialize GitTag ORM entity."""
    return {
        "id": tag.id,
        "repo_id": tag.repo_id,
        "name": tag.name,
        "target_sha": tag.target_sha,
        "tag_type": tag.tag_type,
        "tagger_name": tag.tagger_name,
        "message": tag.message,
        "is_release": tag.is_release,
        "created_at": _iso(tag.created_at),
    }


def map_worktree_record(wt: Worktree) -> dict[str, Any]:
    """Serialize Worktree ORM entity with lease expiration calculation."""
    now = _utc_now()
    lease = wt.lease_expires_at
    lease_expired = False
    remaining_seconds = 0
    if lease is not None:
        if lease.tzinfo is None:
            lease = lease.replace(tzinfo=timezone.utc)
        delta = int((lease - now).total_seconds())
        lease_expired = delta <= 0
        remaining_seconds = max(0, delta)
    dirty_files = list(wt.dirty_files_json or [])
    return {
        "id": wt.id,
        "repo_id": wt.repo_id,
        "worktree_key": wt.worktree_key,
        "branch_name": wt.branch_name,
        "base_ref": wt.base_ref,
        "disk_path": wt.disk_path,
        "agent_id": wt.agent_id,
        "session_id": wt.session_id,
        "head_sha": wt.head_sha,
        "status": wt.status,
        "is_locked": wt.is_locked,
        "lock_reason": wt.lock_reason,
        "dirty_files_json": dirty_files,
        "dirty_count": len(dirty_files),
        "lease_expires_at": _iso(wt.lease_expires_at),
        "lease_expired": lease_expired,
        "lease_remaining_seconds": remaining_seconds,
        "created_at": _iso(wt.created_at),
        "updated_at": _iso(wt.updated_at),
    }


def map_protection_rule_record(rule: BranchProtectionRule) -> dict[str, Any]:
    """Serialize BranchProtectionRule with strictness score."""
    strictness = 0
    if rule.block_force_push:
        strictness += 20
    if rule.block_delete:
        strictness += 20
    if rule.require_trail_gate:
        strictness += 25
    if rule.block_assertion_tamper:
        strictness += 20
    if rule.require_signed_commits:
        strictness += 15
    return {
        "id": rule.id,
        "repo_id": rule.repo_id,
        "pattern": rule.pattern,
        "block_force_push": rule.block_force_push,
        "block_delete": rule.block_delete,
        "require_trail_gate": rule.require_trail_gate,
        "min_eval_score": rule.min_eval_score,
        "block_assertion_tamper": rule.block_assertion_tamper,
        "require_signed_commits": rule.require_signed_commits,
        "allowed_roles_json": list(rule.allowed_roles_json or []),
        "required_checks_json": list(rule.required_checks_json or []),
        "is_enabled": rule.is_enabled,
        "strictness_score": strictness,
        "created_at": _iso(rule.created_at),
    }


def evaluate_protection_rules_for_push(
    rules: list[BranchProtectionRule],
    *,
    branch_name: str,
    actor_role: str = "developer",
    force_push: bool = False,
    is_delete: bool = False,
    eval_score: float = 100.0,
    tamper_count: int = 0,
    is_signed: bool = True,
) -> dict[str, Any]:
    """Evaluate active branch protection rules against a proposed push/update."""
    violations: list[str] = []
    matched_ids: list[str] = []
    for rule in rules:
        if not rule.is_enabled or not match_branch_protection_pattern(branch_name, rule.pattern):
            continue
        matched_ids.append(rule.id)
        allowed_roles = {r.lower() for r in (rule.allowed_roles_json or [])}
        if allowed_roles and actor_role.lower() not in allowed_roles and actor_role.lower() != "admin":
            violations.append(f"role '{actor_role}' not permitted by rule '{rule.pattern}'")
        if force_push and rule.block_force_push:
            violations.append(f"force-push blocked on '{rule.pattern}'")
        if is_delete and rule.block_delete:
            violations.append(f"branch deletion blocked on '{rule.pattern}'")
        if rule.require_trail_gate and eval_score < rule.min_eval_score:
            violations.append(f"eval_score {eval_score:.1f} below minimum {rule.min_eval_score:.1f}")
        if rule.block_assertion_tamper and tamper_count > 0:
            violations.append(f"assertion tampering detected ({tamper_count} finding(s))")
        if rule.require_signed_commits and not is_signed:
            violations.append(f"unsigned commits disallowed on '{rule.pattern}'")
    decision = "block" if violations else ("allow" if matched_ids else "allow")
    return {
        "decision": decision,
        "branch_name": branch_name,
        "matched_rule_ids": matched_ids,
        "violations": violations,
    }


def summarize_repo_topology(db: Session, repo_id: str) -> dict[str, Any]:
    """Aggregate branch, commit, tag, worktree, and protection rule counts for a repository."""
    branches = int(db.execute(select(func.count()).select_from(Branch).where(Branch.repo_id == repo_id)).scalar_one() or 0)
    commits = int(db.execute(select(func.count()).select_from(CommitRecord).where(CommitRecord.repo_id == repo_id)).scalar_one() or 0)
    tags = int(db.execute(select(func.count()).select_from(GitTag).where(GitTag.repo_id == repo_id)).scalar_one() or 0)
    worktrees = int(db.execute(select(func.count()).select_from(Worktree).where(Worktree.repo_id == repo_id)).scalar_one() or 0)
    active_wt = int(
        db.execute(
            select(func.count()).select_from(Worktree).where(Worktree.repo_id == repo_id, Worktree.status == "active")
        ).scalar_one()
        or 0
    )
    protections = int(
        db.execute(select(func.count()).select_from(BranchProtectionRule).where(BranchProtectionRule.repo_id == repo_id)).scalar_one()
        or 0
    )
    return {
        "repo_id": repo_id,
        "branches_count": branches,
        "commits_count": commits,
        "tags_count": tags,
        "worktrees_total": worktrees,
        "active_worktrees": active_wt,
        "protection_rules": protections,
    }


def build_commit_parent_adjacency(commits: list[CommitRecord]) -> dict[str, Any]:
    """Build adjacency graph over commits linking parents to child SHAs and identifying roots/tips."""
    child_map: dict[str, list[str]] = {}
    all_shas = {c.sha for c in commits}
    roots: list[str] = []
    for commit in commits:
        parents = list(commit.parent_shas_json or [])
        if not parents or not any(p in all_shas for p in parents):
            roots.append(commit.sha)
        for parent in parents:
            child_map.setdefault(parent, []).append(commit.sha)
    tips = sorted(sha for sha in all_shas if sha not in child_map)
    return {"roots": sorted(roots), "tips": tips, "children_by_sha": child_map, "node_count": len(all_shas)}


def compute_worktree_staleness(worktrees: list[Worktree], *, stale_hours: int = 24) -> dict[str, Any]:
    """Identify unlocked stale or expired worktrees eligible for pruning."""
    now = _utc_now()
    stale_ids: list[str] = []
    locked_ids: list[str] = []
    dirty_ids: list[str] = []
    for wt in worktrees:
        if wt.is_locked or wt.status == "locked":
            locked_ids.append(wt.id)
            continue
        if wt.dirty_files_json:
            dirty_ids.append(wt.id)
        updated = wt.updated_at if wt.updated_at.tzinfo else wt.updated_at.replace(tzinfo=timezone.utc)
        age_hours = (now - updated).total_seconds() / 3600.0
        lease_past = False
        if wt.lease_expires_at is not None:
            lease_dt = wt.lease_expires_at if wt.lease_expires_at.tzinfo else wt.lease_expires_at.replace(tzinfo=timezone.utc)
            lease_past = lease_dt < now
        if wt.status == "stale" or lease_past or age_hours >= stale_hours:
            stale_ids.append(wt.id)
    return {
        "stale_candidate_ids": stale_ids,
        "locked_ids": locked_ids,
        "dirty_ids": dirty_ids,
        "stale_count": len(stale_ids),
    }


def synthesize_commit_sha(seed_text: str) -> str:
    """Create deterministic 40-char hexadecimal commit SHA for synthetic records."""
    return hashlib.sha1(seed_text.encode("utf-8"), usedforsecurity=False).hexdigest()


def project_repositories_for_csv(repos: list[Repository]) -> list[dict[str, Any]]:
    """Project Repository rows into flat CSV-exportable mappings."""
    return [
        {
            "id": r.id,
            "org_id": r.org_id,
            "slug": r.slug,
            "name": r.name,
            "visibility": r.visibility,
            "default_branch": r.default_branch,
            "object_format": r.object_format,
            "language": r.language,
            "size_kb": r.size_kb,
            "is_archived": r.is_archived,
            "max_stack_depth": r.max_stack_depth,
        }
        for r in repos
    ]


def project_commits_for_csv(commits: list[CommitRecord]) -> list[dict[str, Any]]:
    """Project CommitRecord rows into flat CSV-exportable mappings."""
    return [
        {
            "id": c.id,
            "repo_id": c.repo_id,
            "sha": c.sha,
            "change_id": c.change_id or "",
            "author_name": c.author_name,
            "author_email": c.author_email,
            "subject": c.subject,
            "additions": c.additions,
            "deletions": c.deletions,
            "files_changed": c.files_changed,
            "is_signed": c.is_signed,
        }
        for c in commits
    ]


def project_worktrees_for_csv(worktrees: list[Worktree]) -> list[dict[str, Any]]:
    """Project Worktree rows into flat CSV-exportable mappings."""
    return [
        {
            "id": w.id,
            "repo_id": w.repo_id,
            "worktree_key": w.worktree_key,
            "branch_name": w.branch_name,
            "base_ref": w.base_ref,
            "agent_id": w.agent_id,
            "status": w.status,
            "is_locked": w.is_locked,
            "dirty_count": len(w.dirty_files_json or []),
        }
        for w in worktrees
    ]


def project_branches_for_csv(branches: list[Branch]) -> list[dict[str, Any]]:
    """Project Branch rows into flat CSV-exportable mappings."""
    return [
        {
            "id": b.id,
            "repo_id": b.repo_id,
            "name": b.name,
            "head_sha": b.head_sha,
            "is_default": b.is_default,
            "is_protected": b.is_protected,
            "ahead_count": b.ahead_count,
            "behind_count": b.behind_count,
        }
        for b in branches
    ]


__all__ = [
    "build_clone_url",
    "build_commit_parent_adjacency",
    "compute_worktree_staleness",
    "ensure_org_or_404",
    "ensure_repo_or_404",
    "ensure_user_or_none",
    "evaluate_protection_rules_for_push",
    "map_api_key_public",
    "map_branch_record",
    "map_commit_record",
    "map_git_tag_record",
    "map_org_record",
    "map_protection_rule_record",
    "map_repository_record",
    "map_role_assignment_record",
    "map_user_public",
    "map_worktree_record",
    "project_branches_for_csv",
    "project_commits_for_csv",
    "project_repositories_for_csv",
    "project_worktrees_for_csv",
    "resolve_branch_or_404",
    "summarize_repo_topology",
    "synthesize_commit_sha",
]
