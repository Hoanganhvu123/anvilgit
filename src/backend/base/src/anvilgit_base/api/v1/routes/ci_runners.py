"""FastAPI router for CI runners covering heartbeats, slot headroom, drain lifecycle, label matching, and stale sweeps."""

from __future__ import annotations

import secrets
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import asc, desc, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.ci_dag_engine import compute_runner_fleet_capacity
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import (
    ensure_org_or_404,
    map_ci_runner,
    map_pipeline_job,
    pick_optimal_runner,
    record_chain_audit_entry,
)
from anvilgit_base.api.v1.schemas import (
    CiRunnerCreate,
    CiRunnerUpdate,
    RunnerStatus,
    compute_runner_headroom,
)
from anvilgit_base.db.models import CiRunner, PipelineJob
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/runners", tags=["runners"])

_RUNNER_KINDS = ("ephemeral_firecracker", "docker_dind", "bare_metal", "macos_arm64", "gpu_worker")
_DEFAULT_STALE_SECONDS = 180
_RUNNER_CSV_COLUMNS = ("id", "org_id", "name", "runner_kind", "labels", "status", "cpu_cores", "memory_mb", "active_jobs", "available_slots", "last_heartbeat_at")


class HeartbeatRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    active_jobs: int | None = Field(default=None, ge=0)
    labels_json: list[str] | None = None
    cpu_cores: int | None = Field(default=None, ge=1, le=256)
    memory_mb: int | None = Field(default=None, ge=512, le=1048576)


class RunnerMatchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = None
    required_labels: list[str] = Field(default_factory=list)
    min_cpu_cores: int = Field(default=1, ge=1, le=256)
    min_memory_mb: int = Field(default=512, ge=256, le=1048576)
    require_available_slot: bool = True


class StaleSweepRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = None
    stale_after_seconds: int = Field(default=_DEFAULT_STALE_SECONDS, ge=10, le=86400)
    execute: bool = False


class BulkRunnerStatusRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    runner_ids: list[str] = Field(default_factory=list)
    target_status: RunnerStatus = RunnerStatus.DRAINING
    force: bool = False


class PlacementWorkloadItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    job_name: str = Field(default="ci-job", max_length=120)
    labels: list[str] = Field(default_factory=list)
    cpu_cores: int = Field(default=2, ge=1, le=256)
    memory_mb: int = Field(default=2048, ge=256, le=1048576)


class PlacementSimulationRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = None
    workloads: list[PlacementWorkloadItem] = Field(default_factory=list)


class RunnerForceAction(BaseModel):
    model_config = ConfigDict(extra="ignore")
    force: bool = False
    reason: str = Field(default="operator_action", max_length=200)


class RunnerLabelMutation(BaseModel):
    model_config = ConfigDict(extra="ignore")
    mode: str = Field(default="merge", pattern="^(merge|replace|remove)$")
    labels: list[str] = Field(default_factory=list)


def _heartbeat_age_seconds(runner: CiRunner, now: datetime | None = None) -> float:
    ref = now or datetime.now(timezone.utc)
    hb = runner.last_heartbeat_at
    if hb is None:
        return 1e9
    aware = hb if hb.tzinfo else hb.replace(tzinfo=timezone.utc)
    return round(max(0.0, (ref - aware).total_seconds()), 2)


def _normalize_labels(raw: list[str]) -> list[str]:
    seen: list[str] = []
    for entry in raw:
        cleaned = entry.strip().lower()
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return seen


def _runner_by_id_or_404(db: Session, runner_id: str) -> CiRunner:
    row = db.execute(select(CiRunner).where(CiRunner.id == runner_id)).scalars().first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"CiRunner '{runner_id}' not found in registry",
        )
    return row


def _build_runner_csv_matrix(runners: list[CiRunner]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for runner in runners:
        hr = compute_runner_headroom(runner.cpu_cores, runner.memory_mb, runner.active_jobs)
        records.append(
            {
                "id": runner.id,
                "org_id": runner.org_id,
                "name": runner.name,
                "runner_kind": runner.runner_kind,
                "labels": "|".join(runner.labels_json or []),
                "status": runner.status,
                "cpu_cores": runner.cpu_cores,
                "memory_mb": runner.memory_mb,
                "active_jobs": runner.active_jobs,
                "available_slots": hr["available_slots"],
                "last_heartbeat_at": runner.last_heartbeat_at.isoformat() if runner.last_heartbeat_at else "",
            }
        )
    return records


def _classify_health_band(runner: CiRunner, stale_threshold_s: int = _DEFAULT_STALE_SECONDS) -> str:
    age = _heartbeat_age_seconds(runner)
    if runner.status == "offline":
        return "offline"
    if age > stale_threshold_s:
        return "stale"
    if runner.status == "draining":
        return "draining"
    hr = compute_runner_headroom(runner.cpu_cores, runner.memory_mb, runner.active_jobs)
    if hr["saturated"]:
        return "saturated"
    return "healthy"


@router.get("")
@router.get("/")
def list_ci_runners(
    org_id: str | None = Query(default=None),
    runner_status: str | None = Query(default=None, alias="status"),
    runner_kind: str | None = Query(default=None),
    label: str | None = Query(default=None),
    min_cpu: int | None = Query(default=None, ge=1),
    min_memory_mb: int | None = Query(default=None, ge=256),
    available_only: bool = Query(default=False),
    q: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List CI runners with org, status, kind, label, hardware floor, and headroom filtering."""
    stmt = select(CiRunner)
    if org_id:
        stmt = stmt.where(CiRunner.org_id == org_id)
    if runner_status:
        stmt = stmt.where(CiRunner.status == runner_status.strip().lower())
    if runner_kind:
        stmt = stmt.where(CiRunner.runner_kind == runner_kind.strip().lower())
    if min_cpu is not None:
        stmt = stmt.where(CiRunner.cpu_cores >= min_cpu)
    if min_memory_mb is not None:
        stmt = stmt.where(CiRunner.memory_mb >= min_memory_mb)
    if q:
        stmt = stmt.where(CiRunner.name.ilike(f"%{q.strip()}%"))
    stmt = stmt.order_by(asc(CiRunner.name))
    if not label and not available_only:
        return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_ci_runner)
    candidates = list(db.execute(stmt).scalars().all())
    needle = label.strip().lower() if label else ""
    filtered: list[CiRunner] = []
    for item in candidates:
        labels_low = {lbl.lower() for lbl in (item.labels_json or [])}
        if needle and needle not in labels_low:
            continue
        if available_only:
            hr = compute_runner_headroom(item.cpu_cores, item.memory_mb, item.active_jobs)
            if item.status not in {"online", "busy"} or hr["available_slots"] <= 0:
                continue
        filtered.append(item)
    sliced = filtered[offset : offset + limit]
    return {
        "items": [map_ci_runner(r) for r in sliced],
        "total": len(filtered),
        "limit": limit,
        "offset": offset,
        "has_more": (offset + len(sliced)) < len(filtered),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
def register_ci_runner(
    payload: CiRunnerCreate = Body(default_factory=CiRunnerCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Register a CI runner with unique name generation and offline active-job guard."""
    org = ensure_org_or_404(db, payload.org_id)
    if payload.status == RunnerStatus.OFFLINE and payload.active_jobs > 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Offline runner cannot report active_jobs > 0")
    runner_name = (payload.name or "").strip() or f"runner-{secrets.token_hex(4)}"
    labels = _normalize_labels(payload.labels_json) or ["linux", "ephemeral"]
    runner = CiRunner(
        org_id=org.id,
        name=runner_name,
        runner_kind=payload.runner_kind,
        labels_json=labels,
        status=payload.status.value,
        cpu_cores=payload.cpu_cores,
        memory_mb=payload.memory_mb,
        active_jobs=payload.active_jobs,
        last_heartbeat_at=datetime.now(timezone.utc),
    )
    db.add(runner)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Runner name '{runner_name}' is already registered") from exc
    record_chain_audit_entry(db, org_id=org.id, action="ci_runner.register", resource_type="ci_runner", resource_id=runner.id, payload={"name": runner.name, "kind": runner.runner_kind, "cpu_cores": runner.cpu_cores})
    db.commit()
    db.refresh(runner)
    return map_ci_runner(runner)


@router.get("/stats")
def get_ci_runner_stats(
    org_id: str | None = Query(default=None),
    stale_after_seconds: int = Query(default=_DEFAULT_STALE_SECONDS, ge=10, le=86400),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate CI runner pool statuses, hardware totals, saturation, and heartbeat lag."""
    stmt = select(CiRunner)
    if org_id:
        stmt = stmt.where(CiRunner.org_id == org_id)
    runners = list(db.execute(stmt).scalars().all())
    by_status: Counter[str] = Counter()
    by_kind: Counter[str] = Counter()
    saturated_count = 0
    stale_count = 0
    now = datetime.now(timezone.utc)
    for runner in runners:
        by_status[runner.status] += 1
        by_kind[runner.runner_kind] += 1
        hr = compute_runner_headroom(runner.cpu_cores, runner.memory_mb, runner.active_jobs)
        if hr["saturated"]:
            saturated_count += 1
        if runner.status in {"online", "busy"} and _heartbeat_age_seconds(runner, now) > stale_after_seconds:
            stale_count += 1
    return {"total_runners": len(runners), "by_status": dict(by_status), "by_kind": dict(by_kind), "total_cpu_cores": sum(r.cpu_cores for r in runners), "total_memory_mb": sum(r.memory_mb for r in runners), "total_active_jobs": sum(r.active_jobs for r in runners), "saturated_runners": saturated_count, "stale_runners": stale_count, "stale_threshold_seconds": stale_after_seconds}


@router.get("/capacity")
def get_runner_pool_capacity(
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute fleet slot headroom, utilization percentage, and autoscale recommendation."""
    stmt = select(CiRunner)
    if org_id:
        stmt = stmt.where(CiRunner.org_id == org_id)
    runners = list(db.execute(stmt).scalars().all())
    fleet = compute_runner_fleet_capacity(runners)
    total_slots = 0
    available_slots = 0
    per_runner: list[dict[str, Any]] = []
    for r in runners:
        hr = compute_runner_headroom(r.cpu_cores, r.memory_mb, r.active_jobs)
        if r.status in {"online", "busy"}:
            total_slots += hr["max_slots"]
            available_slots += hr["available_slots"]
        per_runner.append({"id": r.id, "name": r.name, "status": r.status, **hr})
    if fleet["utilization_pct"] >= 85.0:
        autoscale_hint = "scale_up_urgent"
    elif fleet["utilization_pct"] >= 65.0:
        autoscale_hint = "scale_up_soon"
    elif fleet["utilization_pct"] <= 15.0 and len(runners) > 2:
        autoscale_hint = "scale_down_candidate"
    else:
        autoscale_hint = "steady"
    return {"fleet": fleet, "total_headroom_slots": total_slots, "available_headroom_slots": available_slots, "autoscale_recommendation": autoscale_hint, "runners": per_runner}


@router.get("/export", response_model=None)
def export_ci_runners(
    fmt: str = Query(default="json", pattern="^(json|jsonl|csv)$"),
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export runner pool inventory as JSON, JSONL, or formula-safe CSV."""
    stmt = select(CiRunner).order_by(asc(CiRunner.name))
    if org_id:
        stmt = stmt.where(CiRunner.org_id == org_id)
    rows = list(db.execute(stmt).scalars().all())
    if fmt == "csv":
        fname = sanitize_export_filename("ci_runners_export", default_ext=".csv")
        return Response(content=rows_to_csv_bytes(_build_runner_csv_matrix(rows), fieldnames=_RUNNER_CSV_COLUMNS), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    if fmt == "jsonl":
        fname = sanitize_export_filename("ci_runners_export", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(_build_runner_csv_matrix(rows)), media_type="application/x-ndjson; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return {"count": len(rows), "items": [map_ci_runner(r) for r in rows]}


@router.get("/export.csv", response_model=None)
def download_ci_runners_csv(
    org_id: str | None = Query(default=None),
    runner_status: str | None = Query(default=None, alias="status"),
    available_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    """Download CI runner inventory as OWASP-safe CSV with optional org and availability filters."""
    stmt = select(CiRunner).order_by(asc(CiRunner.name))
    if org_id:
        stmt = stmt.where(CiRunner.org_id == org_id)
    if runner_status:
        stmt = stmt.where(CiRunner.status == runner_status.strip().lower())
    rows = list(db.execute(stmt).scalars().all())
    if available_only:
        rows = [
            r
            for r in rows
            if r.status in {"online", "busy"}
            and compute_runner_headroom(r.cpu_cores, r.memory_mb, r.active_jobs)["available_slots"] > 0
        ]
    fname = sanitize_export_filename("anvilgit_ci_runners", default_ext=".csv")
    return Response(
        content=rows_to_csv_bytes(_build_runner_csv_matrix(rows), fieldnames=_RUNNER_CSV_COLUMNS),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-AnvilGit-Scope": "available" if available_only else "all",
            "X-Row-Count": str(len(rows)),
        },
    )


@router.post("/match")
def match_runners_for_labels(
    payload: RunnerMatchRequest = Body(default_factory=RunnerMatchRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Match runners against required labels and hardware floors, ranking optimal placement."""
    stmt = select(CiRunner)
    if payload.org_id:
        ensure_org_or_404(db, payload.org_id)
        stmt = stmt.where(CiRunner.org_id == payload.org_id)
    runners = list(db.execute(stmt).scalars().all())
    req_labels = set(_normalize_labels(payload.required_labels))
    eligible: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    eligible_rows: list[CiRunner] = []
    for r in runners:
        reasons: list[str] = []
        r_labels = {lbl.lower() for lbl in (r.labels_json or [])}
        hr = compute_runner_headroom(r.cpu_cores, r.memory_mb, r.active_jobs)
        if r.status not in {"online", "busy"}:
            reasons.append(f"status_{r.status}")
        if not req_labels.issubset(r_labels):
            reasons.append(f"missing_labels:{','.join(sorted(req_labels - r_labels))}")
        if r.cpu_cores < payload.min_cpu_cores:
            reasons.append("insufficient_cpu")
        if r.memory_mb < payload.min_memory_mb:
            reasons.append("insufficient_memory")
        if payload.require_available_slot and hr["available_slots"] <= 0:
            reasons.append("no_available_slot")
        if reasons:
            rejected.append({"id": r.id, "name": r.name, "reasons": reasons})
        else:
            eligible_rows.append(r)
            eligible.append({**map_ci_runner(r), "score": hr["available_slots"] * 10 + r.cpu_cores})
    eligible.sort(key=lambda item: (-item["score"], item["active_jobs"], item["name"]))
    optimal = pick_optimal_runner(eligible_rows, list(req_labels))
    return {"required_labels": sorted(req_labels), "best_runner": map_ci_runner(optimal) if optimal is not None else None, "eligible_count": len(eligible), "eligible": eligible, "rejected": rejected}


@router.post("/sweep-stale")
def sweep_stale_runners(
    payload: StaleSweepRequest = Body(default_factory=StaleSweepRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Identify or mark runners whose heartbeats exceeded stale_after_seconds."""
    stmt = select(CiRunner).where(CiRunner.status.in_(["online", "busy"]))
    if payload.org_id:
        ensure_org_or_404(db, payload.org_id)
        stmt = stmt.where(CiRunner.org_id == payload.org_id)
    runners = list(db.execute(stmt).scalars().all())
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(seconds=payload.stale_after_seconds)
    flagged: list[dict[str, Any]] = []
    for r in runners:
        hb = r.last_heartbeat_at
        aware = (hb if hb.tzinfo else hb.replace(tzinfo=timezone.utc)) if hb else None
        if aware is not None and aware >= cutoff:
            continue
        target_state = "draining" if r.active_jobs > 0 else "offline"
        flagged.append(
            {
                "id": r.id,
                "name": r.name,
                "previous_status": r.status,
                "next_status": target_state,
                "active_jobs": r.active_jobs,
                "heartbeat_age_seconds": _heartbeat_age_seconds(r, now),
            }
        )
        if payload.execute:
            r.status = target_state
            record_chain_audit_entry(
                db,
                org_id=r.org_id,
                action="ci_runner.stale_sweep",
                resource_type="ci_runner",
                resource_id=r.id,
                payload={"next_status": target_state, "stale_after_seconds": payload.stale_after_seconds},
            )
    if payload.execute and flagged:
        db.commit()
    return {"dry_run": not payload.execute, "stale_after_seconds": payload.stale_after_seconds, "affected_count": len(flagged), "runners": flagged}


@router.get("/labels")
def list_runner_label_inventory(
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Build label coverage matrix showing online runners and available slots per label."""
    stmt = select(CiRunner)
    if org_id:
        stmt = stmt.where(CiRunner.org_id == org_id)
    runners = list(db.execute(stmt).scalars().all())
    matrix: dict[str, dict[str, int]] = defaultdict(lambda: {"total": 0, "online": 0, "available_slots": 0})
    for r in runners:
        hr = compute_runner_headroom(r.cpu_cores, r.memory_mb, r.active_jobs)
        for lbl in set(_normalize_labels(r.labels_json or [])):
            slot = matrix[lbl]
            slot["total"] += 1
            if r.status in {"online", "busy"}:
                slot["online"] += 1
                slot["available_slots"] += hr["available_slots"]
    return {
        "unique_labels": len(matrix),
        "labels": [
            {"label": name, **counts}
            for name, counts in sorted(matrix.items(), key=lambda pair: (-pair[1]["online"], pair[0]))
        ],
    }


@router.post("/bulk-status")
def bulk_update_runner_status(
    payload: BulkRunnerStatusRequest = Body(default_factory=BulkRunnerStatusRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Apply batch drain/online/offline transitions while guarding active jobs."""
    if not payload.runner_ids:
        return {"updated_ids": [], "blocked": []}
    rows = list(db.execute(select(CiRunner).where(CiRunner.id.in_(payload.runner_ids))).scalars().all())
    updated: list[str] = []
    blocked: list[dict[str, Any]] = []
    for r in rows:
        if payload.target_status == RunnerStatus.OFFLINE and r.active_jobs > 0 and not payload.force:
            blocked.append({"id": r.id, "name": r.name, "reason": f"has_{r.active_jobs}_active_jobs"})
            continue
        r.status = payload.target_status.value
        if payload.target_status == RunnerStatus.OFFLINE and payload.force:
            r.active_jobs = 0
        updated.append(r.id)
    db.commit()
    return {"target_status": payload.target_status.value, "updated_ids": updated, "blocked": blocked}


@router.post("/simulate-placement")
def simulate_workload_placement(
    payload: PlacementSimulationRequest = Body(default_factory=PlacementSimulationRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Simulate greedy bin-packing of a batch of CI jobs onto available online runners."""
    stmt = select(CiRunner).where(CiRunner.status.in_(["online", "busy"]))
    if payload.org_id:
        ensure_org_or_404(db, payload.org_id)
        stmt = stmt.where(CiRunner.org_id == payload.org_id)
    pool = [
        {
            "id": r.id,
            "name": r.name,
            "cpu_cores": r.cpu_cores,
            "memory_mb": r.memory_mb,
            "labels": set(_normalize_labels(r.labels_json or [])),
            "remaining_slots": compute_runner_headroom(r.cpu_cores, r.memory_mb, r.active_jobs)["available_slots"],
        }
        for r in db.execute(stmt).scalars().all()
    ]
    assignments: list[dict[str, Any]] = []
    unschedulable: list[str] = []
    for work in payload.workloads:
        needed = set(_normalize_labels(work.labels))
        cands = [
            node
            for node in pool
            if node["remaining_slots"] > 0
            and node["cpu_cores"] >= work.cpu_cores
            and node["memory_mb"] >= work.memory_mb
            and needed.issubset(node["labels"])
        ]
        if not cands:
            unschedulable.append(work.job_name)
            continue
        cands.sort(key=lambda n: (-n["remaining_slots"], n["cpu_cores"], n["name"]))
        pick = cands[0]
        pick["remaining_slots"] -= 1
        assignments.append({"job_name": work.job_name, "runner_id": pick["id"], "runner_name": pick["name"]})
    return {"total_workloads": len(payload.workloads), "scheduled_count": len(assignments), "unschedulable_count": len(unschedulable), "assignments": assignments, "unschedulable": unschedulable}


@router.get("/health-matrix")
def get_runner_health_matrix(
    stale_after_seconds: int = Query(default=_DEFAULT_STALE_SECONDS, ge=10, le=86400),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Classify every runner into healthy, saturated, draining, stale, or offline bands."""
    runners = list(db.execute(select(CiRunner).order_by(asc(CiRunner.name))).scalars().all())
    bands: Counter[str] = Counter()
    rows: list[dict[str, Any]] = []
    for r in runners:
        band = _classify_health_band(r, stale_after_seconds)
        bands[band] += 1
        rows.append(
            {
                "id": r.id,
                "name": r.name,
                "org_id": r.org_id,
                "band": band,
                "status": r.status,
                "heartbeat_age_seconds": _heartbeat_age_seconds(r),
                "headroom": compute_runner_headroom(r.cpu_cores, r.memory_mb, r.active_jobs),
            }
        )
    return {"summary": dict(bands), "runners": rows}


@router.get("/enums")
def get_ci_runner_enums() -> dict[str, Any]:
    """Return valid runner statuses, hardware kinds, and stale heartbeat defaults."""
    return {
        "statuses": [item.value for item in RunnerStatus],
        "runner_kinds": list(_RUNNER_KINDS),
        "default_stale_seconds": _DEFAULT_STALE_SECONDS,
    }


@router.get("/{runner_id}")
def get_ci_runner_detail(runner_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Retrieve runner metadata, slot headroom, heartbeat age, and assigned job count."""
    runner = _runner_by_id_or_404(db, runner_id)
    jobs = list(db.execute(select(PipelineJob).where(PipelineJob.runner_id == runner.id)).scalars().all())
    payload = map_ci_runner(runner)
    payload["heartbeat_age_seconds"] = _heartbeat_age_seconds(runner)
    payload["health_band"] = _classify_health_band(runner)
    payload["assigned_job_count"] = len(jobs)
    payload["running_job_count"] = sum(1 for j in jobs if j.status == "running")
    return payload


@router.patch("/{runner_id}")
def update_ci_runner(
    runner_id: str,
    payload: CiRunnerUpdate,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update runner resources, labels, active_jobs, or status guarding offline active jobs."""
    runner = _runner_by_id_or_404(db, runner_id)
    fields = payload.model_fields_set
    next_status = payload.status.value if ("status" in fields and payload.status is not None) else runner.status
    next_active = payload.active_jobs if ("active_jobs" in fields and payload.active_jobs is not None) else runner.active_jobs
    if next_status == "offline" and next_active > 0:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Cannot set runner offline with active_jobs={next_active}; drain first")
    runner.status = next_status
    runner.active_jobs = next_active
    if "labels_json" in fields and payload.labels_json is not None:
        runner.labels_json = _normalize_labels(payload.labels_json)
    if "cpu_cores" in fields and payload.cpu_cores is not None:
        runner.cpu_cores = payload.cpu_cores
    if "memory_mb" in fields and payload.memory_mb is not None:
        runner.memory_mb = payload.memory_mb
    db.commit()
    db.refresh(runner)
    return map_ci_runner(runner)


@router.delete("/{runner_id}")
def deregister_ci_runner(
    runner_id: str,
    force: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Deregister a runner while preventing deletion of runners executing active jobs."""
    runner = _runner_by_id_or_404(db, runner_id)
    if runner.active_jobs > 0 and not force:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Runner '{runner.name}' still has {runner.active_jobs} active jobs; drain or pass force=true")
    org_id = runner.org_id
    name = runner.name
    db.delete(runner)
    record_chain_audit_entry(db, org_id=org_id, action="ci_runner.delete", resource_type="ci_runner", resource_id=runner_id, payload={"name": name, "force": force})
    db.commit()
    return {"deleted": True, "id": runner_id, "name": name}


@router.post("/{runner_id}/heartbeat")
def refresh_runner_heartbeat(
    runner_id: str,
    payload: HeartbeatRequest = Body(default_factory=HeartbeatRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Refresh last_heartbeat_at and synchronize active job saturation status."""
    runner = _runner_by_id_or_404(db, runner_id)
    runner.last_heartbeat_at = datetime.now(timezone.utc)
    if payload.cpu_cores is not None:
        runner.cpu_cores = payload.cpu_cores
    if payload.memory_mb is not None:
        runner.memory_mb = payload.memory_mb
    if payload.labels_json is not None:
        runner.labels_json = _normalize_labels(payload.labels_json)
    if payload.active_jobs is not None:
        runner.active_jobs = payload.active_jobs
    hr = compute_runner_headroom(runner.cpu_cores, runner.memory_mb, runner.active_jobs)
    if runner.status in {"online", "busy"}:
        runner.status = "busy" if hr["saturated"] else "online"
    elif runner.status == "offline" and runner.active_jobs == 0:
        runner.status = "online"
    db.commit()
    db.refresh(runner)
    return {"runner": map_ci_runner(runner), "heartbeat_age_seconds": 0.0}


@router.post("/{runner_id}/drain")
def drain_ci_runner(
    runner_id: str,
    payload: RunnerForceAction = Body(default_factory=RunnerForceAction),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Transition runner into draining mode so active jobs finish without new dispatches."""
    runner = _runner_by_id_or_404(db, runner_id)
    runner.status = "draining"
    record_chain_audit_entry(db, org_id=runner.org_id, action="ci_runner.drain", resource_type="ci_runner", resource_id=runner.id, payload={"active_jobs": runner.active_jobs, "reason": payload.reason})
    db.commit()
    db.refresh(runner)
    return map_ci_runner(runner)


@router.post("/{runner_id}/online")
def bring_runner_online(runner_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return a runner to online state (or busy if currently at slot saturation)."""
    runner = _runner_by_id_or_404(db, runner_id)
    hr = compute_runner_headroom(runner.cpu_cores, runner.memory_mb, runner.active_jobs)
    runner.status = "busy" if hr["saturated"] else "online"
    runner.last_heartbeat_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(runner)
    return map_ci_runner(runner)


@router.post("/{runner_id}/offline")
def take_runner_offline(
    runner_id: str,
    payload: RunnerForceAction = Body(default_factory=RunnerForceAction),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark a runner offline, rejecting active_jobs > 0 unless force=True."""
    runner = _runner_by_id_or_404(db, runner_id)
    if runner.active_jobs > 0 and not payload.force:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Cannot offline runner with {runner.active_jobs} active jobs; use /drain or force=true")
    runner.status = "offline"
    if payload.force:
        runner.active_jobs = 0
    record_chain_audit_entry(db, org_id=runner.org_id, action="ci_runner.offline", resource_type="ci_runner", resource_id=runner.id, payload={"reason": payload.reason, "force": payload.force})
    db.commit()
    db.refresh(runner)
    return map_ci_runner(runner)


@router.post("/{runner_id}/busy")
def mark_runner_busy(
    runner_id: str,
    payload: RunnerForceAction = Body(default_factory=RunnerForceAction),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark a runner busy; guards offline runners unless forced."""
    runner = _runner_by_id_or_404(db, runner_id)
    if runner.status == "offline" and not payload.force:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Offline runner cannot be marked busy without force=true")
    runner.status = "busy"
    db.commit()
    db.refresh(runner)
    return map_ci_runner(runner)


@router.get("/{runner_id}/headroom")
def get_runner_headroom_detail(runner_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compute slot capacity, per-job CPU/memory allocation, and heartbeat age."""
    runner = _runner_by_id_or_404(db, runner_id)
    hr = compute_runner_headroom(runner.cpu_cores, runner.memory_mb, runner.active_jobs)
    divisor = max(1, runner.active_jobs)
    return {
        "runner_id": runner.id,
        "name": runner.name,
        "status": runner.status,
        **hr,
        "cpu_per_active_job": round(runner.cpu_cores / divisor, 2) if runner.active_jobs else float(runner.cpu_cores),
        "memory_mb_per_active_job": round(runner.memory_mb / divisor, 1) if runner.active_jobs else float(runner.memory_mb),
        "heartbeat_age_seconds": _heartbeat_age_seconds(runner),
    }


@router.get("/{runner_id}/jobs")
def list_jobs_for_runner(
    runner_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List pipeline jobs executed on or assigned to a specific runner."""
    runner = _runner_by_id_or_404(db, runner_id)
    stmt = (
        select(PipelineJob)
        .where(PipelineJob.runner_id == runner.id)
        .order_by(desc(PipelineJob.started_at), asc(PipelineJob.name))
    )
    page = paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_pipeline_job)
    page["runner_name"] = runner.name
    return page


@router.post("/{runner_id}/labels")
def mutate_runner_labels(
    runner_id: str,
    payload: RunnerLabelMutation = Body(default_factory=RunnerLabelMutation),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Merge, replace, or remove scheduling labels attached to a CI runner."""
    runner = _runner_by_id_or_404(db, runner_id)
    current = _normalize_labels(runner.labels_json or [])
    incoming = _normalize_labels(payload.labels)
    if payload.mode == "replace":
        updated = incoming
    elif payload.mode == "remove":
        drop = set(incoming)
        updated = [lbl for lbl in current if lbl not in drop]
    else:
        updated = _normalize_labels([*current, *incoming])
    runner.labels_json = updated
    db.commit()
    db.refresh(runner)
    return {"runner_id": runner.id, "mode": payload.mode, "labels_json": updated}
