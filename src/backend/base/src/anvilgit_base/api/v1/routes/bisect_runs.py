"""Binary bisection runs router for bors-ng speculative merge batches with midpoint stepping and culprit isolation."""

from __future__ import annotations

import math
import secrets
from collections import Counter
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, or_, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_bisect_code
from anvilgit_base.api.utils.engines.stack_bisect_engine import (
    persist_bisect_simulation,
    run_binary_bisection,
)
from anvilgit_base.api.utils.exports import (
    rows_to_csv_bytes,
    rows_to_jsonl_bytes,
    sanitize_export_filename,
)
from anvilgit_base.api.utils.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, paginate_query
from anvilgit_base.api.v1.mappers.queue_ci_mappers import (
    compute_binary_bisect_trace,
    ensure_batch_or_404,
    map_bisect_run,
)
from anvilgit_base.api.v1.mappers.security_mappers import record_chain_audit_entry
from anvilgit_base.api.v1.schemas.queue_ci import (
    BisectRunCreate,
    BisectRunUpdate,
    BisectStatus,
    compute_bisect_midpoint,
)
from anvilgit_base.db.models import AuditLog, BisectRun, MergeBatch, MergeQueueItem, Repository
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/bisect-runs", tags=["bisect-runs"])

BISECT_FSM: dict[str, frozenset[str]] = {
    "running": frozenset({"culprit_found", "inconclusive", "aborted"}),
    "culprit_found": frozenset({"aborted"}),
    "inconclusive": frozenset({"running", "aborted"}),
    "aborted": frozenset({"running"}),
}
_BISECT_CSV_FIELDS = (
    "id",
    "batch_id",
    "bisect_code",
    "status",
    "iterations",
    "culprit_item_id",
    "left_branch_passed",
    "right_branch_passed",
    "summary",
    "created_at",
)


class BisectSimulatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    item_ids: list[str] = Field(default_factory=list, max_length=256)
    batch_size: int = Field(default=8, ge=0, le=128)
    failing_index: int | None = Field(default=None, ge=0)


class BisectMultiSimulatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    item_ids: list[str] = Field(min_length=1, max_length=256)
    failing_item_ids: list[str] = Field(default_factory=list)
    max_iterations: int = Field(default=12, ge=1, le=32)


class BisectAutoRunPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    batch_id: str | None = None
    failing_item_ids: list[str] = Field(default_factory=list)
    apply_ejection: bool = False


class BisectStepPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    left_passed: bool
    right_passed: bool
    note: str = Field(default="", max_length=300)


class BisectAbortPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    reason: str = Field(default="aborted by operator", max_length=300)


class BisectBulkAbortPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    bisect_ids: list[str] = Field(min_length=1, max_length=100)
    reason: str = Field(default="superseded batch", max_length=300)


class BisectMidpointPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    left: int = Field(ge=0)
    right: int = Field(ge=0)


class BisectAutoCompletePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    failing_index: int | None = Field(default=None, ge=0)


def _ensure_queue_item_or_404(db: Session, item_id: str) -> MergeQueueItem:
    item = db.execute(select(MergeQueueItem).where(MergeQueueItem.id == item_id)).scalars().first()
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MergeQueueItem '{item_id}' not found",
        )
    return item


def _load_bisect_or_404(db: Session, bisect_id: str) -> BisectRun:
    row = db.execute(select(BisectRun).where(BisectRun.id == bisect_id)).scalars().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"BisectRun '{bisect_id}' not found")
    return row


def _org_id_for_batch(db: Session, batch_id: str) -> str | None:
    row = db.execute(
        select(Repository.org_id, MergeBatch.batch_code)
        .join(MergeBatch, MergeBatch.repo_id == Repository.id)
        .where(MergeBatch.id == batch_id)
    ).first()
    return str(row[0]) if row is not None else None


def _batch_candidate_ids(db: Session, batch_id: str) -> list[str]:
    rows = list(
        db.execute(
            select(MergeQueueItem)
            .where(MergeQueueItem.batch_id == batch_id)
            .order_by(asc(MergeQueueItem.position), asc(MergeQueueItem.enqueued_at))
        ).scalars().all()
    )
    return [r.id for r in rows]


def _extract_current_window(steps: list[dict[str, Any]], total_items: int) -> dict[str, Any]:
    if total_items <= 0:
        return {"left": 0, "right": -1, "mid": None, "remaining": 0}
    if not steps:
        left, right = 0, total_items - 1
    else:
        last = steps[-1]
        if "next_left" in last and "next_right" in last:
            left, right = int(last["next_left"]), int(last["next_right"])
        else:
            raw_left = last.get("left", 0)
            raw_right = last.get("right", total_items - 1)
            if isinstance(raw_left, list) or isinstance(raw_right, list):
                left_len = len(raw_left) if isinstance(raw_left, list) else 0
                right_len = len(raw_right) if isinstance(raw_right, list) else 0
                left_failed = last.get("left_passed") is False or last.get("left_ok") is False
                right_failed = last.get("right_passed") is False or last.get("right_ok") is False
                if left_failed:
                    left, right = 0, max(0, min(total_items - 1, max(1, left_len) - 1))
                elif right_failed:
                    left = min(total_items - 1, left_len)
                    right = max(left, min(total_items - 1, left_len + max(1, right_len) - 1))
                else:
                    left, right = 0, total_items - 1
            else:
                left = max(0, min(total_items - 1, int(raw_left)))
                right = max(left, min(total_items - 1, int(raw_right)))
                if last.get("left_passed") is False:
                    right = max(left, min(right, int(last.get("mid", right))))
                elif last.get("right_passed") is False:
                    left = min(right, int(last.get("mid", left)) + 1)
    mid = compute_bisect_midpoint(left, right) if right >= left else None
    return {"left": left, "right": right, "mid": mid, "remaining": max(0, right - left + 1)}


def _enrich_bisect(db: Session, row: BisectRun) -> dict[str, Any]:
    payload = map_bisect_run(row)
    candidates = _batch_candidate_ids(db, row.batch_id)
    window = _extract_current_window(payload["steps_json"], len(candidates))
    payload["candidate_count"] = len(candidates)
    payload["active_window"] = window
    payload["theoretical_max_steps"] = math.ceil(math.log2(len(candidates))) if len(candidates) > 1 else 0
    return payload


def _project_bisect_csv(rows: list[BisectRun]) -> list[dict[str, Any]]:
    exported: list[dict[str, Any]] = []
    for item in rows:
        exported.append(
            {
                "id": item.id,
                "batch_id": item.batch_id,
                "bisect_code": item.bisect_code,
                "status": item.status,
                "iterations": item.iterations,
                "culprit_item_id": item.culprit_item_id or "",
                "left_branch_passed": "" if item.left_branch_passed is None else item.left_branch_passed,
                "right_branch_passed": "" if item.right_branch_passed is None else item.right_branch_passed,
                "summary": item.summary,
                "created_at": item.created_at.isoformat() if item.created_at else "",
            }
        )
    return exported


@router.get("")
def list_bisect_runs(
    batch_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    culprit_only: bool = Query(default=False),
    min_iterations: int | None = Query(default=None, ge=0),
    q: str | None = Query(default=None),
    sort: Literal["created_desc", "iterations_desc", "code_asc"] = Query(default="created_desc"),
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(BisectRun)
    if batch_id:
        stmt = stmt.where(BisectRun.batch_id == batch_id)
    if status_filter:
        stmt = stmt.where(BisectRun.status == status_filter)
    if culprit_only:
        stmt = stmt.where(BisectRun.culprit_item_id.is_not(None))
    if min_iterations is not None:
        stmt = stmt.where(BisectRun.iterations >= min_iterations)
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(BisectRun.bisect_code.ilike(needle), BisectRun.summary.ilike(needle)))
    ordering = {
        "created_desc": desc(BisectRun.created_at),
        "iterations_desc": desc(BisectRun.iterations),
        "code_asc": asc(BisectRun.bisect_code),
    }.get(sort, desc(BisectRun.created_at))
    page = paginate_query(db, stmt.order_by(ordering, asc(BisectRun.id)), limit=limit, offset=offset)
    return {
        "items": [_enrich_bisect(db, r) for r in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_bisect_run(
    payload: BisectRunCreate = Body(default_factory=BisectRunCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    batch = ensure_batch_or_404(db, payload.batch_id)
    culprit_id: str | None = None
    if payload.culprit_item_id:
        culprit_item = _ensure_queue_item_or_404(db, payload.culprit_item_id)
        culprit_id = culprit_item.id
    code = (payload.bisect_code or generate_bisect_code(seed=f"{batch.id}:{secrets.token_hex(4)}")).strip().upper()[:24]
    steps = list(payload.steps_json or [])
    candidates = _batch_candidate_ids(db, batch.id)
    if not steps and len(candidates) >= 2 and payload.status == BisectStatus.RUNNING:
        mid = compute_bisect_midpoint(0, len(candidates) - 1)
        steps = [
            {
                "iteration": 0,
                "left": 0,
                "mid": mid,
                "right": len(candidates) - 1,
                "next_left": 0,
                "next_right": len(candidates) - 1,
                "left_count": mid + 1,
                "right_count": len(candidates) - (mid + 1),
                "action": "initialized",
            }
        ]
    now = datetime.now(timezone.utc)
    completed = now if payload.status in {BisectStatus.CULPRIT_FOUND, BisectStatus.INCONCLUSIVE, BisectStatus.ABORTED} else None
    row = BisectRun(
        batch_id=batch.id,
        bisect_code=code,
        status=payload.status.value,
        steps_json=steps,
        culprit_item_id=culprit_id,
        left_branch_passed=payload.left_branch_passed,
        right_branch_passed=payload.right_branch_passed,
        iterations=payload.iterations,
        summary=(payload.summary or f"Bisection initialized on batch {batch.batch_code}")[:4000],
        completed_at=completed,
    )
    db.add(row)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=_org_id_for_batch(db, batch.id),
        action="bisect_run.create",
        resource_type="bisect_run",
        resource_id=row.id,
        payload={"batch_id": batch.id, "bisect_code": code, "candidate_count": len(candidates)},
    )
    db.commit()
    db.refresh(row)
    return _enrich_bisect(db, row)


@router.get("/stats")
def get_bisect_run_stats(
    batch_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(BisectRun)
    if batch_id:
        ensure_batch_or_404(db, batch_id)
        stmt = stmt.where(BisectRun.batch_id == batch_id)
    rows = list(db.execute(stmt).scalars().all())
    by_status = Counter(r.status for r in rows)
    isolated = sum(1 for r in rows if r.status == "culprit_found" and r.culprit_item_id)
    iter_values = [r.iterations for r in rows if r.iterations > 0]
    avg_iters = round(sum(iter_values) / len(iter_values), 2) if iter_values else 0.0
    total_steps = sum(len(r.steps_json or []) for r in rows)
    return {
        "total_runs": len(rows),
        "by_status": dict(by_status),
        "culprits_isolated": isolated,
        "isolation_rate_pct": round((isolated / len(rows)) * 100.0, 2) if rows else 0.0,
        "avg_iterations": avg_iters,
        "max_iterations": max(iter_values, default=0),
        "total_recorded_steps": total_steps,
    }


@router.get("/export", response_model=None)
def export_bisect_runs(
    fmt: Literal["json", "jsonl", "csv"] = Query(default="json", alias="format"),
    batch_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    stmt = select(BisectRun)
    if batch_id:
        stmt = stmt.where(BisectRun.batch_id == batch_id)
    rows = list(db.execute(stmt.order_by(desc(BisectRun.created_at)).limit(1000)).scalars().all())
    if fmt == "csv":
        fname = sanitize_export_filename(f"bisect_runs_{batch_id or 'all'}.csv")
        return Response(
            content=rows_to_csv_bytes(_project_bisect_csv(rows), fieldnames=_BISECT_CSV_FIELDS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    if fmt == "jsonl":
        fname = sanitize_export_filename(f"bisect_runs_{batch_id or 'all'}.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(_project_bisect_csv(rows)),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"run_count": len(rows), "runs": [map_bisect_run(r) for r in rows]}


@router.get("/export.csv", response_model=None)
def export_bisect_runs_csv(
    batch_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(BisectRun)
    if batch_id:
        stmt = stmt.where(BisectRun.batch_id == batch_id)
    rows = list(db.execute(stmt.order_by(desc(BisectRun.created_at)).limit(2000)).scalars().all())
    safe_file = sanitize_export_filename(f"bisect_trace_{batch_id or 'ledger'}.csv")
    return Response(
        content=rows_to_csv_bytes(_project_bisect_csv(rows), fieldnames=_BISECT_CSV_FIELDS),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_file}"'},
    )


@router.get("/efficiency")
def compute_bisection_efficiency(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(BisectRun)).scalars().all())
    comparisons: list[dict[str, Any]] = []
    saved_probes = 0
    for r in rows:
        count = len(_batch_candidate_ids(db, r.batch_id))
        if count < 2:
            continue
        theoretical = math.ceil(math.log2(count))
        actual = r.iterations or theoretical
        linear_saved = max(0, count - actual)
        saved_probes += linear_saved
        comparisons.append(
            {
                "bisect_id": r.id,
                "bisect_code": r.bisect_code,
                "batch_items": count,
                "actual_iterations": actual,
                "theoretical_log2": theoretical,
                "probes_saved_vs_linear": linear_saved,
                "optimal": actual <= theoretical,
            }
        )
    return {
        "evaluated_runs": len(comparisons),
        "total_probes_saved_vs_linear": saved_probes,
        "comparisons": comparisons,
    }


@router.get("/active")
def list_active_bisections(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(
        db.execute(select(BisectRun).where(BisectRun.status == "running").order_by(asc(BisectRun.created_at))).scalars().all()
    )
    items = [_enrich_bisect(db, r) for r in rows]
    return {"active_count": len(items), "items": items}


@router.get("/culprits")
def list_isolated_culprits(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(
        db.execute(select(BisectRun).where(BisectRun.culprit_item_id.is_not(None))).scalars().all()
    )
    counts: Counter[str] = Counter(r.culprit_item_id for r in rows if r.culprit_item_id)
    offenders: list[dict[str, Any]] = []
    for item_id, hits in counts.most_common(25):
        qi = db.execute(select(MergeQueueItem).where(MergeQueueItem.id == item_id)).scalars().first()
        offenders.append(
            {
                "culprit_item_id": item_id,
                "bisect_hits": hits,
                "status": qi.status if qi else "missing",
                "target_branch": qi.target_branch if qi else "",
                "trail_id": qi.trail_id if qi else None,
            }
        )
    return {"distinct_culprits": len(offenders), "culprits": offenders}


@router.post("/simulate")
def simulate_binary_bisect(payload: BisectSimulatePayload) -> dict[str, Any]:
    if payload.item_ids:
        items = list(payload.item_ids)
    else:
        size = payload.batch_size if payload.batch_size > 0 else 8
        items = [f"item-{idx:02d}" for idx in range(size)]
    if payload.failing_index is not None and payload.failing_index >= len(items):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"failing_index {payload.failing_index} out of bounds for {len(items)} items",
        )
    trace = compute_binary_bisect_trace(items, failing_index=payload.failing_index)
    trace["input_count"] = len(items)
    trace["theoretical_max_steps"] = math.ceil(math.log2(len(items))) if len(items) > 1 else 0
    trace["dry_run"] = True
    return trace


@router.post("/simulate-multi")
def simulate_multi_culprit_bisect(payload: BisectMultiSimulatePayload) -> dict[str, Any]:
    outcome = run_binary_bisection(
        payload.item_ids,
        failing_item_ids=payload.failing_item_ids,
        max_iterations=payload.max_iterations,
    )
    result = outcome.to_dict()
    result["dry_run"] = True
    return result


@router.post("/auto-run", status_code=status.HTTP_201_CREATED)
def auto_run_batch_bisection(
    payload: BisectAutoRunPayload = Body(default_factory=BisectAutoRunPayload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    batch = ensure_batch_or_404(db, payload.batch_id)
    outcome, row = persist_bisect_simulation(
        db,
        batch,
        failing_item_ids=payload.failing_item_ids,
        apply_ejection=payload.apply_ejection,
    )
    record_chain_audit_entry(
        db,
        org_id=_org_id_for_batch(db, batch.id),
        action="bisect_run.auto_run",
        resource_type="bisect_run",
        resource_id=row.id,
        payload={"batch_id": batch.id, "culprit_item_id": outcome.culprit_item_id, "ejected": payload.apply_ejection},
    )
    db.commit()
    return {"bisect": _enrich_bisect(db, row), "outcome": outcome.to_dict()}


@router.post("/bulk-abort")
def bulk_abort_bisect_runs(payload: BisectBulkAbortPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(BisectRun).where(BisectRun.id.in_(payload.bisect_ids))).scalars().all())
    aborted: list[str] = []
    skipped: list[str] = []
    now = datetime.now(timezone.utc)
    for row in rows:
        if "aborted" in BISECT_FSM.get(row.status, frozenset()):
            row.status = "aborted"
            row.completed_at = now
            row.summary = f"{row.summary} | aborted: {payload.reason}"[:4000]
            aborted.append(row.id)
        else:
            skipped.append(row.id)
    if aborted:
        record_chain_audit_entry(
            db,
            org_id=_org_id_for_batch(db, rows[0].batch_id),
            action="bisect_run.bulk_abort",
            resource_type="bisect_run",
            resource_id=aborted[0],
            payload={"aborted_count": len(aborted), "reason": payload.reason},
        )
    db.commit()
    return {"aborted_count": len(aborted), "aborted_ids": aborted, "skipped_ids": skipped}


@router.post("/compute-midpoint")
def compute_midpoint_helper(payload: BisectMidpointPayload) -> dict[str, Any]:
    if payload.right < payload.left:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="right must be >= left")
    mid = compute_bisect_midpoint(payload.left, payload.right)
    span = payload.right - payload.left + 1
    return {
        "left": payload.left,
        "mid": mid,
        "right": payload.right,
        "span": span,
        "left_slice_size": mid - payload.left + 1,
        "right_slice_size": payload.right - mid,
        "max_remaining_steps": math.ceil(math.log2(span)) if span > 1 else 0,
    }


@router.get("/{bisect_id}")
def get_bisect_run(bisect_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _load_bisect_or_404(db, bisect_id)
    return _enrich_bisect(db, row)


@router.patch("/{bisect_id}")
def update_bisect_run(
    bisect_id: str,
    payload: BisectRunUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _load_bisect_or_404(db, bisect_id)
    if payload.status is not None and payload.status.value != row.status:
        allowed = BISECT_FSM.get(row.status, frozenset())
        if payload.status.value not in allowed:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid BisectRun transition '{row.status}' -> '{payload.status.value}'",
            )
        row.status = payload.status.value
        if row.status in {"culprit_found", "inconclusive", "aborted"}:
            row.completed_at = datetime.now(timezone.utc)
    if payload.culprit_item_id is not None:
        item = _ensure_queue_item_or_404(db, payload.culprit_item_id)
        row.culprit_item_id = item.id
    if payload.left_branch_passed is not None:
        row.left_branch_passed = payload.left_branch_passed
    if payload.right_branch_passed is not None:
        row.right_branch_passed = payload.right_branch_passed
    if payload.iterations is not None:
        row.iterations = payload.iterations
    if payload.summary is not None:
        row.summary = payload.summary[:4000]
    record_chain_audit_entry(
        db,
        org_id=_org_id_for_batch(db, row.batch_id),
        action="bisect_run.update",
        resource_type="bisect_run",
        resource_id=row.id,
        payload={"status": row.status, "iterations": row.iterations, "culprit_item_id": row.culprit_item_id},
    )
    db.commit()
    db.refresh(row)
    return _enrich_bisect(db, row)


@router.delete("/{bisect_id}")
def delete_bisect_run(bisect_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _load_bisect_or_404(db, bisect_id)
    org_id = _org_id_for_batch(db, row.batch_id)
    code = row.bisect_code
    db.delete(row)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="bisect_run.delete",
        resource_type="bisect_run",
        resource_id=bisect_id,
        payload={"bisect_code": code},
    )
    db.commit()
    return {"deleted": True, "id": bisect_id, "bisect_code": code}


@router.post("/{bisect_id}/step")
def record_bisect_step(
    bisect_id: str,
    payload: BisectStepPayload,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _load_bisect_or_404(db, bisect_id)
    if row.status != "running":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot step BisectRun in terminal/non-running state '{row.status}'",
        )
    candidates = _batch_candidate_ids(db, row.batch_id)
    steps = list(row.steps_json or [])
    window = _extract_current_window(steps, len(candidates))
    left, right = window["left"], window["right"]
    row.left_branch_passed = payload.left_passed
    row.right_branch_passed = payload.right_passed
    row.iterations += 1
    if not candidates:
        row.status = "inconclusive"
        row.completed_at = datetime.now(timezone.utc)
        row.summary = "No batch items present to narrow bisection interval"
        db.commit()
        db.refresh(row)
        return _enrich_bisect(db, row)
    mid = compute_bisect_midpoint(left, right) if right >= left else left
    if payload.left_passed and payload.right_passed:
        next_left, next_right, action = left, right, "both_passed_inconclusive"
        row.status = "inconclusive"
        row.completed_at = datetime.now(timezone.utc)
        row.summary = f"Both halves passed on iteration {row.iterations}; possible flaky CI"
    elif not payload.left_passed:
        next_left, next_right, action = left, mid, "narrow_left"
    else:
        next_left, next_right, action = min(right, mid + 1), right, "narrow_right"
    steps.append(
        {
            "iteration": row.iterations,
            "left": left,
            "mid": mid,
            "right": right,
            "next_left": next_left,
            "next_right": next_right,
            "left_passed": payload.left_passed,
            "right_passed": payload.right_passed,
            "action": action,
            "note": payload.note,
        }
    )
    row.steps_json = steps
    if row.status == "running" and next_left >= next_right:
        row.culprit_item_id = candidates[next_left]
        row.status = "culprit_found"
        row.completed_at = datetime.now(timezone.utc)
        row.summary = f"Isolated culprit {row.culprit_item_id} in {row.iterations} step(s)"
    record_chain_audit_entry(
        db,
        org_id=_org_id_for_batch(db, row.batch_id),
        action="bisect_run.step",
        resource_type="bisect_run",
        resource_id=row.id,
        payload={"iteration": row.iterations, "action": action, "status": row.status},
    )
    db.commit()
    db.refresh(row)
    return _enrich_bisect(db, row)


@router.post("/{bisect_id}/auto-complete")
def auto_complete_bisect(
    bisect_id: str,
    payload: BisectAutoCompletePayload = Body(default_factory=BisectAutoCompletePayload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _load_bisect_or_404(db, bisect_id)
    candidates = _batch_candidate_ids(db, row.batch_id)
    if not candidates:
        row.status = "inconclusive"
        row.completed_at = datetime.now(timezone.utc)
        row.summary = "Empty batch; auto-complete marked inconclusive"
    else:
        fail_idx = payload.failing_index if payload.failing_index is not None else len(candidates) // 2
        if fail_idx >= len(candidates):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="failing_index exceeds candidate count")
        trace = compute_binary_bisect_trace(candidates, failing_index=fail_idx)
        row.steps_json = trace["steps"]
        row.iterations = trace["iterations"]
        row.culprit_item_id = trace["culprit_item_id"]
        row.status = trace["status"]
        row.left_branch_passed = trace["steps"][0]["left_passed"] if trace["steps"] else False
        row.right_branch_passed = trace["steps"][0]["right_passed"] if trace["steps"] else True
        row.completed_at = datetime.now(timezone.utc)
        row.summary = f"Auto-completed in {trace['iterations']} step(s); culprit={trace['culprit_item_id']}"
    db.commit()
    db.refresh(row)
    return _enrich_bisect(db, row)


@router.post("/{bisect_id}/abort")
def abort_bisect_run(
    bisect_id: str,
    payload: BisectAbortPayload = Body(default_factory=BisectAbortPayload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _load_bisect_or_404(db, bisect_id)
    previous_status = row.status
    if "aborted" not in BISECT_FSM.get(previous_status, frozenset()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot abort bisect in state '{previous_status}'")
    row.status = "aborted"
    row.completed_at = datetime.now(timezone.utc)
    row.summary = f"Aborted from {previous_status}: {payload.reason}"[:4000]
    record_chain_audit_entry(
        db,
        org_id=_org_id_for_batch(db, row.batch_id),
        action="bisect_run.abort",
        resource_type="bisect_run",
        resource_id=row.id,
        payload={"from_status": previous_status, "reason": payload.reason},
    )
    db.commit()
    db.refresh(row)
    result = _enrich_bisect(db, row)
    result["previous_status"] = previous_status
    return result


@router.post("/{bisect_id}/mark-inconclusive")
def mark_bisect_inconclusive(
    bisect_id: str,
    payload: BisectAbortPayload = Body(default_factory=BisectAbortPayload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    row = _load_bisect_or_404(db, bisect_id)
    if "inconclusive" not in BISECT_FSM.get(row.status, frozenset()):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot mark '{row.status}' run inconclusive")
    steps = list(row.steps_json or [])
    steps.append({"iteration": row.iterations + 1, "action": "marked_inconclusive", "flaky_ci_suspected": True, "reason": payload.reason})
    row.steps_json = steps
    row.culprit_item_id = None
    row.status = "inconclusive"
    row.completed_at = datetime.now(timezone.utc)
    row.summary = f"Inconclusive (flake suspected): {payload.reason}"[:4000]
    db.commit()
    db.refresh(row)
    out = _enrich_bisect(db, row)
    out["flaky_ci_suspected"] = True
    return out


@router.post("/{bisect_id}/eject-culprit")
def eject_isolated_culprit(bisect_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _load_bisect_or_404(db, bisect_id)
    if not row.culprit_item_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="No culprit_item_id isolated yet")
    items = list(db.execute(select(MergeQueueItem).where(MergeQueueItem.batch_id == row.batch_id)).scalars().all())
    requeued = 0
    ejected_id = None
    now = datetime.now(timezone.utc)
    for item in items:
        if item.id == row.culprit_item_id:
            item.status = "ejected"
            item.is_culprit = True
            item.resolved_at = now
            ejected_id = item.id
        elif item.status in {"batched", "bisecting"}:
            item.status = "waiting"
            requeued += 1
    batch = db.execute(select(MergeBatch).where(MergeBatch.id == row.batch_id)).scalars().first()
    if batch is not None:
        batch.status = "partial" if requeued > 0 else "failed"
    record_chain_audit_entry(
        db,
        org_id=_org_id_for_batch(db, row.batch_id),
        action="bisect_run.eject_culprit",
        resource_type="bisect_run",
        resource_id=row.id,
        payload={"ejected_item_id": ejected_id, "requeued_safe": requeued},
    )
    db.commit()
    return {"bisect_id": row.id, "ejected_item_id": ejected_id, "requeued_safe_items": requeued}


@router.get("/{bisect_id}/trace")
def get_bisect_trace(bisect_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _load_bisect_or_404(db, bisect_id)
    candidates = _batch_candidate_ids(db, row.batch_id)
    steps = list(row.steps_json or [])
    annotated: list[dict[str, Any]] = []
    for st in steps:
        span = max(0, int(st.get("right", 0)) - int(st.get("left", 0)) + 1)
        ratio = round(span / len(candidates), 3) if candidates else 0.0
        annotated.append({**st, "window_size": span, "remaining_fraction": ratio})
    return {
        "bisect_id": row.id,
        "bisect_code": row.bisect_code,
        "status": row.status,
        "candidate_count": len(candidates),
        "steps": annotated,
        "culprit_item_id": row.culprit_item_id,
    }


@router.get("/{bisect_id}/candidates")
def get_bisect_window_candidates(bisect_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = _load_bisect_or_404(db, bisect_id)
    items = list(
        db.execute(
            select(MergeQueueItem)
            .where(MergeQueueItem.batch_id == row.batch_id)
            .order_by(asc(MergeQueueItem.position))
        ).scalars().all()
    )
    window = _extract_current_window(list(row.steps_json or []), len(items))
    sliced = items[window["left"] : window["right"] + 1] if window["right"] >= window["left"] else []
    return {
        "bisect_id": row.id,
        "window": window,
        "remaining_candidates": [
            {"id": it.id, "position": it.position, "status": it.status, "trail_id": it.trail_id, "is_culprit": it.is_culprit}
            for it in sliced
        ],
    }


@router.get("/{bisect_id}/audit")
def get_bisect_audit_log(bisect_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    _load_bisect_or_404(db, bisect_id)
    rows = list(
        db.execute(
            select(AuditLog)
            .where(AuditLog.resource_type == "bisect_run", AuditLog.resource_id == bisect_id)
            .order_by(desc(AuditLog.sequence))
        ).scalars().all()
    )
    return {
        "bisect_id": bisect_id,
        "total_events": len(rows),
        "history": [
            {"sequence": a.sequence, "kind": a.action, "who": a.actor_label, "meta": dict(a.payload_json or {}), "sha256": a.entry_hash}
            for a in rows
        ],
    }
