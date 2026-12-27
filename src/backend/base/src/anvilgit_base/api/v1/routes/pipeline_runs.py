"""CI pipeline runs router with selective stack-fast vs merge-queue classification, DAG validation, and FSM controls."""

from __future__ import annotations

import math
import secrets
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_pipeline_code
from anvilgit_base.api.utils.engines.ci_dag_engine import (
    DEFAULT_PIPELINE_STAGES,
    TRIGGER_MODES,
    build_pipeline_telemetry,
    detect_redundant_dependencies,
    estimate_ci_cost_usd,
    normalize_stage_specs,
    persist_planned_pipeline,
    plan_pipeline_dag,
    validate_dag_topology,
)
from anvilgit_base.api.utils.exports import (
    rows_to_csv_bytes,
    rows_to_jsonl_bytes,
    sanitize_export_filename,
)
from anvilgit_base.api.utils.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, paginate_query
from anvilgit_base.api.v1.mappers.git_mappers import ensure_repo_or_404
from anvilgit_base.api.v1.mappers.queue_ci_mappers import (
    ensure_batch_or_404,
    map_pipeline_run,
    project_pipelines_csv,
)
from anvilgit_base.api.v1.mappers.security_mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.trail_mappers import ensure_trail_or_404
from anvilgit_base.api.v1.schemas.queue_ci import (
    PIPELINE_TRANSITIONS,
    PipelineRunCreate,
    PipelineRunUpdate,
    classify_trigger_profile,
)
from anvilgit_base.db.models import AuditLog, CiRunner, PipelineRun, PipelineStage, Repository
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/pipelines", tags=["pipelines"])

_PIPELINE_CSV_COLS = ("id", "run_code", "repo_id", "trigger_mode", "branch_name", "status", "duration_seconds")


class DagValidatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    stages: list[dict[str, Any]] = Field(default_factory=list)


class DagSimulatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trigger_mode: str = Field(default="stack-fast", max_length=32)
    changed_paths: list[str] = Field(default_factory=list)
    commit_sha: str = Field(default="", max_length=64)
    stages: list[dict[str, Any]] = Field(default_factory=list)
    force_full_on_critical: bool = True


class ClassifyModePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    trigger_mode: str = Field(default="stack-fast", max_length=32)
    changed_paths: list[str] = Field(default_factory=list)


class PipelinePromotePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    target_status: Literal["queued", "running", "passed", "failed", "cancelled", "skipped"] | None = None
    duration_seconds: float | None = Field(default=None, ge=0.0)


class PipelineFailPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    reason: str = Field(default="stage execution failed", max_length=400)
    duration_seconds: float | None = Field(default=None, ge=0.0)


class BulkPipelineIdsPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    run_ids: list[str] = Field(min_length=1, max_length=100)
    reason: str = Field(default="bulk operator action", max_length=240)


def _fetch_pipeline_or_404(db: Session, run_id: str) -> PipelineRun:
    run = db.execute(select(PipelineRun).where(PipelineRun.id == run_id)).scalars().first()
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"PipelineRun '{run_id}' not found")
    return run


def _org_for_pipeline_repo(db: Session, repo_id: str) -> str | None:
    repo = db.execute(select(Repository).where(Repository.id == repo_id)).scalars().first()
    return repo.org_id if repo is not None else None


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = max(0, min(len(sorted_vals) - 1, math.ceil((pct / 100.0) * len(sorted_vals)) - 1))
    return round(sorted_vals[pos], 2)


def _stage_rollup_summary(db: Session, run_id: str) -> dict[str, Any]:
    stages = list(
        db.execute(
            select(PipelineStage).where(PipelineStage.pipeline_run_id == run_id).order_by(asc(PipelineStage.stage_order))
        ).scalars().all()
    )
    total = len(stages)
    skipped = sum(1 for st in stages if st.is_skipped)
    failed = [st.name for st in stages if st.status == "failed"]
    dur_sum = round(sum(st.duration_seconds for st in stages if not st.is_skipped), 2)
    return {
        "stage_count": total,
        "active_stage_count": total - skipped,
        "skipped_stage_count": skipped,
        "failed_stage_names": failed,
        "cumulative_stage_seconds": dur_sum,
    }


def _apply_fsm_transition(run: PipelineRun, target: str) -> None:
    if target == run.status:
        return
    allowed = PIPELINE_TRANSITIONS.get(run.status, frozenset())
    if target not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid pipeline transition '{run.status}' -> '{target}'; allowed={sorted(allowed)}",
        )
    now = datetime.now(timezone.utc)
    run.status = target
    if target == "running" and run.started_at is None:
        run.started_at = now
    elif target in {"passed", "failed", "cancelled", "skipped"}:
        run.completed_at = now
    elif target == "queued":
        run.started_at = None
        run.completed_at = None


@router.get("")
def list_pipeline_runs(
    repo_id: str | None = Query(default=None),
    trail_id: str | None = Query(default=None),
    batch_id: str | None = Query(default=None),
    trigger_mode: str | None = Query(default=None),
    profile: Literal["stack-fast", "merge-queue", "standard"] | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    branch_name: str | None = Query(default=None),
    q: str | None = Query(default=None),
    sort: Literal["created_desc", "duration_desc", "code_asc"] = Query(default="created_desc"),
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(PipelineRun)
    if repo_id:
        stmt = stmt.where(PipelineRun.repo_id == repo_id)
    if trail_id:
        stmt = stmt.where(PipelineRun.trail_id == trail_id)
    if batch_id:
        stmt = stmt.where(PipelineRun.batch_id == batch_id)
    if trigger_mode:
        stmt = stmt.where(PipelineRun.trigger_mode == trigger_mode)
    if status_filter:
        stmt = stmt.where(PipelineRun.status == status_filter)
    if branch_name:
        stmt = stmt.where(PipelineRun.branch_name.ilike(f"%{branch_name.strip()}%"))
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(PipelineRun.run_code.ilike(needle), PipelineRun.branch_name.ilike(needle)))
    sort_expr = {
        "created_desc": desc(PipelineRun.created_at),
        "duration_desc": desc(PipelineRun.duration_seconds),
        "code_asc": asc(PipelineRun.run_code),
    }.get(sort, desc(PipelineRun.created_at))
    page = paginate_query(db, stmt.order_by(sort_expr, asc(PipelineRun.id)), limit=limit, offset=offset)
    rows = page.items
    if profile is not None:
        rows = [r for r in rows if classify_trigger_profile(r.trigger_mode) == profile]
    enriched = [{**map_pipeline_run(r), "stage_rollup": _stage_rollup_summary(db, r.id)} for r in rows]
    return {"items": enriched, "total": page.total, "limit": page.limit, "offset": page.offset, "has_more": page.has_more}


@router.post("", status_code=status.HTTP_201_CREATED)
def create_pipeline_run(
    payload: PipelineRunCreate = Body(default_factory=PipelineRunCreate),
    materialize_stages: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    repo = ensure_repo_or_404(db, payload.repo_id)
    trail = ensure_trail_or_404(db, payload.trail_id) if payload.trail_id else None
    batch = ensure_batch_or_404(db, payload.batch_id) if payload.batch_id else None
    code = (payload.run_code or generate_pipeline_code(seed=f"{repo.id}:{secrets.token_hex(4)}")).strip().upper()[:24]
    dup = db.execute(
        select(PipelineRun).where(PipelineRun.repo_id == repo.id, PipelineRun.run_code == code)
    ).scalars().first()
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Pipeline run_code '{code}' already exists in repo '{repo.id}'",
        )
    raw_spec = dict(payload.dag_spec_json or {})
    changed_paths = [str(p) for p in raw_spec.get("changed_paths", [])] if isinstance(raw_spec.get("changed_paths"), list) else []
    runners = [
        {"id": r.id, "name": r.name, "status": r.status, "cpu_cores": r.cpu_cores, "memory_mb": r.memory_mb, "labels": r.labels_json, "active_jobs": r.active_jobs}
        for r in db.execute(select(CiRunner).where(CiRunner.org_id == repo.org_id)).scalars().all()
    ]
    custom_stages = raw_spec.get("stages") if isinstance(raw_spec.get("stages"), list) else None
    plan = plan_pipeline_dag(
        stages=custom_stages,
        changed_paths=changed_paths,
        trigger_mode=payload.trigger_mode,
        commit_sha=payload.commit_sha,
        runners=runners,
    )
    if not plan.valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid pipeline DAG: cycles={plan.cycle_nodes}, missing={plan.missing_dependencies}",
        )
    now = datetime.now(timezone.utc)
    run = PipelineRun(
        repo_id=repo.id,
        trail_id=trail.id if trail else None,
        batch_id=batch.id if batch else None,
        run_code=code,
        trigger_mode=payload.trigger_mode,
        branch_name=(payload.branch_name or repo.default_branch)[:180],
        commit_sha=(payload.commit_sha or (trail.head_sha if trail else ""))[:64],
        status=payload.status.value,
        dag_spec_json=plan.to_dict(),
        duration_seconds=payload.duration_seconds or plan.estimated_parallel_seconds,
        started_at=now if payload.status.value == "running" else None,
        completed_at=now if payload.status.value in {"passed", "failed", "cancelled", "skipped"} else None,
    )
    db.add(run)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Duplicate pipeline run_code") from exc
    if materialize_stages:
        persist_planned_pipeline(db, run, plan)
    record_chain_audit_entry(
        db,
        org_id=repo.org_id,
        action="pipeline_run.create",
        resource_type="pipeline_run",
        resource_id=run.id,
        payload={
            "run_code": run.run_code,
            "trigger_mode": run.trigger_mode,
            "profile": classify_trigger_profile(run.trigger_mode),
            "skipped_stages": plan.skipped_stage_count,
        },
    )
    db.commit()
    db.refresh(run)
    return {**map_pipeline_run(run), "stage_rollup": _stage_rollup_summary(db, run.id)}


@router.get("/stats")
def get_pipeline_stats(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(PipelineRun)
    if repo_id:
        ensure_repo_or_404(db, repo_id)
        stmt = stmt.where(PipelineRun.repo_id == repo_id)
    runs = list(db.execute(stmt).scalars().all())
    by_status = Counter(r.status for r in runs)
    by_profile = Counter(classify_trigger_profile(r.trigger_mode) for r in runs)
    durations = sorted(float(r.duration_seconds) for r in runs if r.duration_seconds > 0)
    finished = by_status["passed"] + by_status["failed"]
    pass_rate = round((by_status["passed"] / finished) * 100.0, 2) if finished else 100.0
    total_skipped = sum(int((r.dag_spec_json or {}).get("skipped_stage_count", 0)) for r in runs)
    return {
        "total_runs": len(runs),
        "by_status": dict(by_status),
        "by_profile": dict(by_profile),
        "pass_rate_pct": pass_rate,
        "avg_duration_seconds": round(sum(durations) / len(durations), 2) if durations else 0.0,
        "p50_duration_seconds": _percentile(durations, 50),
        "p95_duration_seconds": _percentile(durations, 95),
        "total_skipped_stages": total_skipped,
    }


@router.get("/export", response_model=None)
def export_pipeline_runs(
    fmt: Literal["json", "jsonl", "csv"] = Query(default="json", alias="format"),
    repo_id: str | None = Query(default=None),
    trigger_mode: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    stmt = select(PipelineRun)
    if repo_id:
        stmt = stmt.where(PipelineRun.repo_id == repo_id)
    if trigger_mode:
        stmt = stmt.where(PipelineRun.trigger_mode == trigger_mode)
    if status_filter:
        stmt = stmt.where(PipelineRun.status == status_filter)
    runs = list(db.execute(stmt.order_by(desc(PipelineRun.created_at)).limit(1000)).scalars().all())
    csv_rows = project_pipelines_csv(runs)
    if fmt == "csv":
        fname = sanitize_export_filename(f"pipelines_{repo_id or 'all'}.csv")
        return Response(
            content=rows_to_csv_bytes(csv_rows, fieldnames=_PIPELINE_CSV_COLS),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-Pipeline-Export-Rows": str(len(runs))},
        )
    if fmt == "jsonl":
        fname = sanitize_export_filename(f"pipelines_{repo_id or 'all'}.jsonl", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(csv_rows),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"', "X-Pipeline-Export-Rows": str(len(runs))},
        )
    total_dur = round(sum(float(r.duration_seconds) for r in runs), 2)
    return {"pipeline_count": len(runs), "total_duration_seconds": total_dur, "items": [map_pipeline_run(r) for r in runs]}


@router.get("/export.csv", response_model=None)
def export_pipeline_runs_csv(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(PipelineRun)
    if repo_id:
        stmt = stmt.where(PipelineRun.repo_id == repo_id)
    runs = list(db.execute(stmt.order_by(desc(PipelineRun.created_at)).limit(2000)).scalars().all())
    safe_name = sanitize_export_filename(f"ci_pipelines_{repo_id or 'fleet'}.csv")
    return Response(
        content=rows_to_csv_bytes(project_pipelines_csv(runs), fieldnames=_PIPELINE_CSV_COLS),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}"'},
    )


@router.get("/modes")
def list_ci_trigger_modes() -> dict[str, Any]:
    return {
        "supported_modes": sorted(TRIGGER_MODES),
        "mode_profiles": {mode: classify_trigger_profile(mode) for mode in sorted(TRIGGER_MODES)},
        "default_stage_count": len(DEFAULT_PIPELINE_STAGES),
        "default_stages": list(DEFAULT_PIPELINE_STAGES),
    }


@router.get("/duration-metrics")
def get_pipeline_duration_metrics(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(PipelineRun)
    if repo_id:
        stmt = stmt.where(PipelineRun.repo_id == repo_id)
    runs = list(db.execute(stmt).scalars().all())
    by_mode: dict[str, list[float]] = defaultdict(list)
    by_branch: dict[str, list[float]] = defaultdict(list)
    for r in runs:
        dur = float(r.duration_seconds)
        by_mode[classify_trigger_profile(r.trigger_mode)].append(dur)
        by_branch[r.branch_name].append(dur)
    return {
        "by_profile": {
            key: {"count": len(vals), "avg_s": round(sum(vals) / len(vals), 2), "p50_s": _percentile(sorted(vals), 50), "p95_s": _percentile(sorted(vals), 95)}
            for key, vals in sorted(by_mode.items())
        },
        "by_branch": {
            branch: {"count": len(vals), "avg_s": round(sum(vals) / len(vals), 2), "max_s": round(max(vals), 2)}
            for branch, vals in sorted(by_branch.items())
        },
    }


@router.get("/active")
def list_active_pipelines(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(
        db.execute(
            select(PipelineRun).where(PipelineRun.status.in_(["queued", "running"])).order_by(asc(PipelineRun.created_at))
        ).scalars().all()
    )
    items = [{**map_pipeline_run(r), "stage_rollup": _stage_rollup_summary(db, r.id)} for r in rows]
    return {"active_count": len(items), "runs": items}


@router.get("/failures")
def list_failed_pipelines(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = list(
        db.execute(select(PipelineRun).where(PipelineRun.status == "failed").order_by(desc(PipelineRun.created_at)).limit(limit)).scalars().all()
    )
    details = []
    for r in rows:
        rollup = _stage_rollup_summary(db, r.id)
        details.append({**map_pipeline_run(r), "failed_stages": rollup["failed_stage_names"], "stage_rollup": rollup})
    return {"failure_count": len(details), "failures": details}


@router.post("/validate-dag")
def validate_pipeline_dag_spec(payload: DagValidatePayload) -> dict[str, Any]:
    specs = normalize_stage_specs(payload.stages or None)
    topo = validate_dag_topology(specs)
    redundant = detect_redundant_dependencies(specs) if topo["valid"] else []
    return {**topo, "stage_count": len(specs), "redundant_dependencies": redundant}


@router.post("/simulate")
def simulate_selective_pipeline(payload: DagSimulatePayload) -> dict[str, Any]:
    specs = normalize_stage_specs(payload.stages or None)
    plan = plan_pipeline_dag(
        stages=specs,
        changed_paths=payload.changed_paths,
        trigger_mode=payload.trigger_mode,
        commit_sha=payload.commit_sha,
        force_full_on_critical=payload.force_full_on_critical,
    )
    cost = estimate_ci_cost_usd(plan, specs=specs)
    result = plan.to_dict()
    result["requested_profile"] = classify_trigger_profile(payload.trigger_mode)
    result["cost_estimate"] = cost
    result["dry_run"] = True
    return result


@router.post("/classify-mode")
def classify_pipeline_execution_mode(payload: ClassifyModePayload) -> dict[str, Any]:
    requested = classify_trigger_profile(payload.trigger_mode)
    plan = plan_pipeline_dag(changed_paths=payload.changed_paths, trigger_mode=payload.trigger_mode)
    return {
        "requested_mode": payload.trigger_mode,
        "requested_profile": requested,
        "effective_mode": plan.trigger_mode,
        "effective_profile": classify_trigger_profile(plan.trigger_mode),
        "escalated_to_full": plan.escalated_to_full,
        "active_stages": plan.active_stage_count,
        "skipped_stages": plan.skipped_stage_count,
        "speedup_factor": plan.speedup_factor,
    }


@router.post("/bulk-cancel")
def bulk_cancel_pipelines(payload: BulkPipelineIdsPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(PipelineRun).where(PipelineRun.id.in_(payload.run_ids))).scalars().all())
    cancelled: list[str] = []
    skipped: list[str] = []
    for run in rows:
        if "cancelled" in PIPELINE_TRANSITIONS.get(run.status, frozenset()):
            _apply_fsm_transition(run, "cancelled")
            cancelled.append(run.id)
        else:
            skipped.append(run.id)
    if cancelled:
        record_chain_audit_entry(
            db,
            org_id=_org_for_pipeline_repo(db, rows[0].repo_id),
            action="pipeline_run.bulk_cancel",
            resource_type="pipeline_run",
            resource_id=cancelled[0],
            payload={"cancelled_count": len(cancelled), "reason": payload.reason},
        )
    db.commit()
    return {"cancelled_count": len(cancelled), "cancelled_ids": cancelled, "skipped_ids": skipped}


@router.post("/bulk-retry")
def bulk_retry_pipelines(payload: BulkPipelineIdsPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(PipelineRun).where(PipelineRun.id.in_(payload.run_ids))).scalars().all())
    retried: list[str] = []
    skipped: list[str] = []
    for run in rows:
        if "queued" in PIPELINE_TRANSITIONS.get(run.status, frozenset()):
            _apply_fsm_transition(run, "queued")
            spec = dict(run.dag_spec_json or {})
            spec["retry_count"] = int(spec.get("retry_count", 0)) + 1
            run.dag_spec_json = spec
            retried.append(run.id)
        else:
            skipped.append(run.id)
    if retried:
        record_chain_audit_entry(
            db,
            org_id=_org_for_pipeline_repo(db, rows[0].repo_id),
            action="pipeline_run.bulk_retry",
            resource_type="pipeline_run",
            resource_id=retried[0],
            payload={"retried_count": len(retried), "reason": payload.reason},
        )
    db.commit()
    return {"retried_count": len(retried), "retried_ids": retried, "skipped_ids": skipped}


@router.get("/{run_id}")
def get_pipeline_run(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = _fetch_pipeline_or_404(db, run_id)
    rollup = _stage_rollup_summary(db, run.id)
    repo_durs = [
        float(r.duration_seconds)
        for r in db.execute(select(PipelineRun).where(PipelineRun.repo_id == run.repo_id)).scalars().all()
        if r.duration_seconds > 0
    ]
    repo_avg = round(sum(repo_durs) / len(repo_durs), 2) if repo_durs else 0.0
    data = map_pipeline_run(run)
    data["stage_rollup"] = rollup
    data["duration_delta_vs_repo_avg"] = round(run.duration_seconds - repo_avg, 2)
    return data


@router.patch("/{run_id}")
def update_pipeline_run(
    run_id: str,
    payload: PipelineRunUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = _fetch_pipeline_or_404(db, run_id)
    if payload.status is not None:
        _apply_fsm_transition(run, payload.status.value)
    if payload.dag_spec_json is not None:
        run.dag_spec_json = dict(payload.dag_spec_json)
    if payload.duration_seconds is not None:
        run.duration_seconds = payload.duration_seconds
    record_chain_audit_entry(
        db,
        org_id=_org_for_pipeline_repo(db, run.repo_id),
        action="pipeline_run.update",
        resource_type="pipeline_run",
        resource_id=run.id,
        payload={"status": run.status, "duration_seconds": run.duration_seconds},
    )
    db.commit()
    db.refresh(run)
    return map_pipeline_run(run)


@router.delete("/{run_id}")
def delete_pipeline_run(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = _fetch_pipeline_or_404(db, run_id)
    org_id = _org_for_pipeline_repo(db, run.repo_id)
    run_code = run.run_code
    db.delete(run)
    record_chain_audit_entry(
        db,
        org_id=org_id,
        action="pipeline_run.delete",
        resource_type="pipeline_run",
        resource_id=run_id,
        payload={"run_code": run_code},
    )
    db.commit()
    return {"deleted": True, "id": run_id, "run_code": run_code}


@router.post("/{run_id}/promote")
def promote_pipeline_status(
    run_id: str,
    payload: PipelinePromotePayload = Body(default_factory=PipelinePromotePayload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = _fetch_pipeline_or_404(db, run_id)
    prev = run.status
    if payload.target_status:
        target = payload.target_status
    elif prev == "queued":
        target = "running"
    elif prev == "running":
        target = "passed"
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"No default promotion from '{prev}'")
    _apply_fsm_transition(run, target)
    if payload.duration_seconds is not None:
        run.duration_seconds = payload.duration_seconds
    record_chain_audit_entry(
        db,
        org_id=_org_for_pipeline_repo(db, run.repo_id),
        action="pipeline_run.promote",
        resource_type="pipeline_run",
        resource_id=run.id,
        payload={"from_status": prev, "to_status": target},
    )
    db.commit()
    db.refresh(run)
    return {**map_pipeline_run(run), "previous_status": prev}


@router.post("/{run_id}/cancel")
def cancel_pipeline_run(
    run_id: str,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = _fetch_pipeline_or_404(db, run_id)
    _apply_fsm_transition(run, "cancelled")
    stages = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == run.id)).scalars().all())
    cancelled_stages = 0
    for st in stages:
        if st.status in {"pending", "queued", "running"}:
            st.status = "cancelled"
            cancelled_stages += 1
    db.commit()
    db.refresh(run)
    return {**map_pipeline_run(run), "cancelled_stages": cancelled_stages}


@router.post("/{run_id}/retry")
def retry_pipeline_run(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = _fetch_pipeline_or_404(db, run_id)
    _apply_fsm_transition(run, "queued")
    spec = dict(run.dag_spec_json or {})
    spec["retry_count"] = int(spec.get("retry_count", 0)) + 1
    run.dag_spec_json = spec
    record_chain_audit_entry(
        db,
        org_id=_org_for_pipeline_repo(db, run.repo_id),
        action="pipeline_run.retry",
        resource_type="pipeline_run",
        resource_id=run.id,
        payload={"retry_count": spec["retry_count"]},
    )
    db.commit()
    db.refresh(run)
    return {**map_pipeline_run(run), "retry_count": spec["retry_count"]}


@router.post("/{run_id}/fail")
def mark_pipeline_failed(
    run_id: str,
    payload: PipelineFailPayload = Body(default_factory=PipelineFailPayload),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    run = _fetch_pipeline_or_404(db, run_id)
    _apply_fsm_transition(run, "failed")
    if payload.duration_seconds is not None:
        run.duration_seconds = payload.duration_seconds
    spec = dict(run.dag_spec_json or {})
    spec["failure_reason"] = payload.reason
    run.dag_spec_json = spec
    db.commit()
    db.refresh(run)
    return map_pipeline_run(run)


@router.get("/{run_id}/stages")
def list_pipeline_run_stages(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = _fetch_pipeline_or_404(db, run_id)
    stages = list(
        db.execute(
            select(PipelineStage).where(PipelineStage.pipeline_run_id == run.id).order_by(asc(PipelineStage.stage_order))
        ).scalars().all()
    )
    total_dur = sum(st.duration_seconds for st in stages if not st.is_skipped) or 1.0
    serialized = [
        {
            "id": st.id,
            "name": st.name,
            "stage_order": st.stage_order,
            "depends_on": list(st.depends_on_json or []),
            "fan_in": len(st.depends_on_json or []),
            "status": st.status,
            "is_skipped": st.is_skipped,
            "duration_seconds": st.duration_seconds,
            "duration_share_pct": 0.0 if st.is_skipped else round((st.duration_seconds / total_dur) * 100.0, 2),
        }
        for st in stages
    ]
    return {"run_id": run.id, "run_code": run.run_code, "stages": serialized}


@router.get("/{run_id}/telemetry")
def get_pipeline_live_telemetry(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = _fetch_pipeline_or_404(db, run_id)
    return build_pipeline_telemetry(db, run)


@router.get("/{run_id}/cost")
def get_pipeline_cost_estimate(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    run = _fetch_pipeline_or_404(db, run_id)
    plan = plan_pipeline_dag(
        trigger_mode=run.trigger_mode,
        commit_sha=run.commit_sha,
    )
    return {"run_id": run.id, "run_code": run.run_code, "trigger_mode": run.trigger_mode, **estimate_ci_cost_usd(plan)}


@router.get("/{run_id}/audit")
def get_pipeline_audit_trail(run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    _fetch_pipeline_or_404(db, run_id)
    items = list(
        db.execute(
            select(AuditLog)
            .where(AuditLog.resource_type == "pipeline_run", AuditLog.resource_id == run_id)
            .order_by(desc(AuditLog.sequence))
        ).scalars().all()
    )
    return {
        "pipeline_run_id": run_id,
        "audit_events": len(items),
        "log": [
            {"seq": row.sequence, "op": row.action, "actor": row.actor_label, "details": dict(row.payload_json or {}), "entry_hash": row.entry_hash}
            for row in items
        ],
    }
