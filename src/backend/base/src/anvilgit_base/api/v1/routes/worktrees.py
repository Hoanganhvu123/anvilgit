"""Worktrees API router wired to WorktreeManager with graceful DB-only fallback when bare repos are absent."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.config import get_settings
from anvilgit_base.db.models import DOMAIN_STATUS_ENUMS, Organization, Repository, Worktree
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.worktree_manager import (
    WorktreeConflictError,
    WorktreeError,
    WorktreeLockError,
    WorktreeManager,
    WorktreeNotFoundError,
    normalize_branch_name,
    parse_porcelain_worktree_list,
    validate_agent_id,
    validate_worktree_id,
)

router = APIRouter(prefix="/worktrees", tags=["worktrees"])

VALID_WORKTREE_STATUSES = DOMAIN_STATUS_ENUMS["worktree_status"]
WORKTREE_SORT_MAP = {
    "created_at": Worktree.created_at,
    "updated_at": Worktree.updated_at,
    "lease_expires_at": Worktree.lease_expires_at,
    "agent_id": Worktree.agent_id,
    "worktree_key": Worktree.worktree_key,
}


class WorktreeCreatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    worktree_key: str | None = None
    branch_name: str | None = None
    base_ref: str = "main"
    agent_id: str = "agent-default"
    session_id: str | None = None
    head_sha: str | None = None
    lease_seconds: int = Field(default=3600, ge=60, le=86400)
    dirty_files_json: list[str] = Field(default_factory=list)
    create_on_disk: bool = False

    @model_validator(mode="after")
    def _validate_wt_create(self) -> WorktreeCreatePayload:
        if "worktree_key" in self.model_fields_set and self.worktree_key is not None:
            try:
                validate_worktree_id(self.worktree_key)
            except WorktreeError as exc:
                raise ValueError(str(exc)) from exc
        if "agent_id" in self.model_fields_set:
            try:
                validate_agent_id(self.agent_id)
            except WorktreeError as exc:
                raise ValueError(str(exc)) from exc
        if "branch_name" in self.model_fields_set and self.branch_name is not None:
            try:
                normalize_branch_name(self.branch_name)
            except Exception as exc:
                raise ValueError(str(exc)) from exc
        return self


class WorktreeUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    status: str | None = None
    agent_id: str | None = None
    session_id: str | None = None
    head_sha: str | None = None
    base_ref: str | None = None
    lock_reason: str | None = None
    dirty_files_json: list[str] | None = None

    @model_validator(mode="after")
    def _validate_wt_update(self) -> WorktreeUpdatePayload:
        if "status" in self.model_fields_set and self.status is not None and self.status not in VALID_WORKTREE_STATUSES:
            raise ValueError(f"status must be one of {VALID_WORKTREE_STATUSES}")
        if "agent_id" in self.model_fields_set and self.agent_id is not None:
            try:
                validate_agent_id(self.agent_id)
            except WorktreeError as exc:
                raise ValueError(str(exc)) from exc
        return self


class ConflictCheckPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    branch_name: str
    exclude_worktree_id: str | None = None


class PorcelainParsePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    porcelain_output: str = ""


class PruneWorktreesPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None
    dry_run: bool = True
    force_dirty: bool = False
    sync_disk: bool = True


class ReconcilePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    repo_id: str | None = None


class BulkRenewPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    worktree_ids: list[str] = Field(default_factory=list, max_length=100)
    agent_id: str | None = None
    extend_seconds: int = Field(default=3600, ge=60, le=86400)


class LeaseRenewPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    extend_seconds: int = Field(default=3600, ge=60, le=86400)


class WorktreeLockPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    reason: str = "agent execution in progress"


def _wt_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _build_manager() -> WorktreeManager:
    cfg = get_settings()
    return WorktreeManager(
        cfg.resolved_worktree_base_dir(),
        git_binary=cfg.git_binary,
        default_lease_seconds=cfg.worktree_lease_seconds,
    )


def _safe_wt_disk_path(wt_key: str) -> Path:
    safe_key = validate_worktree_id(wt_key)
    base = get_settings().resolved_worktree_base_dir()
    candidate = (base / safe_key).resolve()
    if not candidate.is_relative_to(base):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Worktree path escapes worktree base directory")
    return candidate


def _bare_repo_dir_for(db: Session, repo: Repository) -> Path:
    base = get_settings().resolved_git_storage_dir()
    if repo.disk_path:
        raw = Path(repo.disk_path)
        abs_p = raw.resolve() if raw.is_absolute() else (Path.cwd() / raw).resolve()
        if abs_p.is_relative_to(base):
            return abs_p
    org = db.get(Organization, repo.org_id)
    org_slug = org.slug if org else "default"
    return (base / org_slug / f"{repo.slug}.git").resolve()


def _serialize_wt(wt: Worktree, *, now: datetime | None = None) -> dict[str, Any]:
    ref_now = now or _wt_now()
    exp = _as_aware(wt.lease_expires_at)
    remaining = int((exp - ref_now).total_seconds()) if exp is not None else None
    expired = bool(exp is not None and exp < ref_now and not wt.is_locked and wt.status != "removed")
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
        "dirty_files": list(wt.dirty_files_json or []),
        "dirty_count": len(wt.dirty_files_json or []),
        "is_expired": expired,
        "lease_remaining_seconds": remaining,
        "lease_expires_at": exp.isoformat() if exp else None,
        "created_at": wt.created_at.isoformat() if wt.created_at else None,
        "updated_at": wt.updated_at.isoformat() if wt.updated_at else None,
    }


def _find_repo_for_wt(db: Session, repo_id: str | None) -> Repository:
    if repo_id is not None:
        found = db.get(Repository, repo_id)
        if found is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
        if found.is_archived:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Repository '{found.slug}' is archived")
        return found
    fallback = db.execute(select(Repository).where(Repository.is_archived.is_(False)).order_by(Repository.created_at.asc()).limit(1)).scalars().first()
    if fallback is None:
        fallback = db.execute(select(Repository).limit(1)).scalars().first()
    if fallback is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No repository exists to host worktree")
    return fallback


def _export_wt_rows(db: Session, repo_id: str | None) -> list[dict[str, Any]]:
    stmt = select(Worktree).order_by(Worktree.created_at.desc())
    if repo_id:
        stmt = stmt.where(Worktree.repo_id == repo_id)
    now = _wt_now()
    items = list(db.execute(stmt).scalars().all())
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
            "is_expired": bool((_as_aware(w.lease_expires_at) or now) < now and not w.is_locked),
            "disk_path": w.disk_path,
        }
        for w in items
    ]


@router.get("/enums")
def get_worktree_enums() -> dict[str, Any]:
    return {
        "statuses": list(VALID_WORKTREE_STATUSES),
        "default_lease_seconds": get_settings().worktree_lease_seconds,
        "worktree_base_dir": str(get_settings().resolved_worktree_base_dir()),
        "lease_bounds_seconds": {"min": 60, "max": 86400},
    }


@router.get("/stats")
def get_worktree_stats(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(Worktree)
    if repo_id:
        stmt = stmt.where(Worktree.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    now = _wt_now()
    by_status: dict[str, int] = defaultdict(int)
    by_agent: dict[str, int] = defaultdict(int)
    locked = 0
    expired = 0
    dirty = 0
    for w in rows:
        by_status[w.status] += 1
        by_agent[w.agent_id] += 1
        if w.is_locked:
            locked += 1
        exp = _as_aware(w.lease_expires_at)
        if exp and exp < now and not w.is_locked and w.status != "removed":
            expired += 1
        if w.dirty_files_json:
            dirty += 1
    manager = _build_manager()
    return {
        "total_db_records": len(rows),
        "locked_count": locked,
        "expired_count": expired,
        "dirty_count": dirty,
        "by_status": dict(by_status),
        "by_agent": dict(sorted(by_agent.items())),
        "disk_registry_snapshot": manager.snapshot_summary(),
    }


@router.get("/utilization")
def get_agent_utilization(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(Worktree).where(Worktree.status != "removed")
    if repo_id:
        stmt = stmt.where(Worktree.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    now = _wt_now()
    soon_cutoff = now + timedelta(minutes=15)
    grouped: dict[str, dict[str, Any]] = {}
    for w in rows:
        bucket = grouped.setdefault(
            w.agent_id,
            {"agent_id": w.agent_id, "active": 0, "locked": 0, "dirty_files_total": 0, "expiring_soon": 0, "expired": 0, "remaining_samples": []},
        )
        bucket["active"] += 1
        if w.is_locked:
            bucket["locked"] += 1
        bucket["dirty_files_total"] += len(w.dirty_files_json or [])
        exp = _as_aware(w.lease_expires_at)
        if exp is not None:
            rem = (exp - now).total_seconds()
            bucket["remaining_samples"].append(max(0.0, rem))
            if exp < now and not w.is_locked:
                bucket["expired"] += 1
            elif exp <= soon_cutoff and not w.is_locked:
                bucket["expiring_soon"] += 1
    report: list[dict[str, Any]] = []
    for item in grouped.values():
        samples = item.pop("remaining_samples")
        item["avg_lease_remaining_seconds"] = round(sum(samples) / len(samples), 1) if samples else 0.0
        report.append(item)
    report.sort(key=lambda x: (-x["active"], x["agent_id"]))
    return {"agent_count": len(report), "agents": report}


@router.get("/export")
@router.get("/export/csv")
def export_worktrees_csv(
    repo_id: str | None = Query(default=None),
    active_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    rows = _export_wt_rows(db, repo_id)
    if active_only:
        rows = [w for w in rows if w["status"] != "removed"]
    headers = ("id", "repo_id", "worktree_key", "branch_name", "base_ref", "agent_id", "status", "is_locked", "dirty_count", "is_expired", "disk_path")
    fname = sanitize_export_filename("anvilgit_worktrees.csv", default_ext=".csv")
    return Response(content=rows_to_csv_bytes(rows, fieldnames=headers), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-Worktree-Count": str(len(rows))})


@router.get("/export/json", response_model=None)
def export_worktrees_json(repo_id: str | None = Query(default=None), as_jsonl: bool = Query(default=False), db: Session = Depends(get_db)) -> Any:
    rows = _export_wt_rows(db, repo_id)
    if as_jsonl:
        fname = sanitize_export_filename("anvilgit_worktrees.jsonl", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(rows), media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return {"count": len(rows), "items": rows}


@router.post("/conflict-check")
def check_worktree_branch_conflict(payload: ConflictCheckPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = _find_repo_for_wt(db, payload.repo_id)
    try:
        clean_branch = normalize_branch_name(payload.branch_name)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    stmt = select(Worktree).where(Worktree.repo_id == repo.id, Worktree.branch_name == clean_branch, Worktree.status.in_(("active", "locked")))
    if payload.exclude_worktree_id:
        stmt = stmt.where(Worktree.id != payload.exclude_worktree_id)
    db_hit = db.execute(stmt).scalars().first()
    disk_hit: dict[str, Any] | None = None
    bare_dir = _bare_repo_dir_for(db, repo)
    if (bare_dir / "HEAD").is_file():
        mgr = _build_manager()
        try:
            lease = mgr.check_branch_conflict(bare_dir, clean_branch, exclude_worktree_id=payload.exclude_worktree_id)
            if lease is not None:
                disk_hit = {"worktree_id": lease.worktree_id, "agent_id": lease.agent_id, "status": lease.status}
        except WorktreeError:
            pass
    has_conflict = db_hit is not None or disk_hit is not None
    return {
        "repo_id": repo.id,
        "branch_name": clean_branch,
        "has_conflict": has_conflict,
        "db_conflict": _serialize_wt(db_hit) if db_hit else None,
        "disk_conflict": disk_hit,
    }


@router.post("/parse-porcelain")
def parse_porcelain_endpoint(payload: PorcelainParsePayload) -> dict[str, Any]:
    entries = parse_porcelain_worktree_list(payload.porcelain_output)
    locked = sum(1 for e in entries if e.get("locked"))
    prunable = sum(1 for e in entries if e.get("prunable"))
    detached = sum(1 for e in entries if e.get("detached"))
    return {"count": len(entries), "locked_count": locked, "prunable_count": prunable, "detached_count": detached, "entries": entries}


@router.post("/prune")
def prune_stale_worktrees(payload: PruneWorktreesPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(Worktree).where(Worktree.status != "removed")
    if payload.repo_id:
        stmt = stmt.where(Worktree.repo_id == payload.repo_id)
    now = _wt_now()
    rows = list(db.execute(stmt).scalars().all())
    reaped_ids: list[str] = []
    skipped_locked: list[str] = []
    skipped_dirty: list[str] = []
    for w in rows:
        if w.is_locked:
            skipped_locked.append(w.id)
            continue
        exp = _as_aware(w.lease_expires_at)
        is_stale = w.status == "stale" or (exp is not None and exp < now)
        if not is_stale:
            continue
        if w.dirty_files_json and not payload.force_dirty:
            skipped_dirty.append(w.id)
            continue
        reaped_ids.append(w.id)
        if not payload.dry_run:
            w.status = "removed"
    disk_report: dict[str, Any] | None = None
    if payload.sync_disk and payload.repo_id and not payload.dry_run:
        repo = db.get(Repository, payload.repo_id)
        if repo is not None:
            bare_dir = _bare_repo_dir_for(db, repo)
            if (bare_dir / "HEAD").is_file():
                res = _build_manager().prune(bare_dir, force_dirty=payload.force_dirty)
                disk_report = {"reaped": list(res.reaped_worktree_ids), "skipped_locked": list(res.skipped_locked_ids), "errors": list(res.errors)}
    if not payload.dry_run and reaped_ids:
        db.commit()
    return {"dry_run": payload.dry_run, "reaped_count": len(reaped_ids), "reaped_ids": reaped_ids, "skipped_locked": skipped_locked, "skipped_dirty": skipped_dirty, "disk_prune": disk_report}


@router.post("/reconcile")
def reconcile_worktrees(payload: ReconcilePayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    body = payload or ReconcilePayload()
    repo = _find_repo_for_wt(db, body.repo_id)
    bare_dir = _bare_repo_dir_for(db, repo)
    db_rows = list(db.execute(select(Worktree).where(Worktree.repo_id == repo.id, Worktree.status != "removed")).scalars().all())
    if not (bare_dir / "HEAD").is_file():
        return {"repo_id": repo.id, "disk_available": False, "db_live_count": len(db_rows), "message": "Bare repo absent on disk; DB metadata only", "healthy": True}
    mgr = _build_manager()
    try:
        disk_rec = mgr.reconcile_registry(bare_dir)
    except WorktreeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return {"repo_id": repo.id, "disk_available": True, "db_live_count": len(db_rows), "disk_reconcile": disk_rec, "healthy": disk_rec["healthy"]}


@router.post("/bulk-renew")
def bulk_renew_leases(payload: BulkRenewPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    if payload.worktree_ids:
        stmt = select(Worktree).where(Worktree.id.in_(payload.worktree_ids), Worktree.status != "removed")
    elif payload.agent_id:
        stmt = select(Worktree).where(Worktree.agent_id == payload.agent_id, Worktree.status != "removed")
    else:
        return {"renewed_count": 0, "renewed_ids": []}
    now = _wt_now()
    rows = list(db.execute(stmt).scalars().all())
    mgr = _build_manager()
    renewed_ids: list[str] = []
    for w in rows:
        base_dt = max(now, _as_aware(w.lease_expires_at) or now)
        w.lease_expires_at = base_dt + timedelta(seconds=payload.extend_seconds)
        if w.status == "stale" and not w.is_locked:
            w.status = "active"
        try:
            mgr.renew_lease(w.worktree_key, extend_seconds=payload.extend_seconds)
        except WorktreeNotFoundError:
            pass
        renewed_ids.append(w.id)
    if renewed_ids:
        db.commit()
    return {"renewed_count": len(renewed_ids), "renewed_ids": renewed_ids, "extend_seconds": payload.extend_seconds}


@router.get("")
def list_worktrees(
    repo_id: str | None = Query(default=None),
    agent_id: str | None = Query(default=None),
    wt_status: str | None = Query(default=None, alias="status"),
    is_locked: bool | None = Query(default=None),
    expired_only: bool = Query(default=False),
    dirty_only: bool = Query(default=False),
    search: str | None = Query(default=None),
    sort_by: str = Query(default="created_at"),
    sort_dir: str = Query(default="desc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(Worktree)
    if repo_id:
        stmt = stmt.where(Worktree.repo_id == repo_id)
    if agent_id:
        stmt = stmt.where(Worktree.agent_id == agent_id)
    if wt_status:
        stmt = stmt.where(Worktree.status == wt_status)
    if is_locked is not None:
        stmt = stmt.where(Worktree.is_locked.is_(is_locked))
    if expired_only:
        stmt = stmt.where(Worktree.lease_expires_at < _wt_now(), Worktree.is_locked.is_(False))
    if search:
        term = f"%{search.strip()}%"
        stmt = stmt.where(or_(Worktree.worktree_key.ilike(term), Worktree.branch_name.ilike(term), Worktree.agent_id.ilike(term)))
    col = WORKTREE_SORT_MAP.get(sort_by, Worktree.created_at)
    stmt = stmt.order_by(asc(col) if sort_dir.lower() == "asc" else desc(col))
    if dirty_only:
        all_rows = [w for w in db.execute(stmt).scalars().all() if w.dirty_files_json]
        sliced = all_rows[offset : offset + limit]
        return {"items": [_serialize_wt(w) for w in sliced], "total": len(all_rows), "limit": limit, "offset": offset, "has_more": offset + len(sliced) < len(all_rows)}
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(serializer=_serialize_wt)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_worktree(payload: WorktreeCreatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    repo = _find_repo_for_wt(db, payload.repo_id)
    wt_key = validate_worktree_id(payload.worktree_key or f"wt-{uuid.uuid4().hex[:10]}")
    branch_raw = payload.branch_name or f"agent/{wt_key}"
    try:
        branch_name = normalize_branch_name(branch_raw)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    conflict = db.execute(
        select(Worktree.id).where(Worktree.repo_id == repo.id, Worktree.branch_name == branch_name, Worktree.status.in_(("active", "locked")))
    ).scalars().first()
    if conflict is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Branch '{branch_name}' is already leased by worktree '{conflict}'")
    target_dir = _safe_wt_disk_path(wt_key)
    disk_mode = "db_only"
    head_sha = payload.head_sha
    if payload.create_on_disk:
        bare_dir = _bare_repo_dir_for(db, repo)
        if not (bare_dir / "HEAD").is_file():
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Bare repository does not exist on disk; initialize bare repo first")
        mgr = _build_manager()
        try:
            lease = mgr.create(bare_dir, branch_name, agent_id=payload.agent_id, base_ref=payload.base_ref, session_id=payload.session_id, worktree_id=wt_key, lease_seconds=payload.lease_seconds)
            head_sha = lease.head_oid or head_sha
            disk_mode = "disk_synced"
        except WorktreeConflictError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        except WorktreeError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    wt = Worktree(
        repo_id=repo.id,
        worktree_key=wt_key,
        branch_name=branch_name,
        base_ref=payload.base_ref,
        disk_path=target_dir.as_posix(),
        agent_id=payload.agent_id,
        session_id=payload.session_id,
        head_sha=head_sha,
        status="active",
        is_locked=False,
        dirty_files_json=list(payload.dirty_files_json),
        lease_expires_at=_wt_now() + timedelta(seconds=payload.lease_seconds),
    )
    db.add(wt)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Worktree key '{wt_key}' already exists") from exc
    db.refresh(wt)
    out = _serialize_wt(wt)
    out["sync_mode"] = disk_mode
    return out


@router.get("/{worktree_id}")
def get_worktree(worktree_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    wt = db.get(Worktree, worktree_id)
    if wt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Worktree '{worktree_id}' not found")
    data = _serialize_wt(wt)
    mgr = _build_manager()
    try:
        report = mgr.status(wt.worktree_key)
        data["disk_status"] = {"exists_on_disk": report.exists_on_disk, "clean": report.clean, "ahead": report.ahead_count, "behind": report.behind_count, "modified": list(report.modified_files)}
    except WorktreeNotFoundError:
        data["disk_status"] = {"exists_on_disk": Path(wt.disk_path).is_dir(), "registered": False}
    return data


@router.patch("/{worktree_id}")
def update_worktree(worktree_id: str, payload: WorktreeUpdatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    wt = db.get(Worktree, worktree_id)
    if wt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Worktree '{worktree_id}' not found")
    for name in ("status", "agent_id", "session_id", "head_sha", "base_ref", "lock_reason", "dirty_files_json"):
        if name in payload.model_fields_set:
            val = getattr(payload, name)
            if val is not None or name in ("session_id", "head_sha"):
                setattr(wt, name, val)
    wt.updated_at = _wt_now()
    db.commit()
    db.refresh(wt)
    return _serialize_wt(wt)


@router.delete("/{worktree_id}")
def delete_worktree(
    worktree_id: str,
    force: bool = Query(default=False),
    soft: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    wt = db.get(Worktree, worktree_id)
    if wt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Worktree '{worktree_id}' not found")
    if wt.is_locked and not force:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Worktree is locked; unlock or pass force=true")
    mgr = _build_manager()
    try:
        mgr.remove(wt.worktree_key, force=force)
    except WorktreeNotFoundError:
        pass
    except WorktreeLockError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except WorktreeError:
        if not force:
            raise
    if soft:
        wt.status = "removed"
        wt.is_locked = False
        db.commit()
    else:
        db.delete(wt)
        db.commit()
    return {"deleted": True, "soft": soft, "id": worktree_id, "worktree_key": wt.worktree_key}


@router.post("/{worktree_id}/renew")
def renew_worktree_lease(worktree_id: str, payload: LeaseRenewPayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    wt = db.get(Worktree, worktree_id)
    if wt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Worktree '{worktree_id}' not found")
    body = payload or LeaseRenewPayload()
    now = _wt_now()
    base = max(now, _as_aware(wt.lease_expires_at) or now)
    wt.lease_expires_at = base + timedelta(seconds=body.extend_seconds)
    if wt.status == "stale" and not wt.is_locked:
        wt.status = "active"
    try:
        _build_manager().renew_lease(wt.worktree_key, extend_seconds=body.extend_seconds)
    except WorktreeNotFoundError:
        pass
    db.commit()
    return _serialize_wt(wt)


@router.post("/{worktree_id}/lock")
def lock_worktree(worktree_id: str, payload: WorktreeLockPayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    wt = db.get(Worktree, worktree_id)
    if wt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Worktree '{worktree_id}' not found")
    reason = (payload.reason if payload else "agent execution in progress").strip()[:180]
    try:
        _build_manager().lock(wt.worktree_key, reason=reason)
    except WorktreeNotFoundError:
        pass
    except WorktreeError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    wt.is_locked = True
    wt.lock_reason = reason
    wt.status = "locked"
    db.commit()
    return _serialize_wt(wt)


@router.post("/{worktree_id}/unlock")
def unlock_worktree(worktree_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    wt = db.get(Worktree, worktree_id)
    if wt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Worktree '{worktree_id}' not found")
    try:
        _build_manager().unlock(wt.worktree_key)
    except WorktreeNotFoundError:
        pass
    wt.is_locked = False
    wt.lock_reason = ""
    wt.status = "active"
    db.commit()
    return _serialize_wt(wt)


@router.post("/{worktree_id}/sync-disk")
def sync_worktree_with_disk(worktree_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    wt = db.get(Worktree, worktree_id)
    if wt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Worktree '{worktree_id}' not found")
    mgr = _build_manager()
    try:
        report = mgr.status(wt.worktree_key)
        wt.head_sha = report.head_oid or wt.head_sha
        wt.dirty_files_json = sorted(set(report.modified_files + report.staged_files + report.untracked_files))
        db.commit()
        return {"synced": True, "worktree": _serialize_wt(wt), "exists_on_disk": report.exists_on_disk, "clean": report.clean}
    except WorktreeNotFoundError:
        return {"synced": False, "reason": "not_registered_on_disk", "worktree": _serialize_wt(wt)}


@router.get("/{worktree_id}/merge-base")
def inspect_worktree_merge_base(worktree_id: str, target_ref: str = Query(default="main"), db: Session = Depends(get_db)) -> dict[str, Any]:
    wt = db.get(Worktree, worktree_id)
    if wt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Worktree '{worktree_id}' not found")
    try:
        return {"source": "git_disk", **_build_manager().check_merge_base(wt.worktree_key, target_ref=target_ref)}
    except (WorktreeNotFoundError, WorktreeError) as exc:
        return {"source": "db_fallback", "worktree_id": wt.id, "branch_name": wt.branch_name, "target_ref": target_ref, "can_fast_forward": None, "note": str(exc)}
