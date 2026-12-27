"""API v1 router for MergeQueueItem ordering with optimistic concurrency lock tokens (HTTP 409)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, func, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers.git_mappers import ensure_repo_or_404, ensure_user_or_none
from anvilgit_base.api.v1.mappers.queue_ci_mappers import (
    compute_queue_lock_token,
    ensure_batch_or_404,
    ensure_stack_or_404,
    map_merge_queue_item,
    project_queue_items_csv,
)
from anvilgit_base.api.v1.mappers.security_mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.trail_mappers import ensure_trail_or_404
from anvilgit_base.api.v1.schemas.queue_ci import (
    QUEUE_ITEM_TRANSITIONS,
    MergeQueueItemCreate,
    MergeQueueItemUpdate,
    QueueItemStatus,
)
from anvilgit_base.db.models import MergeQueueItem
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/merge-queue", tags=["merge-queue"])


def _fetch_queue_item(db: Session, item_id: str) -> MergeQueueItem:
    item = db.execute(select(MergeQueueItem).where(MergeQueueItem.id == item_id)).scalars().first()
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"MergeQueueItem '{item_id}' not found",
        )
    return item


def _verify_optimistic_lock(
    item: MergeQueueItem,
    *,
    supplied_token: str | None = None,
    if_match: str | None = None,
    expected_status: str | None = None,
    expected_position: int | None = None,
) -> None:
    current_token = compute_queue_lock_token(item)
    header_tok = if_match.strip().strip('"') if if_match else None
    candidate = supplied_token or header_tok
    if candidate is not None and candidate != current_token:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "stale_lock_token",
                "message": "Queue item was modified concurrently; refresh lock_token and retry",
                "current_lock_token": current_token,
                "current_status": item.status,
                "current_position": item.position,
            },
        )
    if expected_status is not None and item.status != expected_status:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "status_conflict",
                "expected": expected_status,
                "actual": item.status,
                "current_lock_token": current_token,
            },
        )
    if expected_position is not None and item.position != expected_position:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "position_conflict",
                "expected": expected_position,
                "actual": item.position,
                "current_lock_token": current_token,
            },
        )


def _assert_queue_transition(current: str, target: str) -> None:
    if current == target:
        return
    valid = QUEUE_ITEM_TRANSITIONS.get(current, frozenset())
    if target not in valid:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Queue item FSM disallows '{current}' -> '{target}' (allowed={sorted(valid)})",
        )


@router.get("")
def list_merge_queue_items(
    repo_id: str | None = Query(default=None),
    batch_id: str | None = Query(default=None),
    target_branch: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    culprits_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List speculative merge queue items sorted by priority desc and position asc."""
    stmt = select(MergeQueueItem).order_by(desc(MergeQueueItem.priority), asc(MergeQueueItem.position))
    if repo_id:
        stmt = stmt.where(MergeQueueItem.repo_id == repo_id)
    if batch_id:
        stmt = stmt.where(MergeQueueItem.batch_id == batch_id)
    if target_branch:
        stmt = stmt.where(MergeQueueItem.target_branch == target_branch.strip())
    if status_filter:
        stmt = stmt.where(MergeQueueItem.status == status_filter.strip().lower())
    if culprits_only:
        stmt = stmt.where(MergeQueueItem.is_culprit.is_(True))
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_merge_queue_item(i) for i in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def enqueue_merge_queue_item(
    payload: MergeQueueItemCreate = Body(default_factory=MergeQueueItemCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Enqueue an item with FK validation and return its initial optimistic lock_token."""
    repo = ensure_repo_or_404(db, payload.repo_id)
    trail = ensure_trail_or_404(db, payload.trail_id) if payload.trail_id else None
    stack = ensure_stack_or_404(db, payload.stack_id) if payload.stack_id else None
    batch = ensure_batch_or_404(db, payload.batch_id) if payload.batch_id else None
    enqueuer = ensure_user_or_none(db, payload.enqueued_by)
    next_pos = payload.position
    if "position" not in payload.model_fields_set:
        max_pos = db.execute(
            select(func.max(MergeQueueItem.position)).where(MergeQueueItem.repo_id == repo.id)
        ).scalar_one()
        next_pos = int(max_pos or 0) + 1
    item = MergeQueueItem(
        repo_id=repo.id,
        trail_id=trail.id if trail else None,
        stack_id=stack.id if stack else None,
        batch_id=batch.id if batch else None,
        target_branch=(payload.target_branch or repo.default_branch).strip(),
        priority=payload.priority,
        position=next_pos,
        status=payload.status.value,
        is_culprit=payload.is_culprit,
        enqueued_by=enqueuer.id if enqueuer else None,
    )
    db.add(item)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="merge_queue.enqueued",
        resource_type="merge_queue_item",
        resource_id=item.id,
        payload={"position": item.position, "priority": item.priority, "target_branch": item.target_branch},
    )
    db.commit()
    db.refresh(item)
    return map_merge_queue_item(item)


@router.get("/stats")
def get_merge_queue_stats(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute queue depth, status histogram, culprits tally, and mean priority."""
    stmt = select(MergeQueueItem)
    if repo_id:
        stmt = stmt.where(MergeQueueItem.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    by_status: dict[str, int] = {}
    for row in rows:
        by_status[row.status] = by_status.get(row.status, 0) + 1
    avg_prio = round(sum(r.priority for r in rows) / len(rows), 1) if rows else 0.0
    return {
        "total_items": len(rows),
        "waiting_count": by_status.get("waiting", 0),
        "batched_count": by_status.get("batched", 0),
        "culprits_count": sum(1 for r in rows if r.is_culprit),
        "avg_priority": avg_prio,
        "by_status": by_status,
    }


@router.get("/export", response_model=None)
def export_merge_queue(
    fmt: str = Query(default="json", alias="format"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export merge queue snapshot as JSON or OWASP-safe CSV."""
    rows = list(
        db.execute(select(MergeQueueItem).order_by(asc(MergeQueueItem.position))).scalars().all()
    )
    if fmt.lower() == "csv":
        data = rows_to_csv_bytes(project_queue_items_csv(rows))
        fname = sanitize_export_filename("merge_queue.csv")
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"format": "json", "count": len(rows), "items": [map_merge_queue_item(r) for r in rows]}


@router.get("/export.csv")
def export_merge_queue_csv(db: Session = Depends(get_db)) -> Response:
    """Download merge queue entries as formula-neutralized CSV."""
    rows = list(db.execute(select(MergeQueueItem).order_by(asc(MergeQueueItem.position))).scalars().all())
    csv_bytes = rows_to_csv_bytes(project_queue_items_csv(rows))
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="merge_queue_export.csv"'},
    )


@router.get("/waiting")
def list_waiting_queue_items(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return queue items awaiting batch formation sorted by priority and position."""
    rows = list(
        db.execute(
            select(MergeQueueItem)
            .where(MergeQueueItem.status == QueueItemStatus.WAITING.value)
            .order_by(desc(MergeQueueItem.priority), asc(MergeQueueItem.position))
        )
        .scalars()
        .all()
    )
    return {"waiting_count": len(rows), "items": [map_merge_queue_item(r) for r in rows]}


@router.get("/batched")
def list_batched_queue_items(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return queue items actively attached to speculative merge batches."""
    rows = list(
        db.execute(
            select(MergeQueueItem)
            .where(MergeQueueItem.status.in_(["batched", "bisecting"]))
            .order_by(asc(MergeQueueItem.position))
        )
        .scalars()
        .all()
    )
    return {"batched_count": len(rows), "items": [map_merge_queue_item(r) for r in rows]}


@router.get("/culprits")
def list_culprit_items(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List queue items flagged as culprits by speculative binary bisection."""
    rows = list(
        db.execute(select(MergeQueueItem).where(MergeQueueItem.is_culprit.is_(True))).scalars().all()
    )
    return {"culprit_count": len(rows), "items": [map_merge_queue_item(r) for r in rows]}


@router.get("/branches")
def summarize_queue_by_target_branch(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Summarize pending merge queue depth per target branch."""
    rows = list(db.execute(select(MergeQueueItem)).scalars().all())
    by_branch: dict[str, int] = {}
    for row in rows:
        by_branch[row.target_branch] = by_branch.get(row.target_branch, 0) + 1
    return {"by_target_branch": by_branch, "branch_count": len(by_branch)}


@router.get("/next-batch-preview")
def preview_next_speculative_batch(
    max_size: int = Query(default=4, ge=1, le=20),
    target_branch: str = Query(default="main"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Preview the highest-priority waiting items ready for the next speculative batch."""
    rows = list(
        db.execute(
            select(MergeQueueItem)
            .where(
                MergeQueueItem.status == QueueItemStatus.WAITING.value,
                MergeQueueItem.target_branch == target_branch,
            )
            .order_by(desc(MergeQueueItem.priority), asc(MergeQueueItem.position))
            .limit(max_size)
        )
        .scalars()
        .all()
    )
    return {
        "target_branch": target_branch,
        "batch_size": len(rows),
        "selected_items": [map_merge_queue_item(r) for r in rows],
    }


@router.post("/rebalance")
def rebalance_queue_positions(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Re-number waiting queue items densely by descending priority and enqueue time."""
    target_branch = body.get("target_branch")
    stmt = select(MergeQueueItem).where(MergeQueueItem.status == QueueItemStatus.WAITING.value)
    if target_branch:
        stmt = stmt.where(MergeQueueItem.target_branch == str(target_branch))
    waiting = list(
        db.execute(stmt.order_by(desc(MergeQueueItem.priority), asc(MergeQueueItem.enqueued_at))).scalars().all()
    )
    for idx, item in enumerate(waiting, start=1):
        item.position = idx
    db.commit()
    return {"rebalanced_count": len(waiting), "order": [{"id": i.id, "position": i.position} for i in waiting]}


@router.post("/simulate-order")
def simulate_queue_execution_order(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Estimate batching waves and landing order under supplied batch_size."""
    batch_size = max(1, min(int(body.get("batch_size", 4)), 25))
    waiting = list(
        db.execute(
            select(MergeQueueItem)
            .where(MergeQueueItem.status == QueueItemStatus.WAITING.value)
            .order_by(desc(MergeQueueItem.priority), asc(MergeQueueItem.position))
        )
        .scalars()
        .all()
    )
    waves = [
        [i.id for i in waiting[idx : idx + batch_size]]
        for idx in range(0, len(waiting), batch_size)
    ]
    return {"batch_size": batch_size, "wave_count": len(waves), "waves": waves}


@router.post("/bulk-eject")
def bulk_eject_items(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Eject multiple non-merged queue items from the merge train."""
    ids = [str(x) for x in body.get("item_ids", []) if str(x).strip()]
    rows = list(db.execute(select(MergeQueueItem).where(MergeQueueItem.id.in_(ids))).scalars().all()) if ids else []
    ejected: list[str] = []
    skipped: list[str] = []
    for row in rows:
        if row.status == QueueItemStatus.MERGED.value:
            skipped.append(row.id)
            continue
        row.status = QueueItemStatus.EJECTED.value
        row.resolved_at = datetime.now(timezone.utc)
        ejected.append(row.id)
    db.commit()
    return {"ejected_count": len(ejected), "ejected_ids": ejected, "skipped_merged_ids": skipped}


@router.post("/bulk-cancel")
def bulk_cancel_items(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Cancel multiple waiting or ejected queue items."""
    ids = [str(x) for x in body.get("item_ids", []) if str(x).strip()]
    rows = list(db.execute(select(MergeQueueItem).where(MergeQueueItem.id.in_(ids))).scalars().all()) if ids else []
    cancelled: list[str] = []
    for row in rows:
        if row.status in {"waiting", "ejected"}:
            row.status = QueueItemStatus.CANCELLED.value
            cancelled.append(row.id)
    db.commit()
    return {"cancelled_count": len(cancelled), "cancelled_ids": cancelled}


@router.get("/{item_id}")
def get_merge_queue_item(item_id: str, response: Response, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single queue item and set ETag header equal to its optimistic lock_token."""
    item = _fetch_queue_item(db, item_id)
    data = map_merge_queue_item(item)
    response.headers["ETag"] = f'"{data["lock_token"]}"'
    return data


@router.get("/{item_id}/lock-token")
def get_item_lock_token(item_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return current optimistic concurrency lock token for safe CAS updates."""
    item = _fetch_queue_item(db, item_id)
    return {
        "id": item.id,
        "lock_token": compute_queue_lock_token(item),
        "status": item.status,
        "position": item.position,
    }


@router.get("/{item_id}/position-eta")
def estimate_item_wait_eta(
    item_id: str,
    minutes_per_batch: int = Query(default=6, ge=1, le=60),
    batch_size: int = Query(default=4, ge=1, le=20),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Estimate queue wait time based on ahead waiting items."""
    item = _fetch_queue_item(db, item_id)
    ahead = int(
        db.execute(
            select(func.count())
            .select_from(MergeQueueItem)
            .where(
                MergeQueueItem.target_branch == item.target_branch,
                MergeQueueItem.status == "waiting",
                MergeQueueItem.position < item.position,
            )
        ).scalar_one()
        or 0
    )
    waves_ahead = (ahead // batch_size) + 1 if item.status == "waiting" else 0
    return {
        "id": item.id,
        "ahead_count": ahead,
        "estimated_waves": waves_ahead,
        "estimated_wait_minutes": waves_ahead * minutes_per_batch,
    }


@router.patch("/{item_id}")
def update_merge_queue_item(
    item_id: str,
    payload: MergeQueueItemUpdate = Body(default_factory=MergeQueueItemUpdate),
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update queue item with optimistic concurrency check returning HTTP 409 on stale lock."""
    item = _fetch_queue_item(db, item_id)
    _verify_optimistic_lock(
        item,
        supplied_token=payload.lock_token,
        if_match=if_match,
        expected_status=payload.expected_status.value if payload.expected_status else None,
        expected_position=payload.expected_position,
    )
    fields = payload.model_fields_set
    if "batch_id" in fields and payload.batch_id is not None:
        ensure_batch_or_404(db, payload.batch_id)
        item.batch_id = payload.batch_id
    if "priority" in fields and payload.priority is not None:
        item.priority = payload.priority
    if "position" in fields and payload.position is not None:
        item.position = payload.position
    if "status" in fields and payload.status is not None:
        _assert_queue_transition(item.status, payload.status.value)
        item.status = payload.status.value
    if "is_culprit" in fields and payload.is_culprit is not None:
        item.is_culprit = payload.is_culprit
    db.commit()
    db.refresh(item)
    return map_merge_queue_item(item)


@router.delete("/{item_id}")
def delete_merge_queue_item(item_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Remove an item from the merge queue."""
    item = _fetch_queue_item(db, item_id)
    repo = ensure_repo_or_404(db, item.repo_id)
    db.delete(item)
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="merge_queue.deleted",
        resource_type="merge_queue_item",
        resource_id=item_id,
    )
    db.commit()
    return {"deleted": True, "id": item_id}


@router.post("/{item_id}/promote")
def promote_queue_item(
    item_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Raise priority and move item to position 1 with optimistic lock guard (HTTP 409)."""
    item = _fetch_queue_item(db, item_id)
    _verify_optimistic_lock(item, supplied_token=body.get("lock_token"), if_match=if_match)
    item.priority = min(1000, int(body.get("priority", max(item.priority + 50, 500))))
    item.position = 1
    db.commit()
    db.refresh(item)
    return map_merge_queue_item(item)


@router.post("/{item_id}/eject")
def eject_queue_item(
    item_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Eject a failing item from the queue with stale-token HTTP 409 protection."""
    item = _fetch_queue_item(db, item_id)
    _verify_optimistic_lock(item, supplied_token=body.get("lock_token"), if_match=if_match)
    _assert_queue_transition(item.status, QueueItemStatus.EJECTED.value)
    item.status = QueueItemStatus.EJECTED.value
    item.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(item)
    return map_merge_queue_item(item)


@router.post("/{item_id}/requeue")
def requeue_item(item_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return an ejected or cancelled item back to waiting status."""
    item = _fetch_queue_item(db, item_id)
    _assert_queue_transition(item.status, QueueItemStatus.WAITING.value)
    item.status = QueueItemStatus.WAITING.value
    item.is_culprit = False
    item.resolved_at = None
    db.commit()
    db.refresh(item)
    return map_merge_queue_item(item)


@router.post("/{item_id}/mark-culprit")
def flag_queue_item_as_culprit(item_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Flag queue item as bisection culprit and eject if still active."""
    item = _fetch_queue_item(db, item_id)
    item.is_culprit = True
    if item.status in {"batched", "bisecting"}:
        item.status = QueueItemStatus.EJECTED.value
        item.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(item)
    return map_merge_queue_item(item)


@router.post("/{item_id}/cancel")
def cancel_queue_item(item_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Cancel a waiting or ejected queue entry."""
    item = _fetch_queue_item(db, item_id)
    _assert_queue_transition(item.status, QueueItemStatus.CANCELLED.value)
    item.status = QueueItemStatus.CANCELLED.value
    item.resolved_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(item)
    return map_merge_queue_item(item)


@router.post("/{item_id}/reorder")
def reorder_queue_item(
    item_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    if_match: str | None = Header(default=None, alias="If-Match"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Move item to explicit position after validating optimistic lock token (HTTP 409)."""
    item = _fetch_queue_item(db, item_id)
    _verify_optimistic_lock(
        item,
        supplied_token=body.get("lock_token"),
        if_match=if_match,
        expected_position=body.get("expected_position"),
    )
    new_pos = max(1, int(body.get("position", item.position)))
    item.position = new_pos
    db.commit()
    db.refresh(item)
    return map_merge_queue_item(item)
