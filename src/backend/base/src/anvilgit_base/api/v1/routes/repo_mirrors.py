"""API v1 router for bidirectional RepoMirror management with strict SSRF HTTP 400 checks."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers.git_mappers import ensure_repo_or_404
from anvilgit_base.api.v1.mappers.security_mappers import (
    assess_outbound_url,
    enforce_safe_outbound_url,
    map_repo_mirror,
    project_mirrors_csv,
    record_chain_audit_entry,
    simulate_mirror_ref_sync,
)
from anvilgit_base.api.v1.schemas.security_ops import (
    MIRROR_PROVIDERS,
    MirrorDirection,
    MirrorStatus,
    MirrorSyncRequest,
    RepoMirrorCreate,
    RepoMirrorUpdate,
    UrlValidationRequest,
    verify_mirror_schedule_bounds,
)
from anvilgit_base.db.models import AuditLog, Branch, RepoMirror
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/mirrors", tags=["mirrors"])

DEFAULT_MIRROR_REMOTE_URL = "https://github.com/anvil-labs/anvilgit-mirror.git"


def _fetch_mirror(db: Session, mirror_id: str) -> RepoMirror:
    mirror = db.execute(select(RepoMirror).where(RepoMirror.id == mirror_id)).scalars().first()
    if mirror is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"RepoMirror '{mirror_id}' not found")
    return mirror


def _load_repo_branches(db: Session, repo_id: str) -> list[Branch]:
    return list(db.execute(select(Branch).where(Branch.repo_id == repo_id).order_by(Branch.name.asc())).scalars().all())


@router.get("")
def list_mirrors(
    repo_id: str | None = Query(default=None),
    provider: str | None = Query(default=None),
    direction: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List repository mirrors filterable by repo, upstream provider, direction, or sync state."""
    stmt = select(RepoMirror).order_by(desc(RepoMirror.created_at))
    if repo_id:
        stmt = stmt.where(RepoMirror.repo_id == repo_id)
    if provider:
        stmt = stmt.where(RepoMirror.provider == provider.strip().lower())
    if direction:
        stmt = stmt.where(RepoMirror.direction == direction.strip().lower())
    if status_filter:
        stmt = stmt.where(RepoMirror.status == status_filter.strip().lower())
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_repo_mirror(m) for m in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_repo_mirror(
    payload: RepoMirrorCreate = Body(default_factory=RepoMirrorCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a pull, push, or bidirectional mirror after SSRF URL validation (HTTP 400)."""
    repo = ensure_repo_or_404(db, payload.repo_id)
    candidate_url = payload.remote_url if payload.remote_url is not None else DEFAULT_MIRROR_REMOTE_URL
    safe_url = enforce_safe_outbound_url(candidate_url, allow_http=True)
    provider_clean = (payload.provider or "github").strip().lower()
    if not verify_mirror_schedule_bounds(payload.sync_interval_minutes):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="sync_interval_minutes out of bounds")
    mirror = RepoMirror(
        repo_id=repo.id,
        provider=provider_clean,
        direction=payload.direction.value,
        remote_url=safe_url,
        branch_filter=payload.branch_filter or "*",
        status=payload.status.value,
        sync_interval_minutes=payload.sync_interval_minutes,
        last_synced_sha=payload.last_synced_sha,
        last_error=payload.last_error,
    )
    db.add(mirror)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="mirror.created",
        resource_type="repo_mirror",
        resource_id=mirror.id,
        payload={"provider": mirror.provider, "direction": mirror.direction, "remote_url": safe_url},
    )
    db.commit()
    db.refresh(mirror)
    return map_repo_mirror(mirror)


@router.get("/stats")
def get_mirror_stats(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Aggregate mirror totals by status, provider, and replication direction."""
    mirrors = list(db.execute(select(RepoMirror)).scalars().all())
    by_status: dict[str, int] = {}
    by_provider: dict[str, int] = {}
    by_direction: dict[str, int] = {}
    for row in mirrors:
        by_status[row.status] = by_status.get(row.status, 0) + 1
        by_provider[row.provider] = by_provider.get(row.provider, 0) + 1
        by_direction[row.direction] = by_direction.get(row.direction, 0) + 1
    avg_interval = round(sum(m.sync_interval_minutes for m in mirrors) / len(mirrors), 1) if mirrors else 0.0
    return {
        "total_mirrors": len(mirrors),
        "avg_sync_interval_minutes": avg_interval,
        "by_status": by_status,
        "by_provider": by_provider,
        "by_direction": by_direction,
    }


@router.get("/export", response_model=None)
def export_mirrors(
    fmt: str = Query(default="json", alias="format"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export repository mirror configurations as JSON or OWASP-safe CSV."""
    rows = list(db.execute(select(RepoMirror).order_by(RepoMirror.provider.asc())).scalars().all())
    if fmt.lower() == "csv":
        data = rows_to_csv_bytes(project_mirrors_csv(rows))
        filename = sanitize_export_filename("repo_mirrors.csv")
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    return {"format": "json", "count": len(rows), "items": [map_repo_mirror(r) for r in rows]}


@router.get("/export.csv")
def export_mirrors_csv(db: Session = Depends(get_db)) -> Response:
    """Download mirror topology as formula-neutralized CSV."""
    rows = list(db.execute(select(RepoMirror).order_by(desc(RepoMirror.created_at))).scalars().all())
    csv_payload = rows_to_csv_bytes(project_mirrors_csv(rows))
    return Response(
        content=csv_payload,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="mirrors_export.csv"'},
    )


@router.get("/providers")
def list_mirror_providers() -> dict[str, Any]:
    """Return supported upstream Git forge mirror providers and directions."""
    return {
        "providers": sorted(MIRROR_PROVIDERS),
        "directions": [d.value for d in MirrorDirection],
        "statuses": [s.value for s in MirrorStatus],
    }


@router.post("/validate-url")
def validate_mirror_remote_url(
    payload: UrlValidationRequest = Body(default_factory=UrlValidationRequest),
) -> dict[str, Any]:
    """Verify mirror remote URL against SSRF rules (raises HTTP 400 if blocked)."""
    candidate = payload.remote_url or payload.url or payload.target_url
    if not candidate:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="remote_url is required")
    checked = enforce_safe_outbound_url(candidate, allow_http=payload.allow_http)
    return {"valid": True, "remote_url": checked, "assessment": assess_outbound_url(checked)}


@router.post("/ssrf-check")
def mirror_ssrf_check(
    payload: UrlValidationRequest = Body(default_factory=UrlValidationRequest),
) -> dict[str, Any]:
    """Strict SSRF validation alias for mirror remote URLs."""
    raw = payload.remote_url or payload.url or payload.target_url or ""
    enforced = enforce_safe_outbound_url(raw, allow_http=payload.allow_http)
    return {"ssrf_safe": True, "remote_url": enforced}


@router.get("/lagging")
def list_lagging_mirrors(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Identify mirrors marked lagging or overdue relative to sync_interval_minutes."""
    now = datetime.now(timezone.utc)
    mirrors = list(db.execute(select(RepoMirror)).scalars().all())
    lagging: list[dict[str, Any]] = []
    for row in mirrors:
        overdue = False
        if row.last_synced_at is not None:
            stamp = row.last_synced_at if row.last_synced_at.tzinfo else row.last_synced_at.replace(tzinfo=timezone.utc)
            overdue = (now - stamp).total_seconds() > row.sync_interval_minutes * 60 * 2
        if row.status == MirrorStatus.LAGGING.value or overdue:
            entry = map_repo_mirror(row)
            entry["overdue"] = overdue
            lagging.append(entry)
    return {"count": len(lagging), "items": lagging}


@router.get("/errors")
def list_errored_mirrors(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List mirrors currently in error state with last_error diagnostics."""
    rows = list(
        db.execute(
            select(RepoMirror).where(RepoMirror.status == MirrorStatus.ERROR.value).order_by(desc(RepoMirror.created_at))
        )
        .scalars()
        .all()
    )
    return {"error_count": len(rows), "items": [map_repo_mirror(r) for r in rows]}


@router.get("/paused")
def list_paused_mirrors(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List paused repository mirrors."""
    rows = list(
        db.execute(select(RepoMirror).where(RepoMirror.status == MirrorStatus.PAUSED.value)).scalars().all()
    )
    return {"paused_count": len(rows), "items": [map_repo_mirror(r) for r in rows]}


@router.get("/directions")
def summarize_mirror_directions(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return mirror inventory segmented into pull, push, and bidirectional counts."""
    mirrors = list(db.execute(select(RepoMirror)).scalars().all())
    buckets = {"pull": [], "push": [], "bidirectional": []}
    for m in mirrors:
        buckets.setdefault(m.direction, []).append(m.id)
    return {
        "counts": {k: len(v) for k, v in buckets.items()},
        "mirror_ids_by_direction": buckets,
    }


@router.get("/schedule-health")
def assess_mirror_schedule_health(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Report polling interval distribution and aggressive schedules (< 5 minutes)."""
    mirrors = list(db.execute(select(RepoMirror)).scalars().all())
    aggressive = [m.id for m in mirrors if m.sync_interval_minutes < 5]
    slow = [m.id for m in mirrors if m.sync_interval_minutes > 120]
    return {
        "total": len(mirrors),
        "aggressive_under_5m": aggressive,
        "slow_over_120m": slow,
        "healthy_count": len(mirrors) - len(aggressive) - len(slow),
    }


@router.post("/bulk-pause")
def bulk_pause_mirrors(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Pause multiple repository mirrors atomically."""
    ids = [str(i) for i in body.get("mirror_ids", []) if str(i).strip()]
    if not ids:
        return {"paused_count": 0, "paused_ids": []}
    rows = list(db.execute(select(RepoMirror).where(RepoMirror.id.in_(ids))).scalars().all())
    paused: list[str] = []
    for mirror in rows:
        mirror.status = MirrorStatus.PAUSED.value
        paused.append(mirror.id)
    db.commit()
    return {"paused_count": len(paused), "paused_ids": paused}


@router.post("/bulk-resume")
def bulk_resume_mirrors(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Resume multiple mirrors after re-verifying their remote URLs against SSRF guard."""
    ids = [str(i) for i in body.get("mirror_ids", []) if str(i).strip()]
    if not ids:
        return {"resumed_count": 0, "resumed_ids": [], "blocked_ids": []}
    rows = list(db.execute(select(RepoMirror).where(RepoMirror.id.in_(ids))).scalars().all())
    resumed: list[str] = []
    blocked: list[str] = []
    for mirror in rows:
        check = assess_outbound_url(mirror.remote_url, allow_http=True)
        if not check["allowed"]:
            blocked.append(mirror.id)
            continue
        mirror.status = MirrorStatus.SYNCED.value
        resumed.append(mirror.id)
    db.commit()
    return {"resumed_count": len(resumed), "resumed_ids": resumed, "blocked_ids": blocked}


@router.post("/simulate-schedule")
def simulate_mirror_bandwidth(body: dict[str, Any] = Body(default_factory=dict), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Estimate daily sync executions across active mirrors."""
    horizon_hours = max(1, min(int(body.get("horizon_hours", 24)), 168))
    mirrors = list(db.execute(select(RepoMirror).where(RepoMirror.status != "paused")).scalars().all())
    total_runs = 0
    per_mirror: list[dict[str, Any]] = []
    for m in mirrors:
        runs = int((horizon_hours * 60) // max(1, m.sync_interval_minutes))
        total_runs += runs
        per_mirror.append({"mirror_id": m.id, "interval_minutes": m.sync_interval_minutes, "estimated_runs": runs})
    return {"horizon_hours": horizon_hours, "total_estimated_runs": total_runs, "mirrors": per_mirror}


@router.get("/{mirror_id}")
def get_mirror_detail(mirror_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retrieve a single RepoMirror including matched repository branch count."""
    mirror = _fetch_mirror(db, mirror_id)
    branches = _load_repo_branches(db, mirror.repo_id)
    sim = simulate_mirror_ref_sync(mirror, [b.name for b in branches])
    payload = map_repo_mirror(mirror)
    payload["matched_branches_count"] = sim["refs_evaluated"]
    return payload


@router.patch("/{mirror_id}")
def update_repo_mirror(
    mirror_id: str,
    payload: RepoMirrorUpdate = Body(default_factory=RepoMirrorUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update mirror config; strictly enforces SSRF HTTP 400 when remote_url is changed."""
    mirror = _fetch_mirror(db, mirror_id)
    changed = payload.model_fields_set
    if "remote_url" in changed and payload.remote_url is not None:
        mirror.remote_url = enforce_safe_outbound_url(payload.remote_url, allow_http=True)
    if "provider" in changed and payload.provider is not None:
        mirror.provider = payload.provider.strip().lower()
    if "direction" in changed and payload.direction is not None:
        mirror.direction = payload.direction.value
    if "branch_filter" in changed and payload.branch_filter is not None:
        mirror.branch_filter = payload.branch_filter
    if "status" in changed and payload.status is not None:
        mirror.status = payload.status.value
    if "sync_interval_minutes" in changed and payload.sync_interval_minutes is not None:
        mirror.sync_interval_minutes = payload.sync_interval_minutes
    if "last_synced_sha" in changed and payload.last_synced_sha is not None:
        mirror.last_synced_sha = payload.last_synced_sha
    if "last_error" in changed and payload.last_error is not None:
        mirror.last_error = payload.last_error
    db.commit()
    db.refresh(mirror)
    return map_repo_mirror(mirror)


@router.delete("/{mirror_id}")
def delete_repo_mirror(mirror_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Remove a repository mirror configuration."""
    mirror = _fetch_mirror(db, mirror_id)
    repo = ensure_repo_or_404(db, mirror.repo_id)
    db.delete(mirror)
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="mirror.deleted",
        resource_type="repo_mirror",
        resource_id=mirror_id,
    )
    db.commit()
    return {"deleted": True, "id": mirror_id, "repo_id": repo.id}


@router.get("/{mirror_id}/branches-matched")
def list_mirror_matched_branches(mirror_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Preview which local repository branches match this mirror's branch_filter."""
    mirror = _fetch_mirror(db, mirror_id)
    branches = _load_repo_branches(db, mirror.repo_id)
    return simulate_mirror_ref_sync(mirror, [b.name for b in branches])


@router.get("/{mirror_id}/audit-history")
def get_mirror_audit_history(mirror_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch SHA-256 chained audit records for a specific mirror."""
    _fetch_mirror(db, mirror_id)
    logs = list(
        db.execute(
            select(AuditLog)
            .where(AuditLog.resource_type == "repo_mirror", AuditLog.resource_id == mirror_id)
            .order_by(desc(AuditLog.sequence))
            .limit(50)
        )
        .scalars()
        .all()
    )
    return {"mirror_id": mirror_id, "events": [{"action": x.action, "seq": x.sequence, "hash": x.entry_hash} for x in logs]}


@router.post("/{mirror_id}/sync")
def trigger_mirror_sync(
    mirror_id: str,
    payload: MirrorSyncRequest = Body(default_factory=MirrorSyncRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Run SSRF-checked bidirectional/pull/push mirror synchronization (simulated local sync)."""
    mirror = _fetch_mirror(db, mirror_id)
    enforce_safe_outbound_url(mirror.remote_url, allow_http=True)
    branches = _load_repo_branches(db, mirror.repo_id)
    effective_direction = payload.direction_override.value if payload.direction_override else mirror.direction
    sim = simulate_mirror_ref_sync(mirror, [b.name for b in branches], direction_override=effective_direction)
    head_sha = branches[0].head_sha if branches else secrets.token_hex(20)
    if not payload.dry_run:
        mirror.status = MirrorStatus.SYNCED.value
        mirror.last_synced_sha = head_sha
        mirror.last_error = ""
        mirror.last_synced_at = datetime.now(timezone.utc)
        repo = ensure_repo_or_404(db, mirror.repo_id)
        record_chain_audit_entry(
            db,
            org_id=repo.org_id,
            action="mirror.synced",
            resource_type="repo_mirror",
            resource_id=mirror.id,
            payload={"direction": effective_direction, "refs": sim["refs_evaluated"], "sha": head_sha},
        )
        db.commit()
        db.refresh(mirror)
    return {
        "mirror_id": mirror.id,
        "direction": effective_direction,
        "dry_run": payload.dry_run,
        "status": mirror.status,
        "refs_evaluated": sim["refs_evaluated"],
        "last_synced_sha": head_sha,
        "ssrf_checked": True,
    }


@router.post("/{mirror_id}/simulate-sync")
def simulate_mirror_sync(
    mirror_id: str,
    payload: MirrorSyncRequest = Body(default_factory=MirrorSyncRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Dry-run mirror ref matching with SSRF verification without mutating DB state."""
    mirror = _fetch_mirror(db, mirror_id)
    enforce_safe_outbound_url(mirror.remote_url, allow_http=True)
    branches = _load_repo_branches(db, mirror.repo_id)
    direction = payload.direction_override.value if payload.direction_override else mirror.direction
    return {"dry_run": True, **simulate_mirror_ref_sync(mirror, [b.name for b in branches], direction_override=direction)}


@router.post("/{mirror_id}/pause")
def pause_single_mirror(mirror_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Pause replication for a single mirror."""
    mirror = _fetch_mirror(db, mirror_id)
    mirror.status = MirrorStatus.PAUSED.value
    db.commit()
    db.refresh(mirror)
    return map_repo_mirror(mirror)


@router.post("/{mirror_id}/resume")
def resume_single_mirror(mirror_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Resume replication for a single mirror after SSRF URL verification."""
    mirror = _fetch_mirror(db, mirror_id)
    enforce_safe_outbound_url(mirror.remote_url, allow_http=True)
    mirror.status = MirrorStatus.SYNCED.value
    mirror.last_error = ""
    db.commit()
    db.refresh(mirror)
    return map_repo_mirror(mirror)


@router.post("/{mirror_id}/mark-error")
def mark_mirror_error(
    mirror_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Record a replication error diagnostic on a mirror."""
    mirror = _fetch_mirror(db, mirror_id)
    mirror.status = MirrorStatus.ERROR.value
    mirror.last_error = str(body.get("error", "remote fetch failure"))[:2000]
    db.commit()
    db.refresh(mirror)
    return map_repo_mirror(mirror)


@router.post("/{mirror_id}/reset-error")
def reset_mirror_error(mirror_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Clear last_error and transition mirror back to lagging for resync."""
    mirror = _fetch_mirror(db, mirror_id)
    prev_error = mirror.last_error
    mirror.last_error = ""
    mirror.status = MirrorStatus.LAGGING.value
    db.commit()
    db.refresh(mirror)
    return {"id": mirror.id, "cleared_error": prev_error, "status": mirror.status}


@router.get("/{mirror_id}/health-report")
def get_mirror_health_report(mirror_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Evaluate SSRF status, staleness window, and branch coverage for a mirror."""
    mirror = _fetch_mirror(db, mirror_id)
    branches = _load_repo_branches(db, mirror.repo_id)
    ssrf_report = assess_outbound_url(mirror.remote_url, allow_http=True)
    sync_sim = simulate_mirror_ref_sync(mirror, [b.name for b in branches])
    age_minutes: float | None = None
    overdue = False
    if mirror.last_synced_at is not None:
        synced_at = (
            mirror.last_synced_at
            if mirror.last_synced_at.tzinfo
            else mirror.last_synced_at.replace(tzinfo=timezone.utc)
        )
        age_minutes = round((datetime.now(timezone.utc) - synced_at).total_seconds() / 60.0, 2)
        overdue = age_minutes > (mirror.sync_interval_minutes * 2)
    return {
        "mirror_id": mirror.id,
        "provider": mirror.provider,
        "direction": mirror.direction,
        "status": mirror.status,
        "ssrf_safe": ssrf_report["allowed"],
        "ssrf_reason": ssrf_report["reason"],
        "matched_branches": sync_sim["refs_evaluated"],
        "minutes_since_last_sync": age_minutes,
        "overdue": overdue,
        "has_error": bool(mirror.last_error),
    }
