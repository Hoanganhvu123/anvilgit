"""Review waivers router with approval FSM, trail gate waiver sync, SLA aging, and expiry sweep."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import (
    rows_to_csv_bytes,
    rows_to_jsonl_bytes,
    sanitize_export_filename,
)
from anvilgit_base.api.utils.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.db.models import (
    DOMAIN_STATUS_ENUMS,
    AgentTrail,
    Repository,
    ReviewWaiver,
    User,
)
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/review-waivers", tags=["review-waivers"])

WAIVER_STATUSES: tuple[str, ...] = DOMAIN_STATUS_ENUMS["waiver_status"]
WAIVER_TYPES: tuple[str, ...] = (
    "edit_radius",
    "assertion_tamper",
    "eval_score",
    "branch_protection",
    "secret_scan",
    "emergency_hotfix",
)
WAIVER_FSM: dict[str, frozenset[str]] = {
    "pending": frozenset({"approved", "rejected", "expired"}),
    "approved": frozenset({"expired"}),
    "rejected": frozenset(),
    "expired": frozenset(),
}


class WaiverCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    trail_id: str | None = None
    requested_by: str | None = None
    approved_by: str | None = None
    waiver_type: str = "edit_radius"
    justification: str = "Automated review waiver request pending human approval"
    status: str = "pending"
    expires_at: datetime | None = None
    ttl_hours: int = Field(default=168, ge=1, le=2160)

    @model_validator(mode="after")
    def verify_explicit_waiver(self) -> WaiverCreate:
        if "status" in self.model_fields_set and self.status not in WAIVER_STATUSES:
            raise ValueError(f"status must be one of {WAIVER_STATUSES}")
        if "justification" in self.model_fields_set and not self.justification.strip():
            raise ValueError("explicit justification cannot be blank")
        return self


class WaiverUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    waiver_type: str | None = None
    justification: str | None = None
    status: str | None = None
    approved_by: str | None = None
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def check_explicit_status(self) -> WaiverUpdate:
        if "status" in self.model_fields_set and self.status is not None and self.status not in WAIVER_STATUSES:
            raise ValueError("invalid waiver status")
        return self


class WaiverDecisionBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reviewer_id: str | None = None
    rationale: str = Field(default="", max_length=2000)
    sync_trail_gate: bool = True
    extend_hours: int | None = Field(default=None, ge=1, le=2160)


class WaiverExtendBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    additional_hours: int = Field(default=72, ge=1, le=2160)
    rationale: str = "extended review window"


class WaiverSweepBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    dry_run: bool = False
    revert_trail_gate: bool = True
    include_pending: bool = True


class BulkWaiverDecideBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    waiver_ids: list[str] = Field(default_factory=list)
    decision: Literal["approved", "rejected", "expired"] = "approved"
    reviewer_id: str | None = None
    rationale: str = "bulk governance decision"
    sync_trail_gate: bool = True
    dry_run: bool = False


class WaiverValidateBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    waiver_type: str = "edit_radius"
    justification: str = ""
    current_status: str = "pending"
    target_status: str = "approved"
    ttl_hours: int = 168


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _serialize_waiver(row: ReviewWaiver) -> dict[str, Any]:
    now = _now_utc()
    exp = _as_utc(row.expires_at)
    is_expired_clock = exp is not None and exp < now
    hours_left = round((exp - now).total_seconds() / 3600.0, 2) if exp is not None else None
    age_hours = round((now - (_as_utc(row.created_at) or now)).total_seconds() / 3600.0, 2)
    return {
        "id": row.id,
        "trail_id": row.trail_id,
        "requested_by": row.requested_by,
        "approved_by": row.approved_by,
        "waiver_type": row.waiver_type,
        "justification": row.justification,
        "status": row.status,
        "is_past_expiry": is_expired_clock,
        "hours_until_expiry": hours_left,
        "age_hours": max(0.0, age_hours),
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "decided_at": row.decided_at.isoformat() if row.decided_at else None,
    }


def _write_waiver_audit(db: Session, trail_id: str, action: str, waiver_id: str, payload: dict[str, Any]) -> None:
    trail = db.get(AgentTrail, trail_id)
    if trail is None:
        return
    repo = db.get(Repository, trail.repo_id)
    if repo is None:
        return
    record_chain_audit_entry(db, org_id=repo.org_id, action=action, resource_type="review_waiver", resource_id=waiver_id, actor_label="review-waivers-api", payload={**payload, "trail_id": trail.id})


def _resolve_reviewer(db: Session, reviewer_id: str | None) -> str | None:
    if reviewer_id:
        user = db.get(User, reviewer_id)
        if user is None:
            raise HTTPException(status_code=404, detail=f"Reviewer User '{reviewer_id}' not found")
        return user.id
    fallback = (
        db.execute(select(User).where(User.role.in_(["maintainer", "admin"])).order_by(User.created_at.asc()))
        .scalars()
        .first()
    )
    return fallback.id if fallback is not None else None


def _require_transition(current: str, target: str) -> None:
    if target not in WAIVER_STATUSES:
        raise HTTPException(status_code=400, detail=f"Unknown waiver status '{target}'")
    if current == target:
        return
    allowed = WAIVER_FSM.get(current, frozenset())
    if target not in allowed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invalid waiver FSM transition {current} -> {target}; allowed={sorted(allowed)}",
        )


def _sync_trail_after_waiver_change(db: Session, trail_id: str, new_waiver_status: str, enabled: bool) -> str | None:
    if not enabled:
        return None
    trail = db.get(AgentTrail, trail_id)
    if trail is None:
        return None
    if new_waiver_status == "approved":
        trail.gate_decision = "waived"
        return "waived"
    if new_waiver_status == "expired" and trail.gate_decision == "waived":
        other_active = (
            db.execute(
                select(ReviewWaiver.id).where(
                    ReviewWaiver.trail_id == trail_id,
                    ReviewWaiver.status == "approved",
                )
            )
            .scalars()
            .first()
        )
        if other_active is None:
            trail.gate_decision = "warn"
            return "warn"
    return trail.gate_decision


@router.get("/enums")
def waiver_enums() -> dict[str, Any]:
    return {
        "waiver_statuses": list(WAIVER_STATUSES),
        "waiver_types": list(WAIVER_TYPES),
        "transitions": {k: sorted(v) for k, v in WAIVER_FSM.items()},
    }


@router.get("/stats")
def waiver_stats(trail_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(ReviewWaiver)
    if trail_id:
        stmt = stmt.where(ReviewWaiver.trail_id == trail_id)
    rows = list(db.execute(stmt).scalars().all())
    by_status = {st: 0 for st in WAIVER_STATUSES}
    by_type: dict[str, int] = defaultdict(int)
    now = _now_utc()
    overdue_pending = 0
    for w in rows:
        by_status[w.status] = by_status.get(w.status, 0) + 1
        by_type[w.waiver_type] += 1
        created = _as_utc(w.created_at)
        if w.status == "pending" and created and (now - created).total_seconds() > 86_400:
            overdue_pending += 1
    decided = by_status["approved"] + by_status["rejected"]
    return {
        "total_waivers": len(rows),
        "by_status": by_status,
        "by_type": dict(sorted(by_type.items())),
        "approval_rate_pct": round((by_status["approved"] / decided) * 100.0, 2) if decided else 0.0,
        "pending_over_24h": overdue_pending,
    }


@router.get("/summary")
def waiver_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(ReviewWaiver)).scalars().all())
    now = _now_utc()
    expiring_soon = 0
    latencies: list[float] = []
    for w in rows:
        exp = _as_utc(w.expires_at)
        if w.status == "approved" and exp and 0 <= (exp - now).total_seconds() <= 86_400:
            expiring_soon += 1
        dec = _as_utc(w.decided_at)
        crt = _as_utc(w.created_at)
        if dec and crt and dec >= crt:
            latencies.append((dec - crt).total_seconds() / 3600.0)
    return {
        "total": len(rows),
        "pending": sum(1 for w in rows if w.status == "pending"),
        "approved": sum(1 for w in rows if w.status == "approved"),
        "expiring_within_24h": expiring_soon,
        "avg_decision_latency_hours": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
    }


@router.get("/aging")
def waiver_sla_aging(db: Session = Depends(get_db)) -> dict[str, Any]:
    rows = list(db.execute(select(ReviewWaiver)).scalars().all())
    now = _now_utc()
    buckets: dict[str, list[str]] = {"lt_4h": [], "4h_to_24h": [], "24h_to_72h": [], "gt_72h": []}
    soon_to_expire: list[dict[str, Any]] = []
    for w in rows:
        if w.status == "pending":
            crt = _as_utc(w.created_at) or now
            hrs = (now - crt).total_seconds() / 3600.0
            if hrs < 4:
                buckets["lt_4h"].append(w.id)
            elif hrs < 24:
                buckets["4h_to_24h"].append(w.id)
            elif hrs < 72:
                buckets["24h_to_72h"].append(w.id)
            else:
                buckets["gt_72h"].append(w.id)
        exp = _as_utc(w.expires_at)
        if w.status == "approved" and exp and (exp - now).total_seconds() <= 172_800:
            soon_to_expire.append(
                {
                    "waiver_id": w.id,
                    "trail_id": w.trail_id,
                    "hours_remaining": round((exp - now).total_seconds() / 3600.0, 2),
                }
            )
    return {
        "pending_buckets": {k: {"count": len(v), "ids": v} for k, v in buckets.items()},
        "expiring_within_48h": soon_to_expire,
    }


@router.post("/sweep-expired")
def sweep_expired_waivers(body: WaiverSweepBody | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    cfg = body or WaiverSweepBody()
    now = _now_utc()
    statuses = ["approved", "pending"] if cfg.include_pending else ["approved"]
    candidates = list(
        db.execute(select(ReviewWaiver).where(ReviewWaiver.status.in_(statuses))).scalars().all()
    )
    swept: list[dict[str, Any]] = []
    for w in candidates:
        exp = _as_utc(w.expires_at)
        if exp is None or exp >= now:
            continue
        prev = w.status
        gate_after: str | None = None
        if not cfg.dry_run:
            w.status = "expired"
            w.decided_at = now
            db.flush()
            gate_after = _sync_trail_after_waiver_change(db, w.trail_id, "expired", cfg.revert_trail_gate)
            _write_waiver_audit(db, w.trail_id, "review_waiver.expired_sweep", w.id, {"from": prev, "gate_after": gate_after})
        swept.append({"id": w.id, "trail_id": w.trail_id, "previous_status": prev, "trail_gate_after": gate_after})
    if not cfg.dry_run and swept:
        db.commit()
    return {"dry_run": cfg.dry_run, "scanned": len(candidates), "expired_count": len(swept), "swept": swept}


@router.post("/bulk-decide")
def bulk_decide_waivers(body: BulkWaiverDecideBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    if not body.rationale.strip():
        raise HTTPException(status_code=400, detail="rationale is required for bulk waiver decisions")
    reviewer_id = _resolve_reviewer(db, body.reviewer_id) if not body.dry_run else body.reviewer_id
    outcomes: list[dict[str, Any]] = []
    applied = 0
    for wid in body.waiver_ids:
        row = db.get(ReviewWaiver, wid)
        if row is None:
            outcomes.append({"id": wid, "outcome": "not_found"})
            continue
        allowed = WAIVER_FSM.get(row.status, frozenset())
        if row.status != body.decision and body.decision not in allowed:
            outcomes.append({"id": wid, "outcome": "fsm_rejected", "from": row.status, "to": body.decision})
            continue
        prev = row.status
        if not body.dry_run:
            row.status = body.decision
            row.approved_by = reviewer_id
            row.decided_at = _now_utc()
            row.justification = f"{row.justification} | decision: {body.rationale}"[:2000]
            db.flush()
            _sync_trail_after_waiver_change(db, row.trail_id, body.decision, body.sync_trail_gate)
            _write_waiver_audit(db, row.trail_id, f"review_waiver.bulk_{body.decision}", row.id, {"from": prev, "rationale": body.rationale})
        applied += 1
        outcomes.append({"id": wid, "from": prev, "to": body.decision, "outcome": "would_decide" if body.dry_run else "decided"})
    if not body.dry_run and applied > 0:
        db.commit()
    return {"dry_run": body.dry_run, "applied": applied, "outcomes": outcomes}


@router.post("/validate")
def validate_waiver_request(body: WaiverValidateBody) -> dict[str, Any]:
    issues: list[str] = []
    warnings: list[str] = []
    if body.waiver_type not in WAIVER_TYPES:
        warnings.append(f"custom waiver_type '{body.waiver_type}' outside recommended list")
    if len(body.justification.strip()) < 10:
        issues.append("justification must be at least 10 characters for formal review")
    if body.ttl_hours < 1 or body.ttl_hours > 2160:
        issues.append("ttl_hours must be between 1 and 2160")
    if body.current_status not in WAIVER_STATUSES or body.target_status not in WAIVER_STATUSES:
        issues.append("status value outside DOMAIN_STATUS_ENUMS.waiver_status")
    allowed = WAIVER_FSM.get(body.current_status, frozenset())
    can_move = body.current_status == body.target_status or body.target_status in allowed
    if not can_move:
        issues.append(f"disallowed transition {body.current_status} -> {body.target_status}")
    return {"valid": not issues, "can_transition": can_move, "issues": issues, "warnings": warnings}


@router.get("/export/csv")
def export_waivers_csv(
    trail_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> Response:
    stmt = select(ReviewWaiver).order_by(ReviewWaiver.created_at.desc())
    if trail_id:
        stmt = stmt.where(ReviewWaiver.trail_id == trail_id)
    if status_filter:
        stmt = stmt.where(ReviewWaiver.status == status_filter)
    rows = [_serialize_waiver(w) for w in db.execute(stmt).scalars().all()]
    cols = ("id", "trail_id", "waiver_type", "status", "requested_by", "approved_by", "justification", "expires_at", "created_at", "decided_at")
    fname = sanitize_export_filename("review_waivers", default_ext=".csv")
    return Response(
        content=rows_to_csv_bytes(rows, fieldnames=cols),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/export/json")
def export_waivers_json(
    trail_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ReviewWaiver).order_by(ReviewWaiver.created_at.desc())
    if trail_id:
        stmt = stmt.where(ReviewWaiver.trail_id == trail_id)
    if status_filter:
        stmt = stmt.where(ReviewWaiver.status == status_filter)
    rows = [_serialize_waiver(w) for w in db.execute(stmt).scalars().all()]
    return {"format": "json", "count": len(rows), "items": rows}


@router.get("/export", response_model=None)
def export_waivers(
    fmt: Literal["csv", "json", "jsonl"] = Query(default="csv", alias="format"),
    trail_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    if fmt == "json":
        return export_waivers_json(trail_id=trail_id, status_filter=status_filter, db=db)
    if fmt == "jsonl":
        items = export_waivers_json(trail_id=trail_id, status_filter=status_filter, db=db)["items"]
        fname = sanitize_export_filename("review_waivers", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(items),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return export_waivers_csv(trail_id=trail_id, status_filter=status_filter, db=db)


@router.get("")
def list_waivers(
    trail_id: str | None = None,
    waiver_type: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    requested_by: str | None = None,
    approved_by: str | None = None,
    q: str | None = None,
    sort_by: Literal["created_at", "expires_at", "decided_at", "status"] = "created_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(ReviewWaiver)
    if trail_id:
        stmt = stmt.where(ReviewWaiver.trail_id == trail_id)
    if waiver_type:
        stmt = stmt.where(ReviewWaiver.waiver_type == waiver_type)
    if status_filter:
        stmt = stmt.where(ReviewWaiver.status == status_filter)
    if requested_by:
        stmt = stmt.where(ReviewWaiver.requested_by == requested_by)
    if approved_by:
        stmt = stmt.where(ReviewWaiver.approved_by == approved_by)
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(ReviewWaiver.justification.ilike(needle), ReviewWaiver.waiver_type.ilike(needle)))
    sort_col = {
        "created_at": ReviewWaiver.created_at,
        "expires_at": ReviewWaiver.expires_at,
        "decided_at": ReviewWaiver.decided_at,
        "status": ReviewWaiver.status,
    }[sort_by]
    stmt = stmt.order_by(asc(sort_col) if sort_dir == "asc" else desc(sort_col))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(serializer=_serialize_waiver)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_waiver(body: WaiverCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.trail_id:
        trail = db.get(AgentTrail, body.trail_id)
        if trail is None:
            raise HTTPException(status_code=404, detail=f"AgentTrail '{body.trail_id}' not found")
    else:
        trail = db.execute(select(AgentTrail).order_by(AgentTrail.created_at.asc())).scalars().first()
        if trail is None:
            raise HTTPException(status_code=404, detail="No AgentTrail available for review waiver")
    if body.requested_by and db.get(User, body.requested_by) is None:
        raise HTTPException(status_code=404, detail=f"User '{body.requested_by}' not found")
    if body.approved_by and db.get(User, body.approved_by) is None:
        raise HTTPException(status_code=404, detail=f"User '{body.approved_by}' not found")
    exp_at = _as_utc(body.expires_at) or (_now_utc() + timedelta(hours=body.ttl_hours))
    waiver = ReviewWaiver(
        trail_id=trail.id,
        requested_by=body.requested_by,
        approved_by=body.approved_by,
        waiver_type=body.waiver_type,
        justification=body.justification,
        status=body.status,
        expires_at=exp_at,
        decided_at=_now_utc() if body.status in ("approved", "rejected") else None,
    )
    db.add(waiver)
    try:
        db.flush()
        if waiver.status == "approved":
            _sync_trail_after_waiver_change(db, trail.id, "approved", True)
        _write_waiver_audit(db, trail.id, "review_waiver.create", waiver.id, {"type": waiver.waiver_type, "status": waiver.status})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc.orig)) from exc
    db.refresh(waiver)
    return _serialize_waiver(waiver)


@router.get("/{waiver_id}")
def get_waiver(waiver_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(ReviewWaiver, waiver_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"ReviewWaiver '{waiver_id}' not found")
    data = _serialize_waiver(row)
    trail = db.get(AgentTrail, row.trail_id)
    if trail is not None:
        data["trail_code"] = trail.trail_code
        data["trail_gate_decision"] = trail.gate_decision
    return data


@router.patch("/{waiver_id}")
def update_waiver(waiver_id: str, body: WaiverUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(ReviewWaiver, waiver_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"ReviewWaiver '{waiver_id}' not found")
    fset = body.model_fields_set
    if "waiver_type" in fset and body.waiver_type is not None:
        row.waiver_type = body.waiver_type
    if "justification" in fset and body.justification is not None:
        row.justification = body.justification
    if "approved_by" in fset:
        if body.approved_by is not None and db.get(User, body.approved_by) is None:
            raise HTTPException(status_code=404, detail=f"User '{body.approved_by}' not found")
        row.approved_by = body.approved_by
    if "expires_at" in fset:
        row.expires_at = _as_utc(body.expires_at)
    if "status" in fset and body.status is not None:
        _require_transition(row.status, body.status)
        row.status = body.status
        if body.status in ("approved", "rejected", "expired"):
            row.decided_at = _now_utc()
            _sync_trail_after_waiver_change(db, row.trail_id, body.status, True)
    _write_waiver_audit(db, row.trail_id, "review_waiver.update", row.id, {"status": row.status, "fields": sorted(fset)})
    db.commit()
    db.refresh(row)
    return _serialize_waiver(row)


@router.delete("/{waiver_id}")
def delete_waiver(waiver_id: str, force: bool = False, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(ReviewWaiver, waiver_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"ReviewWaiver '{waiver_id}' not found")
    if row.status == "approved" and not force:
        raise HTTPException(status_code=409, detail="Approved waiver is immutable; expire it or pass force=true")
    tid, old_status = row.trail_id, row.status
    db.delete(row)
    db.flush()
    gate_after = _sync_trail_after_waiver_change(db, tid, "expired", old_status == "approved")
    _write_waiver_audit(db, tid, "review_waiver.delete", waiver_id, {"previous_status": old_status, "force": force})
    db.commit()
    return {"deleted": True, "id": waiver_id, "previous_status": old_status, "trail_gate_after": gate_after}


@router.post("/{waiver_id}/approve")
def approve_waiver(waiver_id: str, body: WaiverDecisionBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(ReviewWaiver, waiver_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"ReviewWaiver '{waiver_id}' not found")
    if len(body.rationale.strip()) < 5:
        raise HTTPException(status_code=400, detail="Approval requires a rationale of at least 5 characters")
    _require_transition(row.status, "approved")
    reviewer_id = _resolve_reviewer(db, body.reviewer_id)
    prev = row.status
    row.status = "approved"
    row.approved_by = reviewer_id
    row.decided_at = _now_utc()
    row.justification = f"{row.justification} | approved: {body.rationale}"[:2000]
    if body.extend_hours is not None:
        row.expires_at = _now_utc() + timedelta(hours=body.extend_hours)
    db.flush()
    gate = _sync_trail_after_waiver_change(db, row.trail_id, "approved", body.sync_trail_gate)
    _write_waiver_audit(db, row.trail_id, "review_waiver.approve", row.id, {"from": prev, "reviewer_id": reviewer_id, "gate": gate})
    db.commit()
    db.refresh(row)
    return {"previous_status": prev, "trail_gate_decision": gate, "waiver": _serialize_waiver(row)}


@router.post("/{waiver_id}/reject")
def reject_waiver(waiver_id: str, body: WaiverDecisionBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(ReviewWaiver, waiver_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"ReviewWaiver '{waiver_id}' not found")
    if len(body.rationale.strip()) < 5:
        raise HTTPException(status_code=400, detail="Rejection requires a rationale of at least 5 characters")
    _require_transition(row.status, "rejected")
    reviewer_id = _resolve_reviewer(db, body.reviewer_id)
    prev = row.status
    row.status = "rejected"
    row.approved_by = reviewer_id
    row.decided_at = _now_utc()
    row.justification = f"{row.justification} | rejected: {body.rationale}"[:2000]
    _write_waiver_audit(db, row.trail_id, "review_waiver.reject", row.id, {"from": prev, "reviewer_id": reviewer_id})
    db.commit()
    db.refresh(row)
    return {"previous_status": prev, "waiver": _serialize_waiver(row)}


@router.post("/{waiver_id}/expire")
def expire_waiver(waiver_id: str, body: WaiverDecisionBody | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(ReviewWaiver, waiver_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"ReviewWaiver '{waiver_id}' not found")
    opts = body or WaiverDecisionBody(rationale="manually expired")
    _require_transition(row.status, "expired")
    prev = row.status
    row.status = "expired"
    row.decided_at = _now_utc()
    if opts.rationale:
        row.justification = f"{row.justification} | expired: {opts.rationale}"[:2000]
    db.flush()
    gate = _sync_trail_after_waiver_change(db, row.trail_id, "expired", opts.sync_trail_gate)
    _write_waiver_audit(db, row.trail_id, "review_waiver.expire", row.id, {"from": prev, "gate_after": gate})
    db.commit()
    db.refresh(row)
    return {"previous_status": prev, "trail_gate_decision": gate, "waiver": _serialize_waiver(row)}


@router.post("/{waiver_id}/extend")
def extend_waiver_window(waiver_id: str, body: WaiverExtendBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(ReviewWaiver, waiver_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"ReviewWaiver '{waiver_id}' not found")
    if row.status not in ("pending", "approved"):
        raise HTTPException(status_code=409, detail=f"Cannot extend waiver in status '{row.status}'")
    anchor = _as_utc(row.expires_at) or _now_utc()
    if anchor < _now_utc():
        anchor = _now_utc()
    row.expires_at = anchor + timedelta(hours=body.additional_hours)
    row.justification = f"{row.justification} | extended +{body.additional_hours}h: {body.rationale}"[:2000]
    _write_waiver_audit(db, row.trail_id, "review_waiver.extend", row.id, {"additional_hours": body.additional_hours})
    db.commit()
    db.refresh(row)
    return _serialize_waiver(row)
