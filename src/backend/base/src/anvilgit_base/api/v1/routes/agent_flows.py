"""API v1 router for GitLab Duo-style Agent Flow Runs with FSM gates, budget circuit breakers, and checkpoints."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import duo_agent_flow_engine as flow_eng
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.git_mappers import ensure_org_or_404, ensure_repo_or_404
from anvilgit_base.api.v1.mappers.gitlab_mappers import (
    ensure_agent_flow_or_404,
    ensure_issue_or_none,
    ensure_train_car_or_none,
    generate_gitlab_entity_code,
    map_agent_flow_run,
    project_gitlab_csv_rows,
    verify_optional_fk_row,
)
from anvilgit_base.api.v1.schemas.gitlab_parity import (
    AgentFlowAdvanceRequest,
    AgentFlowRollbackRequest,
    AgentFlowRunCreate,
    AgentFlowRunUpdate,
    AgentFlowUsageRequest,
)
from anvilgit_base.db.models import (
    AgentFlowRun,
    AgentSession,
    AgentTrail,
    PipelineRun,
    User,
    Worktree,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/agent-flows", tags=["agent-flows"])

FLOW_EXPORT_COLUMNS: tuple[str, ...] = (
    "id",
    "org_id",
    "repo_id",
    "flow_code",
    "flow_kind",
    "current_stage",
    "status",
    "branch_name",
    "spent_budget_usd",
    "max_budget_usd",
    "tokens_used",
    "max_tokens",
    "steps_executed",
    "max_steps",
    "rollback_ref",
)


@router.get("")
def list_agent_flows(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    issue_id: str | None = Query(default=None),
    current_stage: str | None = Query(default=None),
    flow_status: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List Duo-style autonomous AgentFlowRuns with stage, status, and issue filters."""
    stmt = select(AgentFlowRun).order_by(desc(AgentFlowRun.updated_at))
    if org_id:
        stmt = stmt.where(AgentFlowRun.org_id == org_id)
    if repo_id:
        stmt = stmt.where(AgentFlowRun.repo_id == repo_id)
    if issue_id:
        stmt = stmt.where(AgentFlowRun.issue_id == issue_id)
    if current_stage:
        stmt = stmt.where(AgentFlowRun.current_stage == current_stage)
    if flow_status:
        stmt = stmt.where(AgentFlowRun.status == flow_status)
    if search:
        pat = f"%{search.strip()}%"
        stmt = stmt.where(
            AgentFlowRun.flow_code.ilike(pat)
            | AgentFlowRun.branch_name.ilike(pat)
            | AgentFlowRun.flow_kind.ilike(pat)
        )
    page = paginate_query(db, stmt, limit=limit, offset=offset)
    return {
        "items": [map_agent_flow_run(row) for row in page.items],
        "total": page.total,
        "limit": page.limit,
        "offset": page.offset,
        "has_more": page.has_more,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
def launch_agent_flow(
    payload: AgentFlowRunCreate = Body(default_factory=AgentFlowRunCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Initialize a new Duo-style AgentFlowRun bound to optional issue, worktree, trail, or car FKs."""
    org = ensure_org_or_404(db, payload.org_id)
    repo = ensure_repo_or_404(db, payload.repo_id)
    issue = ensure_issue_or_none(db, payload.issue_id)
    trail_id = verify_optional_fk_row(db, AgentTrail, payload.trail_id, "AgentTrail")
    worktree_id = verify_optional_fk_row(db, Worktree, payload.worktree_id, "Worktree")
    session_id = verify_optional_fk_row(db, AgentSession, payload.session_id, "AgentSession")
    pipeline_run_id = verify_optional_fk_row(db, PipelineRun, payload.pipeline_run_id, "PipelineRun")
    car = ensure_train_car_or_none(db, payload.merge_train_car_id)
    triggered_by = verify_optional_fk_row(db, User, payload.triggered_by, "User")
    code = (payload.flow_code or generate_gitlab_entity_code("FLO", seed=secrets.token_hex(4))).strip().upper()
    rollback_ref = payload.rollback_ref or f"refs/heads/{repo.default_branch}"

    try:
        row = flow_eng.start_agent_flow(
            db,
            org_id=org.id,
            repo_id=repo.id,
            flow_code=code,
            issue=issue,
            flow_kind=payload.flow_kind,
            max_budget_usd=payload.max_budget_usd,
            max_tokens=payload.max_tokens,
            max_steps=payload.max_steps,
            rollback_ref=rollback_ref,
            triggered_by=triggered_by,
        )
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"AgentFlowRun '{code}' already exists in repo '{repo.id}'",
        ) from exc
    except flow_eng.AgentFlowStateError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if trail_id:
        row.trail_id = trail_id
    if worktree_id:
        row.worktree_id = worktree_id
    if session_id:
        row.session_id = session_id
    if pipeline_run_id:
        row.pipeline_run_id = pipeline_run_id
    if car:
        row.merge_train_car_id = car.id
    if payload.branch_name.strip():
        row.branch_name = payload.branch_name.strip()
    if "current_stage" in payload.model_fields_set:
        row.current_stage = payload.current_stage
    if "status" in payload.model_fields_set:
        row.status = payload.status
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="agent_flow.launched",
        resource_type="agent_flow_run",
        resource_id=row.id,
        payload={"flow_code": row.flow_code, "branch_name": row.branch_name, "max_budget_usd": row.max_budget_usd},
    )
    db.commit()
    db.refresh(row)
    return map_agent_flow_run(row)


@router.get("/stats")
def get_agent_flow_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return flow telemetry rollup across stages, statuses, token burn, and spend totals."""
    stmt = select(AgentFlowRun)
    if org_id:
        stmt = stmt.where(AgentFlowRun.org_id == org_id)
    if repo_id:
        stmt = stmt.where(AgentFlowRun.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return flow_eng.summarize_flow_telemetry(rows)


@router.get("/telemetry")
def get_agent_flow_telemetry(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Alias exposing Duo Agent Flow telemetry enriched with average budget utilization."""
    stmt = select(AgentFlowRun)
    if repo_id:
        stmt = stmt.where(AgentFlowRun.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    base = flow_eng.summarize_flow_telemetry(rows)
    mapped = [map_agent_flow_run(r) for r in rows]
    avg_util = round(sum(m["budget_utilization_pct"] for m in mapped) / len(mapped), 2) if mapped else 0.0
    return {**base, "avg_budget_utilization_pct": avg_util}


@router.get("/plan-preview")
def preview_duo_flow_plan(
    issue_code: str = Query(default="ISS-DEMO01"),
    title: str = Query(default="Implement speculative merge train UI"),
    description: str = Query(default="Update src/backend/app.py and src/frontend/src/App.tsx"),
    weight: int = Query(default=3, ge=1, le=13),
    priority: str = Query(default="medium"),
) -> dict[str, Any]:
    """Deterministically preview the 6-stage Duo Agent Flow plan, globs, and estimated cost."""
    plan = flow_eng.build_flow_plan(
        issue_code=issue_code,
        title=title,
        description=description,
        weight=weight,
        priority=priority,
    )
    return plan.to_dict()


@router.get("/active")
def list_active_agent_flows(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return all queued, running, or paused Duo Agent Flows ordered by recent activity."""
    stmt = select(AgentFlowRun).where(AgentFlowRun.status.in_(("queued", "running", "paused")))
    if repo_id:
        stmt = stmt.where(AgentFlowRun.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(AgentFlowRun.updated_at))).scalars().all())
    return {"active_count": len(rows), "items": [map_agent_flow_run(r) for r in rows]}


@router.get("/budget-alerts")
def list_flow_budget_alerts(
    threshold_pct: float = Query(default=75.0, ge=1.0, le=100.0),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Flag flows whose spend, token, or step utilization exceeds threshold_pct."""
    stmt = select(AgentFlowRun)
    if repo_id:
        stmt = stmt.where(AgentFlowRun.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    alerts: list[dict[str, Any]] = []
    for row in rows:
        dto = map_agent_flow_run(row)
        peak = max(dto["budget_utilization_pct"], dto["token_utilization_pct"], dto["step_utilization_pct"])
        if peak >= threshold_pct:
            alerts.append({"flow_id": row.id, "flow_code": row.flow_code, "peak_utilization_pct": peak, "status": row.status})
    alerts.sort(key=lambda item: -item["peak_utilization_pct"])
    return {"threshold_pct": threshold_pct, "alert_count": len(alerts), "alerts": alerts}


@router.get("/completed")
def list_completed_agent_flows(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List Duo Agent Flows that completed Trail Gate and merge train submission."""
    stmt = select(AgentFlowRun).where(AgentFlowRun.status == "completed")
    if repo_id:
        stmt = stmt.where(AgentFlowRun.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(AgentFlowRun.completed_at))).scalars().all())
    return {"count": len(rows), "items": [map_agent_flow_run(r) for r in rows]}


@router.get("/rolled-back")
def list_rolled_back_agent_flows(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List Duo Agent Flows reverted via Trail Gate failure or budget circuit breaker."""
    stmt = select(AgentFlowRun).where(AgentFlowRun.status == "rolled_back")
    if repo_id:
        stmt = stmt.where(AgentFlowRun.repo_id == repo_id)
    rows = list(db.execute(stmt.order_by(desc(AgentFlowRun.updated_at))).scalars().all())
    return {"count": len(rows), "items": [map_agent_flow_run(r) for r in rows]}


@router.get("/paused")
def list_paused_agent_flows(repo_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """List flows awaiting human approval to resume."""
    stmt = select(AgentFlowRun).where(AgentFlowRun.status == "paused")
    if repo_id:
        stmt = stmt.where(AgentFlowRun.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    return {"count": len(rows), "items": [map_agent_flow_run(r) for r in rows]}


@router.get("/stages")
def get_duo_flow_stage_catalog() -> dict[str, Any]:
    """Expose canonical Duo Agent Flow stage ordering and legal transition map."""
    return {
        "stages": list(flow_eng.FLOW_STAGE_ORDER) if hasattr(flow_eng, "FLOW_STAGE_ORDER") else ["issue", "plan", "worktree", "patch", "trail_gate", "merge_train", "completed"],
        "stage_transitions": {k: sorted(v) for k, v in getattr(flow_eng, "STAGE_TRANSITIONS", {}).items()},
    }


@router.post("/budget-check")
def check_flow_budget_envelope(payload: dict[str, Any] = Body(default_factory=dict)) -> dict[str, Any]:
    """Evaluate candidate spend, token, and step counters against circuit-breaker limits."""
    snap = flow_eng.evaluate_budget_caps(
        max_budget_usd=float(payload.get("max_budget_usd", 5.0)),
        spent_budget_usd=float(payload.get("spent_budget_usd", 0.0)),
        max_tokens=int(payload.get("max_tokens", 200000)),
        tokens_used=int(payload.get("tokens_used", 0)),
        max_steps=int(payload.get("max_steps", 24)),
        steps_executed=int(payload.get("steps_executed", 0)),
    )
    return snap.to_dict()


@router.post("/batch-cancel")
def batch_cancel_agent_flows(payload: dict[str, Any] = Body(default_factory=dict), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Cancel multiple non-terminal Duo Agent Flows atomically."""
    ids = [str(i) for i in (payload.get("flow_ids") or [])[:50]]
    cancelled: list[str] = []
    skipped: list[str] = []
    for fid in ids:
        row = db.execute(select(AgentFlowRun).where(AgentFlowRun.id == fid)).scalars().first()
        if row is None or row.status in {"completed", "cancelled"}:
            skipped.append(fid)
            continue
        row.status = "cancelled"
        row.error_summary = str(payload.get("reason") or "Batch cancelled")
        row.completed_at = datetime.now(timezone.utc)
        cancelled.append(fid)
    db.commit()
    return {"cancelled": cancelled, "skipped": skipped, "cancelled_count": len(cancelled)}


@router.get("/spend-summary")
def get_agent_flow_spend_summary(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return total USD spend, token burn, and remaining budgeted capacity."""
    stmt = select(AgentFlowRun)
    if org_id:
        stmt = stmt.where(AgentFlowRun.org_id == org_id)
    rows = list(db.execute(stmt).scalars().all())
    spent = round(sum(r.spent_budget_usd for r in rows), 4)
    budgeted = round(sum(r.max_budget_usd for r in rows), 4)
    return {"flow_count": len(rows), "total_spent_usd": spent, "total_budget_usd": budgeted, "remaining_usd": round(max(0.0, budgeted - spent), 4)}


@router.get("/export", response_model=None)
def export_agent_flows(
    fmt: str = Query(default="csv", alias="format"),
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export agent flow run telemetry as OWASP-neutralized CSV, JSONL, or JSON."""
    stmt = select(AgentFlowRun).order_by(desc(AgentFlowRun.updated_at)).limit(limit)
    if repo_id:
        stmt = stmt.where(AgentFlowRun.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    projected = project_gitlab_csv_rows(rows, map_agent_flow_run, FLOW_EXPORT_COLUMNS)
    fmt_low = fmt.strip().lower()
    if fmt_low == "csv":
        fname = sanitize_export_filename("agent_flow_runs.csv", default_ext=".csv")
        return Response(
            content=rows_to_csv_bytes(projected, fieldnames=FLOW_EXPORT_COLUMNS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    if fmt_low in {"jsonl", "ndjson"}:
        fname = sanitize_export_filename("agent_flow_runs.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(projected),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return {"count": len(projected), "items": projected}


@router.get("/{flow_id}")
def get_agent_flow(flow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch full AgentFlowRun detail including plan, checkpoints, and budget metrics."""
    return map_agent_flow_run(ensure_agent_flow_or_404(db, flow_id))


@router.patch("/{flow_id}")
def update_agent_flow(
    flow_id: str,
    payload: AgentFlowRunUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update mutable flow properties such as branch, patch_diff, or budget caps."""
    row = ensure_agent_flow_or_404(db, flow_id)
    fields = payload.model_fields_set
    if "branch_name" in fields and payload.branch_name is not None:
        row.branch_name = payload.branch_name.strip()
    if "patch_diff" in fields and payload.patch_diff is not None:
        row.patch_diff = payload.patch_diff
    if "max_budget_usd" in fields and payload.max_budget_usd is not None:
        row.max_budget_usd = payload.max_budget_usd
    if "max_tokens" in fields and payload.max_tokens is not None:
        row.max_tokens = payload.max_tokens
    if "max_steps" in fields and payload.max_steps is not None:
        row.max_steps = payload.max_steps
    if "rollback_ref" in fields and payload.rollback_ref is not None:
        row.rollback_ref = payload.rollback_ref
    if "error_summary" in fields and payload.error_summary is not None:
        row.error_summary = payload.error_summary
    db.commit()
    db.refresh(row)
    return map_agent_flow_run(row)


@router.delete("/{flow_id}")
def delete_agent_flow(flow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete an AgentFlowRun record and log an audit entry."""
    row = ensure_agent_flow_or_404(db, flow_id)
    org_id = row.org_id
    code = row.flow_code
    db.delete(row)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="agent_flow.deleted",
        resource_type="agent_flow_run",
        resource_id=flow_id,
        payload={"flow_code": code},
    )
    db.commit()
    return {"deleted": True, "id": flow_id, "flow_code": code}


@router.post("/{flow_id}/advance")
def advance_agent_flow(
    flow_id: str,
    payload: AgentFlowAdvanceRequest = Body(default_factory=AgentFlowAdvanceRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Advance an AgentFlowRun to its next FSM stage, enforcing Trail Gate and budgets."""
    row = ensure_agent_flow_or_404(db, flow_id)
    wt = db.execute(select(Worktree).where(Worktree.id == payload.worktree_id)).scalars().first() if payload.worktree_id else None
    if payload.worktree_id and wt is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Worktree '{payload.worktree_id}' not found")
    tr = db.execute(select(AgentTrail).where(AgentTrail.id == payload.trail_id)).scalars().first() if payload.trail_id else None
    if payload.trail_id and tr is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AgentTrail '{payload.trail_id}' not found")
    car = ensure_train_car_or_none(db, payload.merge_train_car_id)

    try:
        outcome = flow_eng.advance_agent_flow_stage(
            db,
            row,
            target_stage=payload.target_stage,
            note=payload.note,
            delta_usd=payload.delta_usd,
            delta_tokens=payload.delta_tokens,
            patch_diff=payload.patch_diff,
            worktree=wt,
            trail=tr,
            merge_train_car=car,
            min_gate_score=payload.min_gate_score,
        )
    except flow_eng.AgentFlowBudgetExceededError as exc:
        db.commit()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except flow_eng.AgentFlowStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc

    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="agent_flow.advanced",
        resource_type="agent_flow_run",
        resource_id=row.id,
        payload={"from_stage": outcome.previous_stage, "to_stage": outcome.current_stage, "status": outcome.status},
    )
    db.commit()
    db.refresh(row)
    return {"outcome": outcome.to_dict(), "flow": map_agent_flow_run(row)}


@router.post("/{flow_id}/rollback")
def rollback_flow_endpoint(
    flow_id: str,
    payload: AgentFlowRollbackRequest = Body(default_factory=AgentFlowRollbackRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Roll back an AgentFlowRun to a prior checkpoint and release locked worktrees."""
    row = ensure_agent_flow_or_404(db, flow_id)
    outcome = flow_eng.rollback_agent_flow(
        db,
        row,
        reason=payload.reason,
        target_checkpoint_id=payload.target_checkpoint_id,
    )
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="agent_flow.rolled_back",
        resource_type="agent_flow_run",
        resource_id=row.id,
        payload={"reason": payload.reason, "rollback_ref": row.rollback_ref},
    )
    db.commit()
    db.refresh(row)
    return {"outcome": outcome.to_dict(), "flow": map_agent_flow_run(row)}


@router.post("/{flow_id}/usage")
def record_usage_endpoint(
    flow_id: str,
    payload: AgentFlowUsageRequest = Body(default_factory=AgentFlowUsageRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Record budget, token, and step consumption, tripping circuit breaker if exceeded."""
    row = ensure_agent_flow_or_404(db, flow_id)
    try:
        snap = flow_eng.record_flow_usage(
            db,
            row,
            delta_usd=payload.delta_usd,
            delta_tokens=payload.delta_tokens,
            delta_steps=payload.delta_steps,
            auto_rollback_on_exceed=payload.auto_rollback_on_exceed,
        )
    except flow_eng.AgentFlowBudgetExceededError as exc:
        db.commit()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    db.commit()
    db.refresh(row)
    return {"budget": snap.to_dict(), "flow": map_agent_flow_run(row)}


@router.get("/{flow_id}/budget")
def get_flow_budget_snapshot(flow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Inspect exact Decimal budget, token, and step utilization caps for a flow."""
    row = ensure_agent_flow_or_404(db, flow_id)
    snap = flow_eng.evaluate_budget_caps(
        max_budget_usd=row.max_budget_usd,
        spent_budget_usd=row.spent_budget_usd,
        max_tokens=row.max_tokens,
        tokens_used=row.tokens_used,
        max_steps=row.max_steps,
        steps_executed=row.steps_executed,
    )
    return {"flow_id": row.id, "flow_code": row.flow_code, **snap.to_dict()}


@router.get("/{flow_id}/checkpoints")
def list_flow_checkpoints(flow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return ordered checkpoint snapshots and stage transition history for a flow."""
    row = ensure_agent_flow_or_404(db, flow_id)
    return {
        "flow_id": row.id,
        "flow_code": row.flow_code,
        "rollback_ref": row.rollback_ref,
        "checkpoints": list(row.checkpoints_json or []),
        "stage_history": list(row.stage_history_json or []),
    }


@router.post("/{flow_id}/cancel")
def cancel_agent_flow(flow_id: str, reason: str = Query(default="Cancelled by operator"), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Cancel a non-terminal AgentFlowRun and release any locked worktree."""
    row = ensure_agent_flow_or_404(db, flow_id)
    if row.status in {"completed", "cancelled"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Flow already in terminal status '{row.status}'")
    row.status = "cancelled"
    row.error_summary = reason
    row.completed_at = datetime.now(timezone.utc)
    if row.worktree_id:
        wt = db.execute(select(Worktree).where(Worktree.id == row.worktree_id)).scalars().first()
        if wt is not None and wt.is_locked:
            wt.is_locked = False
            wt.lock_reason = ""
            wt.status = "stale"
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="agent_flow.cancelled",
        resource_type="agent_flow_run",
        resource_id=row.id,
        payload={"reason": reason},
    )
    db.commit()
    db.refresh(row)
    return map_agent_flow_run(row)


@router.post("/{flow_id}/pause")
def pause_agent_flow(flow_id: str, reason: str = Query(default="Paused for human review"), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Pause a running or queued Duo Agent Flow without releasing its checkpoint."""
    row = ensure_agent_flow_or_404(db, flow_id)
    if row.status not in {"queued", "running"}:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Cannot pause flow in status '{row.status}'")
    row.status = "paused"
    row.error_summary = reason
    db.commit()
    db.refresh(row)
    return map_agent_flow_run(row)


@router.post("/{flow_id}/resume")
def resume_agent_flow(flow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Resume a paused Duo Agent Flow run if budget caps remain unbreached."""
    row = ensure_agent_flow_or_404(db, flow_id)
    if row.status != "paused":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Only paused flows can resume (current='{row.status}')")
    snap = flow_eng.evaluate_budget_caps(
        max_budget_usd=row.max_budget_usd,
        spent_budget_usd=row.spent_budget_usd,
        max_tokens=row.max_tokens,
        tokens_used=row.tokens_used,
        max_steps=row.max_steps,
        steps_executed=row.steps_executed,
    )
    if snap.exceeded:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Budget exhausted: {snap.breached_caps}")
    row.status = "running"
    row.error_summary = ""
    db.commit()
    db.refresh(row)
    return map_agent_flow_run(row)


@router.get("/{flow_id}/timeline")
def get_flow_timeline(flow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return merged chronological timeline of stage transitions and checkpoints."""
    row = ensure_agent_flow_or_404(db, flow_id)
    events: list[dict[str, Any]] = []
    for item in row.stage_history_json or []:
        events.append({"kind": "transition", "timestamp": item.get("timestamp", ""), **item})
    for cp in row.checkpoints_json or []:
        events.append({"kind": "checkpoint", "timestamp": cp.get("created_at", ""), **cp})
    events.sort(key=lambda e: str(e.get("timestamp", "")))
    return {"flow_id": row.id, "flow_code": row.flow_code, "event_count": len(events), "events": events}


@router.get("/{flow_id}/plan")
def get_flow_plan(flow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return the generated execution plan and declared edit globs for a flow."""
    row = ensure_agent_flow_or_404(db, flow_id)
    return {"flow_id": row.id, "flow_code": row.flow_code, "plan": dict(row.plan_json or {})}


@router.get("/{flow_id}/patch")
def get_flow_patch(flow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return current unified diff patch recorded on a Duo Agent Flow."""
    row = ensure_agent_flow_or_404(db, flow_id)
    return {"flow_id": row.id, "flow_code": row.flow_code, "line_count": len(row.patch_diff.splitlines()) if row.patch_diff else 0, "patch_diff": row.patch_diff}


@router.get("/{flow_id}/history")
def get_flow_stage_history(flow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return ordered stage transition history entries for a flow."""
    row = ensure_agent_flow_or_404(db, flow_id)
    return {"flow_id": row.id, "flow_code": row.flow_code, "history": list(row.stage_history_json or [])}


@router.get("/{flow_id}/status")
def get_flow_compact_status(flow_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return lightweight polling descriptor for live Duo Agent Flow progress bars."""
    row = ensure_agent_flow_or_404(db, flow_id)
    dto = map_agent_flow_run(row)
    return {
        "flow_id": row.id,
        "flow_code": row.flow_code,
        "current_stage": row.current_stage,
        "status": row.status,
        "budget_utilization_pct": dto["budget_utilization_pct"],
        "token_utilization_pct": dto["token_utilization_pct"],
        "step_utilization_pct": dto["step_utilization_pct"],
    }
