"""FastAPI router for CI pipeline stages with DAG cycle validation, topological ordering, critical path, and skip cascading."""

from __future__ import annotations

import secrets
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.ci_dag_engine import (
    DagStageSpec,
    compute_critical_path,
    detect_redundant_dependencies,
    estimate_ci_cost_usd,
    plan_pipeline_dag,
    validate_dag_topology,
)
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import (
    ensure_pipeline_run_or_404,
    map_pipeline_job,
    map_pipeline_stage,
    record_chain_audit_entry,
)
from anvilgit_base.api.v1.schemas import PIPELINE_TRANSITIONS, PipelineStageCreate, PipelineStageUpdate, PipelineStatus
from anvilgit_base.db.models import PipelineJob, PipelineRun, PipelineStage, Repository
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/pipeline-stages", tags=["pipeline-stages"])
_VALID_STAGE_STATUSES = {item.value for item in PipelineStatus}
_STAGE_CSV_COLUMNS = ("id", "pipeline_run_id", "name", "stage_order", "depends_on", "fan_in", "status", "is_skipped", "duration_seconds", "created_at")


class DagValidationRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pipeline_run_id: str | None = None
    stages: list[dict[str, Any]] = Field(default_factory=list)
    strict: bool = True


class SelectivePlanRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pipeline_run_id: str | None = None
    changed_paths: list[str] = Field(default_factory=list)
    trigger_mode: str = Field(default="stack-fast", max_length=32)
    commit_sha: str = Field(default="", max_length=64)
    force_full_on_critical: bool = True


class BulkSkipRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    stage_ids: list[str] = Field(default_factory=list)
    skip: bool = True
    cascade_dependents: bool = True
    force: bool = False
    reason: str = Field(default="selective_ci_optimization", max_length=240)


class BulkReorderRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    pipeline_run_id: str
    ordered_stage_ids: list[str] = Field(default_factory=list)
    validate_dag_order: bool = True


class BulkStageResetRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    stage_ids: list[str] = Field(default_factory=list)
    clear_skip: bool = True


class StageSkipAction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    cascade: bool = True
    force: bool = False
    reason: str = Field(default="manual_skip", max_length=240)


class StageCascadeResultAction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    duration_seconds: float | None = Field(default=None, ge=0.0)
    propagate: bool = True
    note: str = Field(default="", max_length=400)


class StageCloneRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    target_pipeline_run_id: str | None = None
    new_name: str | None = Field(default=None, max_length=96)
    reset_status: bool = True


def _resolve_stage_org_id(db: Session, run: PipelineRun) -> str | None:
    repo = db.execute(select(Repository.org_id).where(Repository.id == run.repo_id)).scalars().first()
    return repo


def _specs_from_rows(rows: list[PipelineStage]) -> list[DagStageSpec]:
    return [
        DagStageSpec(name=r.name, depends_on=tuple(str(d).strip() for d in (r.depends_on_json or []) if str(d).strip()), estimated_seconds=max(1.0, float(r.duration_seconds or 30.0)))
        for r in rows
    ]


def _collect_downstream_stages(rows: list[PipelineStage], root_name: str) -> list[PipelineStage]:
    adjacency: dict[str, list[str]] = defaultdict(list)
    by_name = {row.name: row for row in rows}
    for row in rows:
        for dep in row.depends_on_json or []:
            adjacency[str(dep)].append(row.name)
    queue: deque[str] = deque(adjacency.get(root_name, ()))
    visited: set[str] = set()
    ordered: list[PipelineStage] = []
    while queue:
        current = queue.popleft()
        if current in visited or current == root_name:
            continue
        visited.add(current)
        if current in by_name:
            ordered.append(by_name[current])
        queue.extend(adjacency.get(current, ()))
    return ordered


def _collect_upstream_names(rows: list[PipelineStage], target_name: str) -> list[str]:
    by_name = {row.name: row for row in rows}
    start = by_name.get(target_name)
    if start is None:
        return []
    stack = [str(d) for d in (start.depends_on_json or [])]
    seen: set[str] = set()
    ancestors: list[str] = []
    while stack:
        node = stack.pop()
        if node in seen or node == target_name:
            continue
        seen.add(node)
        ancestors.append(node)
        parent = by_name.get(node)
        if parent is not None:
            stack.extend(str(d) for d in (parent.depends_on_json or []))
    return sorted(ancestors)


def _check_run_dag_or_raise(rows: list[PipelineStage]) -> dict[str, Any]:
    report = validate_dag_topology(_specs_from_rows(rows))
    if not report["valid"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"error": "invalid_stage_dag", "cycle_nodes": report["cycle_nodes"], "missing_dependencies": report["missing_dependencies"]},
        )
    return report


def _project_stage_csv_rows(rows: list[PipelineStage]) -> list[dict[str, Any]]:
    return [
        {
            "id": item.id,
            "pipeline_run_id": item.pipeline_run_id,
            "name": item.name,
            "stage_order": item.stage_order,
            "depends_on": "|".join(item.depends_on_json or []),
            "fan_in": len(item.depends_on_json or []),
            "status": item.status,
            "is_skipped": item.is_skipped,
            "duration_seconds": round(float(item.duration_seconds or 0.0), 3),
            "created_at": item.created_at.isoformat() if item.created_at else "",
        }
        for item in rows
    ]


def _fetch_stage_row(db: Session, stage_id: str) -> PipelineStage:
    row = db.execute(select(PipelineStage).where(PipelineStage.id == stage_id)).scalars().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"PipelineStage '{stage_id}' does not exist")
    return row


def _percentile(sorted_values: list[float], ratio: float) -> float:
    if not sorted_values:
        return 0.0
    pos = (len(sorted_values) - 1) * ratio
    low = int(pos)
    high = min(low + 1, len(sorted_values) - 1)
    return round(sorted_values[low] + (sorted_values[high] - sorted_values[low]) * (pos - low), 2)


@router.get("")
@router.get("/")
def list_pipeline_stages(
    pipeline_run_id: str | None = Query(default=None),
    stage_status: str | None = Query(default=None, alias="status"),
    is_skipped: bool | None = Query(default=None),
    min_order: int | None = Query(default=None, ge=1),
    max_order: int | None = Query(default=None, ge=1),
    q: str | None = Query(default=None),
    sort: str = Query(default="order_asc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List pipeline stages with DAG order, skip, and status filters."""
    stmt = select(PipelineStage)
    if pipeline_run_id:
        stmt = stmt.where(PipelineStage.pipeline_run_id == pipeline_run_id)
    if stage_status:
        stmt = stmt.where(PipelineStage.status == stage_status.strip().lower())
    if is_skipped is not None:
        stmt = stmt.where(PipelineStage.is_skipped == is_skipped)
    if min_order is not None:
        stmt = stmt.where(PipelineStage.stage_order >= min_order)
    if max_order is not None:
        stmt = stmt.where(PipelineStage.stage_order <= max_order)
    if q:
        stmt = stmt.where(PipelineStage.name.ilike(f"%{q.strip()}%"))
    order_col = {"order_asc": asc(PipelineStage.stage_order), "order_desc": desc(PipelineStage.stage_order), "duration_desc": desc(PipelineStage.duration_seconds), "newest": desc(PipelineStage.created_at)}.get(sort, asc(PipelineStage.stage_order))
    page = paginate_query(db, stmt.order_by(order_col, asc(PipelineStage.name)), limit=limit, offset=offset)
    envelope = page.to_dict(map_pipeline_stage)
    envelope["skipped_in_page"] = sum(1 for item in page.items if item.is_skipped)
    envelope["active_in_page"] = len(page.items) - envelope["skipped_in_page"]
    return envelope


@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
def create_pipeline_stage(payload: PipelineStageCreate = Body(default_factory=PipelineStageCreate), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Create a DAG pipeline stage, verifying parent run existence and cycle freedom."""
    run = ensure_pipeline_run_or_404(db, payload.pipeline_run_id)
    siblings = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == run.id).order_by(asc(PipelineStage.stage_order))).scalars().all())
    existing_names = {s.name for s in siblings}
    stage_name = (payload.name or "").strip() or f"stage-{secrets.token_hex(3)}"
    if stage_name in existing_names and payload.name:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Stage '{stage_name}' already exists in pipeline run '{run.id}'")
    if stage_name in existing_names:
        stage_name = f"{stage_name}-{secrets.token_hex(2)}"
    cleaned_deps = list(dict.fromkeys(d.strip() for d in payload.depends_on_json if d and d.strip()))
    if stage_name in cleaned_deps:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Stage '{stage_name}' cannot declare a self-dependency")
    computed_order = payload.stage_order if "stage_order" in payload.model_fields_set else (max((s.stage_order for s in siblings), default=0) + 1)
    candidate = PipelineStage(pipeline_run_id=run.id, name=stage_name, stage_order=computed_order, depends_on_json=cleaned_deps, status="skipped" if payload.is_skipped else payload.status.value, is_skipped=payload.is_skipped, duration_seconds=payload.duration_seconds)
    topo_report = _check_run_dag_or_raise([*siblings, candidate])
    db.add(candidate)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Stage conflict: {exc.orig}") from exc
    record_chain_audit_entry(db, org_id=_resolve_stage_org_id(db, run), action="pipeline_stage.create", resource_type="pipeline_stage", resource_id=candidate.id, payload={"pipeline_run_id": run.id, "name": candidate.name, "depends_on": cleaned_deps})
    db.commit()
    db.refresh(candidate)
    return {**map_pipeline_stage(candidate), "dag_layers": topo_report["layers"]}


@router.get("/stats")
def get_pipeline_stage_stats(pipeline_run_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compute stage execution counts, skip savings, fan-in metrics, and duration percentiles."""
    stmt = select(PipelineStage).where(PipelineStage.pipeline_run_id == pipeline_run_id) if pipeline_run_id else select(PipelineStage)
    rows = list(db.execute(stmt).scalars().all())
    by_status: dict[str, int] = defaultdict(int)
    per_run: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "skipped": 0, "failed": 0, "passed": 0})
    active_durations: list[float] = []
    skipped_count = 0
    max_fan_in = 0
    for item in rows:
        by_status[item.status] += 1
        bucket = per_run[item.pipeline_run_id]
        bucket["total"] += 1
        if item.is_skipped:
            skipped_count += 1
            bucket["skipped"] += 1
        else:
            active_durations.append(float(item.duration_seconds or 0.0))
        if item.status in {"failed", "passed"}:
            bucket[item.status] += 1
        max_fan_in = max(max_fan_in, len(item.depends_on_json or []))
    active_durations.sort()
    total = len(rows)
    return {
        "total_stages": total,
        "active_stages": total - skipped_count,
        "skipped_stages": skipped_count,
        "skip_rate_pct": round((skipped_count / total) * 100.0, 2) if total else 0.0,
        "by_status": dict(sorted(by_status.items())),
        "max_fan_in": max_fan_in,
        "duration_stats": {"total_active_seconds": round(sum(active_durations), 2), "avg_seconds": round(sum(active_durations) / len(active_durations), 2) if active_durations else 0.0, "p50_seconds": _percentile(active_durations, 0.50), "p95_seconds": _percentile(active_durations, 0.95), "max_seconds": round(max(active_durations), 2) if active_durations else 0.0},
        "runs_represented": len(per_run),
        "per_run_summary": dict(list(per_run.items())[:25]),
    }


@router.get("/export", response_model=None)
def export_pipeline_stages(fmt: str = Query(default="json", pattern="^(json|jsonl|csv)$"), pipeline_run_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> Response | dict[str, Any]:
    """Export pipeline stages as JSON envelope, JSONL stream, or OWASP-safe CSV."""
    stmt = select(PipelineStage).order_by(asc(PipelineStage.pipeline_run_id), asc(PipelineStage.stage_order))
    if pipeline_run_id:
        stmt = stmt.where(PipelineStage.pipeline_run_id == pipeline_run_id)
    rows = list(db.execute(stmt).scalars().all())
    if fmt == "csv":
        filename = sanitize_export_filename("pipeline_stages_export", default_ext=".csv")
        return Response(content=rows_to_csv_bytes(_project_stage_csv_rows(rows), fieldnames=_STAGE_CSV_COLUMNS), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    if fmt == "jsonl":
        filename = sanitize_export_filename("pipeline_stages_export", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes([map_pipeline_stage(r) for r in rows]), media_type="application/x-ndjson; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    return {"count": len(rows), "exported_at": datetime.now(timezone.utc).isoformat(), "items": [map_pipeline_stage(r) for r in rows]}


@router.get("/export.csv", response_model=None)
def export_pipeline_stages_csv(pipeline_run_id: str | None = Query(default=None), include_skipped: bool = Query(default=True), db: Session = Depends(get_db)) -> Response:
    """Download pipeline stages strictly as formula-neutralized CSV."""
    stmt = select(PipelineStage).order_by(asc(PipelineStage.pipeline_run_id), asc(PipelineStage.stage_order))
    if pipeline_run_id:
        stmt = stmt.where(PipelineStage.pipeline_run_id == pipeline_run_id)
    if not include_skipped:
        stmt = stmt.where(PipelineStage.is_skipped.is_(False))
    rows = list(db.execute(stmt).scalars().all())
    filename = sanitize_export_filename("anvilgit_pipeline_stages", default_ext=".csv")
    return Response(content=rows_to_csv_bytes(_project_stage_csv_rows(rows), fieldnames=_STAGE_CSV_COLUMNS), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{filename}"', "X-Include-Skipped": str(include_skipped).lower()})


@router.get("/run/{pipeline_run_id}/topology")
def get_run_stage_topology(pipeline_run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compute Kahn topological execution layers and cycle diagnostics for a pipeline run."""
    run = ensure_pipeline_run_or_404(db, pipeline_run_id)
    rows = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == run.id).order_by(asc(PipelineStage.stage_order))).scalars().all())
    topo = validate_dag_topology(_specs_from_rows(rows))
    by_name = {row.name: row for row in rows}
    layer_cards = [
        {"layer_index": idx, "parallel_width": len(names), "stages": [{"id": by_name[n].id, "name": n, "status": by_name[n].status, "is_skipped": by_name[n].is_skipped, "duration_seconds": by_name[n].duration_seconds} for n in names if n in by_name]}
        for idx, names in enumerate(topo["layers"])
    ]
    return {"pipeline_run_id": run.id, "run_code": run.run_code, "valid": topo["valid"], "stage_count": len(rows), "cycle_nodes": topo["cycle_nodes"], "missing_dependencies": topo["missing_dependencies"], "topological_order": topo["topological_order"], "layers": layer_cards}


@router.get("/run/{pipeline_run_id}/critical-path")
def get_run_critical_path(pipeline_run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Calculate CPM earliest/latest schedule windows, slack, makespan, and speedup."""
    run = ensure_pipeline_run_or_404(db, pipeline_run_id)
    rows = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == run.id)).scalars().all())
    if not rows:
        return {"pipeline_run_id": run.id, "valid": True, "critical_path": [], "serial_seconds": 0.0, "parallel_makespan_seconds": 0.0, "speedup_factor": 1.0, "schedule": []}
    topo = _check_run_dag_or_raise(rows)
    durations = {r.name: 0.0 if r.is_skipped else max(0.0, float(r.duration_seconds or 0.0)) for r in rows}
    es, ef, ls, lf, critical = compute_critical_path(_specs_from_rows(rows), topo["topological_order"], durations)
    serial = round(sum(durations.values()), 2)
    makespan = round(max(ef.values(), default=0.0), 2)
    critical_set = set(critical)
    schedule = [{"stage": n, "duration_seconds": durations[n], "earliest_start_s": es[n], "earliest_finish_s": ef[n], "latest_start_s": ls[n], "latest_finish_s": lf[n], "slack_s": round(max(0.0, ls[n] - es[n]), 2), "on_critical_path": n in critical_set} for n in topo["topological_order"]]
    return {"pipeline_run_id": run.id, "valid": True, "critical_path": critical, "serial_seconds": serial, "parallel_makespan_seconds": makespan, "speedup_factor": round(serial / makespan, 2) if makespan > 0 else 1.0, "schedule": schedule}


@router.get("/run/{pipeline_run_id}/redundant-deps")
def get_run_redundant_dependencies(pipeline_run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Identify transitive redundant dependency edges in a pipeline run's stage DAG."""
    run = ensure_pipeline_run_or_404(db, pipeline_run_id)
    rows = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == run.id)).scalars().all())
    redundant = detect_redundant_dependencies(_specs_from_rows(rows))
    return {"pipeline_run_id": run.id, "stage_count": len(rows), "redundant_count": len(redundant), "redundant_edges": redundant}


@router.post("/validate-dag")
def validate_stage_dag_dry_run(payload: DagValidationRequest = Body(default_factory=DagValidationRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Dry-run Kahn cycle detection and missing-dependency verification for stage definitions."""
    specs: list[DagStageSpec] = []
    if payload.stages:
        for entry in payload.stages:
            name = str(entry.get("name", "")).strip()
            if not name:
                continue
            deps = tuple(str(d).strip() for d in (entry.get("depends_on") or entry.get("depends_on_json") or []) if str(d).strip())
            est = max(1.0, float(entry.get("estimated_seconds", entry.get("duration_seconds", 30.0)) or 30.0))
            specs.append(DagStageSpec(name=name, depends_on=deps, estimated_seconds=est))
    elif payload.pipeline_run_id:
        ensure_pipeline_run_or_404(db, payload.pipeline_run_id)
        rows = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == payload.pipeline_run_id)).scalars().all())
        specs = _specs_from_rows(rows)
    report = validate_dag_topology(specs)
    if not report["valid"] and payload.strict:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"error": "dag_validation_failed", "cycle_nodes": report["cycle_nodes"], "missing_dependencies": report["missing_dependencies"]})
    return {"stage_count": len(specs), "redundant_edges": detect_redundant_dependencies(specs), **report}


@router.post("/plan-selective")
def simulate_selective_stage_plan(payload: SelectivePlanRequest = Body(default_factory=SelectivePlanRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Simulate selective stack-fast vs merge-queue stage skipping and USD compute savings."""
    raw_specs: list[DagStageSpec] | None = None
    if payload.pipeline_run_id:
        ensure_pipeline_run_or_404(db, payload.pipeline_run_id)
        rows = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == payload.pipeline_run_id)).scalars().all())
        if rows:
            raw_specs = _specs_from_rows(rows)
    plan = plan_pipeline_dag(stages=raw_specs, changed_paths=payload.changed_paths, trigger_mode=payload.trigger_mode, commit_sha=payload.commit_sha, force_full_on_critical=payload.force_full_on_critical)
    return {"plan": plan.to_dict(), "cost_estimate": estimate_ci_cost_usd(plan, specs=raw_specs)}


@router.post("/bulk-skip")
def bulk_skip_stages(payload: BulkSkipRequest = Body(default_factory=BulkSkipRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Bulk skip or unskip stages with optional downstream cascade and passed-stage guard."""
    if not payload.stage_ids:
        return {"updated_ids": [], "skipped_guard_ids": [], "cascaded_ids": []}
    rows = list(db.execute(select(PipelineStage).where(PipelineStage.id.in_(payload.stage_ids))).scalars().all())
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No matching pipeline stages found")
    updated: list[str] = []
    guarded: list[str] = []
    cascaded: list[str] = []
    by_run: dict[str, list[PipelineStage]] = defaultdict(list)
    for row in rows:
        by_run[row.pipeline_run_id].append(row)
    for run_id, targets in by_run.items():
        siblings = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == run_id)).scalars().all())
        for stage in targets:
            if payload.skip and stage.status == "passed" and not payload.force:
                guarded.append(stage.id)
                continue
            stage.is_skipped = payload.skip
            stage.status = "skipped" if payload.skip else "queued"
            updated.append(stage.id)
            if payload.skip and payload.cascade_dependents:
                for child in _collect_downstream_stages(siblings, stage.name):
                    if child.status == "passed" and not payload.force:
                        guarded.append(child.id)
                        continue
                    child.is_skipped = True
                    child.status = "skipped"
                    if child.id not in updated and child.id not in cascaded:
                        cascaded.append(child.id)
        run = db.execute(select(PipelineRun).where(PipelineRun.id == run_id)).scalars().first()
        if run is not None:
            record_chain_audit_entry(db, org_id=_resolve_stage_org_id(db, run), action="pipeline_stage.bulk_skip", resource_type="pipeline_run", resource_id=run_id, payload={"skip": payload.skip, "reason": payload.reason, "updated_count": len(updated)})
    db.commit()
    return {"updated_ids": updated, "cascaded_ids": cascaded, "skipped_guard_ids": sorted(set(guarded))}


@router.post("/bulk-reorder")
def bulk_reorder_stages(payload: BulkReorderRequest = Body(default_factory=BulkReorderRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Atomically reorder stages inside a pipeline run, checking DAG prerequisite order."""
    run = ensure_pipeline_run_or_404(db, payload.pipeline_run_id)
    rows = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == run.id)).scalars().all())
    by_id = {row.id: row for row in rows}
    unknown = [sid for sid in payload.ordered_stage_ids if sid not in by_id]
    if unknown:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Unknown stage IDs for run '{run.id}': {unknown}")
    new_pos = {sid: idx for idx, sid in enumerate(payload.ordered_stage_ids, start=1)}
    name_to_pos = {by_id[sid].name: pos for sid, pos in new_pos.items()}
    if payload.validate_dag_order:
        violations = [f"{by_id[sid].name}({pos}) before dependency {dep}({name_to_pos[str(dep)]})" for sid, pos in new_pos.items() for dep in (by_id[sid].depends_on_json or []) if str(dep) in name_to_pos and name_to_pos[str(dep)] >= pos]
        if violations:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail={"error": "order_violates_dag", "violations": violations})
    for sid, pos in new_pos.items():
        by_id[sid].stage_order = pos
    record_chain_audit_entry(db, org_id=_resolve_stage_org_id(db, run), action="pipeline_stage.bulk_reorder", resource_type="pipeline_run", resource_id=run.id, payload={"reordered_count": len(new_pos)})
    db.commit()
    return {"pipeline_run_id": run.id, "reordered": [{"id": sid, "name": by_id[sid].name, "stage_order": by_id[sid].stage_order} for sid in payload.ordered_stage_ids]}


@router.post("/bulk-reset")
def bulk_reset_stages(payload: BulkStageResetRequest = Body(default_factory=BulkStageResetRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Reset failed, cancelled, or skipped stages back into queued execution state."""
    if not payload.stage_ids:
        return {"reset_ids": [], "ignored_ids": []}
    rows = list(db.execute(select(PipelineStage).where(PipelineStage.id.in_(payload.stage_ids))).scalars().all())
    reset_ids: list[str] = []
    ignored_ids: list[str] = []
    for stage in rows:
        if stage.status in {"failed", "cancelled", "skipped"}:
            stage.status = "queued"
            if payload.clear_skip:
                stage.is_skipped = False
            reset_ids.append(stage.id)
        else:
            ignored_ids.append(stage.id)
    db.commit()
    return {"reset_ids": reset_ids, "ignored_ids": ignored_ids}


@router.get("/bottlenecks")
def list_stage_bottlenecks(top_n: int = Query(default=10, ge=1, le=50), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Rank slowest non-skipped stages paired with downstream fan-out pressure."""
    rows = list(db.execute(select(PipelineStage).where(PipelineStage.is_skipped.is_(False))).scalars().all())
    fan_out_map: dict[tuple[str, str], int] = defaultdict(int)
    for item in rows:
        for dep in item.depends_on_json or []:
            fan_out_map[(item.pipeline_run_id, str(dep))] += 1
    scored = sorted(rows, key=lambda r: (-(float(r.duration_seconds or 0.0) * (1.0 + 0.25 * fan_out_map[(r.pipeline_run_id, r.name)])), -float(r.duration_seconds or 0.0)))[:top_n]
    return {
        "evaluated_stages": len(rows),
        "bottlenecks": [
            {"id": st.id, "pipeline_run_id": st.pipeline_run_id, "name": st.name, "status": st.status, "duration_seconds": st.duration_seconds, "fan_in": len(st.depends_on_json or []), "fan_out": fan_out_map[(st.pipeline_run_id, st.name)], "impact_score": round(float(st.duration_seconds or 0.0) * (1.0 + 0.25 * fan_out_map[(st.pipeline_run_id, st.name)]), 2)}
            for st in scored
        ],
    }


@router.get("/enums")
def get_pipeline_stage_enums() -> dict[str, Any]:
    """Return allowed pipeline stage statuses and FSM transition rules."""
    return {"statuses": sorted(_VALID_STAGE_STATUSES), "transitions": {k: sorted(v) for k, v in PIPELINE_TRANSITIONS.items()}, "csv_columns": list(_STAGE_CSV_COLUMNS)}


@router.get("/{stage_id}")
def get_pipeline_stage_detail(stage_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retrieve a single stage alongside parent run info, upstream/downstream graph, and jobs."""
    stage = _fetch_stage_row(db, stage_id)
    run = db.execute(select(PipelineRun).where(PipelineRun.id == stage.pipeline_run_id)).scalars().first()
    siblings = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == stage.pipeline_run_id)).scalars().all())
    jobs = list(db.execute(select(PipelineJob).where(PipelineJob.stage_id == stage.id)).scalars().all())
    detail = map_pipeline_stage(stage)
    detail["run_code"] = run.run_code if run is not None else None
    detail["upstream_stages"] = _collect_upstream_names(siblings, stage.name)
    detail["downstream_stages"] = [c.name for c in _collect_downstream_stages(siblings, stage.name)]
    detail["job_count"] = len(jobs)
    detail["failed_job_count"] = sum(1 for j in jobs if j.status == "failed")
    return detail


@router.patch("/{stage_id}")
def update_pipeline_stage(stage_id: str, payload: PipelineStageUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Update stage order, dependencies, status, skip flag, or duration with DAG & FSM guards."""
    stage = _fetch_stage_row(db, stage_id)
    fields = payload.model_fields_set
    if "status" in fields and payload.status is not None and payload.status.value != stage.status:
        allowed = PIPELINE_TRANSITIONS.get(stage.status, frozenset())
        if stage.status in PIPELINE_TRANSITIONS and payload.status.value not in allowed:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Cannot transition stage from '{stage.status}' to '{payload.status.value}'")
        stage.status = payload.status.value
    if "stage_order" in fields and payload.stage_order is not None:
        stage.stage_order = payload.stage_order
    if "is_skipped" in fields and payload.is_skipped is not None:
        stage.is_skipped = payload.is_skipped
        if payload.is_skipped and stage.status == "queued":
            stage.status = "skipped"
    if "duration_seconds" in fields and payload.duration_seconds is not None:
        stage.duration_seconds = payload.duration_seconds
    if "depends_on_json" in fields and payload.depends_on_json is not None:
        cleaned = list(dict.fromkeys(d.strip() for d in payload.depends_on_json if d and d.strip()))
        if stage.name in cleaned:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Stage cannot depend on itself")
        stage.depends_on_json = cleaned
        _check_run_dag_or_raise(list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == stage.pipeline_run_id)).scalars().all()))
    db.commit()
    db.refresh(stage)
    return map_pipeline_stage(stage)


@router.delete("/{stage_id}")
def delete_pipeline_stage(stage_id: str, force: bool = Query(default=False), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a stage, guarding downstream dependents unless force=True strips the reference."""
    stage = _fetch_stage_row(db, stage_id)
    siblings = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == stage.pipeline_run_id)).scalars().all())
    dependents = [row for row in siblings if stage.name in (row.depends_on_json or [])]
    if dependents and not force:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"error": "stage_has_dependents", "dependents": [d.name for d in dependents], "hint": "Pass force=true to unlink downstream references before deletion"})
    unlinked = []
    for child in dependents:
        child.depends_on_json = [d for d in (child.depends_on_json or []) if d != stage.name]
        unlinked.append(child.id)
    run = db.execute(select(PipelineRun).where(PipelineRun.id == stage.pipeline_run_id)).scalars().first()
    org_id = _resolve_stage_org_id(db, run) if run is not None else None
    deleted_name = stage.name
    db.delete(stage)
    record_chain_audit_entry(db, org_id=org_id, action="pipeline_stage.delete", resource_type="pipeline_stage", resource_id=stage_id, payload={"name": deleted_name, "unlinked_dependents": unlinked, "force": force})
    db.commit()
    return {"deleted": True, "id": stage_id, "name": deleted_name, "unlinked_dependents": unlinked}


@router.post("/{stage_id}/skip")
def skip_pipeline_stage(stage_id: str, payload: StageSkipAction = Body(default_factory=StageSkipAction), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Mark a stage skipped and optionally cascade skip across downstream DAG dependents."""
    stage = _fetch_stage_row(db, stage_id)
    if stage.status == "passed" and not payload.force:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Passed stage cannot be skipped without force=true")
    stage.is_skipped = True
    stage.status = "skipped"
    cascaded_names: list[str] = []
    if payload.cascade:
        siblings = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == stage.pipeline_run_id)).scalars().all())
        for child in _collect_downstream_stages(siblings, stage.name):
            if child.status != "passed" or payload.force:
                child.is_skipped = True
                child.status = "skipped"
                cascaded_names.append(child.name)
    run = db.execute(select(PipelineRun).where(PipelineRun.id == stage.pipeline_run_id)).scalars().first()
    if run is not None:
        record_chain_audit_entry(db, org_id=_resolve_stage_org_id(db, run), action="pipeline_stage.skip", resource_type="pipeline_stage", resource_id=stage.id, payload={"reason": payload.reason, "cascaded": cascaded_names})
    db.commit()
    db.refresh(stage)
    return {"stage": map_pipeline_stage(stage), "cascaded_stages": cascaded_names, "reason": payload.reason}


@router.post("/{stage_id}/unskip")
def unskip_pipeline_stage(stage_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Restore a skipped stage back to queued after confirming prerequisite stages."""
    stage = _fetch_stage_row(db, stage_id)
    if not stage.is_skipped and stage.status != "skipped":
        return {"stage": map_pipeline_stage(stage), "changed": False, "blocked_by": []}
    siblings = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == stage.pipeline_run_id)).scalars().all())
    by_name = {s.name: s for s in siblings}
    blocked_by = [d for d in (stage.depends_on_json or []) if d in by_name and by_name[d].status in {"failed", "cancelled"}]
    stage.is_skipped = False
    stage.status = "queued"
    db.commit()
    db.refresh(stage)
    return {"stage": map_pipeline_stage(stage), "changed": True, "blocked_by": blocked_by}


@router.post("/{stage_id}/cascade-pass")
def cascade_stage_pass(stage_id: str, payload: StageCascadeResultAction = Body(default_factory=StageCascadeResultAction), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Mark a stage passed and compute which downstream stages now have all deps satisfied."""
    stage = _fetch_stage_row(db, stage_id)
    stage.status = "passed"
    stage.is_skipped = False
    if payload.duration_seconds is not None:
        stage.duration_seconds = payload.duration_seconds
    siblings = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == stage.pipeline_run_id)).scalars().all())
    by_name = {s.name: s for s in siblings}
    ready_downstream: list[str] = []
    if payload.propagate:
        for other in siblings:
            if other.id == stage.id or other.is_skipped or other.status not in {"queued", "pending"}:
                continue
            deps = other.depends_on_json or []
            if stage.name in deps and all(by_name[d].status in {"passed", "skipped"} for d in deps if d in by_name):
                other.status = "queued"
                ready_downstream.append(other.name)
    run = db.execute(select(PipelineRun).where(PipelineRun.id == stage.pipeline_run_id)).scalars().first()
    if run is not None:
        record_chain_audit_entry(db, org_id=_resolve_stage_org_id(db, run), action="pipeline_stage.cascade_pass", resource_type="pipeline_stage", resource_id=stage.id, payload={"ready_downstream": ready_downstream, "note": payload.note})
    db.commit()
    db.refresh(stage)
    return {"stage": map_pipeline_stage(stage), "unblocked_stages": ready_downstream}


@router.post("/{stage_id}/cascade-fail")
def cascade_stage_fail(stage_id: str, payload: StageCascadeResultAction = Body(default_factory=StageCascadeResultAction), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Mark a stage failed and cancel/skip downstream transitive dependents."""
    stage = _fetch_stage_row(db, stage_id)
    stage.status = "failed"
    stage.is_skipped = False
    if payload.duration_seconds is not None:
        stage.duration_seconds = payload.duration_seconds
    cancelled_downstream: list[str] = []
    if payload.propagate:
        siblings = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == stage.pipeline_run_id)).scalars().all())
        for child in _collect_downstream_stages(siblings, stage.name):
            if child.status not in {"passed", "failed"}:
                child.status = "cancelled"
                child.is_skipped = True
                cancelled_downstream.append(child.name)
    run = db.execute(select(PipelineRun).where(PipelineRun.id == stage.pipeline_run_id)).scalars().first()
    if run is not None:
        record_chain_audit_entry(db, org_id=_resolve_stage_org_id(db, run), action="pipeline_stage.cascade_fail", resource_type="pipeline_stage", resource_id=stage.id, payload={"cancelled_downstream": cancelled_downstream, "note": payload.note})
    db.commit()
    db.refresh(stage)
    return {"stage": map_pipeline_stage(stage), "cancelled_downstream": cancelled_downstream}


@router.post("/{stage_id}/clone", status_code=status.HTTP_201_CREATED)
def clone_pipeline_stage(stage_id: str, payload: StageCloneRequest = Body(default_factory=StageCloneRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Clone a pipeline stage into the same run or another verified pipeline run."""
    source = _fetch_stage_row(db, stage_id)
    target_run = ensure_pipeline_run_or_404(db, payload.target_pipeline_run_id or source.pipeline_run_id)
    siblings = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == target_run.id)).scalars().all())
    existing_names = {s.name for s in siblings}
    candidate_name = (payload.new_name or f"{source.name}-copy").strip()
    if candidate_name in existing_names:
        candidate_name = f"{candidate_name}-{secrets.token_hex(2)}"
    safe_deps = [d for d in (source.depends_on_json or []) if d in existing_names]
    clone = PipelineStage(pipeline_run_id=target_run.id, name=candidate_name, stage_order=max((s.stage_order for s in siblings), default=0) + 1, depends_on_json=safe_deps, status="queued" if payload.reset_status else source.status, is_skipped=False if payload.reset_status else source.is_skipped, duration_seconds=source.duration_seconds)
    db.add(clone)
    db.commit()
    db.refresh(clone)
    return {"source_id": source.id, "cloned": map_pipeline_stage(clone)}


@router.get("/{stage_id}/dependencies")
def get_stage_dependencies(stage_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Inspect direct/transitive upstream ancestors and downstream dependents of a stage."""
    stage = _fetch_stage_row(db, stage_id)
    siblings = list(db.execute(select(PipelineStage).where(PipelineStage.pipeline_run_id == stage.pipeline_run_id)).scalars().all())
    upstream_all = _collect_upstream_names(siblings, stage.name)
    downstream_rows = _collect_downstream_stages(siblings, stage.name)
    return {"stage_id": stage.id, "name": stage.name, "direct_dependencies": list(stage.depends_on_json or []), "transitive_ancestors": upstream_all, "downstream_dependents": [{"id": r.id, "name": r.name, "status": r.status} for r in downstream_rows], "fan_in": len(stage.depends_on_json or []), "fan_out": len(downstream_rows)}


@router.get("/{stage_id}/jobs")
def list_stage_child_jobs(stage_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """List pipeline jobs belonging to a stage with execution status summary."""
    stage = _fetch_stage_row(db, stage_id)
    jobs = list(db.execute(select(PipelineJob).where(PipelineJob.stage_id == stage.id).order_by(asc(PipelineJob.name))).scalars().all())
    counts: dict[str, int] = defaultdict(int)
    for job in jobs:
        counts[job.status] += 1
    return {"stage_id": stage.id, "stage_name": stage.name, "total_jobs": len(jobs), "status_counts": dict(counts), "items": [map_pipeline_job(j) for j in jobs]}
