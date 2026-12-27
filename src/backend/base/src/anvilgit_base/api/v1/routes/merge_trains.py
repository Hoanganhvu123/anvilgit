"""API v1 router for MergeTrainCar speculative queues, admission gates, cascades, and promotion plans."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.merge_train_engine import (
    ACTIVE_TRAIN_STATUSES,
    TERMINAL_TRAIN_STATUSES,
    TRAIN_CAR_FSM,
    MergeTrainStateError,
    advance_merge_train,
    assert_train_transition,
    build_speculative_chain,
    compute_speculative_sha,
    compute_train_telemetry,
    detect_file_overlaps,
    eject_car_and_cascade,
    enqueue_train_car,
    evaluate_train_admission,
    plan_fast_forward_promotion,
    reconcile_train_positions,
    simulate_car_ejection_cascade,
    synthesize_train_ref,
)
from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.git_mappers import ensure_org_or_404, ensure_repo_or_404
from anvilgit_base.api.v1.mappers.gitlab_mappers import (
    generate_gitlab_entity_code,
    map_merge_train_car,
    project_gitlab_csv_rows,
    verify_optional_fk_row,
)
from anvilgit_base.api.v1.schemas.gitlab_parity import (
    MergeTrainAdvanceRequest,
    MergeTrainCarCreate,
    MergeTrainCarUpdate,
    MergeTrainEjectRequest,
)
from anvilgit_base.db.models import AgentTrail, MergeBatch, PipelineRun, User, Worktree
from anvilgit_base.db.models_gitlab import MergeTrainCar
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/merge-trains", tags=["merge-trains"])

_TRAIN_CSV_HEADERS: tuple[str, ...] = (
    "id", "org_id", "repo_id", "car_code", "target_branch", "source_branch",
    "source_sha", "target_sha", "speculative_sha", "merged_ref", "position",
    "status", "changed_file_count", "auto_merge_enabled", "rebase_required",
    "conflict_detected", "eject_reason", "duration_seconds", "enqueued_at", "completed_at",
)


def _find_car_or_404(db: Session, car_id: str) -> MergeTrainCar:
    car = db.execute(select(MergeTrainCar).where(MergeTrainCar.id == car_id)).scalars().first()
    if car is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"MergeTrainCar '{car_id}' not found")
    return car


def _ensure_utc_aware(cars: list[MergeTrainCar]) -> list[MergeTrainCar]:
    # SQLite returns naive datetimes for timezone-aware columns; normalize before engine arithmetic/sorting.
    for car in cars:
        for attr in ("enqueued_at", "started_at", "completed_at"):
            val = getattr(car, attr)
            if val is not None and val.tzinfo is None:
                setattr(car, attr, val.replace(tzinfo=timezone.utc))
    return cars


def _load_branch_queue(db: Session, repo_id: str, target_branch: str, *, active_only: bool = True) -> list[MergeTrainCar]:
    stmt = select(MergeTrainCar).where(MergeTrainCar.repo_id == repo_id, MergeTrainCar.target_branch == target_branch)
    if active_only:
        stmt = stmt.where(MergeTrainCar.status.in_(tuple(ACTIVE_TRAIN_STATUSES)))
    rows = list(db.execute(stmt.order_by(asc(MergeTrainCar.position), asc(MergeTrainCar.enqueued_at))).scalars().all())
    return _ensure_utc_aware(rows)


def _validate_car_links(db: Session, payload: MergeTrainCarCreate) -> tuple[dict[str, str | None], AgentTrail | None]:
    refs = {
        "trail_id": verify_optional_fk_row(db, AgentTrail, payload.trail_id, "AgentTrail"),
        "batch_id": verify_optional_fk_row(db, MergeBatch, payload.batch_id, "MergeBatch"),
        "pipeline_run_id": verify_optional_fk_row(db, PipelineRun, payload.pipeline_run_id, "PipelineRun"),
        "worktree_id": verify_optional_fk_row(db, Worktree, payload.worktree_id, "Worktree"),
        "author_id": verify_optional_fk_row(db, User, payload.author_id, "User"),
    }
    trail = db.execute(select(AgentTrail).where(AgentTrail.id == refs["trail_id"])).scalars().first() if refs["trail_id"] else None
    return refs, trail


def _resolve_base_sha(active_cars: list[MergeTrainCar], requested_sha: str) -> str:
    clean = (requested_sha or "").strip()
    if clean:
        return clean
    return active_cars[0].target_sha if (active_cars and active_cars[0].target_sha) else ("0" * 40)


def _elapsed_since_start(started_at: datetime | None, now: datetime) -> float:
    if started_at is None:
        return 0.0
    aware = started_at if started_at.tzinfo else started_at.replace(tzinfo=timezone.utc)
    return round(max(0.0, (now - aware).total_seconds()), 2)


def _branch_queue_breakdown(cars: list[MergeTrainCar]) -> dict[str, dict[str, int]]:
    grouped: dict[str, dict[str, int]] = {}
    for car in cars:
        bucket = grouped.setdefault(
            car.target_branch,
            {"active": 0, "waiting": 0, "rebasing": 0, "running": 0, "merged": 0, "ejected": 0, "conflicts": 0},
        )
        if car.status in ACTIVE_TRAIN_STATUSES:
            bucket["active"] += 1
        if car.status in bucket:
            bucket[car.status] += 1
        if car.conflict_detected:
            bucket["conflicts"] += 1
    return grouped


def _guard_car_transition(current: str, target: str, *, force: bool) -> None:
    if target not in TRAIN_CAR_FSM:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Unknown merge train status '{target}'; allowed={sorted(TRAIN_CAR_FSM.keys())}")
    if current == target or force:
        return
    try:
        assert_train_transition(current, target)
    except MergeTrainStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("")
def list_merge_train_cars(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    target_branch: str | None = Query(default=None),
    source_branch: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    trail_id: str | None = Query(default=None),
    batch_id: str | None = Query(default=None),
    active_only: bool = Query(default=False),
    conflict_only: bool = Query(default=False),
    sort_by: str = Query(default="position_asc"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List speculative merge train cars filtered by branch, status, conflict, or trail linkage."""
    stmt = select(MergeTrainCar)
    for col, val in (
        (MergeTrainCar.org_id, org_id), (MergeTrainCar.repo_id, repo_id),
        (MergeTrainCar.trail_id, trail_id), (MergeTrainCar.batch_id, batch_id),
    ):
        if val:
            stmt = stmt.where(col == val)
    if target_branch:
        stmt = stmt.where(MergeTrainCar.target_branch == target_branch.strip())
    if source_branch:
        stmt = stmt.where(MergeTrainCar.source_branch == source_branch.strip())
    if status_filter:
        stmt = stmt.where(MergeTrainCar.status == status_filter.strip().lower())
    if active_only:
        stmt = stmt.where(MergeTrainCar.status.in_(tuple(ACTIVE_TRAIN_STATUSES)))
    if conflict_only:
        stmt = stmt.where(MergeTrainCar.conflict_detected.is_(True))
    order_key = sort_by.strip().lower()
    if order_key == "enqueued_desc":
        stmt = stmt.order_by(desc(MergeTrainCar.enqueued_at))
    elif order_key == "duration_desc":
        stmt = stmt.order_by(desc(MergeTrainCar.duration_seconds), asc(MergeTrainCar.position))
    else:
        stmt = stmt.order_by(asc(MergeTrainCar.position), asc(MergeTrainCar.enqueued_at))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_merge_train_car)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_merge_train_car(payload: MergeTrainCarCreate = Body(default_factory=MergeTrainCarCreate), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Board a speculative car onto a merge train (empty body creates unique branch car)."""
    repo = ensure_repo_or_404(db, payload.repo_id)
    org = ensure_org_or_404(db, payload.org_id) if payload.org_id else ensure_org_or_404(db, repo.org_id)
    refs, trail = _validate_car_links(db, payload)
    if payload.car_code is not None and not payload.car_code.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="car_code cannot be blank")
    car_code = (payload.car_code or generate_gitlab_entity_code("MTC")).strip().upper()
    if db.execute(select(MergeTrainCar).where(MergeTrainCar.repo_id == repo.id, MergeTrainCar.car_code == car_code)).scalars().first() is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Merge train car code '{car_code}' already exists in repository '{repo.id}'")
    target_branch = payload.target_branch.strip()
    source_branch = payload.source_branch.strip() if "source_branch" in payload.model_fields_set else f"feat/train-{car_code.lower()}"
    source_sha = payload.source_sha.strip() or compute_speculative_sha("src", car_code, source_branch, 1)
    if payload.status == "waiting":
        try:
            car, admission = enqueue_train_car(
                db, org_id=org.id, repo_id=repo.id, car_code=car_code,
                source_branch=source_branch, source_sha=source_sha, target_branch=target_branch,
                base_sha=payload.target_sha, changed_files=payload.changed_files_json, trail=trail,
                author_id=refs["author_id"], auto_merge_enabled=payload.auto_merge_enabled,
                min_eval_score=payload.min_eval_score,
            )
        except MergeTrainStateError as exc:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
        car.batch_id, car.pipeline_run_id, car.worktree_id = refs["batch_id"], refs["pipeline_run_id"], refs["worktree_id"]
        car.duration_seconds = payload.duration_seconds
        warnings = list(admission.warnings)
    else:
        if source_branch == target_branch:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Source branch cannot equal target branch")
        active = _load_branch_queue(db, repo.id, target_branch, active_only=True)
        pos = len(active) + 1
        parent_sha = active[-1].speculative_sha if active else (payload.target_sha or "0" * 40)
        overlaps, risk = detect_file_overlaps(payload.changed_files_json, [c.changed_files_json or [] for c in active])
        now = datetime.now(timezone.utc)
        car = MergeTrainCar(
            org_id=org.id, repo_id=repo.id, trail_id=refs["trail_id"], batch_id=refs["batch_id"],
            pipeline_run_id=refs["pipeline_run_id"], worktree_id=refs["worktree_id"], author_id=refs["author_id"],
            car_code=car_code, target_branch=target_branch, source_branch=source_branch, source_sha=source_sha,
            target_sha=parent_sha, speculative_sha=compute_speculative_sha(parent_sha, source_sha, target_branch, pos),
            merged_ref=synthesize_train_ref(target_branch, car_code, pos), position=pos, status=payload.status,
            changed_files_json=list(payload.changed_files_json or []), auto_merge_enabled=payload.auto_merge_enabled,
            conflict_detected=(risk == "high" and bool(overlaps)), duration_seconds=payload.duration_seconds,
            enqueued_at=now, started_at=now if payload.status in ("running", "merged") else None,
            completed_at=now if payload.status in TERMINAL_TRAIN_STATUSES else None,
        )
        db.add(car)
        warnings = []
    db.flush()
    record_chain_audit_entry(
        db, org_id=org.id, action="merge_train.enqueue", resource_type="merge_train_car", resource_id=car.id,
        payload={"car_code": car.car_code, "target_branch": target_branch, "position": car.position, "status": car.status},
    )
    db.commit()
    db.refresh(car)
    result = map_merge_train_car(car)
    if warnings:
        result["admission_warnings"] = warnings
    return result


@router.get("/stats")
def get_merge_train_stats(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    target_branch: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize merge train throughput, status counts, conflict ratios, and per-branch queues."""
    stmt = select(MergeTrainCar)
    if org_id:
        stmt = stmt.where(MergeTrainCar.org_id == org_id)
    if repo_id:
        stmt = stmt.where(MergeTrainCar.repo_id == repo_id)
    if target_branch:
        stmt = stmt.where(MergeTrainCar.target_branch == target_branch.strip())
    cars = list(db.execute(stmt).scalars().all())
    return {
        "telemetry": compute_train_telemetry(cars),
        "by_status": dict(Counter(c.status for c in cars)),
        "rebase_pending_count": sum(1 for c in cars if c.rebase_required),
        "avg_changed_files": round(sum(len(c.changed_files_json or []) for c in cars) / len(cars), 2) if cars else 0.0,
        "by_branch": _branch_queue_breakdown(cars),
    }


@router.get("/export", response_model=None)
def export_merge_train_cars(
    fmt: str = Query(default="json", alias="format"),
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    target_branch: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export merge train queue history as JSON, JSONL, or OWASP-safe CSV."""
    stmt = select(MergeTrainCar).order_by(asc(MergeTrainCar.position), desc(MergeTrainCar.enqueued_at))
    if org_id:
        stmt = stmt.where(MergeTrainCar.org_id == org_id)
    if repo_id:
        stmt = stmt.where(MergeTrainCar.repo_id == repo_id)
    if target_branch:
        stmt = stmt.where(MergeTrainCar.target_branch == target_branch.strip())
    if status_filter:
        stmt = stmt.where(MergeTrainCar.status == status_filter.strip().lower())
    rows = list(db.execute(stmt).scalars().all())
    mode = fmt.strip().lower()
    if mode == "csv":
        projected = project_gitlab_csv_rows(rows, map_merge_train_car, _TRAIN_CSV_HEADERS)
        filename = sanitize_export_filename("merge_trains.csv")
        return Response(content=rows_to_csv_bytes(projected, fieldnames=_TRAIN_CSV_HEADERS), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    if mode == "jsonl":
        filename = sanitize_export_filename("merge_trains.jsonl", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes([map_merge_train_car(r) for r in rows]), media_type="application/x-ndjson; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{filename}"'})
    return {"format": "json", "count": len(rows), "items": [map_merge_train_car(r) for r in rows]}


@router.post("/admit")
def evaluate_car_admission(
    payload: MergeTrainCarCreate = Body(default_factory=MergeTrainCarCreate),
    enqueue: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Evaluate admission eligibility against Trail Gate rules, capacity, and file overlaps."""
    repo = ensure_repo_or_404(db, payload.repo_id)
    org = ensure_org_or_404(db, payload.org_id) if payload.org_id else ensure_org_or_404(db, repo.org_id)
    refs, trail = _validate_car_links(db, payload)
    car_code = (payload.car_code or generate_gitlab_entity_code("MTC")).strip().upper()
    target_branch = payload.target_branch.strip()
    source_branch = payload.source_branch.strip() if "source_branch" in payload.model_fields_set else f"feat/admit-{car_code.lower()}"
    active = _load_branch_queue(db, repo.id, target_branch, active_only=True)
    decision = evaluate_train_admission(
        source_branch=source_branch, target_branch=target_branch, car_code=car_code,
        active_cars=active, trail=trail, min_eval_score=payload.min_eval_score,
    )
    overlaps, risk = detect_file_overlaps(payload.changed_files_json, [list(c.changed_files_json or []) for c in active])
    response_body: dict[str, Any] = {
        **decision.to_dict(), "repo_id": repo.id, "target_branch": target_branch, "source_branch": source_branch,
        "active_depth": len(active), "overlap_files": overlaps, "conflict_risk": risk,
        "trail_code": trail.trail_code if trail is not None else None, "enqueued": False, "car": None,
    }
    if enqueue:
        if not decision.allowed:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=response_body)
        src_sha = payload.source_sha.strip() or compute_speculative_sha("src", car_code, source_branch, decision.projected_position)
        car, _ = enqueue_train_car(
            db, org_id=org.id, repo_id=repo.id, car_code=car_code, source_branch=source_branch,
            source_sha=src_sha, target_branch=target_branch, base_sha=payload.target_sha,
            changed_files=payload.changed_files_json, trail=trail, author_id=refs["author_id"],
            auto_merge_enabled=payload.auto_merge_enabled, min_eval_score=payload.min_eval_score,
        )
        record_chain_audit_entry(
            db, org_id=org.id, action="merge_train.admit_enqueue", resource_type="merge_train_car",
            resource_id=car.id, payload={"car_code": car.car_code, "position": car.position, "conflict_risk": risk},
        )
        db.commit()
        db.refresh(car)
        response_body["enqueued"], response_body["car"] = True, map_merge_train_car(car)
    return response_body


@router.get("/chain")
def get_speculative_chain(
    repo_id: str | None = Query(default=None),
    target_branch: str = Query(default="main"),
    base_sha: str = Query(default=""),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute live speculative SHA chain, pipeline refs, and file-overlap risk alerts."""
    repo = ensure_repo_or_404(db, repo_id)
    branch = target_branch.strip() or "main"
    active = _load_branch_queue(db, repo.id, branch, active_only=True)
    effective_base = _resolve_base_sha(active, base_sha)
    nodes = build_speculative_chain(active, target_branch=branch, base_sha=effective_base)
    alerts = [
        {"car_code": n.car_code, "position": n.position, "risk": n.conflict_risk, "overlap_files": n.overlap_files}
        for n in nodes if n.conflict_risk in ("medium", "high")
    ]
    return {
        "repo_id": repo.id, "target_branch": branch, "base_sha": effective_base,
        "active_depth": len(nodes), "conflict_alert_count": len(alerts),
        "conflict_alerts": alerts, "chain": [n.to_dict() for n in nodes],
    }


@router.post("/advance")
def advance_branch_merge_train(payload: MergeTrainAdvanceRequest = Body(default_factory=MergeTrainAdvanceRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Promote passing head cars, launch the next queued car, and refresh speculative SHAs."""
    repo = ensure_repo_or_404(db, payload.repo_id)
    branch = payload.target_branch.strip() or "main"
    active = _load_branch_queue(db, repo.id, branch, active_only=True)
    effective_base = _resolve_base_sha(active, payload.base_sha)
    try:
        outcome = advance_merge_train(db, repo_id=repo.id, target_branch=branch, base_sha=effective_base)
    except MergeTrainStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    record_chain_audit_entry(
        db, org_id=repo.org_id, action="merge_train.advance", resource_type="merge_train",
        resource_id=f"{repo.id}:{branch}", payload={"promoted": outcome["promoted_cars"], "started": outcome["started_cars"]},
    )
    db.commit()
    outcome["repo_id"] = repo.id
    return outcome


@router.get("/telemetry")
def get_merge_train_telemetry(
    repo_id: str | None = Query(default=None),
    target_branch: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return merge success rate, conflict ratio, p50/p95 durations, and top overlap files."""
    stmt = select(MergeTrainCar)
    if repo_id:
        stmt = stmt.where(MergeTrainCar.repo_id == repo_id)
    if target_branch:
        stmt = stmt.where(MergeTrainCar.target_branch == target_branch.strip())
    cars = list(db.execute(stmt).scalars().all())
    eject_reasons = Counter(c.eject_reason.strip()[:120] for c in cars if c.status == "ejected" and c.eject_reason.strip())
    file_churn = Counter(str(p).strip() for c in cars for p in (c.changed_files_json or []) if str(p).strip())
    return {
        "repo_id": repo_id, "target_branch": target_branch, **compute_train_telemetry(cars),
        "top_eject_reasons": [{"reason": r, "count": cnt} for r, cnt in eject_reasons.most_common(10)],
        "hot_changed_files": [{"path": path, "touches": cnt} for path, cnt in file_churn.most_common(15)],
    }


@router.get("/fast-forward-plan")
def get_fast_forward_promotion_plan(
    repo_id: str | None = Query(default=None),
    target_branch: str = Query(default="main"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Identify the contiguous conflict-free head prefix eligible for fast-forward promotion."""
    repo = ensure_repo_or_404(db, repo_id)
    branch = target_branch.strip() or "main"
    active = _load_branch_queue(db, repo.id, branch, active_only=True)
    plan = plan_fast_forward_promotion(active)
    blocker = next((c for c in active if c.car_code == plan["blocked_at"]), None)
    plan.update({"repo_id": repo.id, "target_branch": branch, "active_depth": len(active)})
    plan["blocker_detail"] = (
        {"car_code": blocker.car_code, "status": blocker.status, "conflict_detected": blocker.conflict_detected, "rebase_required": blocker.rebase_required}
        if blocker is not None else None
    )
    return plan


@router.get("/{car_id}")
def get_merge_train_car_detail(car_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch a single merge train car enriched with preceding overlaps and legal FSM transitions."""
    car = _find_car_or_404(db, car_id)
    active = _load_branch_queue(db, car.repo_id, car.target_branch, active_only=True)
    preceding = [list(c.changed_files_json or []) for c in active if c.position < car.position and c.id != car.id]
    overlaps, risk = detect_file_overlaps(car.changed_files_json or [], preceding)
    detail = map_merge_train_car(car)
    detail.update({
        "preceding_overlap_files": overlaps, "overlap_risk": risk,
        "active_train_depth": len(active), "allowed_next_statuses": sorted(TRAIN_CAR_FSM.get(car.status, frozenset())),
    })
    return detail


@router.patch("/{car_id}")
def update_merge_train_car(car_id: str, payload: MergeTrainCarUpdate = Body(default_factory=MergeTrainCarUpdate), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Update merge train car attributes, status flags, or changed file manifest."""
    car = _find_car_or_404(db, car_id)
    fields = payload.model_fields_set
    status_changed = False
    now = datetime.now(timezone.utc)
    if "status" in fields and payload.status is not None:
        _guard_car_transition(car.status, payload.status, force=payload.force_transition)
        status_changed = payload.status != car.status
        car.status = payload.status
        if payload.status == "running" and car.started_at is None:
            car.started_at = now
        if payload.status in TERMINAL_TRAIN_STATUSES:
            car.completed_at = now
            car.duration_seconds = payload.duration_seconds if ("duration_seconds" in fields and payload.duration_seconds is not None) else _elapsed_since_start(car.started_at, now)
    for attr in ("auto_merge_enabled", "rebase_required", "conflict_detected", "eject_reason", "duration_seconds"):
        if attr in fields and getattr(payload, attr) is not None:
            setattr(car, attr, getattr(payload, attr))
    files_changed = False
    if "changed_files_json" in fields and payload.changed_files_json is not None:
        car.changed_files_json = list(payload.changed_files_json)
        files_changed = True
    db.flush()
    if status_changed or files_changed:
        active = _load_branch_queue(db, car.repo_id, car.target_branch, active_only=True)
        reconcile_train_positions(db, repo_id=car.repo_id, target_branch=car.target_branch, base_sha=_resolve_base_sha(active, ""))
    record_chain_audit_entry(
        db, org_id=car.org_id, action="merge_train.update", resource_type="merge_train_car",
        resource_id=car.id, payload={"changed_fields": sorted(fields), "status": car.status},
    )
    db.commit()
    db.refresh(car)
    return map_merge_train_car(car)


@router.delete("/{car_id}")
def delete_merge_train_car(car_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a merge train car and re-index any remaining active cars on the target branch."""
    car = _find_car_or_404(db, car_id)
    was_active = car.status in ACTIVE_TRAIN_STATUSES
    receipt = {"deleted": True, "id": car.id, "car_code": car.car_code, "target_branch": car.target_branch}
    org_id, repo_id, branch = car.org_id, car.repo_id, car.target_branch
    db.delete(car)
    db.flush()
    reconciled_count = 0
    if was_active:
        remaining = _load_branch_queue(db, repo_id, branch, active_only=True)
        if remaining:
            reconciled_count = len(reconcile_train_positions(db, repo_id=repo_id, target_branch=branch, base_sha=_resolve_base_sha(remaining, "")))
    record_chain_audit_entry(
        db, org_id=org_id, action="merge_train.delete", resource_type="merge_train_car",
        resource_id=receipt["id"], payload={"car_code": receipt["car_code"], "reconciled_cars": reconciled_count},
    )
    db.commit()
    receipt["reconciled_cars"] = reconciled_count
    return receipt


@router.post("/{car_id}/eject")
def eject_merge_train_car(car_id: str, payload: MergeTrainEjectRequest = Body(default_factory=MergeTrainEjectRequest), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Eject a failing car and simulate or persist cascading speculative rebases downstream."""
    car = _find_car_or_404(db, car_id)
    if car.status not in ACTIVE_TRAIN_STATUSES:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Cannot eject car '{car.car_code}' in terminal status '{car.status}'")
    active = _load_branch_queue(db, car.repo_id, car.target_branch, active_only=True)
    base_sha = _resolve_base_sha(active, payload.base_sha)
    try:
        if payload.dry_run:
            plan = simulate_car_ejection_cascade(active, eject_car_id=car.id, target_branch=car.target_branch, base_sha=base_sha, reason=payload.reason)
        else:
            plan = eject_car_and_cascade(db, repo_id=car.repo_id, target_branch=car.target_branch, eject_car_id=car.id, base_sha=base_sha, reason=payload.reason)
    except MergeTrainStateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    if not payload.dry_run:
        record_chain_audit_entry(
            db, org_id=car.org_id, action="merge_train.eject", resource_type="merge_train_car",
            resource_id=car.id, payload={"car_code": car.car_code, "reason": payload.reason[:200], "rebased_count": len(plan.rebased_cars)},
        )
        db.commit()
    return {"dry_run": payload.dry_run, "cascade_plan": plan.to_dict()}


@router.post("/{car_id}/transition")
def transition_merge_train_car(car_id: str, body: dict[str, Any] = Body(default_factory=dict), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Transition a merge train car across TRAIN_CAR_FSM with timestamp and queue reconciliation."""
    car = _find_car_or_404(db, car_id)
    target = str(body.get("target_status") or body.get("status") or "").strip().lower()
    force, reason = bool(body.get("force", False)), str(body.get("reason") or "").strip()
    if not target:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="target_status is required")
    previous = car.status
    _guard_car_transition(previous, target, force=force)
    now = datetime.now(timezone.utc)
    car.status = target
    if target == "running" and car.started_at is None:
        car.started_at = now
    if target in TERMINAL_TRAIN_STATUSES:
        car.completed_at = now
        car.duration_seconds = _elapsed_since_start(car.started_at, now)
        if reason and target == "ejected":
            car.eject_reason = reason[:2000]
    elif previous in TERMINAL_TRAIN_STATUSES:
        car.completed_at, car.enqueued_at = None, now
    db.flush()
    active = _load_branch_queue(db, car.repo_id, car.target_branch, active_only=True)
    reconcile_train_positions(db, repo_id=car.repo_id, target_branch=car.target_branch, base_sha=_resolve_base_sha(active, str(body.get("base_sha") or "")))
    record_chain_audit_entry(
        db, org_id=car.org_id, action="merge_train.transition", resource_type="merge_train_car",
        resource_id=car.id, payload={"from": previous, "to": target, "force": force, "reason": reason[:200]},
    )
    db.commit()
    db.refresh(car)
    return {"previous_status": previous, "current_status": car.status, "car": map_merge_train_car(car)}


@router.get("/{car_id}/rebase-preview")
def preview_car_rebase(car_id: str, base_sha: str = Query(default=""), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Preview speculative parent SHA, overlap alerts, and what-if ejection impact for one car."""
    car = _find_car_or_404(db, car_id)
    active = _load_branch_queue(db, car.repo_id, car.target_branch, active_only=True)
    effective_base = _resolve_base_sha(active, base_sha)
    if car.status not in ACTIVE_TRAIN_STATUSES:
        return {"car_id": car.id, "car_code": car.car_code, "active": False, "status": car.status, "message": "Car is in a terminal state and no longer part of the active speculative chain."}
    chain = build_speculative_chain(active, target_branch=car.target_branch, base_sha=effective_base)
    current_node = next((n for n in chain if n.car_id == car.id), None)
    ejection_what_if = simulate_car_ejection_cascade(active, eject_car_id=car.id, target_branch=car.target_branch, base_sha=effective_base, reason="Hypothetical rebase preview")
    return {
        "car_id": car.id, "car_code": car.car_code, "active": True, "target_branch": car.target_branch,
        "base_sha": effective_base, "speculative_node": current_node.to_dict() if current_node is not None else None,
        "ejection_what_if": ejection_what_if.to_dict(),
    }
