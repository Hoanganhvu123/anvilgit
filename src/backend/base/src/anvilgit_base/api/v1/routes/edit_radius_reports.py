"""Edit radius reports router with diff-vs-glob collateral analysis, heatmaps, and simulation."""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, select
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
    EditRadiusReport,
    Repository,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.diff_blame import (
    HIGH_RISK_PREFIXES,
    calculate_edit_radius,
    parse_unified_diff,
)

router = APIRouter(prefix="/edit-radius-reports", tags=["edit-radius-reports"])

RISK_TIERS: tuple[str, ...] = DOMAIN_STATUS_ENUMS["radius_tier"]
TIER_SEVERITY_ORDER: dict[str, int] = {"low": 0, "medium": 1, "high": 2, "critical": 3}


class RadiusCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    trail_id: str | None = None
    declared_globs_json: list[str] | None = None
    in_scope_files_json: list[str] | None = None
    collateral_files_json: list[str] | None = None
    high_risk_files_json: list[str] | None = None
    collateral_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    radius_score: int | None = Field(default=None, ge=0, le=100)
    risk_tier: str | None = None
    total_additions: int | None = Field(default=None, ge=0)
    total_deletions: int | None = Field(default=None, ge=0)
    diff_text: str = ""
    recompute_from_diff: bool = True

    @model_validator(mode="after")
    def verify_explicit_tier(self) -> RadiusCreate:
        if "risk_tier" in self.model_fields_set and self.risk_tier is not None:
            if self.risk_tier not in RISK_TIERS:
                raise ValueError(f"risk_tier must be one of {RISK_TIERS}")
        return self


class RadiusUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    declared_globs_json: list[str] | None = None
    in_scope_files_json: list[str] | None = None
    collateral_files_json: list[str] | None = None
    high_risk_files_json: list[str] | None = None
    collateral_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    radius_score: int | None = Field(default=None, ge=0, le=100)
    risk_tier: str | None = None
    total_additions: int | None = Field(default=None, ge=0)
    total_deletions: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_update_tier(self) -> RadiusUpdate:
        if "risk_tier" in self.model_fields_set and self.risk_tier is not None and self.risk_tier not in RISK_TIERS:
            raise ValueError(f"invalid risk_tier '{self.risk_tier}'")
        return self


class RadiusSimulatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    trail_id: str | None = None
    diff_text: str = ""
    baseline_globs: list[str] = Field(default_factory=list)
    candidate_globs: list[str] = Field(default_factory=list)


class RadiusComputePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    trail_id: str | None = None
    diff_text: str = ""
    declared_globs: list[str] = Field(default_factory=list)
    persist: bool = False
    sync_trail_tier: bool = True


class GlobValidatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    globs: list[str] = Field(default_factory=list)


class BulkRecomputePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    trail_ids: list[str] = Field(default_factory=list)
    dry_run: bool = False


class TighterSimPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    candidate_globs: list[str] = Field(default_factory=list)


def _radius_to_dict(row: EditRadiusReport) -> dict[str, Any]:
    in_scope = list(row.in_scope_files_json or [])
    collateral = list(row.collateral_files_json or [])
    high_risk = list(row.high_risk_files_json or [])
    return {
        "id": row.id,
        "trail_id": row.trail_id,
        "declared_globs_json": list(row.declared_globs_json or []),
        "in_scope_files_json": in_scope,
        "collateral_files_json": collateral,
        "high_risk_files_json": high_risk,
        "changed_file_count": len(set(in_scope) | set(collateral)),
        "collateral_ratio": round(float(row.collateral_ratio), 4),
        "radius_score": row.radius_score,
        "risk_tier": row.risk_tier,
        "total_additions": row.total_additions,
        "total_deletions": row.total_deletions,
        "total_churn": row.total_additions + row.total_deletions,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _record_radius_audit(db: Session, trail_id: str, action: str, report_id: str, meta: dict[str, Any]) -> None:
    tr = db.get(AgentTrail, trail_id)
    if tr is not None:
        repo = db.get(Repository, tr.repo_id)
        if repo is not None:
            record_chain_audit_entry(db, org_id=repo.org_id, action=action, resource_type="edit_radius_report", resource_id=report_id, actor_label="edit-radius-api", payload=meta)


def _summary_dict_from_calc(diff_text: str, globs: list[str]) -> dict[str, Any]:
    res = calculate_edit_radius(diff_text, globs)
    return {
        "declared_globs": list(res.declared_globs),
        "changed_files": list(res.changed_files),
        "in_scope_files": list(res.in_scope_files),
        "collateral_files": list(res.collateral_files),
        "high_risk_touched": list(res.high_risk_touched),
        "total_additions": res.total_additions,
        "total_deletions": res.total_deletions,
        "collateral_ratio": res.collateral_ratio,
        "radius_score": res.radius_score,
        "risk_tier": res.risk_tier,
    }


def _explain_tier_reason(score: int, collateral_ratio: float, high_risk_count: int) -> str:
    if high_risk_count >= 2:
        return f"critical: {high_risk_count} high-risk files touched"
    if score >= 70:
        return f"critical: radius score {score} >= 70"
    if score >= 40 or collateral_ratio >= 0.35:
        return f"high: score={score}, collateral_ratio={collateral_ratio:.2f}"
    if score >= 15 or collateral_ratio > 0:
        return f"medium: minor out-of-scope churn (ratio={collateral_ratio:.2f})"
    return "low: changes remain tightly inside declared globs"


@router.get("/enums")
def radius_enums() -> dict[str, Any]:
    return {
        "risk_tiers": list(RISK_TIERS),
        "high_risk_prefixes": list(HIGH_RISK_PREFIXES),
        "thresholds": {
            "critical": "score >= 70 or high_risk_files >= 2",
            "high": "score >= 40 or collateral_ratio >= 0.35",
            "medium": "score >= 15 or any collateral file",
            "low": "otherwise",
        },
    }


@router.get("/stats")
def radius_stats(trail_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(EditRadiusReport)
    if trail_id:
        stmt = stmt.where(EditRadiusReport.trail_id == trail_id)
    reports = list(db.execute(stmt).scalars().all())
    by_tier = {tier: 0 for tier in RISK_TIERS}
    total_add = 0
    total_del = 0
    max_score = 0
    max_ratio = 0.0
    for rep in reports:
        by_tier[rep.risk_tier] = by_tier.get(rep.risk_tier, 0) + 1
        total_add += rep.total_additions
        total_del += rep.total_deletions
        max_score = max(max_score, rep.radius_score)
        max_ratio = max(max_ratio, float(rep.collateral_ratio))
    n = max(1, len(reports))
    return {
        "total_reports": len(reports),
        "by_risk_tier": by_tier,
        "avg_radius_score": round(sum(r.radius_score for r in reports) / n, 2) if reports else 0.0,
        "max_radius_score": max_score,
        "avg_collateral_ratio": round(sum(float(r.collateral_ratio) for r in reports) / n, 4) if reports else 0.0,
        "max_collateral_ratio": round(max_ratio, 4),
        "total_additions": total_add,
        "total_deletions": total_del,
    }


@router.get("/summary")
def radius_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    reports = list(db.execute(select(EditRadiusReport)).scalars().all())
    if not reports:
        return {"total": 0, "clean_scope_pct": 0.0, "high_or_critical_count": 0, "worst_report_id": None}
    clean = sum(1 for r in reports if float(r.collateral_ratio) == 0.0)
    severe = sum(1 for r in reports if r.risk_tier in ("high", "critical"))
    worst = max(reports, key=lambda r: (r.radius_score, float(r.collateral_ratio)))
    return {
        "total": len(reports),
        "clean_scope_pct": round((clean / len(reports)) * 100.0, 2),
        "high_or_critical_count": severe,
        "worst_report_id": worst.id,
        "worst_trail_id": worst.trail_id,
        "worst_score": worst.radius_score,
    }


@router.get("/heatmap")
def high_risk_path_heatmap(
    top_n: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    reports = list(db.execute(select(EditRadiusReport)).scalars().all())
    hr_hits: Counter[str] = Counter()
    col_hits: Counter[str] = Counter()
    prefix_hits: Counter[str] = Counter()
    for rep in reports:
        for path in rep.high_risk_files_json or []:
            hr_hits[path] += 1
            low = path.lower()
            for pfx in HIGH_RISK_PREFIXES:
                if pfx in low:
                    prefix_hits[pfx] += 1
        for path in rep.collateral_files_json or []:
            col_hits[path] += 1
    combined_paths = sorted(
        [
            {
                "path": path,
                "high_risk_hits": hr_hits[path],
                "collateral_hits": col_hits[path],
                "heat_score": hr_hits[path] * 3 + col_hits[path],
            }
            for path in set(hr_hits.keys()) | set(col_hits.keys())
        ],
        key=lambda item: item["heat_score"],
        reverse=True,
    )[:top_n]
    return {
        "reports_scanned": len(reports),
        "paths": combined_paths,
        "prefix_breakdown": dict(prefix_hits.most_common()),
    }


@router.post("/simulate")
def simulate_glob_tightening(body: RadiusSimulatePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    diff_raw = body.diff_text
    base_globs = list(body.baseline_globs)
    if body.trail_id:
        trail = db.get(AgentTrail, body.trail_id)
        if trail is None:
            raise HTTPException(status_code=404, detail=f"AgentTrail '{body.trail_id}' not found")
        if not diff_raw:
            diff_raw = trail.diff_text or ""
        if not base_globs:
            base_globs = list(trail.declared_globs_json or [])
    baseline = _summary_dict_from_calc(diff_raw, base_globs)
    candidate = _summary_dict_from_calc(diff_raw, body.candidate_globs)
    newly_collateral = sorted(set(candidate["collateral_files"]) - set(baseline["collateral_files"]))
    newly_in_scope = sorted(set(candidate["in_scope_files"]) - set(baseline["in_scope_files"]))
    return {
        "trail_id": body.trail_id,
        "baseline": baseline,
        "candidate": candidate,
        "delta_radius_score": candidate["radius_score"] - baseline["radius_score"],
        "delta_collateral_ratio": round(candidate["collateral_ratio"] - baseline["collateral_ratio"], 4),
        "tier_changed": baseline["risk_tier"] != candidate["risk_tier"],
        "newly_collateral_files": newly_collateral,
        "newly_in_scope_files": newly_in_scope,
    }


@router.get("/baseline-compare")
def compare_radius_reports(
    base_id: str = Query(...),
    candidate_id: str = Query(...),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    base = db.get(EditRadiusReport, base_id)
    cand = db.get(EditRadiusReport, candidate_id)
    if base is None:
        raise HTTPException(status_code=404, detail=f"Baseline report '{base_id}' not found")
    if cand is None:
        raise HTTPException(status_code=404, detail=f"Candidate report '{candidate_id}' not found")
    base_col = set(base.collateral_files_json or [])
    cand_col = set(cand.collateral_files_json or [])
    base_hr = set(base.high_risk_files_json or [])
    cand_hr = set(cand.high_risk_files_json or [])
    score_delta = cand.radius_score - base.radius_score
    return {
        "base_id": base.id,
        "candidate_id": cand.id,
        "score_delta": score_delta,
        "collateral_ratio_delta": round(float(cand.collateral_ratio) - float(base.collateral_ratio), 4),
        "tier_shift": f"{base.risk_tier} -> {cand.risk_tier}",
        "worsened": TIER_SEVERITY_ORDER.get(cand.risk_tier, 0) > TIER_SEVERITY_ORDER.get(base.risk_tier, 0) or score_delta > 0,
        "added_collateral": sorted(cand_col - base_col),
        "removed_collateral": sorted(base_col - cand_col),
        "added_high_risk": sorted(cand_hr - base_hr),
    }


@router.post("/compute")
def compute_live_radius(body: RadiusComputePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    diff_raw = body.diff_text
    globs = list(body.declared_globs)
    trail: AgentTrail | None = None
    if body.trail_id:
        trail = db.get(AgentTrail, body.trail_id)
        if trail is None:
            raise HTTPException(status_code=404, detail=f"AgentTrail '{body.trail_id}' not found")
        if not diff_raw:
            diff_raw = trail.diff_text or ""
        if not globs:
            globs = list(trail.declared_globs_json or [])
    calc = _summary_dict_from_calc(diff_raw, globs)
    calc["reason"] = _explain_tier_reason(calc["radius_score"], calc["collateral_ratio"], len(calc["high_risk_touched"]))
    calc["file_count_parsed"] = len(parse_unified_diff(diff_raw)) if diff_raw else 0
    saved_id: str | None = None
    if body.persist and trail is not None:
        rep = EditRadiusReport(
            trail_id=trail.id,
            declared_globs_json=globs,
            in_scope_files_json=calc["in_scope_files"],
            collateral_files_json=calc["collateral_files"],
            high_risk_files_json=calc["high_risk_touched"],
            collateral_ratio=calc["collateral_ratio"],
            radius_score=calc["radius_score"],
            risk_tier=calc["risk_tier"],
            total_additions=calc["total_additions"],
            total_deletions=calc["total_deletions"],
        )
        db.add(rep)
        db.flush()
        saved_id = rep.id
        if body.sync_trail_tier:
            trail.radius_tier = rep.risk_tier
        _record_radius_audit(db, trail.id, "edit_radius.compute_persist", rep.id, {"score": rep.radius_score, "tier": rep.risk_tier})
        db.commit()
    calc["persisted_report_id"] = saved_id
    return calc


@router.post("/validate")
def validate_declared_globs(body: GlobValidatePayload) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    for pat in body.globs:
        clean = pat.strip()
        if not clean:
            errors.append("empty glob pattern detected")
        elif ".." in clean:
            errors.append(f"parent traversal not allowed in glob '{clean}'")
        elif clean in ("*", "**", "**/*"):
            warnings.append(f"overly permissive glob '{clean}' defeats scope tracking")
    if not body.globs:
        warnings.append("no globs declared; all touched files default to in-scope")
    return {"valid": not errors, "count": len(body.globs), "errors": errors, "warnings": warnings}


@router.post("/bulk-recompute")
def bulk_recompute_radius(body: BulkRecomputePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    tids = body.trail_ids or list(db.execute(select(AgentTrail.id).limit(25)).scalars().all())
    entries: list[dict[str, Any]] = []
    missing: list[str] = []
    for tid in tids:
        tr = db.get(AgentTrail, tid)
        if tr is None:
            missing.append(tid)
            continue
        calc = _summary_dict_from_calc(tr.diff_text or "", list(tr.declared_globs_json or []))
        if body.dry_run:
            entries.append({"trail_id": tid, "trail_code": tr.trail_code, "predicted_tier": calc["risk_tier"], "score": calc["radius_score"]})
            continue
        rep = EditRadiusReport(
            trail_id=tr.id,
            declared_globs_json=list(tr.declared_globs_json or []),
            in_scope_files_json=calc["in_scope_files"],
            collateral_files_json=calc["collateral_files"],
            high_risk_files_json=calc["high_risk_touched"],
            collateral_ratio=calc["collateral_ratio"],
            radius_score=calc["radius_score"],
            risk_tier=calc["risk_tier"],
            total_additions=calc["total_additions"],
            total_deletions=calc["total_deletions"],
        )
        db.add(rep)
        db.flush()
        tr.radius_tier = rep.risk_tier
        entries.append({"report_id": rep.id, "trail_id": tid, "risk_tier": rep.risk_tier, "radius_score": rep.radius_score})
    if not body.dry_run and entries:
        db.commit()
    return {"dry_run": body.dry_run, "processed": len(entries), "missing": missing, "results": entries}


@router.get("/export/csv")
def export_radius_csv(trail_id: str | None = None, risk_tier: str | None = None, db: Session = Depends(get_db)) -> Response:
    stmt = select(EditRadiusReport).order_by(EditRadiusReport.created_at.desc())
    if trail_id:
        stmt = stmt.where(EditRadiusReport.trail_id == trail_id)
    if risk_tier:
        stmt = stmt.where(EditRadiusReport.risk_tier == risk_tier)
    rows = [_radius_to_dict(r) for r in db.execute(stmt).scalars().all()]
    cols = (
        "id", "trail_id", "declared_globs_json", "collateral_ratio", "radius_score",
        "risk_tier", "total_additions", "total_deletions", "changed_file_count", "created_at",
    )
    fname = sanitize_export_filename("edit_radius_reports", default_ext=".csv")
    return Response(
        content=rows_to_csv_bytes(rows, fieldnames=cols),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/export/json")
def export_radius_json(trail_id: str | None = None, risk_tier: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(EditRadiusReport).order_by(EditRadiusReport.created_at.desc())
    if trail_id:
        stmt = stmt.where(EditRadiusReport.trail_id == trail_id)
    if risk_tier:
        stmt = stmt.where(EditRadiusReport.risk_tier == risk_tier)
    rows = [_radius_to_dict(r) for r in db.execute(stmt).scalars().all()]
    return {"format": "json", "count": len(rows), "items": rows}


@router.get("/export", response_model=None)
def export_radius(
    fmt: Literal["csv", "json", "jsonl"] = Query(default="csv", alias="format"),
    trail_id: str | None = None,
    risk_tier: str | None = None,
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    if fmt == "json":
        return export_radius_json(trail_id=trail_id, risk_tier=risk_tier, db=db)
    if fmt == "jsonl":
        items = export_radius_json(trail_id=trail_id, risk_tier=risk_tier, db=db)["items"]
        fname = sanitize_export_filename("edit_radius_reports", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(items),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return export_radius_csv(trail_id=trail_id, risk_tier=risk_tier, db=db)


@router.get("")
def list_radius_reports(
    trail_id: str | None = None,
    risk_tier: str | None = None,
    min_score: int | None = Query(default=None, ge=0, le=100),
    max_score: int | None = Query(default=None, ge=0, le=100),
    min_collateral_ratio: float | None = Query(default=None, ge=0.0, le=1.0),
    sort_by: Literal["created_at", "radius_score", "collateral_ratio", "risk_tier"] = "created_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(EditRadiusReport)
    if trail_id:
        stmt = stmt.where(EditRadiusReport.trail_id == trail_id)
    if risk_tier:
        stmt = stmt.where(EditRadiusReport.risk_tier == risk_tier)
    if min_score is not None:
        stmt = stmt.where(EditRadiusReport.radius_score >= min_score)
    if max_score is not None:
        stmt = stmt.where(EditRadiusReport.radius_score <= max_score)
    if min_collateral_ratio is not None:
        stmt = stmt.where(EditRadiusReport.collateral_ratio >= min_collateral_ratio)
    col_map = {
        "created_at": EditRadiusReport.created_at,
        "radius_score": EditRadiusReport.radius_score,
        "collateral_ratio": EditRadiusReport.collateral_ratio,
        "risk_tier": EditRadiusReport.risk_tier,
    }
    stmt = stmt.order_by(asc(col_map[sort_by]) if sort_dir == "asc" else desc(col_map[sort_by]))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(serializer=_radius_to_dict)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_radius_report(body: RadiusCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.trail_id:
        trail = db.get(AgentTrail, body.trail_id)
        if trail is None:
            raise HTTPException(status_code=404, detail=f"AgentTrail '{body.trail_id}' not found")
    else:
        trail = db.execute(select(AgentTrail).order_by(AgentTrail.created_at.asc())).scalars().first()
        if trail is None:
            raise HTTPException(status_code=404, detail="No AgentTrail exists for edit radius report")
    globs = list(body.declared_globs_json) if body.declared_globs_json is not None else list(trail.declared_globs_json or [])
    diff_src = body.diff_text or (trail.diff_text or "")
    calc = _summary_dict_from_calc(diff_src, globs) if body.recompute_from_diff else None
    rep = EditRadiusReport(
        trail_id=trail.id,
        declared_globs_json=globs,
        in_scope_files_json=body.in_scope_files_json if body.in_scope_files_json is not None else (calc["in_scope_files"] if calc else []),
        collateral_files_json=body.collateral_files_json if body.collateral_files_json is not None else (calc["collateral_files"] if calc else []),
        high_risk_files_json=body.high_risk_files_json if body.high_risk_files_json is not None else (calc["high_risk_touched"] if calc else []),
        collateral_ratio=body.collateral_ratio if body.collateral_ratio is not None else (calc["collateral_ratio"] if calc else 0.0),
        radius_score=body.radius_score if body.radius_score is not None else (calc["radius_score"] if calc else 0),
        risk_tier=body.risk_tier if body.risk_tier is not None else (calc["risk_tier"] if calc else "low"),
        total_additions=body.total_additions if body.total_additions is not None else (calc["total_additions"] if calc else 0),
        total_deletions=body.total_deletions if body.total_deletions is not None else (calc["total_deletions"] if calc else 0),
    )
    db.add(rep)
    try:
        db.flush()
        _record_radius_audit(db, trail.id, "edit_radius.create", rep.id, {"score": rep.radius_score, "tier": rep.risk_tier})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc.orig)) from exc
    db.refresh(rep)
    return _radius_to_dict(rep)


@router.get("/{report_id}")
def get_radius_report(report_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rep = db.get(EditRadiusReport, report_id)
    if rep is None:
        raise HTTPException(status_code=404, detail=f"EditRadiusReport '{report_id}' not found")
    data = _radius_to_dict(rep)
    data["tier_explanation"] = _explain_tier_reason(rep.radius_score, float(rep.collateral_ratio), len(rep.high_risk_files_json or []))
    return data


@router.patch("/{report_id}")
def update_radius_report(report_id: str, body: RadiusUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    rep = db.get(EditRadiusReport, report_id)
    if rep is None:
        raise HTTPException(status_code=404, detail=f"EditRadiusReport '{report_id}' not found")
    fset = body.model_fields_set
    for list_fld in ("declared_globs_json", "in_scope_files_json", "collateral_files_json", "high_risk_files_json"):
        if list_fld in fset and getattr(body, list_fld) is not None:
            setattr(rep, list_fld, list(getattr(body, list_fld)))
    for scalar_fld in ("collateral_ratio", "radius_score", "risk_tier", "total_additions", "total_deletions"):
        if scalar_fld in fset and getattr(body, scalar_fld) is not None:
            setattr(rep, scalar_fld, getattr(body, scalar_fld))
    _record_radius_audit(db, rep.trail_id, "edit_radius.update", rep.id, {"score": rep.radius_score, "tier": rep.risk_tier})
    db.commit()
    db.refresh(rep)
    return _radius_to_dict(rep)


@router.delete("/{report_id}")
def delete_radius_report(report_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rep = db.get(EditRadiusReport, report_id)
    if rep is None:
        raise HTTPException(status_code=404, detail=f"EditRadiusReport '{report_id}' not found")
    tid, old_tier = rep.trail_id, rep.risk_tier
    db.delete(rep)
    db.flush()
    fallback = db.execute(select(EditRadiusReport).where(EditRadiusReport.trail_id == tid).order_by(EditRadiusReport.created_at.desc())).scalars().first()
    new_tier = fallback.risk_tier if fallback is not None else "low"
    trail = db.get(AgentTrail, tid)
    if trail is not None:
        trail.radius_tier = new_tier
    _record_radius_audit(db, tid, "edit_radius.delete", report_id, {"old_tier": old_tier, "synced_tier": new_tier})
    db.commit()
    return {"deleted": True, "id": report_id, "trail_id": tid, "trail_tier_synced_to": new_tier}


@router.post("/{report_id}/recompute")
def recompute_radius_report(report_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rep = db.get(EditRadiusReport, report_id)
    if rep is None:
        raise HTTPException(status_code=404, detail=f"EditRadiusReport '{report_id}' not found")
    trail = db.get(AgentTrail, rep.trail_id)
    if trail is None:
        raise HTTPException(status_code=404, detail=f"Parent AgentTrail '{rep.trail_id}' missing")
    globs = list(rep.declared_globs_json or trail.declared_globs_json or [])
    calc = _summary_dict_from_calc(trail.diff_text or "", globs)
    prev_score = rep.radius_score
    rep.in_scope_files_json = calc["in_scope_files"]
    rep.collateral_files_json = calc["collateral_files"]
    rep.high_risk_files_json = calc["high_risk_touched"]
    rep.collateral_ratio = calc["collateral_ratio"]
    rep.radius_score = calc["radius_score"]
    rep.risk_tier = calc["risk_tier"]
    rep.total_additions = calc["total_additions"]
    rep.total_deletions = calc["total_deletions"]
    trail.radius_tier = rep.risk_tier
    _record_radius_audit(db, trail.id, "edit_radius.recompute", rep.id, {"prev_score": prev_score, "new_score": rep.radius_score})
    db.commit()
    db.refresh(rep)
    return {"previous_score": prev_score, "report": _radius_to_dict(rep)}


@router.post("/{report_id}/simulate-tighter")
def simulate_tighter_globs(report_id: str, body: TighterSimPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    rep = db.get(EditRadiusReport, report_id)
    if rep is None:
        raise HTTPException(status_code=404, detail=f"EditRadiusReport '{report_id}' not found")
    sim = RadiusSimulatePayload(
        trail_id=rep.trail_id,
        baseline_globs=list(rep.declared_globs_json or []),
        candidate_globs=body.candidate_globs,
    )
    return simulate_glob_tightening(body=sim, db=db)


@router.get("/{report_id}/breakdown")
def get_radius_breakdown(report_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    rep = db.get(EditRadiusReport, report_id)
    if rep is None:
        raise HTTPException(status_code=404, detail=f"EditRadiusReport '{report_id}' not found")
    in_sc = len(rep.in_scope_files_json or [])
    col = len(rep.collateral_files_json or [])
    hr = len(rep.high_risk_files_json or [])
    total_files = max(1, in_sc + col)
    return {
        "report_id": rep.id,
        "risk_tier": rep.risk_tier,
        "radius_score": rep.radius_score,
        "in_scope_pct": round((in_sc / total_files) * 100.0, 2),
        "collateral_pct": round((col / total_files) * 100.0, 2),
        "high_risk_pct": round((hr / total_files) * 100.0, 2),
        "volume_penalty_est": min(30, (rep.total_additions + rep.total_deletions) // 40),
        "tier_explanation": _explain_tier_reason(rep.radius_score, float(rep.collateral_ratio), hr),
    }
