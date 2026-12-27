"""API v1 router implementing bors-ng speculative MergeBatch FSM and bisection orchestration."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_batch_code, generate_bisect_code
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers.git_mappers import ensure_repo_or_404
from anvilgit_base.api.v1.mappers.queue_ci_mappers import (
    compute_binary_bisect_trace,
    map_bisect_run,
    map_merge_batch,
    map_merge_queue_item,
)
from anvilgit_base.api.v1.mappers.security_mappers import record_chain_audit_entry
from anvilgit_base.api.v1.schemas.queue_ci import (
    BATCH_TRANSITIONS,
    BatchStatus,
    MergeBatchCreate,
    MergeBatchUpdate,
)
from anvilgit_base.db.models import BisectRun, MergeBatch, MergeQueueItem
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/merge-batches", tags=["merge-batches"])


def _get_batch(db: Session, batch_id: str) -> MergeBatch:
    batch = db.execute(select(MergeBatch).where(MergeBatch.id == batch_id)).scalars().first()
    if batch is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MergeBatch '{batch_id}' not found")
    return batch


def _transition_batch_state(batch: MergeBatch, target: BatchStatus) -> str:
    previous = batch.status
    if previous == target.value:
        return previous
    allowed = BATCH_TRANSITIONS.get(previous, frozenset())
    if target.value not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"bors-ng batch FSM disallows '{previous}' -> '{target.value}' (allowed={sorted(allowed)})",
        )
    batch.status = target.value
    now = datetime.now(timezone.utc)
    if target in {BatchStatus.RUNNING, BatchStatus.BISECTING} and batch.started_at is None:
        batch.started_at = now
    if target in {BatchStatus.MERGED, BatchStatus.FAILED, BatchStatus.PARTIAL}:
        batch.completed_at = now
    return previous


def _batches_csv_rows(rows: list[MergeBatch]) -> list[dict[str, Any]]:
    return [
        {
            "id": b.id,
            "repo_id": b.repo_id,
            "batch_code": b.batch_code,
            "target_branch": b.target_branch,
            "status": b.status,
            "item_count": b.item_count,
            "bisect_depth": b.bisect_depth,
            "failure_summary": b.failure_summary,
        }
        for b in rows
    ]


@router.get("")
def list_merge_batches(
    repo_id: str | None = Query(default=None),
    target_branch: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List speculative merge batches filtered by repository, branch, or FSM state."""
    stmt = select(MergeBatch).order_by(desc(MergeBatch.created_at))
    if repo_id:
        stmt = stmt.where(MergeBatch.repo_id == repo_id)
    if target_branch:
        stmt = stmt.where(MergeBatch.target_branch == target_branch.strip())
    if status_filter:
        stmt = stmt.where(MergeBatch.status == status_filter.strip().lower())
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_merge_batch(b) for b in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_merge_batch(
    payload: MergeBatchCreate = Body(default_factory=MergeBatchCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a speculative merge batch in queued state."""
    repo = ensure_repo_or_404(db, payload.repo_id)
    code = (payload.batch_code or generate_batch_code(seed=secrets.token_hex(4))).strip()
    dup = (
        db.execute(select(MergeBatch).where(MergeBatch.repo_id == repo.id, MergeBatch.batch_code == code))
        .scalars()
        .first()
    )
    if dup is not None:
        code = generate_batch_code(seed=f"{code}-{secrets.token_hex(3)}")
    batch = MergeBatch(
        repo_id=repo.id,
        batch_code=code,
        target_branch=(payload.target_branch or repo.default_branch).strip(),
        base_sha=payload.base_sha or secrets.token_hex(20),
        speculative_sha=payload.speculative_sha,
        status=payload.status.value,
        item_count=payload.item_count,
        bisect_depth=payload.bisect_depth,
        failure_summary=payload.failure_summary,
    )
    db.add(batch)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="merge_batch.created",
        resource_type="merge_batch",
        resource_id=batch.id,
        payload={"batch_code": batch.batch_code, "target_branch": batch.target_branch},
    )
    db.commit()
    db.refresh(batch)
    return map_merge_batch(batch)


@router.get("/stats")
def get_merge_batch_stats(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Aggregate batch FSM state counts, merge rate, and mean bisect depth."""
    batches = list(db.execute(select(MergeBatch)).scalars().all())
    by_status: dict[str, int] = {}
    for b in batches:
        by_status[b.status] = by_status.get(b.status, 0) + 1
    total = len(batches)
    merged = by_status.get("merged", 0)
    avg_items = round(sum(b.item_count for b in batches) / total, 2) if total else 0.0
    avg_bisect = round(sum(b.bisect_depth for b in batches) / total, 2) if total else 0.0
    return {
        "total_batches": total,
        "merge_success_rate": round(merged / total, 4) if total else 0.0,
        "avg_item_count": avg_items,
        "avg_bisect_depth": avg_bisect,
        "by_status": by_status,
    }


@router.get("/export", response_model=None)
def export_merge_batches(
    fmt: str = Query(default="json", alias="format"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export speculative merge batches as JSON or OWASP-safe CSV."""
    rows = list(db.execute(select(MergeBatch).order_by(desc(MergeBatch.created_at))).scalars().all())
    if fmt.lower() == "csv":
        payload = rows_to_csv_bytes(_batches_csv_rows(rows))
        fname = sanitize_export_filename("merge_batches.csv")
        return Response(
            content=payload,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"format": "json", "count": len(rows), "items": [map_merge_batch(r) for r in rows]}


@router.get("/export.csv")
def export_merge_batches_csv(db: Session = Depends(get_db)) -> Response:
    """Download merge batch history as formula-neutralized CSV."""
    rows = list(db.execute(select(MergeBatch).order_by(MergeBatch.batch_code.asc())).scalars().all())
    blob = rows_to_csv_bytes(_batches_csv_rows(rows))
    return Response(
        content=blob,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="merge_batches_export.csv"'},
    )


@router.get("/active")
def list_active_batches(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List batches currently queued, running, or actively bisecting."""
    rows = list(
        db.execute(
            select(MergeBatch)
            .where(MergeBatch.status.in_(["queued", "running", "bisecting"]))
            .order_by(desc(MergeBatch.created_at))
        )
        .scalars()
        .all()
    )
    return {"active_count": len(rows), "items": [map_merge_batch(r) for r in rows]}


@router.get("/bisecting")
def list_bisecting_batches(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List batches currently isolated inside binary bisection."""
    rows = list(
        db.execute(select(MergeBatch).where(MergeBatch.status == BatchStatus.BISECTING.value)).scalars().all()
    )
    return {"bisecting_count": len(rows), "items": [map_merge_batch(r) for r in rows]}


@router.get("/failed")
def list_failed_batches(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List failed or partial merge batches with diagnostic failure summaries."""
    rows = list(
        db.execute(
            select(MergeBatch)
            .where(MergeBatch.status.in_(["failed", "partial"]))
            .order_by(desc(MergeBatch.created_at))
        )
        .scalars()
        .all()
    )
    return {"count": len(rows), "items": [map_merge_batch(r) for r in rows]}


@router.get("/throughput")
def compute_batch_throughput(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compute landed item throughput across merged and partial batches."""
    rows = list(db.execute(select(MergeBatch)).scalars().all())
    merged_items = sum(b.item_count for b in rows if b.status == "merged")
    partial_items = sum(max(0, b.item_count - 1) for b in rows if b.status == "partial")
    total_queued_items = sum(b.item_count for b in rows)
    return {
        "total_batches": len(rows),
        "merged_items": merged_items,
        "estimated_partial_landed": partial_items,
        "total_batch_items": total_queued_items,
    }


@router.get("/fsm-map")
def get_batch_fsm_map() -> dict[str, Any]:
    """Expose authoritative bors-ng speculative batch state machine transitions."""
    return {
        "states": [s.value for s in BatchStatus],
        "transitions": {k: sorted(v) for k, v in BATCH_TRANSITIONS.items()},
    }


@router.post("/assemble", status_code=status.HTTP_201_CREATED)
def assemble_batch_from_waiting_queue(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Assemble highest-priority waiting queue items into a new speculative MergeBatch."""
    repo = ensure_repo_or_404(db, body.get("repo_id"))
    target_branch = str(body.get("target_branch") or repo.default_branch)
    max_items = max(1, min(int(body.get("max_items", 4)), 16))
    waiting = list(
        db.execute(
            select(MergeQueueItem)
            .where(
                MergeQueueItem.repo_id == repo.id,
                MergeQueueItem.target_branch == target_branch,
                MergeQueueItem.status == "waiting",
            )
            .order_by(desc(MergeQueueItem.priority), asc(MergeQueueItem.position))
            .limit(max_items)
        )
        .scalars()
        .all()
    )
    code = generate_batch_code(seed=secrets.token_hex(4))
    batch = MergeBatch(
        repo_id=repo.id,
        batch_code=code,
        target_branch=target_branch,
        base_sha=secrets.token_hex(20),
        speculative_sha=secrets.token_hex(20),
        status=BatchStatus.QUEUED.value,
        item_count=len(waiting),
    )
    db.add(batch)
    db.flush()
    for item in waiting:
        item.batch_id = batch.id
        item.status = "batched"
    db.commit()
    db.refresh(batch)
    return {"batch": map_merge_batch(batch), "attached_item_ids": [i.id for i in waiting]}


@router.post("/simulate-speculative")
def simulate_speculative_batch_bisect(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Simulate bors-ng speculative failure isolation over synthetic or supplied item IDs."""
    raw_ids = [str(i) for i in body.get("item_ids", []) if str(i).strip()]
    if not raw_ids:
        count = max(2, min(int(body.get("size", 8)), 32))
        raw_ids = [f"item-{idx}" for idx in range(count)]
    failing_idx = body.get("failing_index")
    idx_val = int(failing_idx) if failing_idx is not None else len(raw_ids) // 2
    trace = compute_binary_bisect_trace(raw_ids, failing_index=idx_val)
    return {"batch_size": len(raw_ids), "failing_index": idx_val, "trace": trace}


@router.post("/bulk-retry")
def bulk_retry_failed_batches(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Re-queue multiple failed batches back into queued state."""
    ids = [str(x) for x in body.get("batch_ids", []) if str(x).strip()]
    rows = list(db.execute(select(MergeBatch).where(MergeBatch.id.in_(ids))).scalars().all()) if ids else []
    requeued: list[str] = []
    skipped: list[str] = []
    for row in rows:
        if row.status != BatchStatus.FAILED.value:
            skipped.append(row.id)
            continue
        _transition_batch_state(row, BatchStatus.QUEUED)
        row.failure_summary = ""
        requeued.append(row.id)
    db.commit()
    return {"requeued_count": len(requeued), "requeued_ids": requeued, "skipped_ids": skipped}


@router.get("/{batch_id}")
def get_merge_batch_detail(batch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a MergeBatch enriched with its attached queue item IDs and bisect count."""
    batch = _get_batch(db, batch_id)
    items = list(db.execute(select(MergeQueueItem).where(MergeQueueItem.batch_id == batch.id)).scalars().all())
    bisects = list(db.execute(select(BisectRun).where(BisectRun.batch_id == batch.id)).scalars().all())
    data = map_merge_batch(batch)
    data["item_ids"] = [i.id for i in items]
    data["bisect_count"] = len(bisects)
    return data


@router.patch("/{batch_id}")
def update_merge_batch(
    batch_id: str,
    payload: MergeBatchUpdate = Body(default_factory=MergeBatchUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Patch speculative batch metadata while guarding FSM transitions."""
    batch = _get_batch(db, batch_id)
    changed = payload.model_fields_set
    if "status" in changed and payload.status is not None:
        _transition_batch_state(batch, payload.status)
    if "speculative_sha" in changed:
        batch.speculative_sha = payload.speculative_sha
    if "item_count" in changed and payload.item_count is not None:
        batch.item_count = payload.item_count
    if "bisect_depth" in changed and payload.bisect_depth is not None:
        batch.bisect_depth = payload.bisect_depth
    if "failure_summary" in changed and payload.failure_summary is not None:
        batch.failure_summary = payload.failure_summary
    db.commit()
    db.refresh(batch)
    return map_merge_batch(batch)


@router.delete("/{batch_id}")
def delete_merge_batch(batch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a merge batch and its child bisect records."""
    batch = _get_batch(db, batch_id)
    code = batch.batch_code
    db.delete(batch)
    db.commit()
    return {"deleted": True, "id": batch_id, "batch_code": code}


@router.get("/{batch_id}/items")
def list_batch_items(batch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """List queue items attached to this speculative batch."""
    _get_batch(db, batch_id)
    rows = list(
        db.execute(
            select(MergeQueueItem)
            .where(MergeQueueItem.batch_id == batch_id)
            .order_by(asc(MergeQueueItem.position))
        )
        .scalars()
        .all()
    )
    return {"batch_id": batch_id, "count": len(rows), "items": [map_merge_queue_item(r) for r in rows]}


@router.get("/{batch_id}/bisects")
def list_batch_bisect_runs(batch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """List binary bisection runs associated with this batch."""
    _get_batch(db, batch_id)
    runs = list(
        db.execute(
            select(BisectRun).where(BisectRun.batch_id == batch_id).order_by(desc(BisectRun.created_at))
        )
        .scalars()
        .all()
    )
    return {"batch_id": batch_id, "count": len(runs), "items": [map_bisect_run(r) for r in runs]}


@router.get("/{batch_id}/bisect-plan")
def preview_batch_bisect_plan(
    batch_id: str,
    failing_index: int | None = Query(default=None, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute binary bisection split plan over items currently attached to this batch."""
    batch = _get_batch(db, batch_id)
    items = list(
        db.execute(
            select(MergeQueueItem)
            .where(MergeQueueItem.batch_id == batch.id)
            .order_by(asc(MergeQueueItem.position))
        )
        .scalars()
        .all()
    )
    item_ids = [i.id for i in items]
    trace = compute_binary_bisect_trace(item_ids, failing_index=failing_index)
    return {"batch_id": batch.id, "batch_code": batch.batch_code, "item_count": len(item_ids), **trace}


@router.post("/{batch_id}/start")
def start_speculative_batch(batch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Transition batch from queued to running and assign speculative merge SHA."""
    batch = _get_batch(db, batch_id)
    _transition_batch_state(batch, BatchStatus.RUNNING)
    if not batch.speculative_sha:
        batch.speculative_sha = secrets.token_hex(20)
    db.commit()
    db.refresh(batch)
    return map_merge_batch(batch)


@router.post("/{batch_id}/pass")
def mark_batch_merged(batch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Finalize running/bisecting/partial batch as merged and mark attached items merged."""
    batch = _get_batch(db, batch_id)
    _transition_batch_state(batch, BatchStatus.MERGED)
    items = list(db.execute(select(MergeQueueItem).where(MergeQueueItem.batch_id == batch.id)).scalars().all())
    now = datetime.now(timezone.utc)
    for item in items:
        if not item.is_culprit and item.status in {"batched", "bisecting", "waiting"}:
            item.status = "merged"
            item.resolved_at = now
    db.commit()
    db.refresh(batch)
    return map_merge_batch(batch)


@router.post("/{batch_id}/fail")
def mark_batch_failed(
    batch_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Transition batch to failed state and capture CI failure summary."""
    batch = _get_batch(db, batch_id)
    _transition_batch_state(batch, BatchStatus.FAILED)
    batch.failure_summary = str(body.get("reason", "speculative batch CI failed"))[:4000]
    db.commit()
    db.refresh(batch)
    return map_merge_batch(batch)


@router.post("/{batch_id}/trigger-bisect")
def trigger_batch_bisection(
    batch_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Transition running batch to bisecting and spawn a BisectRun isolating culprit item."""
    batch = _get_batch(db, batch_id)
    _transition_batch_state(batch, BatchStatus.BISECTING)
    items = list(
        db.execute(
            select(MergeQueueItem)
            .where(MergeQueueItem.batch_id == batch.id)
            .order_by(asc(MergeQueueItem.position))
        )
        .scalars()
        .all()
    )
    failing_index = body.get("failing_index")
    trace = compute_binary_bisect_trace(
        [i.id for i in items],
        failing_index=int(failing_index) if failing_index is not None else None,
    )
    bisect = BisectRun(
        batch_id=batch.id,
        bisect_code=generate_bisect_code(seed=secrets.token_hex(4)),
        status=trace["status"],
        steps_json=trace["steps"],
        culprit_item_id=trace["culprit_item_id"],
        left_branch_passed=trace["steps"][-1]["left_passed"] if trace["steps"] else None,
        right_branch_passed=trace["steps"][-1]["right_passed"] if trace["steps"] else None,
        iterations=trace["iterations"],
        summary=f"Automated bisection across {len(items)} item(s)",
    )
    batch.bisect_depth = max(batch.bisect_depth, trace["iterations"])
    db.add(bisect)
    db.commit()
    db.refresh(bisect)
    return {"batch": map_merge_batch(batch), "bisect_run": map_bisect_run(bisect)}


@router.post("/{batch_id}/resolve-partial")
def resolve_batch_partial(batch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Transition bisecting batch into partial state once culprit is isolated."""
    batch = _get_batch(db, batch_id)
    _transition_batch_state(batch, BatchStatus.PARTIAL)
    db.commit()
    db.refresh(batch)
    return map_merge_batch(batch)


@router.post("/{batch_id}/requeue")
def requeue_failed_batch(batch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return a failed batch to queued state for re-execution."""
    batch = _get_batch(db, batch_id)
    _transition_batch_state(batch, BatchStatus.QUEUED)
    batch.failure_summary = ""
    batch.completed_at = None
    db.commit()
    db.refresh(batch)
    return map_merge_batch(batch)
