"""API v1 router for DiffStack lifecycle management enforcing hard MAX_STACK_DEPTH = 5."""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_change_id, generate_code
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers.git_mappers import ensure_repo_or_404, ensure_user_or_none
from anvilgit_base.api.v1.mappers.queue_ci_mappers import map_diff_stack, map_stack_layer
from anvilgit_base.api.v1.mappers.security_mappers import record_chain_audit_entry
from anvilgit_base.api.v1.schemas.queue_ci import (
    MAX_STACK_DEPTH,
    STACK_TRANSITIONS,
    DiffStackCreate,
    DiffStackUpdate,
    StackLayerCreate,
    StackStatus,
    validate_stack_depth,
)
from anvilgit_base.db.models import AuditLog, DiffStack, MergeQueueItem, StackLayer
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/stacks", tags=["stacks"])


def _load_stack_row(db: Session, stack_id: str) -> DiffStack:
    row = db.execute(select(DiffStack).where(DiffStack.id == stack_id)).scalars().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"DiffStack '{stack_id}' not found")
    return row


def _guard_depth_limit(depth: int, max_depth: int) -> None:
    if max_depth > MAX_STACK_DEPTH or max_depth < 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"max_depth={max_depth} violates hard limit MAX_STACK_DEPTH={MAX_STACK_DEPTH}",
        )
    if not validate_stack_depth(depth, max_depth):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"stack depth={depth} exceeds permitted ceiling {max_depth} (hard cap {MAX_STACK_DEPTH})",
        )


def _check_stack_fsm(current: str, target: str) -> None:
    if current == target:
        return
    allowed = STACK_TRANSITIONS.get(current, frozenset())
    if target not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Stack transition '{current}' -> '{target}' is invalid; allowed={sorted(allowed)}",
        )


def _stack_csv_rows(rows: list[DiffStack]) -> list[dict[str, Any]]:
    return [
        {
            "id": s.id,
            "repo_id": s.repo_id,
            "stack_code": s.stack_code,
            "title": s.title,
            "base_branch": s.base_branch,
            "depth": s.depth,
            "max_depth": s.max_depth,
            "status": s.status,
            "auto_rebase": s.auto_rebase,
        }
        for s in rows
    ]


@router.get("")
def list_diff_stacks(
    repo_id: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    base_branch: str | None = Query(default=None),
    auto_rebase: bool | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List stacked diffs filterable by repository, lifecycle status, base branch, or auto-rebase."""
    stmt = select(DiffStack).order_by(desc(DiffStack.updated_at))
    if repo_id:
        stmt = stmt.where(DiffStack.repo_id == repo_id)
    if status_filter:
        stmt = stmt.where(DiffStack.status == status_filter.strip().lower())
    if base_branch:
        stmt = stmt.where(DiffStack.base_branch == base_branch.strip())
    if auto_rebase is not None:
        stmt = stmt.where(DiffStack.auto_rebase.is_(auto_rebase))
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_diff_stack(s) for s in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def create_diff_stack(
    payload: DiffStackCreate = Body(default_factory=DiffStackCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Create a stacked diff while enforcing hard MAX_STACK_DEPTH = 5 and FK existence."""
    repo = ensure_repo_or_404(db, payload.repo_id)
    owner = ensure_user_or_none(db, payload.owner_id)
    _guard_depth_limit(payload.depth, payload.max_depth)
    code = (payload.stack_code or generate_code("STK", seed=secrets.token_hex(4))).strip()
    collision = (
        db.execute(select(DiffStack).where(DiffStack.repo_id == repo.id, DiffStack.stack_code == code))
        .scalars()
        .first()
    )
    if collision is not None:
        code = generate_code("STK", seed=f"{code}-{secrets.token_hex(3)}")
    stack = DiffStack(
        repo_id=repo.id,
        stack_code=code,
        title=(payload.title or f"Stack {code}").strip(),
        base_branch=(payload.base_branch or repo.default_branch).strip(),
        depth=payload.depth,
        max_depth=min(payload.max_depth, MAX_STACK_DEPTH),
        status=payload.status.value,
        auto_rebase=payload.auto_rebase,
        owner_id=owner.id if owner else None,
    )
    db.add(stack)
    db.flush()
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="stack.created",
        resource_type="diff_stack",
        resource_id=stack.id,
        payload={"stack_code": stack.stack_code, "depth": stack.depth, "max_depth": stack.max_depth},
    )
    db.commit()
    db.refresh(stack)
    return map_diff_stack(stack, layer_count=0)


@router.get("/stats")
def get_diff_stack_stats(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate stack counts, average depth, saturation rate, and status breakdown."""
    stmt = select(DiffStack)
    if repo_id:
        stmt = stmt.where(DiffStack.repo_id == repo_id)
    stacks = list(db.execute(stmt).scalars().all())
    by_status: dict[str, int] = {}
    at_max = 0
    for st in stacks:
        by_status[st.status] = by_status.get(st.status, 0) + 1
        if st.depth >= min(st.max_depth, MAX_STACK_DEPTH):
            at_max += 1
    avg_depth = round(sum(s.depth for s in stacks) / len(stacks), 2) if stacks else 0.0
    return {
        "total_stacks": len(stacks),
        "hard_max_depth": MAX_STACK_DEPTH,
        "average_depth": avg_depth,
        "stacks_at_ceiling": at_max,
        "auto_rebase_enabled": sum(1 for s in stacks if s.auto_rebase),
        "by_status": by_status,
    }


@router.get("/export", response_model=None)
def export_diff_stacks(
    fmt: str = Query(default="json", alias="format"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export diff stacks as JSON or formula-neutralized CSV."""
    rows = list(db.execute(select(DiffStack).order_by(desc(DiffStack.created_at))).scalars().all())
    if fmt.lower() == "csv":
        data = rows_to_csv_bytes(_stack_csv_rows(rows))
        fname = sanitize_export_filename("diff_stacks.csv")
        return Response(
            content=data,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"format": "json", "count": len(rows), "items": [map_diff_stack(r) for r in rows]}


@router.get("/export.csv")
def export_diff_stacks_csv(db: Session = Depends(get_db)) -> Response:
    """Download stacked diff inventory as OWASP-safe CSV."""
    rows = list(db.execute(select(DiffStack).order_by(DiffStack.stack_code.asc())).scalars().all())
    blob = rows_to_csv_bytes(_stack_csv_rows(rows))
    return Response(
        content=blob,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="stacks_export.csv"'},
    )


@router.get("/policy")
def get_stack_depth_policy() -> dict[str, Any]:
    """Return authoritative stack depth ceiling and FSM transition table."""
    return {
        "max_stack_depth": MAX_STACK_DEPTH,
        "transitions": {k: sorted(v) for k, v in STACK_TRANSITIONS.items()},
        "auto_rebase_supported": True,
    }


@router.get("/active")
def list_active_stacks(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return stacks currently active or executing CI checks."""
    rows = list(
        db.execute(
            select(DiffStack)
            .where(DiffStack.status.in_(["active", "ci_running"]))
            .order_by(desc(DiffStack.updated_at))
        )
        .scalars()
        .all()
    )
    return {"count": len(rows), "items": [map_diff_stack(r) for r in rows]}


@router.get("/queued")
def list_queued_stacks(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return stacks enqueued for landing in the speculative merge queue."""
    rows = list(
        db.execute(select(DiffStack).where(DiffStack.status == StackStatus.QUEUED.value)).scalars().all()
    )
    return {"queued_count": len(rows), "items": [map_diff_stack(r) for r in rows]}


@router.get("/merged")
def list_merged_stacks(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return historical stacks that landed cleanly on target branches."""
    rows = list(
        db.execute(
            select(DiffStack)
            .where(DiffStack.status == StackStatus.MERGED.value)
            .order_by(desc(DiffStack.updated_at))
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {"merged_count": len(rows), "items": [map_diff_stack(r) for r in rows]}


@router.get("/auto-rebase")
def list_auto_rebase_stacks(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List stacks opted into cascading automatic rebase propagation."""
    rows = list(db.execute(select(DiffStack).where(DiffStack.auto_rebase.is_(True))).scalars().all())
    return {"count": len(rows), "items": [map_diff_stack(r) for r in rows]}


@router.get("/by-branch")
def aggregate_stacks_by_base_branch(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Group stack counts by target base branch name."""
    stacks = list(db.execute(select(DiffStack)).scalars().all())
    grouped: dict[str, int] = {}
    for row in stacks:
        grouped[row.base_branch] = grouped.get(row.base_branch, 0) + 1
    return {"by_base_branch": grouped, "total_branches": len(grouped)}


@router.post("/validate-depth")
def validate_proposed_stack_depth(body: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Check whether proposed depth and max_depth comply with MAX_STACK_DEPTH = 5."""
    depth = int(body.get("depth", 1))
    max_depth = int(body.get("max_depth", MAX_STACK_DEPTH))
    valid = (1 <= max_depth <= MAX_STACK_DEPTH) and validate_stack_depth(depth, max_depth)
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Proposed depth={depth}, max_depth={max_depth} exceeds MAX_STACK_DEPTH={MAX_STACK_DEPTH}",
        )
    return {"valid": True, "depth": depth, "max_depth": max_depth, "remaining_layers": max_depth - depth}


@router.post("/simulate-land")
def simulate_stack_landing(body: dict[str, Any] = Body(default_factory=dict), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Simulate bottom-to-top landing order across requested stack IDs."""
    stack_ids = [str(s) for s in body.get("stack_ids", []) if str(s).strip()]
    rows = (
        list(db.execute(select(DiffStack).where(DiffStack.id.in_(stack_ids))).scalars().all())
        if stack_ids
        else list(db.execute(select(DiffStack).where(DiffStack.status.in_(["active", "queued"]))).scalars().all())
    )
    plan: list[dict[str, Any]] = []
    for st in rows:
        layers = list(
            db.execute(
                select(StackLayer).where(StackLayer.stack_id == st.id).order_by(asc(StackLayer.layer_order))
            )
            .scalars()
            .all()
        )
        ready = all(ly.ci_status in {"passed", "ok"} and ly.gate_status in {"pass", "waived"} for ly in layers)
        plan.append(
            {
                "stack_id": st.id,
                "stack_code": st.stack_code,
                "layer_count": len(layers),
                "ready_to_land": ready if layers else st.status == "queued",
                "landing_order": [ly.branch_name for ly in layers],
            }
        )
    return {"simulated_stacks": len(plan), "plan": plan}


@router.post("/bulk-status")
def bulk_transition_stacks(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Apply FSM-guarded status transitions across multiple stacks."""
    target = str(body.get("status", "active")).strip().lower()
    ids = [str(i) for i in body.get("stack_ids", []) if str(i).strip()]
    rows = list(db.execute(select(DiffStack).where(DiffStack.id.in_(ids))).scalars().all()) if ids else []
    moved: list[str] = []
    rejected: list[dict[str, str]] = []
    for row in rows:
        allowed = STACK_TRANSITIONS.get(row.status, frozenset())
        if row.status != target and target not in allowed:
            rejected.append({"id": row.id, "from": row.status, "to": target})
            continue
        row.status = target
        moved.append(row.id)
    db.commit()
    return {"target_status": target, "updated_ids": moved, "rejected": rejected}


@router.get("/{stack_id}")
def get_diff_stack_detail(stack_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch single DiffStack enriched with ordered layer records."""
    stack = _load_stack_row(db, stack_id)
    layers = list(
        db.execute(
            select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(asc(StackLayer.layer_order))
        )
        .scalars()
        .all()
    )
    payload = map_diff_stack(stack, layer_count=len(layers))
    payload["layers"] = [map_stack_layer(ly) for ly in layers]
    return payload


@router.patch("/{stack_id}")
def update_diff_stack(
    stack_id: str,
    payload: DiffStackUpdate = Body(default_factory=DiffStackUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update stack metadata while guarding MAX_STACK_DEPTH = 5 and FSM transitions."""
    stack = _load_stack_row(db, stack_id)
    changed = payload.model_fields_set
    new_max = payload.max_depth if ("max_depth" in changed and payload.max_depth is not None) else stack.max_depth
    new_depth = payload.depth if ("depth" in changed and payload.depth is not None) else stack.depth
    if "max_depth" in changed or "depth" in changed:
        _guard_depth_limit(new_depth, new_max)
        stack.depth = new_depth
        stack.max_depth = new_max
    if "status" in changed and payload.status is not None:
        _check_stack_fsm(stack.status, payload.status.value)
        stack.status = payload.status.value
    if "title" in changed and payload.title is not None:
        stack.title = payload.title.strip()
    if "base_branch" in changed and payload.base_branch is not None:
        stack.base_branch = payload.base_branch.strip()
    if "auto_rebase" in changed and payload.auto_rebase is not None:
        stack.auto_rebase = payload.auto_rebase
    db.commit()
    db.refresh(stack)
    return map_diff_stack(stack)


@router.delete("/{stack_id}")
def delete_diff_stack(stack_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a DiffStack and its dependent layers."""
    stack = _load_stack_row(db, stack_id)
    repo = ensure_repo_or_404(db, stack.repo_id)
    code = stack.stack_code
    db.delete(stack)
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="stack.deleted",
        resource_type="diff_stack",
        resource_id=stack_id,
        payload={"stack_code": code},
    )
    db.commit()
    return {"deleted": True, "id": stack_id, "stack_code": code}


@router.get("/{stack_id}/layers")
def list_stack_layers_nested(stack_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """List layers belonging to a stack in bottom-to-top merge order."""
    stack = _load_stack_row(db, stack_id)
    layers = list(
        db.execute(
            select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(asc(StackLayer.layer_order))
        )
        .scalars()
        .all()
    )
    return {
        "stack_id": stack.id,
        "max_depth": min(stack.max_depth, MAX_STACK_DEPTH),
        "count": len(layers),
        "items": [map_stack_layer(ly) for ly in layers],
    }


@router.get("/{stack_id}/health")
def get_stack_readiness_health(stack_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Evaluate CI pass ratio and gate approval readiness across all stack layers."""
    stack = _load_stack_row(db, stack_id)
    layers = list(db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id)).scalars().all())
    total = len(layers)
    ci_passed = sum(1 for ly in layers if ly.ci_status in {"passed", "ok"})
    gates_ok = sum(1 for ly in layers if ly.gate_status in {"pass", "waived"})
    return {
        "stack_id": stack.id,
        "status": stack.status,
        "layer_count": total,
        "ci_passed_count": ci_passed,
        "gates_approved_count": gates_ok,
        "all_ready": total > 0 and ci_passed == total and gates_ok == total,
    }


@router.get("/{stack_id}/audit-events")
def get_stack_audit_events(stack_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch tamper-evident audit records for a given stack."""
    _load_stack_row(db, stack_id)
    logs = list(
        db.execute(
            select(AuditLog)
            .where(AuditLog.resource_type == "diff_stack", AuditLog.resource_id == stack_id)
            .order_by(desc(AuditLog.sequence))
            .limit(40)
        )
        .scalars()
        .all()
    )
    return {"stack_id": stack_id, "events": [{"action": a.action, "seq": a.sequence, "hash": a.entry_hash} for a in logs]}


@router.post("/{stack_id}/transition")
def transition_diff_stack_status(
    stack_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Transition DiffStack status through STACK_TRANSITIONS FSM."""
    stack = _load_stack_row(db, stack_id)
    target = str(body.get("target_status", "")).strip().lower()
    if target not in STACK_TRANSITIONS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown stack status '{target}'")
    previous = stack.status
    _check_stack_fsm(previous, target)
    stack.status = target
    repo = ensure_repo_or_404(db, stack.repo_id)
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="stack.transitioned",
        resource_type="diff_stack",
        resource_id=stack.id,
        payload={"from": previous, "to": target},
    )
    db.commit()
    db.refresh(stack)
    return map_diff_stack(stack)


@router.post("/{stack_id}/add-layer", status_code=status.HTTP_201_CREATED)
def add_layer_to_stack(
    stack_id: str,
    payload: StackLayerCreate = Body(default_factory=StackLayerCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Append a new StackLayer while rejecting additions beyond MAX_STACK_DEPTH = 5 (HTTP 400)."""
    stack = _load_stack_row(db, stack_id)
    existing = list(
        db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(asc(StackLayer.layer_order)))
        .scalars()
        .all()
    )
    cap = min(stack.max_depth, MAX_STACK_DEPTH)
    if len(existing) >= cap:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Cannot exceed stack depth limit of {cap} layers (MAX_STACK_DEPTH={MAX_STACK_DEPTH})",
        )
    next_order = payload.layer_order if payload.layer_order is not None else (len(existing) + 1)
    if next_order > cap:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"layer_order {next_order} exceeds stack cap {cap}",
        )
    layer = StackLayer(
        stack_id=stack.id,
        trail_id=payload.trail_id,
        layer_order=next_order,
        branch_name=payload.branch_name or f"stack/{stack.stack_code.lower()}-l{next_order}",
        commit_sha=payload.commit_sha or secrets.token_hex(20),
        change_id=payload.change_id or generate_change_id(),
        title=payload.title or f"Layer {next_order}",
        ci_status=payload.ci_status,
        gate_status=payload.gate_status,
    )
    db.add(layer)
    stack.depth = max(stack.depth, len(existing) + 1)
    db.commit()
    db.refresh(layer)
    return map_stack_layer(layer)


@router.post("/{stack_id}/rebase")
def simulate_stack_cascade_rebase(stack_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Propagate synthetic rebased commit SHAs bottom-to-top through stack layers."""
    stack = _load_stack_row(db, stack_id)
    layers = list(
        db.execute(
            select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(asc(StackLayer.layer_order))
        )
        .scalars()
        .all()
    )
    rebased: list[dict[str, str]] = []
    for ly in layers:
        old_sha = ly.commit_sha
        ly.commit_sha = secrets.token_hex(20)
        rebased.append({"layer_id": ly.id, "old_sha": old_sha, "new_sha": ly.commit_sha})
    db.commit()
    return {"stack_id": stack.id, "rebased_layers": len(rebased), "details": rebased}


@router.post("/{stack_id}/enqueue")
def enqueue_stack_to_merge_queue(stack_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Promote an active stack into queued state and create a MergeQueueItem entry."""
    stack = _load_stack_row(db, stack_id)
    if stack.status == "draft":
        stack.status = "active"
    _check_stack_fsm(stack.status, "queued")
    stack.status = "queued"
    q_item = MergeQueueItem(
        repo_id=stack.repo_id,
        stack_id=stack.id,
        target_branch=stack.base_branch,
        priority=100,
        position=1,
        status="waiting",
    )
    db.add(q_item)
    db.commit()
    db.refresh(q_item)
    return {"stack_id": stack.id, "stack_status": stack.status, "queue_item_id": q_item.id}


@router.post("/{stack_id}/abandon")
def abandon_diff_stack(stack_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Mark a non-merged DiffStack as abandoned."""
    stack = _load_stack_row(db, stack_id)
    _check_stack_fsm(stack.status, StackStatus.ABANDONED.value)
    stack.status = StackStatus.ABANDONED.value
    db.commit()
    db.refresh(stack)
    return map_diff_stack(stack)
