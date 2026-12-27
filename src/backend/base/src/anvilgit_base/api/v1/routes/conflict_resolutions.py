"""Conflict resolutions router with 3-way merge previews, marker validation, auto-resolve, waivers, and bulk ops."""

from __future__ import annotations

import secrets
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import PurePosixPath
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, or_, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import (
    rows_to_csv_bytes,
    rows_to_jsonl_bytes,
    sanitize_export_filename,
)
from anvilgit_base.api.utils.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, paginate_query
from anvilgit_base.api.v1.mappers.git_mappers import ensure_repo_or_404, ensure_user_or_none
from anvilgit_base.api.v1.mappers.queue_ci_mappers import (
    map_conflict_resolution,
    simulate_merge_conflict_strategy,
)
from anvilgit_base.api.v1.mappers.security_mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.trail_mappers import ensure_trail_or_404
from anvilgit_base.api.v1.schemas.queue_ci import ConflictResolutionCreate, ConflictResolutionUpdate
from anvilgit_base.db.models import AuditLog, ConflictResolution, Repository, StackLayer
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/conflict-resolutions", tags=["conflict-resolutions"])

ALL_STRATEGIES: tuple[str, ...] = ("ours", "theirs", "union", "auto_ast", "manual")
_MARKER_PREFIXES: tuple[tuple[str, str], ...] = (
    ("<<<<<<<", "start_ours"),
    ("|||||||", "diff3_base"),
    ("=======", "separator"),
    (">>>>>>>", "end_theirs"),
)
_CONFLICT_CSV_COLS = (
    "id",
    "repo_id",
    "trail_id",
    "stack_layer_id",
    "file_path",
    "strategy",
    "status",
    "has_markers",
    "resolved_at",
)


class ThreeWayPreviewPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    base_content: str = ""
    ours_content: str = ""
    theirs_content: str = ""
    preferred_strategy: Literal["manual", "ours", "theirs", "union", "auto_ast"] = "auto_ast"


class MarkerValidationPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    content: str = ""
    file_path: str = Field(default="unknown", max_length=512)


class AutoResolveActionPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    strategy: Literal["ours", "theirs", "union", "auto_ast"] = "auto_ast"
    actor_id: str | None = None


class ManualResolveActionPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    resolved_content: str
    resolved_by: str | None = None
    allow_markers: bool = False


class WaiveConflictPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    justification: str = Field(min_length=3, max_length=1000)
    waived_by: str | None = None


class BulkResolveConflictsPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    conflict_ids: list[str] = Field(min_length=1, max_length=100)
    strategy: Literal["ours", "theirs", "union", "auto_ast"] = "union"
    resolved_by: str | None = None


class BulkWaiveConflictsPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    conflict_ids: list[str] = Field(min_length=1, max_length=100)
    justification: str = Field(min_length=3, max_length=500)


def _scan_conflict_markers(text: str) -> dict[str, Any]:
    findings: list[dict[str, Any]] = []
    for lineno, line in enumerate((text or "").splitlines(), start=1):
        stripped = line.lstrip()
        for prefix, kind in _MARKER_PREFIXES:
            if stripped.startswith(prefix):
                findings.append({"line": lineno, "kind": kind, "marker": prefix, "excerpt": line[:80]})
                break
    open_count = sum(1 for f in findings if f["kind"] == "start_ours")
    close_count = sum(1 for f in findings if f["kind"] == "end_theirs")
    balanced = open_count == close_count
    return {
        "has_markers": len(findings) > 0,
        "marker_count": len(findings),
        "conflict_blocks": max(open_count, close_count),
        "balanced_blocks": balanced,
        "markers": findings,
    }


def _line_divergence_metrics(base: str, ours: str, theirs: str) -> dict[str, Any]:
    base_lines = (base or "").splitlines()
    ours_lines = (ours or "").splitlines()
    theirs_lines = (theirs or "").splitlines()
    ours_set, theirs_set, base_set = set(ours_lines), set(theirs_lines), set(base_lines)
    only_ours = len(ours_set - theirs_set - base_set)
    only_theirs = len(theirs_set - ours_set - base_set)
    shared_added = len((ours_set & theirs_set) - base_set)
    overlap_denom = len(ours_set | theirs_set) or 1
    similarity = round(len(ours_set & theirs_set) / overlap_denom, 3)
    return {
        "base_line_count": len(base_lines),
        "ours_line_count": len(ours_lines),
        "theirs_line_count": len(theirs_lines),
        "only_ours_lines": only_ours,
        "only_theirs_lines": only_theirs,
        "shared_added_lines": shared_added,
        "jaccard_similarity": similarity,
    }


def _recommend_strategy(base: str, ours: str, theirs: str) -> str:
    if (ours or "").strip() == (theirs or "").strip():
        return "ours"
    if (ours or "").strip() == (base or "").strip():
        return "theirs"
    if (theirs or "").strip() == (base or "").strip():
        return "ours"
    metrics = _line_divergence_metrics(base, ours, theirs)
    if metrics["jaccard_similarity"] >= 0.65:
        return "auto_ast"
    if metrics["only_ours_lines"] <= 3 and metrics["only_theirs_lines"] <= 3:
        return "union"
    return "manual"


def _fetch_conflict_or_404(db: Session, conflict_id: str) -> ConflictResolution:
    row = db.execute(select(ConflictResolution).where(ConflictResolution.id == conflict_id)).scalars().first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"ConflictResolution '{conflict_id}' not found",
        )
    return row


def _ensure_stack_layer_optional(db: Session, layer_id: str | None) -> StackLayer | None:
    clean = (layer_id or "").strip()
    if not clean:
        return None
    layer = db.execute(select(StackLayer).where(StackLayer.id == clean)).scalars().first()
    if layer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"StackLayer '{clean}' not found")
    return layer


def _org_for_repo(db: Session, repo_id: str) -> str | None:
    repo = db.execute(select(Repository).where(Repository.id == repo_id)).scalars().first()
    return repo.org_id if repo is not None else None


def _enrich_conflict(row: ConflictResolution) -> dict[str, Any]:
    out = map_conflict_resolution(row)
    marker_info = _scan_conflict_markers(row.resolved_content)
    out["marker_check"] = marker_info
    out["recommended_strategy"] = _recommend_strategy(row.base_content, row.ours_content, row.theirs_content)
    out["divergence"] = _line_divergence_metrics(row.base_content, row.ours_content, row.theirs_content)
    return out


def _flatten_conflict_csv(rows: list[ConflictResolution]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for row in rows:
        has_m = _scan_conflict_markers(row.resolved_content)["has_markers"]
        records.append(
            {
                "id": row.id,
                "repo_id": row.repo_id,
                "trail_id": row.trail_id or "",
                "stack_layer_id": row.stack_layer_id or "",
                "file_path": row.file_path,
                "strategy": row.strategy,
                "status": row.status,
                "has_markers": has_m,
                "resolved_at": row.resolved_at.isoformat() if row.resolved_at else "",
            }
        )
    return records


@router.get("")
def list_conflict_resolutions(
    repo_id: str | None = Query(default=None),
    trail_id: str | None = Query(default=None),
    stack_layer_id: str | None = Query(default=None),
    strategy: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    has_markers: bool | None = Query(default=None),
    q: str | None = Query(default=None),
    sort: Literal["created_desc", "file_asc", "status_asc"] = Query(default="created_desc"),
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ConflictResolution)
    if repo_id:
        stmt = stmt.where(ConflictResolution.repo_id == repo_id)
    if trail_id:
        stmt = stmt.where(ConflictResolution.trail_id == trail_id)
    if stack_layer_id:
        stmt = stmt.where(ConflictResolution.stack_layer_id == stack_layer_id)
    if strategy:
        stmt = stmt.where(ConflictResolution.strategy == strategy)
    if status_filter:
        stmt = stmt.where(ConflictResolution.status == status_filter)
    if q:
        pat = f"%{q.strip()}%"
        stmt = stmt.where(or_(ConflictResolution.file_path.ilike(pat), ConflictResolution.resolved_content.ilike(pat)))
    order_expr = {
        "created_desc": desc(ConflictResolution.created_at),
        "file_asc": asc(ConflictResolution.file_path),
        "status_asc": asc(ConflictResolution.status),
    }.get(sort, desc(ConflictResolution.created_at))
    page = paginate_query(db, stmt.order_by(order_expr, asc(ConflictResolution.id)), limit=limit, offset=offset)
    items = [_enrich_conflict(r) for r in page.items]
    if has_markers is not None:
        items = [it for it in items if it["marker_check"]["has_markers"] is has_markers]
    return {"items": items, "total": page.total, "limit": page.limit, "offset": page.offset, "has_more": page.has_more}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_conflict_resolution(
    payload: ConflictResolutionCreate = Body(default_factory=ConflictResolutionCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = ensure_repo_or_404(db, payload.repo_id)
    trail = ensure_trail_or_404(db, payload.trail_id) if payload.trail_id else None
    layer = _ensure_stack_layer_optional(db, payload.stack_layer_id)
    resolver = ensure_user_or_none(db, payload.resolved_by)
    raw_path = (payload.file_path or f"src/conflicts/merged_{secrets.token_hex(3)}.py").strip().replace("\\", "/")
    if ".." in raw_path.split("/"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="file_path must not traverse parent directories")
    ours = payload.ours_content
    theirs = payload.theirs_content
    resolved_text = payload.resolved_content
    status_val = payload.status.value
    if not resolved_text and payload.strategy != "manual" and (ours or theirs):
        resolved_text = simulate_merge_conflict_strategy(ours, theirs, payload.strategy)
        if not _scan_conflict_markers(resolved_text)["has_markers"] and status_val == "unresolved":
            status_val = "auto_resolved"
    resolved_at = datetime.now(timezone.utc) if status_val in {"auto_resolved", "manual_resolved", "waived"} else None
    record = ConflictResolution(
        repo_id=repo.id,
        trail_id=trail.id if trail else None,
        stack_layer_id=layer.id if layer else None,
        file_path=raw_path[:512],
        strategy=payload.strategy,
        status=status_val,
        base_content=payload.base_content,
        ours_content=ours,
        theirs_content=theirs,
        resolved_content=resolved_text,
        resolved_by=resolver.id if resolver else None,
        resolved_at=resolved_at,
    )
    db.add(record)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="conflict_resolution.create",
        resource_type="conflict_resolution",
        resource_id=record.id,
        payload={"file_path": record.file_path, "strategy": record.strategy, "status": record.status},
    )
    db.commit()
    db.refresh(record)
    return _enrich_conflict(record)


@router.get("/stats")
def get_conflict_resolution_stats(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ConflictResolution)
    if repo_id:
        ensure_repo_or_404(db, repo_id)
        stmt = stmt.where(ConflictResolution.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    by_status = Counter(r.status for r in rows)
    by_strategy = Counter(r.strategy for r in rows)
    clean_count = sum(1 for r in rows if not _scan_conflict_markers(r.resolved_content)["has_markers"])
    resolved_total = by_status["auto_resolved"] + by_status["manual_resolved"] + by_status["waived"]
    auto_share = round((by_status["auto_resolved"] / resolved_total) * 100.0, 2) if resolved_total else 0.0
    return {
        "total_conflicts": len(rows),
        "by_status": dict(by_status),
        "by_strategy": dict(by_strategy),
        "resolved_count": resolved_total,
        "unresolved_count": by_status["unresolved"],
        "auto_resolve_share_pct": auto_share,
        "marker_clean_count": clean_count,
        "marker_clean_rate_pct": round((clean_count / len(rows)) * 100.0, 2) if rows else 100.0,
    }


@router.get("/export", response_model=None)
def export_conflict_resolutions(
    fmt: Literal["json", "jsonl", "csv"] = Query(default="json", alias="format"),
    repo_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    strategy: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    stmt = select(ConflictResolution)
    if repo_id:
        stmt = stmt.where(ConflictResolution.repo_id == repo_id)
    if status_filter:
        stmt = stmt.where(ConflictResolution.status == status_filter)
    if strategy:
        stmt = stmt.where(ConflictResolution.strategy == strategy)
    rows = list(db.execute(stmt.order_by(desc(ConflictResolution.created_at)).limit(1000)).scalars().all())
    flattened = _flatten_conflict_csv(rows)
    if fmt == "csv":
        name = sanitize_export_filename(f"conflicts_{repo_id or 'all'}.csv")
        return Response(
            content=rows_to_csv_bytes(flattened, fieldnames=_CONFLICT_CSV_COLS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"', "X-Conflict-Count": str(len(rows))},
        )
    if fmt == "jsonl":
        name = sanitize_export_filename(f"conflicts_{repo_id or 'all'}.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(flattened),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )
    unresolved = sum(1 for r in rows if r.status == "unresolved")
    return {"count": len(rows), "unresolved_count": unresolved, "conflicts": [_enrich_conflict(r) for r in rows]}


@router.get("/export.csv", response_model=None)
def export_conflict_resolutions_csv(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(ConflictResolution)
    if repo_id:
        stmt = stmt.where(ConflictResolution.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(asc(ConflictResolution.file_path)).limit(2000)).scalars().all())
    safe_name = sanitize_export_filename(f"conflict_ledger_{repo_id or 'global'}.csv")
    return Response(
        content=rows_to_csv_bytes(_flatten_conflict_csv(rows), fieldnames=_CONFLICT_CSV_COLS),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.get("/unresolved")
def list_unresolved_conflicts(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ConflictResolution).where(ConflictResolution.status == "unresolved")
    if repo_id:
        stmt = stmt.where(ConflictResolution.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(asc(ConflictResolution.file_path))).scalars().all())
    by_ext: Counter[str] = Counter()
    items: list[dict[str, Any]] = []
    for row in rows:
        ext = PurePosixPath(row.file_path).suffix.lower() or "(noext)"
        by_ext[ext] += 1
        items.append(_enrich_conflict(row))
    return {"unresolved_count": len(items), "by_extension": dict(by_ext), "items": items}


@router.get("/hotspots")
def list_conflict_hotspots(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ConflictResolution)
    if repo_id:
        stmt = stmt.where(ConflictResolution.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    grouped: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "unresolved": 0, "auto": 0})
    for row in rows:
        bucket = grouped[row.file_path]
        bucket["total"] += 1
        bucket["unresolved"] += 1 if row.status == "unresolved" else 0
        bucket["auto"] += 1 if row.status == "auto_resolved" else 0
    ranked = sorted(
        ({"file_path": path, **counts} for path, counts in grouped.items()),
        key=lambda x: (-x["unresolved"], -x["total"], x["file_path"]),
    )[:limit]
    return {"hotspot_count": len(ranked), "hotspots": ranked}


@router.get("/strategies")
def describe_merge_strategies() -> dict[str, Any]:
    return {
        "strategies": [
            {"name": "ours", "automated": True, "summary": "Retains current target branch hunk verbatim."},
            {"name": "theirs", "automated": True, "summary": "Retains incoming stack/trail hunk verbatim."},
            {"name": "union", "automated": True, "summary": "Order-preserving deduplicated union of both sides."},
            {"name": "auto_ast", "automated": True, "summary": "Deduplicates identical content or stacks clean blocks."},
            {"name": "manual", "automated": False, "summary": "Emits standard git conflict markers for human resolution."},
        ]
    }


@router.post("/preview")
def preview_three_way_merge(payload: ThreeWayPreviewPayload) -> dict[str, Any]:
    previews: dict[str, dict[str, Any]] = {}
    for strategy in ALL_STRATEGIES:
        merged = simulate_merge_conflict_strategy(payload.ours_content, payload.theirs_content, strategy)
        previews[strategy] = {
            "content": merged,
            "line_count": len(merged.splitlines()),
            "marker_check": _scan_conflict_markers(merged),
        }
    recommended = _recommend_strategy(payload.base_content, payload.ours_content, payload.theirs_content)
    return {
        "preferred_strategy": payload.preferred_strategy,
        "recommended_strategy": recommended,
        "divergence": _line_divergence_metrics(payload.base_content, payload.ours_content, payload.theirs_content),
        "previews": previews,
    }


@router.post("/validate-markers")
def validate_conflict_markers(payload: MarkerValidationPayload) -> dict[str, Any]:
    scan = _scan_conflict_markers(payload.content)
    return {"file_path": payload.file_path, "clean": not scan["has_markers"], **scan}


@router.post("/bulk-resolve")
def bulk_resolve_conflicts(payload: BulkResolveConflictsPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    resolver = ensure_user_or_none(db, payload.resolved_by)
    rows = list(db.execute(select(ConflictResolution).where(ConflictResolution.id.in_(payload.conflict_ids))).scalars().all())
    resolved_ids: list[str] = []
    now = datetime.now(timezone.utc)
    for row in rows:
        merged = simulate_merge_conflict_strategy(row.ours_content, row.theirs_content, payload.strategy)
        row.strategy = payload.strategy
        row.resolved_content = merged
        row.status = "auto_resolved"
        row.resolved_by = resolver.id if resolver else row.resolved_by
        row.resolved_at = now
        resolved_ids.append(row.id)
    if resolved_ids:
        record_chain_audit_entry(
            db,
            org_id=_org_for_repo(db, rows[0].repo_id),
            action="conflict_resolution.bulk_resolve",
            resource_type="conflict_resolution",
            resource_id=resolved_ids[0],
            payload={"strategy": payload.strategy, "count": len(resolved_ids)},
        )
    db.commit()
    return {"strategy": payload.strategy, "resolved_count": len(resolved_ids), "resolved_ids": resolved_ids}


@router.post("/bulk-waive")
def bulk_waive_conflicts(payload: BulkWaiveConflictsPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(ConflictResolution).where(ConflictResolution.id.in_(payload.conflict_ids))).scalars().all())
    waived_ids: list[str] = []
    now = datetime.now(timezone.utc)
    for row in rows:
        row.status = "waived"
        row.resolved_at = now
        if not row.resolved_content.strip():
            row.resolved_content = f"/* WAIVED: {payload.justification} */"
        waived_ids.append(row.id)
    if waived_ids:
        record_chain_audit_entry(
            db,
            org_id=_org_for_repo(db, rows[0].repo_id),
            action="conflict_resolution.bulk_waive",
            resource_type="conflict_resolution",
            resource_id=waived_ids[0],
            payload={"waived_count": len(waived_ids), "justification": payload.justification},
        )
    db.commit()
    return {"waived_count": len(waived_ids), "waived_ids": waived_ids}


@router.post("/diff-stats")
def compute_three_way_diff_stats(payload: ThreeWayPreviewPayload) -> dict[str, Any]:
    metrics = _line_divergence_metrics(payload.base_content, payload.ours_content, payload.theirs_content)
    metrics["recommended_strategy"] = _recommend_strategy(payload.base_content, payload.ours_content, payload.theirs_content)
    return metrics


@router.get("/{conflict_id}")
def get_conflict_resolution(conflict_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    return _enrich_conflict(_fetch_conflict_or_404(db, conflict_id))


@router.patch("/{conflict_id}")
def update_conflict_resolution(
    conflict_id: str,
    payload: ConflictResolutionUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _fetch_conflict_or_404(db, conflict_id)
    if payload.resolved_by is not None:
        user = ensure_user_or_none(db, payload.resolved_by)
        row.resolved_by = user.id if user else None
    if payload.strategy is not None:
        row.strategy = payload.strategy
    if payload.resolved_content is not None:
        row.resolved_content = payload.resolved_content
    if payload.status is not None:
        target = payload.status.value
        if target in {"auto_resolved", "manual_resolved"} and _scan_conflict_markers(row.resolved_content)["has_markers"]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot mark conflict resolved while unresolved git conflict markers remain",
            )
        row.status = target
        row.resolved_at = None if target == "unresolved" else datetime.now(timezone.utc)
    record_chain_audit_entry(
        db,
        org_id=_org_for_repo(db, row.repo_id),
        action="conflict_resolution.update",
        resource_type="conflict_resolution",
        resource_id=row.id,
        payload={"strategy": row.strategy, "status": row.status},
    )
    db.commit()
    db.refresh(row)
    return _enrich_conflict(row)


@router.delete("/{conflict_id}")
def delete_conflict_resolution(conflict_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _fetch_conflict_or_404(db, conflict_id)
    org_id = _org_for_repo(db, row.repo_id)
    fpath = row.file_path
    db.delete(row)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="conflict_resolution.delete",
        resource_type="conflict_resolution",
        resource_id=conflict_id,
        payload={"file_path": fpath},
    )
    db.commit()
    return {"deleted": True, "id": conflict_id, "file_path": fpath}


@router.post("/{conflict_id}/auto-resolve")
def auto_resolve_conflict(
    conflict_id: str,
    payload: AutoResolveActionPayload = Body(default_factory=AutoResolveActionPayload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _fetch_conflict_or_404(db, conflict_id)
    actor = ensure_user_or_none(db, payload.actor_id)
    merged = simulate_merge_conflict_strategy(row.ours_content, row.theirs_content, payload.strategy)
    if _scan_conflict_markers(merged)["has_markers"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Auto-resolution left conflict markers")
    row.strategy = payload.strategy
    row.resolved_content = merged
    row.status = "auto_resolved"
    row.resolved_by = actor.id if actor else row.resolved_by
    row.resolved_at = datetime.now(timezone.utc)
    record_chain_audit_entry(
        db,
        org_id=_org_for_repo(db, row.repo_id),
        action="conflict_resolution.auto_resolve",
        resource_type="conflict_resolution",
        resource_id=row.id,
        payload={"strategy": payload.strategy},
    )
    db.commit()
    db.refresh(row)
    return _enrich_conflict(row)


@router.post("/{conflict_id}/manual-resolve")
def manual_resolve_conflict(
    conflict_id: str,
    payload: ManualResolveActionPayload,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _fetch_conflict_or_404(db, conflict_id)
    resolver = ensure_user_or_none(db, payload.resolved_by)
    scan = _scan_conflict_markers(payload.resolved_content)
    if scan["has_markers"] and not payload.allow_markers:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Manual resolution rejected: {scan['marker_count']} conflict marker(s) detected",
        )
    row.strategy = "manual"
    row.resolved_content = payload.resolved_content
    row.status = "manual_resolved"
    row.resolved_by = resolver.id if resolver else row.resolved_by
    row.resolved_at = datetime.now(timezone.utc)
    record_chain_audit_entry(
        db,
        org_id=_org_for_repo(db, row.repo_id),
        action="conflict_resolution.manual_resolve",
        resource_type="conflict_resolution",
        resource_id=row.id,
        payload={"marker_count": scan["marker_count"]},
    )
    db.commit()
    db.refresh(row)
    return _enrich_conflict(row)


@router.post("/{conflict_id}/waive")
def waive_conflict_resolution(
    conflict_id: str,
    payload: WaiveConflictPayload,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _fetch_conflict_or_404(db, conflict_id)
    approver = ensure_user_or_none(db, payload.waived_by)
    row.status = "waived"
    row.resolved_by = approver.id if approver else row.resolved_by
    row.resolved_at = datetime.now(timezone.utc)
    if not row.resolved_content.strip():
        row.resolved_content = f"/* WAIVED: {payload.justification} */"
    record_chain_audit_entry(
        db,
        org_id=_org_for_repo(db, row.repo_id),
        action="conflict_resolution.waive",
        resource_type="conflict_resolution",
        resource_id=row.id,
        payload={"justification": payload.justification},
    )
    db.commit()
    db.refresh(row)
    return _enrich_conflict(row)


@router.post("/{conflict_id}/reopen")
def reopen_conflict_resolution(conflict_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _fetch_conflict_or_404(db, conflict_id)
    if row.status == "unresolved":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Conflict is already unresolved")
    row.status = "unresolved"
    row.resolved_at = None
    db.commit()
    db.refresh(row)
    return _enrich_conflict(row)


@router.get("/{conflict_id}/preview")
def preview_stored_conflict(conflict_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _fetch_conflict_or_404(db, conflict_id)
    results = {
        strat: {
            "content": simulate_merge_conflict_strategy(row.ours_content, row.theirs_content, strat),
            "clean": not _scan_conflict_markers(simulate_merge_conflict_strategy(row.ours_content, row.theirs_content, strat))["has_markers"],
        }
        for strat in ALL_STRATEGIES
    }
    return {
        "conflict_id": row.id,
        "file_path": row.file_path,
        "recommended": _recommend_strategy(row.base_content, row.ours_content, row.theirs_content),
        "strategies": results,
    }


@router.get("/{conflict_id}/markers")
def inspect_stored_conflict_markers(conflict_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _fetch_conflict_or_404(db, conflict_id)
    return {
        "conflict_id": row.id,
        "base": _scan_conflict_markers(row.base_content),
        "ours": _scan_conflict_markers(row.ours_content),
        "theirs": _scan_conflict_markers(row.theirs_content),
        "resolved": _scan_conflict_markers(row.resolved_content),
    }


@router.post("/{conflict_id}/compare-strategies")
def rank_strategies_for_conflict(conflict_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _fetch_conflict_or_404(db, conflict_id)
    base_lines = set((row.base_content or "").splitlines())
    target_union = set((row.ours_content or "").splitlines()) | set((row.theirs_content or "").splitlines())
    ranked: list[dict[str, Any]] = []
    for strat in ALL_STRATEGIES:
        output = simulate_merge_conflict_strategy(row.ours_content, row.theirs_content, strat)
        scan = _scan_conflict_markers(output)
        out_lines = set(output.splitlines())
        preserved = round(len(out_lines & target_union) / (len(target_union) or 1), 3)
        base_retained = round(len(out_lines & base_lines) / (len(base_lines) or 1), 3)
        score = round((0.0 if scan["has_markers"] else 50.0) + preserved * 35.0 + base_retained * 15.0, 2)
        ranked.append(
            {
                "strategy": strat,
                "score": score,
                "clean": not scan["has_markers"],
                "union_preservation": preserved,
                "base_retention": base_retained,
                "line_count": len(output.splitlines()),
            }
        )
    ranked.sort(key=lambda item: (-item["score"], item["strategy"]))
    return {"conflict_id": row.id, "best_strategy": ranked[0]["strategy"], "rankings": ranked}


@router.get("/{conflict_id}/audit")
def get_conflict_audit_entries(conflict_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    _fetch_conflict_or_404(db, conflict_id)
    rows = list(
        db.execute(
            select(AuditLog)
            .where(AuditLog.resource_type == "conflict_resolution", AuditLog.resource_id == conflict_id)
            .order_by(desc(AuditLog.sequence))
        ).scalars().all()
    )
    return {
        "conflict_id": conflict_id,
        "event_count": len(rows),
        "records": [
            {"id": x.id, "seq": x.sequence, "action": x.action, "payload": dict(x.payload_json or {}), "entry_hash": x.entry_hash}
            for x in rows
        ],
    }
