"""API v1 router for Git LFS file locking FSM, ours/theirs verification, push conflicts, and force-unlock."""

from __future__ import annotations

import secrets
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.git_lfs_engine import (
    LfsError,
    LfsLockConflictError,
    check_push_lock_conflicts,
    create_db_lfs_lock,
    format_lfs_lock_payload,
    partition_locks_for_verify,
    transition_lock_state,
    unlock_db_lfs_lock,
    validate_lfs_lock_path,
)
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    map_lfs_lock,
    resolve_gh_record_404,
    resolve_scope_pair,
    verify_gh_fk,
)
from anvilgit_base.api.v1.schemas.github_ai import (
    LfsLockCreate,
    LfsLockUpdate,
    LfsLockVerifyRequest,
)
from anvilgit_base.db.models import LfsLock, User
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/lfs-locks", tags=["lfs-locks"])

_LOCK_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "repo_id",
    "lock_code",
    "path",
    "refspec",
    "owner_name",
    "state",
    "is_expired",
    "reason",
    "locked_at",
    "expires_at",
    "unlocked_at",
)


def _lock_filter_stmt(
    *,
    org_id: str | None = None,
    repo_id: str | None = None,
    state_filter: str | None = None,
    owner_name: str | None = None,
    refspec: str | None = None,
    path_prefix: str | None = None,
) -> Any:
    stmt = select(LfsLock)
    if org_id:
        stmt = stmt.where(LfsLock.org_id == org_id)
    if repo_id:
        stmt = stmt.where(LfsLock.repo_id == repo_id)
    if state_filter:
        stmt = stmt.where(LfsLock.state == state_filter.strip().lower())
    if owner_name:
        stmt = stmt.where(LfsLock.owner_name == owner_name.strip())
    if refspec:
        stmt = stmt.where(LfsLock.refspec == refspec.strip())
    if path_prefix and path_prefix.strip():
        stmt = stmt.where(LfsLock.path.ilike(f"{path_prefix.strip()}%"))
    return stmt


@router.get("")
def list_lfs_locks(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    state_filter: str | None = Query(default=None, alias="state"),
    owner_name: str | None = Query(default=None),
    refspec: str | None = Query(default=None),
    path_prefix: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List Git LFS file locks with repo, owner, refspec, state, and path filters."""
    stmt = _lock_filter_stmt(
        org_id=org_id,
        repo_id=repo_id,
        state_filter=state_filter,
        owner_name=owner_name,
        refspec=refspec,
        path_prefix=path_prefix,
    ).order_by(desc(LfsLock.locked_at))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_lfs_lock)


@router.post("", status_code=status.HTTP_201_CREATED)
def acquire_lfs_lock(
    payload: LfsLockCreate = Body(default_factory=LfsLockCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Acquire an exclusive Git LFS file lock (empty {} allocates a unique model path)."""
    org, repo = resolve_scope_pair(db, payload.org_id, payload.repo_id)
    owner_id = verify_gh_fk(db, User, payload.owner_id, "User")
    rel_path = payload.path or f"weights/checkpoint-{secrets.token_hex(4)}.safetensors"
    try:
        lock_row = create_db_lfs_lock(
            db,
            org_id=org.id,
            repo_id=repo.id,
            path=rel_path,
            owner_name=payload.owner_name.strip() or "anvil-agent",
            owner_id=owner_id,
            refspec=payload.refspec.strip() or "refs/heads/main",
            reason=payload.reason,
        )
    except LfsLockConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": str(exc), "existing_lock": exc.existing_lock},
        ) from exc
    if payload.ttl_hours:
        lock_row.expires_at = datetime.now(timezone.utc) + timedelta(hours=payload.ttl_hours)
    if payload.state != "active" and "state" in payload.model_fields_set:
        lock_row.state = payload.state
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="lfs_lock.acquire",
        resource_type="lfs_lock",
        resource_id=lock_row.id,
        payload={"lock_code": lock_row.lock_code, "path": lock_row.path, "owner": lock_row.owner_name},
    )
    db.commit()
    db.refresh(lock_row)
    return {**map_lfs_lock(lock_row), "lock": format_lfs_lock_payload(lock_row)}


@router.get("/stats")
def get_lfs_lock_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate LFS lock counts across lifecycle states, owners, refspecs, and expiry."""
    rows = list(db.execute(_lock_filter_stmt(org_id=org_id, repo_id=repo_id)).scalars().all())
    by_state = Counter(r.state for r in rows)
    by_owner = Counter(r.owner_name for r in rows if r.state == "active")
    by_refspec = Counter(r.refspec for r in rows if r.state == "active")
    now = datetime.now(timezone.utc)
    expired_active = 0
    for row in rows:
        if row.state == "active" and row.expires_at is not None:
            exp = row.expires_at if row.expires_at.tzinfo is not None else row.expires_at.replace(tzinfo=timezone.utc)
            if exp <= now:
                expired_active += 1
    return {
        "total_locks": len(rows),
        "active_locks": by_state.get("active", 0),
        "released_locks": by_state.get("released", 0),
        "force_unlocked_locks": by_state.get("force_unlocked", 0),
        "expired_active_locks": expired_active,
        "unique_active_owners": len(by_owner),
        "by_state": dict(by_state),
        "by_owner": dict(by_owner.most_common(12)),
        "by_refspec": dict(by_refspec),
    }


@router.get("/export", response_model=None)
def export_lfs_locks(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export LFS locks as OWASP formula-neutralized CSV, JSONL, or JSON."""
    rows = list(db.execute(_lock_filter_stmt(org_id=org_id, repo_id=repo_id).order_by(desc(LfsLock.locked_at))).scalars().all())
    return build_gh_export_response(rows, map_lfs_lock, _LOCK_EXPORT_COLS, fmt=fmt, basename="lfs_locks_export")


@router.post("/verify")
def verify_lfs_locks(
    payload: LfsLockVerifyRequest = Body(default_factory=LfsLockVerifyRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Partition active repository locks into ours and theirs per Git LFS locking API."""
    stmt = select(LfsLock).where(LfsLock.state == "active")
    if payload.repo_id:
        stmt = stmt.where(LfsLock.repo_id == payload.repo_id)
    rows = list(db.execute(stmt).scalars().all())
    dicts = [
        {
            "id": r.id,
            "path": r.path,
            "refspec": r.refspec,
            "owner_name": r.owner_name,
            "state": r.state,
            "locked_at": r.locked_at,
        }
        for r in rows
    ]
    return partition_locks_for_verify(
        dicts,
        actor_name=payload.actor_name.strip() or "anvil-agent",
        refspec=payload.refspec,
        cursor=payload.cursor,
        limit=payload.limit,
    )


@router.post("/check-push-conflicts")
def check_lfs_push_conflicts(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Detect whether pushed file paths collide with active LFS locks owned by others."""
    repo_id = body.get("repo_id")
    actor_name = str(body.get("actor_name") or "anvil-agent").strip()
    changed_paths = [str(p) for p in (body.get("changed_paths") or [])]
    if not changed_paths:
        return {"allowed": True, "conflicts": [], "owned_locks_touched": []}
    stmt = select(LfsLock).where(LfsLock.state == "active")
    if repo_id:
        stmt = stmt.where(LfsLock.repo_id == str(repo_id))
    rows = list(db.execute(stmt).scalars().all())
    active_dicts = [
        {"id": r.id, "path": r.path, "owner_name": r.owner_name, "state": r.state}
        for r in rows
    ]
    return check_push_lock_conflicts(changed_paths, active_dicts, actor_name=actor_name)


@router.get("/active")
def list_active_lfs_locks(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List currently active exclusive LFS locks."""
    stmt = select(LfsLock).where(LfsLock.state == "active").order_by(LfsLock.path.asc())
    if repo_id:
        stmt = stmt.where(LfsLock.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_lfs_lock(r) for r in rows]}


@router.get("/expired")
def list_expired_lfs_locks(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return active LFS locks whose lease expires_at timestamp has passed."""
    stmt = select(LfsLock).where(LfsLock.state == "active")
    if repo_id:
        stmt = stmt.where(LfsLock.repo_id == repo_id)
    now = datetime.now(timezone.utc)
    expired: list[dict[str, Any]] = []
    for row in db.execute(stmt).scalars().all():
        if row.expires_at is None:
            continue
        exp = row.expires_at if row.expires_at.tzinfo is not None else row.expires_at.replace(tzinfo=timezone.utc)
        if exp <= now:
            expired.append(map_lfs_lock(row))
    return {"count": len(expired), "items": expired}


@router.post("/validate-path")
def validate_lock_path_endpoint(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Validate and normalize a repository-relative LFS lock path (blocks traversal)."""
    raw_path = str(body.get("path") or "models/adapter.safetensors")
    normalized = validate_lfs_lock_path(raw_path)
    return {"valid": True, "normalized_path": normalized}


@router.get("/released")
def list_released_lfs_locks(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List historically released LFS locks for audit review."""
    rows = list(db.execute(_lock_filter_stmt(repo_id=repo_id, state_filter="released").order_by(desc(LfsLock.unlocked_at))).scalars().all())
    return {"count": len(rows), "items": [map_lfs_lock(r) for r in rows]}


@router.get("/force-unlocked")
def list_force_unlocked_lfs_locks(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List LFS locks released via admin force-unlock override."""
    rows = list(db.execute(_lock_filter_stmt(repo_id=repo_id, state_filter="force_unlocked")).scalars().all())
    return {"count": len(rows), "items": [map_lfs_lock(r) for r in rows]}


@router.get("/audit/contested-paths")
def list_contested_lfs_paths(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Identify file paths locked multiple times or force-unlocked historically."""
    rows = list(db.execute(select(LfsLock)).scalars().all())
    counts = Counter(r.path for r in rows)
    contested = [{"path": p, "lock_events": c} for p, c in counts.most_common(20) if c > 1]
    return {"contested_count": len(contested), "paths": contested}


@router.get("/{lock_id}")
def get_lfs_lock(lock_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retrieve a single Git LFS lock record by UUID."""
    row = resolve_gh_record_404(db, LfsLock, lock_id, "LfsLock")
    return {**map_lfs_lock(row), "lock": format_lfs_lock_payload(row)}


@router.patch("/{lock_id}")
def update_lfs_lock(
    lock_id: str,
    payload: LfsLockUpdate = Body(default_factory=LfsLockUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update LFS lock reason, TTL expiry, or transition lifecycle state."""
    row = resolve_gh_record_404(db, LfsLock, lock_id, "LfsLock")
    fields = payload.model_fields_set
    if "reason" in fields and payload.reason is not None:
        row.reason = payload.reason
    if "ttl_hours" in fields and payload.ttl_hours is not None:
        row.expires_at = datetime.now(timezone.utc) + timedelta(hours=payload.ttl_hours)
    if "state" in fields and payload.state is not None and payload.state != row.state:
        try:
            row.state = transition_lock_state(row.state, payload.state)
        except LfsError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        if row.state in ("released", "force_unlocked"):
            row.unlocked_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(row)
    return map_lfs_lock(row)


@router.delete("/{lock_id}")
def delete_lfs_lock(lock_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete an LFS lock row and record an immutable audit trail entry."""
    return delete_gh_row_with_audit(
        db,
        model=LfsLock,
        obj_id=lock_id,
        label="LfsLock",
        action="lfs_lock.delete",
        resource_type="lfs_lock",
        code_attr="lock_code",
    )


@router.post("/{lock_id}/unlock")
def unlock_lfs_lock(
    lock_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Release an active LFS lock verifying owner match unless force=true."""
    row = resolve_gh_record_404(db, LfsLock, lock_id, "LfsLock")
    actor_name = str(body.get("actor_name") or row.owner_name).strip()
    force = bool(body.get("force", False))
    try:
        updated = unlock_db_lfs_lock(db, lock_row=row, actor_name=actor_name, force=force)
    except LfsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    record_chain_audit_entry(
        db,
        org_id=updated.org_id,
        action="lfs_lock.unlock",
        resource_type="lfs_lock",
        resource_id=updated.id,
        payload={"lock_code": updated.lock_code, "actor": actor_name, "force": force, "state": updated.state},
    )
    db.commit()
    db.refresh(updated)
    return {"unlocked": True, "lock": format_lfs_lock_payload(updated), "record": map_lfs_lock(updated)}


@router.post("/{lock_id}/force-unlock")
def force_unlock_lfs_lock(
    lock_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Force-release an active LFS lock held by another collaborator."""
    row = resolve_gh_record_404(db, LfsLock, lock_id, "LfsLock")
    actor_name = str(body.get("actor_name") or "admin-override").strip()
    try:
        updated = unlock_db_lfs_lock(db, lock_row=row, actor_name=actor_name, force=True)
    except LfsError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
    record_chain_audit_entry(
        db,
        org_id=updated.org_id,
        action="lfs_lock.force_unlock",
        resource_type="lfs_lock",
        resource_id=updated.id,
        payload={"lock_code": updated.lock_code, "actor": actor_name, "state": updated.state},
    )
    db.commit()
    db.refresh(updated)
    return {"force_unlocked": True, "record": map_lfs_lock(updated)}


@router.post("/{lock_id}/extend")
def extend_lfs_lock_lease(
    lock_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Extend the expiry timestamp of an active LFS file lock."""
    row = resolve_gh_record_404(db, LfsLock, lock_id, "LfsLock")
    if row.state != "active":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Cannot extend lock in state '{row.state}'")
    hours = max(1, min(720, int(body.get("hours", 24))))
    base_dt = row.expires_at if row.expires_at is not None else datetime.now(timezone.utc)
    if base_dt.tzinfo is None:
        base_dt = base_dt.replace(tzinfo=timezone.utc)
    anchor = max(base_dt, datetime.now(timezone.utc))
    row.expires_at = anchor + timedelta(hours=hours)
    db.commit()
    db.refresh(row)
    return {"extended_hours": hours, "expires_at": row.expires_at.isoformat(), "record": map_lfs_lock(row)}


@router.post("/expire-overdue")
def expire_overdue_locks(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Transition all active LFS locks past expires_at into expired state."""
    now = datetime.now(timezone.utc)
    rows = list(db.execute(select(LfsLock).where(LfsLock.state == "active")).scalars().all())
    expired_codes: list[str] = []
    for row in rows:
        if row.expires_at is None:
            continue
        exp = row.expires_at if row.expires_at.tzinfo is not None else row.expires_at.replace(tzinfo=timezone.utc)
        if exp <= now:
            row.state = "expired"
            expired_codes.append(row.lock_code)
    if expired_codes:
        db.commit()
    return {"expired_count": len(expired_codes), "expired_codes": sorted(expired_codes)}


@router.get("/owners/summary")
def get_lfs_lock_owner_summary(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Rank active lock holders by number of exclusively locked files."""
    stmt = select(LfsLock).where(LfsLock.state == "active")
    if repo_id:
        stmt = stmt.where(LfsLock.repo_id == repo_id)
    owners: dict[str, list[str]] = {}
    for row in db.execute(stmt).scalars().all():
        owners.setdefault(row.owner_name, []).append(row.path)
    ranked = sorted(
        [{"owner_name": k, "lock_count": len(v), "paths": sorted(v)[:20]} for k, v in owners.items()],
        key=lambda item: (-item["lock_count"], item["owner_name"]),
    )
    return {"owner_count": len(ranked), "owners": ranked}


@router.get("/refspecs/summary")
def get_lfs_lock_refspec_summary(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Group active LFS file locks by Git refspec to surface branch contention."""
    stmt = select(LfsLock).where(LfsLock.state == "active")
    if repo_id:
        stmt = stmt.where(LfsLock.repo_id == repo_id)
    counts: Counter[str] = Counter()
    owners_by_ref: dict[str, set[str]] = {}
    for row in db.execute(stmt).scalars().all():
        counts[row.refspec] += 1
        owners_by_ref.setdefault(row.refspec, set()).add(row.owner_name)
    items = [
        {"refspec": ref, "active_locks": cnt, "distinct_owners": len(owners_by_ref[ref])}
        for ref, cnt in counts.most_common()
    ]
    return {"refspec_count": len(items), "refspecs": items}


@router.post("/batch-acquire")
def batch_acquire_lfs_locks(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Acquire exclusive LFS locks across multiple paths, reporting conflicts without partial abort."""
    org, repo = resolve_scope_pair(db, body.get("org_id"), body.get("repo_id"))
    owner_name = str(body.get("owner_name") or "anvil-agent").strip()
    refspec = str(body.get("refspec") or "refs/heads/main").strip()
    raw_paths = [str(p) for p in (body.get("paths") or [])][:50]
    acquired: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for path in raw_paths:
        try:
            lock_row = create_db_lfs_lock(
                db,
                org_id=org.id,
                repo_id=repo.id,
                path=path,
                owner_name=owner_name,
                refspec=refspec,
                reason=str(body.get("reason") or "batch lock"),
            )
            acquired.append(format_lfs_lock_payload(lock_row))
        except LfsLockConflictError as exc:
            conflicts.append({"path": path, "existing_lock": exc.existing_lock})
    if acquired:
        db.commit()
    return {"acquired_count": len(acquired), "conflict_count": len(conflicts), "acquired": acquired, "conflicts": conflicts}


@router.post("/batch-unlock")
def batch_unlock_lfs_locks(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Release multiple active LFS locks in one call respecting ownership unless force=true."""
    lock_ids = [str(x).strip() for x in (body.get("lock_ids") or []) if str(x).strip()][:50]
    actor_name = str(body.get("actor_name") or "").strip()
    force = bool(body.get("force", False))
    released: list[str] = []
    errors: list[dict[str, str]] = []
    for lid in dict.fromkeys(lock_ids):
        row = db.execute(select(LfsLock).where(LfsLock.id == lid)).scalars().first()
        if row is None:
            errors.append({"lock_id": lid, "reason": "not_found"})
            continue
        try:
            unlock_db_lfs_lock(db, lock_row=row, actor_name=actor_name or row.owner_name, force=force)
            released.append(lid)
        except LfsError as exc:
            errors.append({"lock_id": lid, "reason": str(exc)})
    if released:
        db.commit()
    return {"released_ids": released, "errors": errors}


@router.get("/history/path")
def get_lfs_lock_history_for_path(
    path: str = Query(default=""),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return lock/unlock audit history for a specific repository-relative path."""
    stmt = select(LfsLock)
    if repo_id:
        stmt = stmt.where(LfsLock.repo_id == repo_id)
    if path.strip():
        clean = validate_lfs_lock_path(path.strip())
        stmt = stmt.where(LfsLock.path == clean)
    rows = list(db.execute(stmt.order_by(desc(LfsLock.locked_at)).limit(50)).scalars().all())
    return {"path": path, "count": len(rows), "events": [map_lfs_lock(r) for r in rows]}

