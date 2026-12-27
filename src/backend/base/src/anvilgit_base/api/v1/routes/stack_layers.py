"""Stack layers router enforcing MAX_STACK_DEPTH=5, atomic reordering, cascade readiness, and rebase propagation."""

from __future__ import annotations

import hashlib
import secrets
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_change_id, generate_code
from anvilgit_base.api.utils.engines.stack_bisect_engine import (
    build_stack_health_report,
    plan_stack_rebase_cascade,
    recommend_stack_splits,
)
from anvilgit_base.api.utils.exports import (
    rows_to_csv_bytes,
    rows_to_jsonl_bytes,
    sanitize_export_filename,
)
from anvilgit_base.api.utils.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, paginate_query
from anvilgit_base.api.v1.mappers.git_mappers import ensure_repo_or_404
from anvilgit_base.api.v1.mappers.queue_ci_mappers import ensure_stack_or_404, map_stack_layer
from anvilgit_base.api.v1.mappers.security_mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.trail_mappers import ensure_trail_or_404
from anvilgit_base.api.v1.schemas.queue_ci import (
    MAX_STACK_DEPTH,
    StackLayerCreate,
    StackLayerUpdate,
)
from anvilgit_base.db.models import AuditLog, DiffStack, Repository, StackLayer
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/stack-layers", tags=["stack-layers"])

VALID_CI_STATES: frozenset[str] = frozenset({"pending", "queued", "running", "passed", "ok", "failed", "cancelled", "skipped"})
VALID_GATE_STATES: frozenset[str] = frozenset({"pending", "pass", "warn", "fail", "waived"})
_LAYER_CSV_COLS = ("id", "stack_id", "trail_id", "layer_order", "branch_name", "commit_sha", "change_id", "title", "ci_status", "gate_status", "created_at")


class LayerReorderPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    stack_id: str
    ordered_layer_ids: list[str] = Field(min_length=1, max_length=MAX_STACK_DEPTH)


class LayerSwapPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    first_layer_id: str
    second_layer_id: str


class PropagateRebasePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    stack_id: str
    new_base_sha: str = Field(min_length=7, max_length=64)
    from_layer_order: int = Field(default=1, ge=1, le=MAX_STACK_DEPTH)
    apply_changes: bool = True


class BulkGateUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    layer_ids: list[str] = Field(min_length=1, max_length=100)
    gate_status: Literal["pending", "pass", "warn", "fail", "waived"]
    enforce_cascade: bool = False


class BulkCiUpdatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    layer_ids: list[str] = Field(min_length=1, max_length=100)
    ci_status: Literal["pending", "queued", "running", "passed", "ok", "failed", "cancelled", "skipped"]


class GatePromotePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    gate_status: Literal["pending", "pass", "warn", "fail", "waived"] = "pass"
    override_lower_layers: bool = False


class RecordCiPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    ci_status: Literal["pending", "queued", "running", "passed", "ok", "failed", "cancelled", "skipped"]
    commit_sha: str | None = Field(default=None, max_length=64)


class LinkTrailPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trail_id: str | None = None
    sync_metadata: bool = True


class SplitPlanPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    stack_id: str
    max_depth: int = Field(default=MAX_STACK_DEPTH, ge=1, le=MAX_STACK_DEPTH)


def _fetch_layer_or_404(db: Session, layer_id: str) -> StackLayer:
    layer = db.execute(select(StackLayer).where(StackLayer.id == layer_id)).scalars().first()
    if layer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"StackLayer '{layer_id}' not found")
    return layer


def _stack_org_id(db: Session, stack_id: str) -> str | None:
    return db.execute(
        select(Repository.org_id).join(DiffStack, DiffStack.repo_id == Repository.id).where(DiffStack.id == stack_id)
    ).scalars().first()


def _compute_stack_cascade_map(layers: list[StackLayer]) -> dict[str, dict[str, Any]]:
    ordered = sorted(layers, key=lambda lyr: lyr.layer_order)
    cascade: dict[str, dict[str, Any]] = {}
    upstream_ok = True
    blocker_order: int | None = None
    for lyr in ordered:
        own_ready = lyr.ci_status in {"passed", "ok"} and lyr.gate_status in {"pass", "waived"}
        if not own_ready and blocker_order is None:
            blocker_order = lyr.layer_order
        effective_ready = upstream_ok and own_ready
        cascade[lyr.id] = {
            "own_ready": own_ready,
            "upstream_ready": upstream_ok,
            "cascade_ready": effective_ready,
            "blocked_by_layer_order": None if effective_ready else (blocker_order if not upstream_ok else lyr.layer_order),
        }
        upstream_ok = upstream_ok and own_ready
    return cascade


def _pick_auto_stack_and_order(db: Session) -> tuple[DiffStack, int]:
    stacks = list(db.execute(select(DiffStack).order_by(asc(DiffStack.created_at))).scalars().all())
    for st in stacks:
        existing_orders = {
            lyr.layer_order
            for lyr in db.execute(select(StackLayer).where(StackLayer.stack_id == st.id)).scalars().all()
        }
        cap = min(st.max_depth or MAX_STACK_DEPTH, MAX_STACK_DEPTH)
        for slot in range(1, cap + 1):
            if slot not in existing_orders:
                return st, slot
    repo = ensure_repo_or_404(db, None)
    code = generate_code("STK", seed=secrets.token_hex(4))
    fresh = DiffStack(repo_id=repo.id, stack_code=code, title=f"Auto Stack {code}", base_branch=repo.default_branch, depth=1, max_depth=MAX_STACK_DEPTH, status="active")
    db.add(fresh)
    db.flush()
    return fresh, 1


def _sync_stack_depth(db: Session, stack_id: str) -> int:
    stack = db.execute(select(DiffStack).where(DiffStack.id == stack_id)).scalars().first()
    count = len(list(db.execute(select(StackLayer.id).where(StackLayer.stack_id == stack_id)).scalars().all()))
    if stack is not None:
        stack.depth = max(1, count)
    return count


def _serialize_layer_csv(rows: list[StackLayer]) -> list[dict[str, Any]]:
    return [
        {"id": lyr.id, "stack_id": lyr.stack_id, "trail_id": lyr.trail_id or "", "layer_order": lyr.layer_order, "branch_name": lyr.branch_name, "commit_sha": lyr.commit_sha, "change_id": lyr.change_id, "title": lyr.title, "ci_status": lyr.ci_status, "gate_status": lyr.gate_status, "created_at": lyr.created_at.isoformat() if lyr.created_at else ""}
        for lyr in rows
    ]


@router.get("")
def list_stack_layers(
    stack_id: str | None = Query(default=None),
    trail_id: str | None = Query(default=None),
    ci_status: str | None = Query(default=None),
    gate_status: str | None = Query(default=None),
    change_id: str | None = Query(default=None),
    ready_only: bool = Query(default=False),
    q: str | None = Query(default=None),
    sort: Literal["order_asc", "order_desc", "created_desc"] = Query(default="order_asc"),
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(StackLayer)
    if stack_id:
        stmt = stmt.where(StackLayer.stack_id == stack_id)
    if trail_id:
        stmt = stmt.where(StackLayer.trail_id == trail_id)
    if ci_status:
        stmt = stmt.where(StackLayer.ci_status == ci_status)
    if gate_status:
        stmt = stmt.where(StackLayer.gate_status == gate_status)
    if change_id:
        stmt = stmt.where(StackLayer.change_id.ilike(f"%{change_id.strip()}%"))
    if ready_only:
        stmt = stmt.where(StackLayer.ci_status.in_(["passed", "ok"]), StackLayer.gate_status.in_(["pass", "waived"]))
    if q:
        pat = f"%{q.strip()}%"
        stmt = stmt.where(or_(StackLayer.title.ilike(pat), StackLayer.branch_name.ilike(pat), StackLayer.change_id.ilike(pat)))
    order_clause = {"order_asc": asc(StackLayer.layer_order), "order_desc": desc(StackLayer.layer_order), "created_desc": desc(StackLayer.created_at)}.get(sort, asc(StackLayer.layer_order))
    page = paginate_query(db, stmt.order_by(order_clause, asc(StackLayer.stack_id)), limit=limit, offset=offset)
    data = page.to_dict(map_stack_layer)
    data["max_stack_depth"] = MAX_STACK_DEPTH
    return data


@router.post("", status_code=status.HTTP_201_CREATED)
def create_stack_layer(
    payload: StackLayerCreate = Body(default_factory=StackLayerCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    if payload.ci_status not in VALID_CI_STATES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid ci_status '{payload.ci_status}'")
    if payload.gate_status not in VALID_GATE_STATES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid gate_status '{payload.gate_status}'")
    trail = ensure_trail_or_404(db, payload.trail_id) if payload.trail_id else None
    if payload.stack_id:
        stack = ensure_stack_or_404(db, payload.stack_id)
        existing = list(db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id)).scalars().all())
        taken_orders = {lyr.layer_order for lyr in existing}
        cap = min(stack.max_depth or MAX_STACK_DEPTH, MAX_STACK_DEPTH)
        if payload.layer_order is not None:
            if payload.layer_order > MAX_STACK_DEPTH or payload.layer_order > cap:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"layer_order {payload.layer_order} exceeds stack cap {cap} (hard max {MAX_STACK_DEPTH})")
            if payload.layer_order in taken_orders:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"layer_order {payload.layer_order} already exists on stack '{stack.id}'")
            order = payload.layer_order
        else:
            free = [slot for slot in range(1, cap + 1) if slot not in taken_orders]
            if not free:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Stack '{stack.id}' reached MAX_STACK_DEPTH={cap}; split into a chained stack")
            order = free[0]
    else:
        stack, order = _pick_auto_stack_and_order(db)
        if payload.layer_order is not None:
            if payload.layer_order > MAX_STACK_DEPTH:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"layer_order cannot exceed MAX_STACK_DEPTH={MAX_STACK_DEPTH}")
            collision = db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id, StackLayer.layer_order == payload.layer_order)).scalars().first()
            if collision is None:
                order = payload.layer_order
    suffix = secrets.token_hex(3)
    change_id = (payload.change_id or (trail.change_id if trail and trail.change_id else None) or generate_change_id(suffix))[:32]
    layer = StackLayer(stack_id=stack.id, trail_id=trail.id if trail else None, layer_order=order, branch_name=(payload.branch_name or f"stack/{stack.stack_code.lower()}/l{order}-{suffix}")[:180], commit_sha=(payload.commit_sha or (trail.head_sha if trail else "") or hashlib.sha1(suffix.encode("utf-8"), usedforsecurity=False).hexdigest())[:64], change_id=change_id, title=(payload.title or f"Layer {order} ({suffix})")[:200], ci_status=payload.ci_status, gate_status=payload.gate_status)
    db.add(layer)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Duplicate layer_order in stack") from exc
    depth_now = _sync_stack_depth(db, stack.id)
    record_chain_audit_entry(db, org_id=_stack_org_id(db, stack.id), action="stack_layer.create", resource_type="stack_layer", resource_id=layer.id, payload={"stack_id": stack.id, "layer_order": order, "change_id": layer.change_id, "depth": depth_now})
    db.commit()
    db.refresh(layer)
    return map_stack_layer(layer)


@router.get("/stats")
def get_stack_layer_stats(
    stack_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(StackLayer)
    if stack_id:
        ensure_stack_or_404(db, stack_id)
        stmt = stmt.where(StackLayer.stack_id == stack_id)
    layers = list(db.execute(stmt).scalars().all())
    by_order: Counter[int] = Counter(lyr.layer_order for lyr in layers)
    by_ci: Counter[str] = Counter(lyr.ci_status for lyr in layers)
    by_gate: Counter[str] = Counter(lyr.gate_status for lyr in layers)
    ready_count = sum(1 for lyr in layers if lyr.ci_status in {"passed", "ok"} and lyr.gate_status in {"pass", "waived"})
    linked_trails = sum(1 for lyr in layers if lyr.trail_id is not None)
    distinct_stacks = len({lyr.stack_id for lyr in layers})
    return {
        "hard_max_depth": MAX_STACK_DEPTH, "total_layers": len(layers), "distinct_stacks": distinct_stacks,
        "avg_layers_per_stack": round(len(layers) / distinct_stacks, 2) if distinct_stacks else 0.0,
        "ready_to_land_count": ready_count, "ready_ratio_pct": round((ready_count / len(layers)) * 100.0, 2) if layers else 0.0,
        "trail_linked_count": linked_trails, "depth_histogram": {str(slot): by_order.get(slot, 0) for slot in range(1, MAX_STACK_DEPTH + 1)},
        "ci_breakdown": dict(by_ci), "gate_breakdown": dict(by_gate),
    }


@router.get("/export", response_model=None)
def export_stack_layers(
    fmt: Literal["json", "jsonl", "csv"] = Query(default="json", alias="format"),
    stack_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    stmt = select(StackLayer)
    if stack_id:
        stmt = stmt.where(StackLayer.stack_id == stack_id)
    layers = list(db.execute(stmt.order_by(asc(StackLayer.stack_id), asc(StackLayer.layer_order)).limit(1000)).scalars().all())
    if fmt == "csv":
        fname = sanitize_export_filename(f"stack_layers_{stack_id or 'all'}.csv")
        return Response(content=rows_to_csv_bytes(_serialize_layer_csv(layers), fieldnames=_LAYER_CSV_COLS), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    if fmt == "jsonl":
        fname = sanitize_export_filename(f"stack_layers_{stack_id or 'all'}.jsonl", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(_serialize_layer_csv(layers)), media_type="application/x-ndjson; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return {"layer_count": len(layers), "max_depth": MAX_STACK_DEPTH, "items": [map_stack_layer(lyr) for lyr in layers]}


@router.get("/export.csv", response_model=None)
def export_stack_layers_csv(
    stack_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(StackLayer)
    if stack_id:
        stmt = stmt.where(StackLayer.stack_id == stack_id)
    layers = list(db.execute(stmt.order_by(asc(StackLayer.stack_id), asc(StackLayer.layer_order)).limit(2000)).scalars().all())
    body = rows_to_csv_bytes(_serialize_layer_csv(layers), fieldnames=_LAYER_CSV_COLS)
    safe = sanitize_export_filename(f"stack_layers_{stack_id or 'matrix'}.csv")
    return Response(content=body, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{safe}"'})


@router.get("/readiness-matrix")
def get_cascade_readiness_matrix(
    stack_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(StackLayer)
    if stack_id:
        ensure_stack_or_404(db, stack_id)
        stmt = stmt.where(StackLayer.stack_id == stack_id)
    grouped: dict[str, list[StackLayer]] = defaultdict(list)
    for lyr in db.execute(stmt.order_by(asc(StackLayer.layer_order))).scalars().all():
        grouped[lyr.stack_id].append(lyr)
    matrix: list[dict[str, Any]] = []
    for sid, items in sorted(grouped.items()):
        cascade = _compute_stack_cascade_map(items)
        ready_prefix = sum(1 for lyr in items if cascade[lyr.id]["cascade_ready"])
        matrix.append({"stack_id": sid, "layer_count": len(items), "ready_prefix_count": ready_prefix, "all_ready": ready_prefix == len(items) and bool(items), "layers": [{"id": lyr.id, "layer_order": lyr.layer_order, "branch_name": lyr.branch_name, "ci_status": lyr.ci_status, "gate_status": lyr.gate_status, **cascade[lyr.id]} for lyr in sorted(items, key=lambda x: x.layer_order)]})
    return {"stack_count": len(matrix), "stacks": matrix}


@router.get("/depth-audit")
def audit_stack_depths(db: Session = Depends(get_db)) -> dict[str, Any]:
    stacks = list(db.execute(select(DiffStack)).scalars().all())
    all_layers = list(db.execute(select(StackLayer).order_by(asc(StackLayer.layer_order))).scalars().all())
    by_stack: dict[str, list[StackLayer]] = defaultdict(list)
    for lyr in all_layers:
        by_stack[lyr.stack_id].append(lyr)
    findings: list[dict[str, Any]] = []
    for st in stacks:
        layers = by_stack.get(st.id, [])
        orders = [lyr.layer_order for lyr in layers]
        expected = list(range(1, len(layers) + 1))
        has_gap = orders != expected
        at_limit = len(layers) >= min(st.max_depth or MAX_STACK_DEPTH, MAX_STACK_DEPTH)
        over_limit = any(o > MAX_STACK_DEPTH for o in orders)
        if has_gap or at_limit or over_limit or st.depth != len(layers):
            findings.append({"stack_id": st.id, "stack_code": st.stack_code, "actual_count": len(layers), "recorded_depth": st.depth, "orders": orders, "has_gap": has_gap, "at_limit": at_limit, "over_hard_limit": over_limit})
    return {"audited_stacks": len(stacks), "flagged_count": len(findings), "findings": findings}


@router.get("/conflicts-preview")
def preview_layer_anomalies(
    stack_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(StackLayer)
    if stack_id:
        stmt = stmt.where(StackLayer.stack_id == stack_id)
    layers = list(db.execute(stmt).scalars().all())
    change_id_map: dict[str, list[str]] = defaultdict(list)
    branch_map: dict[str, list[str]] = defaultdict(list)
    missing_sha: list[str] = []
    for lyr in layers:
        change_id_map[lyr.change_id].append(lyr.id)
        branch_map[lyr.branch_name].append(lyr.id)
        if not lyr.commit_sha.strip():
            missing_sha.append(lyr.id)
    dup_change_ids = {k: v for k, v in change_id_map.items() if len(v) > 1}
    dup_branches = {k: v for k, v in branch_map.items() if len(v) > 1}
    return {"scanned_layers": len(layers), "duplicate_change_ids": dup_change_ids, "duplicate_branches": dup_branches, "missing_commit_sha_ids": missing_sha, "has_anomalies": bool(dup_change_ids or dup_branches or missing_sha)}


@router.post("/reorder")
def reorder_stack_layers(payload: LayerReorderPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    stack = ensure_stack_or_404(db, payload.stack_id)
    layers = list(
        db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(asc(StackLayer.layer_order))).scalars().all()
    )
    existing_ids = [lyr.id for lyr in layers]
    if len(set(payload.ordered_layer_ids)) != len(payload.ordered_layer_ids):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="ordered_layer_ids contains duplicates")
    if set(payload.ordered_layer_ids) != set(existing_ids):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="ordered_layer_ids must match the exact set of layers belonging to the stack",
        )
    if len(payload.ordered_layer_ids) > MAX_STACK_DEPTH:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Cannot exceed MAX_STACK_DEPTH={MAX_STACK_DEPTH}")
    by_id = {lyr.id: lyr for lyr in layers}
    for temp_idx, lid in enumerate(payload.ordered_layer_ids, start=100):
        by_id[lid].layer_order = temp_idx
    db.flush()
    for final_idx, lid in enumerate(payload.ordered_layer_ids, start=1):
        by_id[lid].layer_order = final_idx
    record_chain_audit_entry(db, org_id=_stack_org_id(db, stack.id), action="stack_layer.reorder", resource_type="diff_stack", resource_id=stack.id, payload={"ordered_layer_ids": payload.ordered_layer_ids})
    db.commit()
    refreshed = sorted(by_id.values(), key=lambda x: x.layer_order)
    return {"stack_id": stack.id, "layer_count": len(refreshed), "layers": [map_stack_layer(lyr) for lyr in refreshed]}


@router.post("/swap")
def swap_two_stack_layers(payload: LayerSwapPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    if payload.first_layer_id == payload.second_layer_id:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Cannot swap a layer with itself")
    first = _fetch_layer_or_404(db, payload.first_layer_id)
    second = _fetch_layer_or_404(db, payload.second_layer_id)
    if first.stack_id != second.stack_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Both layers must belong to the same DiffStack to swap orders",
        )
    orig_first, orig_second = first.layer_order, second.layer_order
    first.layer_order = 999
    db.flush()
    second.layer_order = orig_first
    db.flush()
    first.layer_order = orig_second
    record_chain_audit_entry(db, org_id=_stack_org_id(db, first.stack_id), action="stack_layer.swap", resource_type="diff_stack", resource_id=first.stack_id, payload={"first_id": first.id, "second_id": second.id, "swapped_orders": [orig_first, orig_second]})
    db.commit()
    db.refresh(first)
    db.refresh(second)
    return {"stack_id": first.stack_id, "first": map_stack_layer(first), "second": map_stack_layer(second)}


@router.post("/propagate-rebase")
def propagate_stack_rebase(payload: PropagateRebasePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    stack = ensure_stack_or_404(db, payload.stack_id)
    layers = list(
        db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(asc(StackLayer.layer_order))).scalars().all()
    )
    plan = plan_stack_rebase_cascade(
        layers,
        new_base_sha=payload.new_base_sha.strip(),
        modified_layer_order=payload.from_layer_order,
    )
    updated_count = 0
    if payload.apply_changes:
        by_id = {lyr.id: lyr for lyr in layers}
        for step in plan["steps"]:
            target = by_id.get(step["layer_id"])
            if target is not None:
                target.commit_sha = step["predicted_sha"]
                if target.ci_status in {"passed", "ok"}:
                    target.ci_status = "pending"
                updated_count += 1
        record_chain_audit_entry(db, org_id=_stack_org_id(db, stack.id), action="stack_layer.propagate_rebase", resource_type="diff_stack", resource_id=stack.id, payload={"new_base_sha": payload.new_base_sha, "updated_count": updated_count})
        db.commit()
    plan["applied"] = payload.apply_changes
    plan["updated_layers"] = updated_count
    plan["stack_id"] = stack.id
    return plan


@router.post("/bulk-gate-update")
def bulk_update_layer_gates(payload: BulkGateUpdatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(StackLayer).where(StackLayer.id.in_(payload.layer_ids))).scalars().all())
    found = {r.id: r for r in rows}
    missing = [lid for lid in payload.layer_ids if lid not in found]
    updated: list[str] = []
    skipped_blocked: list[str] = []
    for lid in payload.layer_ids:
        lyr = found.get(lid)
        if lyr is None:
            continue
        if payload.enforce_cascade and payload.gate_status in {"pass", "waived"}:
            siblings = list(db.execute(select(StackLayer).where(StackLayer.stack_id == lyr.stack_id)).scalars().all())
            lower_blocked = any(s.layer_order < lyr.layer_order and s.gate_status == "fail" for s in siblings)
            if lower_blocked:
                skipped_blocked.append(lyr.id)
                continue
        lyr.gate_status = payload.gate_status
        updated.append(lyr.id)
    if updated:
        record_chain_audit_entry(db, org_id=_stack_org_id(db, found[updated[0]].stack_id), action="stack_layer.bulk_gate", resource_type="stack_layer", resource_id=updated[0], payload={"gate_status": payload.gate_status, "count": len(updated)})
    db.commit()
    return {"gate_status": payload.gate_status, "updated_count": len(updated), "updated_ids": updated, "skipped_blocked_ids": skipped_blocked, "missing_ids": missing}


@router.post("/bulk-ci-update")
def bulk_update_layer_ci(payload: BulkCiUpdatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(StackLayer).where(StackLayer.id.in_(payload.layer_ids))).scalars().all())
    for lyr in rows:
        lyr.ci_status = payload.ci_status
    if rows:
        record_chain_audit_entry(db, org_id=_stack_org_id(db, rows[0].stack_id), action="stack_layer.bulk_ci", resource_type="stack_layer", resource_id=rows[0].id, payload={"ci_status": payload.ci_status, "count": len(rows)})
    db.commit()
    return {"ci_status": payload.ci_status, "updated_count": len(rows), "updated_ids": [r.id for r in rows]}


@router.post("/simulate-rebase")
def simulate_stack_rebase(payload: PropagateRebasePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    stack = ensure_stack_or_404(db, payload.stack_id)
    layers = list(
        db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(asc(StackLayer.layer_order))).scalars().all()
    )
    preview = plan_stack_rebase_cascade(layers, new_base_sha=payload.new_base_sha, modified_layer_order=payload.from_layer_order)
    preview["dry_run"] = True
    preview["stack_health"] = build_stack_health_report(db, stack)
    return preview


@router.post("/split-plan")
def compute_stack_split_plan(payload: SplitPlanPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    stack = ensure_stack_or_404(db, payload.stack_id)
    layers = list(
        db.execute(select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(asc(StackLayer.layer_order))).scalars().all()
    )
    chunks = recommend_stack_splits(layers, max_depth=payload.max_depth)
    return {
        "stack_id": stack.id,
        "stack_code": stack.stack_code,
        "total_layers": len(layers),
        "max_depth": payload.max_depth,
        "chunk_count": len(chunks),
        "chunks": chunks,
    }


@router.get("/{layer_id}")
def get_stack_layer(layer_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    layer = _fetch_layer_or_404(db, layer_id)
    peers = list(
        db.execute(select(StackLayer).where(StackLayer.stack_id == layer.stack_id).order_by(asc(StackLayer.layer_order))).scalars().all()
    )
    cascade = _compute_stack_cascade_map(peers)
    out = map_stack_layer(layer)
    out["cascade"] = cascade[layer.id]
    out["upstream_layer_id"] = next((p.id for p in peers if p.layer_order == layer.layer_order - 1), None)
    out["downstream_layer_id"] = next((p.id for p in peers if p.layer_order == layer.layer_order + 1), None)
    return out


@router.patch("/{layer_id}")
def update_stack_layer(
    layer_id: str,
    payload: StackLayerUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    layer = _fetch_layer_or_404(db, layer_id)
    if payload.layer_order is not None:
        if payload.layer_order > MAX_STACK_DEPTH:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"layer_order {payload.layer_order} exceeds MAX_STACK_DEPTH={MAX_STACK_DEPTH}",
            )
        if payload.layer_order != layer.layer_order:
            clash = db.execute(
                select(StackLayer).where(
                    StackLayer.stack_id == layer.stack_id,
                    StackLayer.layer_order == payload.layer_order,
                    StackLayer.id != layer.id,
                )
            ).scalars().first()
            if clash is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"layer_order {payload.layer_order} already occupied by '{clash.id}'",
                )
            layer.layer_order = payload.layer_order
    if payload.ci_status is not None:
        if payload.ci_status not in VALID_CI_STATES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid ci_status '{payload.ci_status}'")
        layer.ci_status = payload.ci_status
    if payload.gate_status is not None:
        if payload.gate_status not in VALID_GATE_STATES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid gate_status '{payload.gate_status}'")
        layer.gate_status = payload.gate_status
    if payload.branch_name is not None:
        layer.branch_name = payload.branch_name.strip()[:180]
    if payload.commit_sha is not None:
        layer.commit_sha = payload.commit_sha.strip()[:64]
    if payload.title is not None:
        layer.title = payload.title.strip()[:200]
    record_chain_audit_entry(db, org_id=_stack_org_id(db, layer.stack_id), action="stack_layer.update", resource_type="stack_layer", resource_id=layer.id, payload={"layer_order": layer.layer_order, "ci_status": layer.ci_status, "gate_status": layer.gate_status})
    db.commit()
    db.refresh(layer)
    return map_stack_layer(layer)


@router.delete("/{layer_id}")
def delete_stack_layer(
    layer_id: str,
    compact_orders: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    layer = _fetch_layer_or_404(db, layer_id)
    stack_id = layer.stack_id
    org_id = _stack_org_id(db, stack_id)
    removed_order = layer.layer_order
    db.delete(layer)
    db.flush()
    compacted = 0
    if compact_orders:
        remaining = list(
            db.execute(select(StackLayer).where(StackLayer.stack_id == stack_id).order_by(asc(StackLayer.layer_order))).scalars().all()
        )
        for idx, item in enumerate(remaining, start=100):
            item.layer_order = idx
        db.flush()
        for idx, item in enumerate(remaining, start=1):
            item.layer_order = idx
            compacted += 1
    depth_after = _sync_stack_depth(db, stack_id)
    record_chain_audit_entry(db, org_id=org_id, action="stack_layer.delete", resource_type="stack_layer", resource_id=layer_id, payload={"stack_id": stack_id, "removed_order": removed_order, "depth_after": depth_after})
    db.commit()
    return {"deleted": True, "id": layer_id, "stack_id": stack_id, "compacted_layers": compacted, "depth_after": depth_after}


@router.post("/{layer_id}/promote-gate")
def promote_layer_gate(
    layer_id: str,
    payload: GatePromotePayload = Body(default_factory=GatePromotePayload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    layer = _fetch_layer_or_404(db, layer_id)
    if payload.gate_status in {"pass", "waived"} and not payload.override_lower_layers:
        lower = list(
            db.execute(
                select(StackLayer).where(StackLayer.stack_id == layer.stack_id, StackLayer.layer_order < layer.layer_order)
            ).scalars().all()
        )
        failing = [lyr.layer_order for lyr in lower if lyr.gate_status == "fail"]
        if failing:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot promote layer {layer.layer_order}; lower layers failed gate: {failing}",
            )
    prev = layer.gate_status
    layer.gate_status = payload.gate_status
    record_chain_audit_entry(db, org_id=_stack_org_id(db, layer.stack_id), action="stack_layer.promote_gate", resource_type="stack_layer", resource_id=layer.id, payload={"from_gate": prev, "to_gate": payload.gate_status})
    db.commit()
    db.refresh(layer)
    out = map_stack_layer(layer)
    out["previous_gate_status"] = prev
    return out


@router.post("/{layer_id}/record-ci")
def record_layer_ci_status(
    layer_id: str,
    payload: RecordCiPayload,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    layer = _fetch_layer_or_404(db, layer_id)
    layer.ci_status = payload.ci_status
    if payload.commit_sha:
        layer.commit_sha = payload.commit_sha.strip()[:64]
    if payload.ci_status == "failed" and layer.gate_status == "pass":
        layer.gate_status = "warn"
    db.commit()
    db.refresh(layer)
    return map_stack_layer(layer)


@router.post("/{layer_id}/link-trail")
def link_layer_to_trail(
    layer_id: str,
    payload: LinkTrailPayload,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    layer = _fetch_layer_or_404(db, layer_id)
    if payload.trail_id is None:
        layer.trail_id = None
    else:
        trail = ensure_trail_or_404(db, payload.trail_id)
        layer.trail_id = trail.id
        if payload.sync_metadata:
            if trail.head_sha:
                layer.commit_sha = trail.head_sha
            if trail.change_id:
                layer.change_id = trail.change_id
    db.commit()
    db.refresh(layer)
    return map_stack_layer(layer)


@router.post("/{layer_id}/rebase-from-parent")
def rebase_layer_from_parent(layer_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    layer = _fetch_layer_or_404(db, layer_id)
    parent = db.execute(
        select(StackLayer).where(
            StackLayer.stack_id == layer.stack_id,
            StackLayer.layer_order == layer.layer_order - 1,
        )
    ).scalars().first()
    base_sha = parent.commit_sha if parent and parent.commit_sha else "0" * 40
    old_sha = layer.commit_sha
    new_sha = hashlib.sha1(f"rebase:{base_sha}:{layer.change_id}:{datetime.now(timezone.utc).timestamp()}".encode("utf-8"), usedforsecurity=False).hexdigest()
    layer.commit_sha = new_sha
    layer.ci_status = "pending"
    db.commit()
    db.refresh(layer)
    return {
        "layer_id": layer.id,
        "parent_layer_id": parent.id if parent else None,
        "parent_sha": base_sha,
        "previous_sha": old_sha,
        "rebased_sha": new_sha,
        "ci_status": layer.ci_status,
    }


@router.get("/{layer_id}/cascade")
def get_layer_cascade_chain(layer_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    anchor = _fetch_layer_or_404(db, layer_id)
    peers = list(
        db.execute(select(StackLayer).where(StackLayer.stack_id == anchor.stack_id).order_by(asc(StackLayer.layer_order))).scalars().all()
    )
    cascade = _compute_stack_cascade_map(peers)
    return {
        "anchor_id": anchor.id,
        "stack_id": anchor.stack_id,
        "upstream": [map_stack_layer(p) for p in peers if p.layer_order < anchor.layer_order],
        "anchor": {**map_stack_layer(anchor), "cascade": cascade[anchor.id]},
        "downstream": [map_stack_layer(p) for p in peers if p.layer_order > anchor.layer_order],
    }


@router.get("/{layer_id}/audit")
def get_stack_layer_audit(layer_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    _fetch_layer_or_404(db, layer_id)
    logs = list(
        db.execute(
            select(AuditLog)
            .where(AuditLog.resource_type == "stack_layer", AuditLog.resource_id == layer_id)
            .order_by(desc(AuditLog.sequence))
        ).scalars().all()
    )
    return {
        "layer_id": layer_id,
        "audit_count": len(logs),
        "entries": [
            {"sequence": row.sequence, "action": row.action, "actor_label": row.actor_label, "payload": dict(row.payload_json or {}), "hash": row.entry_hash}
            for row in logs
        ],
    }
