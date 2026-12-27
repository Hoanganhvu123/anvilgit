"""API v2 Queue & Stack Simulator: stacked diff depth/rebase, speculative batches, optimistic locks, and binary bisection."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import stack_bisect_engine as sb_eng
from anvilgit_base.api.v2.schemas import (
    BatchPlanRequest,
    BisectSimulationRequest,
    QueueLockVerifyRequest,
    QueueSimulationRequest,
    StackDepthCheckRequest,
    StackRebasePlanRequest,
    StackSplitPreviewRequest,
)
from anvilgit_base.api.v2.trails_hub import _fetch_repo_or_404
from anvilgit_base.db.models import (
    BisectRun,
    ChangeIdRecord,
    ConflictResolution,
    DiffStack,
    MergeBatch,
    MergeQueueItem,
    StackLayer,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/queue", tags=["v2-queue-simulator"])


def _resolve_repo_or_404(db: Session, repo_id: str | None) -> Any:
    return _fetch_repo_or_404(db, repo_id)


def _fetch_stack_or_404(db: Session, stack_id: str) -> DiffStack:
    row = db.get(DiffStack, stack_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"DiffStack '{stack_id}' not found")
    return row


def _fetch_batch_or_404(db: Session, batch_id: str) -> MergeBatch:
    row = db.get(MergeBatch, batch_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MergeBatch '{batch_id}' not found")
    return row


@router.get("/overview")
def queue_overview(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize stacks, queue items, merge batches, bisections, and unresolved conflicts."""
    if repo_id:
        _resolve_repo_or_404(db, repo_id)
    stack_stmt = select(DiffStack).where(DiffStack.repo_id == repo_id) if repo_id else select(DiffStack)
    item_stmt = select(MergeQueueItem).where(MergeQueueItem.repo_id == repo_id) if repo_id else select(MergeQueueItem)
    batch_stmt = select(MergeBatch).where(MergeBatch.repo_id == repo_id) if repo_id else select(MergeBatch)
    conflict_stmt = select(ConflictResolution).where(ConflictResolution.repo_id == repo_id) if repo_id else select(ConflictResolution)

    stacks = list(db.execute(stack_stmt).scalars().all())
    items = list(db.execute(item_stmt).scalars().all())
    batches = list(db.execute(batch_stmt).scalars().all())
    conflicts = list(db.execute(conflict_stmt).scalars().all())
    bisects = list(db.execute(select(BisectRun)).scalars().all())

    return {
        "repo_id": repo_id,
        "max_stack_depth": sb_eng.MAX_STACK_DEPTH,
        "stack_count": len(stacks),
        "stack_statuses": dict(Counter(s.status for s in stacks)),
        "queue_item_count": len(items),
        "queue_statuses": dict(Counter(i.status for i in items)),
        "culprit_count": sum(1 for i in items if i.is_culprit),
        "batch_count": len(batches),
        "batch_statuses": dict(Counter(b.status for b in batches)),
        "bisect_run_count": len(bisects),
        "unresolved_conflicts": sum(1 for c in conflicts if c.status == "unresolved"),
        "queue_fsm": {k: sorted(v) for k, v in sb_eng.QUEUE_ITEM_FSM.items()},
        "batch_fsm": {k: sorted(v) for k, v in sb_eng.BATCH_FSM.items()},
    }


@router.get("/change-ids/anomalies")
def change_id_anomalies(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Detect divergent Change-Id heads, rewrite churn, and parent cycles."""
    stmt = select(ChangeIdRecord)
    if repo_id:
        _resolve_repo_or_404(db, repo_id)
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    anomalies = sb_eng.detect_change_id_divergences(rows)
    return {
        "repo_id": repo_id,
        "records_checked": len(rows),
        "anomaly_count": len(anomalies),
        "anomalies": anomalies,
    }


@router.get("/conflicts/summary")
def conflicts_summary(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate merge conflict resolution states and strategies."""
    stmt = select(ConflictResolution)
    if repo_id:
        _resolve_repo_or_404(db, repo_id)
        stmt = stmt.where(ConflictResolution.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {
        "repo_id": repo_id,
        "total_conflicts": len(rows),
        "by_status": dict(Counter(r.status for r in rows)),
        "by_strategy": dict(Counter(r.strategy for r in rows)),
        "hot_files": [
            {"file_path": fp, "count": cnt}
            for fp, cnt in Counter(r.file_path for r in rows if r.status == "unresolved").most_common(10)
        ],
    }


@router.get("/bisects/recent")
def list_recent_bisects(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return latest binary bisection runs with culprit isolation outcomes."""
    rows = list(db.execute(select(BisectRun).order_by(desc(BisectRun.created_at)).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": r.id,
                "batch_id": r.batch_id,
                "bisect_code": r.bisect_code,
                "status": r.status,
                "iterations": r.iterations,
                "culprit_item_id": r.culprit_item_id,
                "left_branch_passed": r.left_branch_passed,
                "right_branch_passed": r.right_branch_passed,
                "summary": r.summary,
            }
            for r in rows
        ],
    }


@router.get("/lock-tokens")
def list_queue_lock_tokens(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Emit optimistic concurrency tokens for active queue items."""
    stmt = select(MergeQueueItem)
    if repo_id:
        _resolve_repo_or_404(db, repo_id)
        stmt = stmt.where(MergeQueueItem.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(MergeQueueItem.position.asc()).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "item_id": it.id,
                "status": it.status,
                "position": it.position,
                "priority": it.priority,
                "batch_id": it.batch_id,
                "lock_token": sb_eng.compute_queue_lock_token(it),
            }
            for it in rows
        ],
    }


@router.get("/stacks/compliance")
def stacks_depth_compliance(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Verify every DiffStack satisfies MAX_STACK_DEPTH=5 and CI/gate readiness."""
    stmt = select(DiffStack)
    if repo_id:
        _resolve_repo_or_404(db, repo_id)
        stmt = stmt.where(DiffStack.repo_id == repo_id)
    stacks = list(db.execute(stmt).scalars().all())
    reports = [sb_eng.build_stack_health_report(db, s) for s in stacks]
    compliant = sum(1 for r in reports if r["depth_compliant"])
    return {
        "max_stack_depth": sb_eng.MAX_STACK_DEPTH,
        "stack_count": len(reports),
        "compliant_count": compliant,
        "violation_count": len(reports) - compliant,
        "stacks": reports,
    }


@router.post("/simulate")
def simulate_queue_endpoint(payload: QueueSimulationRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Simulate batching efficiency, CI minutes saved, and expected bisection overhead."""
    repo = _resolve_repo_or_404(db, payload.repo_id)
    if repo is None:
        return {
            "repo_id": None,
            "target_branch": payload.target_branch,
            "total_queue_items": 0,
            "active_items": 0,
            "estimated_savings_pct": 0.0,
        }
    return sb_eng.simulate_queue_throughput(
        db,
        repo.id,
        target_branch=payload.target_branch,
        batch_size=payload.batch_size,
        failure_probability=payload.failure_probability,
        avg_ci_minutes=payload.avg_ci_minutes,
    )


@router.post("/batches/plan")
def plan_speculative_batch_endpoint(payload: BatchPlanRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Generate ordered bors-ng speculative batch plan from waiting queue items."""
    repo = _resolve_repo_or_404(db, payload.repo_id)
    if repo is None:
        return {"ordered_items": [], "ci_mode": "stack-fast", "predicted_bisect_max_steps": 0}
    items = list(
        db.execute(
            select(MergeQueueItem).where(
                MergeQueueItem.repo_id == repo.id,
                MergeQueueItem.target_branch == payload.target_branch,
            )
        ).scalars().all()
    )
    plan = sb_eng.plan_speculative_batch(
        items,
        target_branch=payload.target_branch,
        base_sha=payload.base_sha,
        max_batch_size=payload.max_batch_size,
    )
    return asdict(plan)


@router.post("/bisect/simulate")
def simulate_bisect_endpoint(payload: BisectSimulationRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Execute deterministic binary bisection over explicit IDs or a real MergeBatch."""
    if payload.batch_id:
        batch = _fetch_batch_or_404(db, payload.batch_id)
        if payload.persist:
            outcome, row = sb_eng.persist_bisect_simulation(
                db,
                batch,
                failing_item_ids=payload.failing_item_ids,
                apply_ejection=payload.apply_ejection,
            )
            out = outcome.to_dict()
            out["batch_id"] = batch.id
            out["bisect_run_id"] = row.id
            return out
        items = list(
            db.execute(
                select(MergeQueueItem).where(MergeQueueItem.batch_id == batch.id).order_by(MergeQueueItem.position.asc())
            ).scalars().all()
        )
        ids = payload.item_ids or [it.id for it in items]
        bad = payload.failing_item_ids or [it.id for it in items if it.is_culprit]
        outcome = sb_eng.run_binary_bisection(ids, failing_item_ids=bad, max_iterations=payload.max_iterations)
        out = outcome.to_dict()
        out["batch_id"] = batch.id
        out["bisect_run_id"] = None
        return out

    synth_ids = payload.item_ids or [f"item-{i}" for i in range(1, 9)]
    synth_bad = payload.failing_item_ids or ([synth_ids[len(synth_ids) // 2]] if synth_ids else [])
    outcome = sb_eng.run_binary_bisection(synth_ids, failing_item_ids=synth_bad, max_iterations=payload.max_iterations)
    return outcome.to_dict()


@router.post("/stacks/depth-check")
def stack_depth_check_endpoint(payload: StackDepthCheckRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Verify whether adding stack layers complies with MAX_STACK_DEPTH=5."""
    current = payload.current_layers
    cap = payload.max_depth
    if payload.stack_id:
        stack = _fetch_stack_or_404(db, payload.stack_id)
        layers = list(db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id)).scalars().all())
        current = len(layers)
        cap = min(stack.max_depth, sb_eng.MAX_STACK_DEPTH)
    ok, msg = sb_eng.validate_stack_depth(current, adding=payload.adding, max_depth=cap)
    return {
        "stack_id": payload.stack_id,
        "current_layers": current,
        "adding": payload.adding,
        "projected_depth": current + payload.adding,
        "max_depth": cap,
        "allowed": ok,
        "message": msg,
    }


@router.post("/stacks/rebase-plan")
def stack_rebase_plan_endpoint(payload: StackRebasePlanRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Produce top-down rebase plan preserving Jujutsu Change-Ids."""
    if payload.stack_id:
        stack = _fetch_stack_or_404(db, payload.stack_id)
    else:
        stack = db.execute(select(DiffStack).order_by(DiffStack.created_at.asc())).scalars().first()
        if stack is None:
            return {"layer_count": 0, "restack_count": 0, "steps": []}
    layers = list(
        db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(StackLayer.layer_order.asc())).scalars().all()
    )
    plan = sb_eng.plan_stack_rebase_cascade(
        layers,
        new_base_sha=payload.new_base_sha or (layers[0].commit_sha if layers else "0" * 40),
        modified_layer_order=payload.modified_layer_order,
    )
    plan["stack_id"] = stack.id
    plan["stack_code"] = stack.stack_code
    return plan


@router.post("/stacks/split-preview")
def stack_split_preview_endpoint(payload: StackSplitPreviewRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Partition stack layers into compliant sub-stacks within MAX_STACK_DEPTH."""
    if payload.stack_id:
        stack = _fetch_stack_or_404(db, payload.stack_id)
    else:
        stack = db.execute(select(DiffStack).order_by(DiffStack.created_at.asc())).scalars().first()
        if stack is None:
            return {"chunk_count": 0, "chunks": []}
    layers = list(
        db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(StackLayer.layer_order.asc())).scalars().all()
    )
    chunks = sb_eng.recommend_stack_splits(layers, max_depth=payload.max_depth)
    return {"stack_id": stack.id, "total_layers": len(layers), "chunk_count": len(chunks), "chunks": chunks}


@router.post("/lock-verify")
def verify_lock_token_endpoint(payload: QueueLockVerifyRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Verify optimistic concurrency token against live MergeQueueItem state."""
    if payload.item_id:
        item = db.get(MergeQueueItem, payload.item_id)
        if item is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MergeQueueItem '{payload.item_id}' not found")
    else:
        item = db.execute(select(MergeQueueItem).order_by(MergeQueueItem.enqueued_at.asc())).scalars().first()
        if item is None:
            return {"valid": False, "reason": "no_queue_items"}
    current = sb_eng.compute_queue_lock_token(item)
    matched = sb_eng.verify_queue_lock_token(item, payload.lock_token)
    return {
        "item_id": item.id,
        "valid": matched,
        "supplied_token_provided": bool(payload.lock_token),
        "current_status": item.status,
        "expected_hint": current[:6] + "..." if not matched else current,
    }


@router.get("/stacks/{stack_id}/health")
def get_stack_health(stack_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Inspect single DiffStack compliance, CI readiness, and rebase cascade."""
    stack = _fetch_stack_or_404(db, stack_id)
    return sb_eng.build_stack_health_report(db, stack)


@router.get("/batches/{batch_id}/detail")
def get_batch_detail(batch_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return MergeBatch with ordered queue items and linked BisectRun traces."""
    batch = _fetch_batch_or_404(db, batch_id)
    items = list(
        db.execute(select(MergeQueueItem).where(MergeQueueItem.batch_id == batch.id).order_by(MergeQueueItem.position.asc())).scalars().all()
    )
    bisects = list(
        db.execute(select(BisectRun).where(BisectRun.batch_id == batch.id).order_by(desc(BisectRun.created_at))).scalars().all()
    )
    return {
        "batch": {
            "id": batch.id,
            "batch_code": batch.batch_code,
            "target_branch": batch.target_branch,
            "status": batch.status,
            "base_sha": batch.base_sha,
            "speculative_sha": batch.speculative_sha,
            "item_count": batch.item_count,
            "bisect_depth": batch.bisect_depth,
            "failure_summary": batch.failure_summary,
        },
        "items": [
            {
                "id": it.id,
                "trail_id": it.trail_id,
                "stack_id": it.stack_id,
                "position": it.position,
                "priority": it.priority,
                "status": it.status,
                "is_culprit": it.is_culprit,
                "lock_token": sb_eng.compute_queue_lock_token(it),
            }
            for it in items
        ],
        "bisect_runs": [
            {
                "id": b.id,
                "bisect_code": b.bisect_code,
                "status": b.status,
                "iterations": b.iterations,
                "culprit_item_id": b.culprit_item_id,
                "steps": b.steps_json,
                "summary": b.summary,
            }
            for b in bisects
        ],
    }


@router.get("/items/{item_id}/transitions")
def get_queue_item_transitions(item_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return allowed FSM transitions and fresh optimistic lock token for a queue item."""
    item = db.get(MergeQueueItem, item_id)
    if item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MergeQueueItem '{item_id}' not found")
    allowed = sorted(sb_eng.QUEUE_ITEM_FSM.get(item.status, frozenset()))
    return {
        "item_id": item.id,
        "current_status": item.status,
        "allowed_next_statuses": allowed,
        "lock_token": sb_eng.compute_queue_lock_token(item),
    }


@router.get("/throughput/recommendations")
def throughput_recommendations(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compare batch sizes 1, 2, 4, and 8 to recommend optimal speculative merge batching."""
    repo = _resolve_repo_or_404(db, repo_id)
    if repo is None:
        return {"repo_id": None, "recommended_batch_size": 4, "comparisons": []}
    comparisons = [
        sb_eng.simulate_queue_throughput(db, repo.id, batch_size=bs)
        for bs in (1, 2, 4, 8)
    ]
    best = max(comparisons, key=lambda c: c["estimated_savings_pct"]) if comparisons else {"batch_size": 4}
    return {
        "repo_id": repo.id,
        "recommended_batch_size": best["batch_size"],
        "comparisons": [
            {
                "batch_size": c["batch_size"],
                "naive_ci_minutes": c["naive_ci_minutes"],
                "speculative_ci_minutes": c["speculative_ci_minutes"],
                "estimated_savings_pct": c["estimated_savings_pct"],
                "expected_bisections": c["expected_bisections"],
            }
            for c in comparisons
        ],
    }


@router.get("/bisect/complexity-guide")
def bisect_complexity_guide(
    max_batch: int = Query(default=32, ge=2, le=128),
) -> dict[str, Any]:
    """Emit worst-case binary bisection steps and CI savings table for batch sizes."""
    import math

    rows = []
    size = 1
    while size <= max_batch:
        steps = 0 if size <= 1 else math.ceil(math.log2(size))
        rows.append(
            {
                "batch_size": size,
                "linear_worst_case_runs": size,
                "binary_bisect_worst_case_runs": steps,
                "reduction_factor": round(size / max(1, steps), 2) if steps else 1.0,
            }
        )
        size *= 2
    return {"max_batch_evaluated": max_batch, "schedule": rows}


@router.get("/positions/preview")
def preview_queue_ordering(
    repo_id: str | None = Query(default=None),
    target_branch: str = Query(default="main"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Preview deterministic priority-then-FIFO ordering of waiting MergeQueueItems."""
    repo = _resolve_repo_or_404(db, repo_id)
    if repo is None:
        return {"repo_id": None, "target_branch": target_branch, "items": []}
    rows = list(
        db.execute(
            select(MergeQueueItem).where(
                MergeQueueItem.repo_id == repo.id,
                MergeQueueItem.target_branch == target_branch,
                MergeQueueItem.status.in_(("waiting", "batched")),
            )
        ).scalars().all()
    )
    rows.sort(key=lambda it: (it.priority, it.position, it.enqueued_at.isoformat() if it.enqueued_at else ""))
    return {
        "repo_id": repo.id,
        "target_branch": target_branch,
        "count": len(rows),
        "items": [
            {
                "slot": idx,
                "item_id": it.id,
                "priority": it.priority,
                "position": it.position,
                "status": it.status,
                "trail_id": it.trail_id,
                "stack_id": it.stack_id,
                "lock_token": sb_eng.compute_queue_lock_token(it),
            }
            for idx, it in enumerate(rows, start=1)
        ],
    }


@router.get("/change-ids/lineage")
def list_change_id_lineage(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return Jujutsu-style Change-Id rewrite histories ordered by churn descending."""
    stmt = select(ChangeIdRecord)
    if repo_id:
        _resolve_repo_or_404(db, repo_id)
        stmt = stmt.where(ChangeIdRecord.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(ChangeIdRecord.rewrite_count)).limit(limit)).scalars().all())
    return {
        "count": len(rows),
        "items": [
            {
                "id": rec.id,
                "change_id": rec.change_id,
                "current_sha": rec.current_sha,
                "parent_change_id": rec.parent_change_id,
                "rewrite_count": rec.rewrite_count,
                "is_divergent": rec.is_divergent,
                "previous_sha_count": len(rec.previous_shas_json or []),
                "description": rec.description,
            }
            for rec in rows
        ],
    }
