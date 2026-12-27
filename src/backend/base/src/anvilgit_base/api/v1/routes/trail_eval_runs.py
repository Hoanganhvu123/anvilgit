"""Trail evaluation runs router with weighted rubric scoring, drift compare, and histogram."""

from __future__ import annotations

import re
import time
from collections import defaultdict
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, func, select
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
    TamperFinding,
    TrailEvalRun,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.diff_blame import (
    calculate_edit_radius,
    extract_assertion_tampers,
    parse_unified_diff,
)

router = APIRouter(prefix="/trail-eval-runs", tags=["trail-eval-runs"])

VERDICT_VALUES: tuple[str, ...] = DOMAIN_STATUS_ENUMS["gate_decision"]
VERDICT_FSM: dict[str, frozenset[str]] = {
    "pending": frozenset({"pass", "warn", "fail", "waived"}),
    "pass": frozenset({"warn", "fail", "waived"}),
    "warn": frozenset({"pass", "fail", "waived"}),
    "fail": frozenset({"waived", "pending", "warn", "pass"}),
    "waived": frozenset({"pass", "fail"}),
}
DEFAULT_RUBRIC_WEIGHTS: dict[str, float] = {
    "ast_quality": 0.30,
    "test_integrity": 0.30,
    "scope_discipline": 0.25,
    "security": 0.15,
}
_RISK_ADD_PATTERNS: tuple[tuple[str, re.Pattern[str], float], ...] = (
    ("dynamic_exec", re.compile(r"\b(?:eval|exec)\s*\("), 18.0),
    ("shell_true", re.compile(r"shell\s*=\s*True"), 16.0),
    ("pickle_load", re.compile(r"\bpickle\.loads?\s*\("), 14.0),
    ("verify_false", re.compile(r"verify\s*=\s*False"), 10.0),
    ("sql_fstring", re.compile(r"(?:SELECT|DELETE|UPDATE|INSERT)\s+.*\{[^}]+\}", re.IGNORECASE), 12.0),
)


class EvalRunCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    trail_id: str | None = None
    evaluator_version: str = "v1.0.0"
    overall_score: float | None = Field(default=None, ge=0.0, le=100.0)
    ast_quality_score: float | None = Field(default=None, ge=0.0, le=100.0)
    test_integrity_score: float | None = Field(default=None, ge=0.0, le=100.0)
    scope_discipline_score: float | None = Field(default=None, ge=0.0, le=100.0)
    security_score: float | None = Field(default=None, ge=0.0, le=100.0)
    verdict: str | None = None
    rubric_json: dict[str, Any] = Field(default_factory=dict)
    duration_ms: int = Field(default=0, ge=0)
    auto_score: bool = True

    @model_validator(mode="after")
    def verify_explicit_verdict(self) -> EvalRunCreate:
        if "verdict" in self.model_fields_set and self.verdict is not None:
            if self.verdict not in VERDICT_VALUES:
                raise ValueError(f"verdict must be one of {VERDICT_VALUES}")
        return self


class EvalRunUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    evaluator_version: str | None = None
    overall_score: float | None = Field(default=None, ge=0.0, le=100.0)
    ast_quality_score: float | None = Field(default=None, ge=0.0, le=100.0)
    test_integrity_score: float | None = Field(default=None, ge=0.0, le=100.0)
    scope_discipline_score: float | None = Field(default=None, ge=0.0, le=100.0)
    security_score: float | None = Field(default=None, ge=0.0, le=100.0)
    verdict: str | None = None
    rubric_json: dict[str, Any] | None = None
    duration_ms: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def verify_update_verdict(self) -> EvalRunUpdate:
        if "verdict" in self.model_fields_set and self.verdict is not None:
            if self.verdict not in VERDICT_VALUES:
                raise ValueError(f"verdict '{self.verdict}' invalid")
        return self


class RescoreRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    weights: dict[str, float] | None = None
    pass_threshold: float = Field(default=80.0, ge=0.0, le=100.0)
    warn_threshold: float = Field(default=60.0, ge=0.0, le=100.0)
    sync_trail: bool = True


class ScorePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    diff_text: str = ""
    declared_globs: list[str] = Field(default_factory=list)
    weights: dict[str, float] | None = None
    pass_threshold: float = Field(default=80.0, ge=0.0, le=100.0)
    warn_threshold: float = Field(default=60.0, ge=0.0, le=100.0)


class VerdictTransitionBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    verdict: str
    rationale: str = ""
    sync_trail: bool = False


class BulkTriggerBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    trail_ids: list[str] = Field(default_factory=list)
    evaluator_version: str = "v1.0.0"
    dry_run: bool = False
    sync_trail_scores: bool = True


class RubricValidateBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    weights: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_RUBRIC_WEIGHTS))
    pass_threshold: float = 80.0
    warn_threshold: float = 60.0


def _normalize_weights(custom: dict[str, float] | None) -> dict[str, float]:
    base = dict(DEFAULT_RUBRIC_WEIGHTS)
    if custom:
        for key in base:
            if key in custom and float(custom[key]) >= 0:
                base[key] = float(custom[key])
    total = sum(base.values())
    if total <= 0:
        return dict(DEFAULT_RUBRIC_WEIGHTS)
    return {k: round(v / total, 4) for k, v in base.items()}


def _score_diff_rubric(
    diff_text: str,
    declared_globs: list[str],
    weights: dict[str, float] | None = None,
    pass_threshold: float = 80.0,
    warn_threshold: float = 60.0,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    norm_w = _normalize_weights(weights)
    files = parse_unified_diff(diff_text) if diff_text else []
    tampers = extract_assertion_tampers(diff_text) if diff_text else []
    radius = calculate_edit_radius(diff_text, declared_globs) if diff_text else None
    added_lines = [dl.content for fd in files for h in fd.hunks for dl in h.lines if dl.kind == "add"]
    sec_hits: list[str] = []
    sec_penalty = 0.0
    for code, pat, pen in _RISK_ADD_PATTERNS:
        if any(pat.search(line) for line in added_lines):
            sec_hits.append(code)
            sec_penalty += pen
    long_lines = sum(1 for ln in added_lines if len(ln) > 140)
    hunk_total = sum(len(fd.hunks) for fd in files)
    ast_score = round(max(10.0, 98.0 - long_lines * 2.5 - max(0, hunk_total - 8) * 1.5 - len(tampers) * 3.0), 2)
    tamper_penalty = sum(
        28.0 if t.severity == "critical" else (18.0 if t.severity == "high" else 8.0) for t in tampers
    )
    test_score = round(max(0.0, 100.0 - tamper_penalty), 2)
    scope_score = round(
        max(0.0, 100.0 - (radius.collateral_ratio * 65.0 + len(radius.high_risk_touched) * 10.0)),
        2,
    ) if radius is not None else 100.0
    security_score = round(max(0.0, 100.0 - sec_penalty), 2)
    overall = round(
        ast_score * norm_w["ast_quality"]
        + test_score * norm_w["test_integrity"]
        + scope_score * norm_w["scope_discipline"]
        + security_score * norm_w["security"],
        2,
    )
    if any(t.severity == "critical" for t in tampers) or overall < warn_threshold:
        verdict = "fail"
    elif overall < pass_threshold or tampers or sec_hits:
        verdict = "warn"
    else:
        verdict = "pass"
    elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
    return {
        "overall_score": overall,
        "ast_quality_score": ast_score,
        "test_integrity_score": test_score,
        "scope_discipline_score": scope_score,
        "security_score": security_score,
        "verdict": verdict,
        "duration_ms": elapsed_ms,
        "rubric_json": {
            "weights": norm_w,
            "pass_threshold": pass_threshold,
            "warn_threshold": warn_threshold,
            "tamper_hits": len(tampers),
            "security_flags": sec_hits,
            "files_changed": len(files),
        },
    }


def _present_eval_run(row: TrailEvalRun) -> dict[str, Any]:
    return {
        "id": row.id,
        "trail_id": row.trail_id,
        "evaluator_version": row.evaluator_version,
        "overall_score": round(float(row.overall_score), 2),
        "ast_quality_score": round(float(row.ast_quality_score), 2),
        "test_integrity_score": round(float(row.test_integrity_score), 2),
        "scope_discipline_score": round(float(row.scope_discipline_score), 2),
        "security_score": round(float(row.security_score), 2),
        "verdict": row.verdict,
        "rubric_json": row.rubric_json or {},
        "duration_ms": row.duration_ms,
        "executed_at": row.executed_at.isoformat() if row.executed_at else None,
    }


def _log_eval_audit(db: Session, trail_id: str, action: str, eval_id: str, info: dict[str, Any]) -> None:
    trail = db.get(AgentTrail, trail_id)
    repo = db.get(Repository, trail.repo_id) if trail is not None else None
    if repo is not None:
        record_chain_audit_entry(db, org_id=repo.org_id, action=action, resource_type="trail_eval_run", resource_id=eval_id, actor_label="trail-eval-api", payload={**info, "trail_code": trail.trail_code if trail else ""})


@router.get("/enums")
def eval_enums() -> dict[str, Any]:
    return {
        "verdicts": list(VERDICT_VALUES),
        "verdict_transitions": {k: sorted(v) for k, v in VERDICT_FSM.items()},
        "default_weights": DEFAULT_RUBRIC_WEIGHTS,
    }


@router.get("/stats")
def eval_stats(trail_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(TrailEvalRun)
    if trail_id:
        stmt = stmt.where(TrailEvalRun.trail_id == trail_id)
    runs = list(db.execute(stmt).scalars().all())
    by_verdict: dict[str, int] = {v: 0 for v in VERDICT_VALUES}
    versions: dict[str, int] = defaultdict(int)
    durs: list[int] = []
    for r in runs:
        by_verdict[r.verdict] = by_verdict.get(r.verdict, 0) + 1
        versions[r.evaluator_version] += 1
        durs.append(r.duration_ms)
    durs.sort()
    p50 = durs[len(durs) // 2] if durs else 0
    p95 = durs[min(len(durs) - 1, int(len(durs) * 0.95))] if durs else 0
    cnt = max(1, len(runs))
    return {
        "total_runs": len(runs),
        "by_verdict": by_verdict,
        "by_evaluator_version": dict(sorted(versions.items())),
        "avg_overall_score": round(sum(float(r.overall_score) for r in runs) / cnt, 2) if runs else 0.0,
        "avg_ast_quality": round(sum(float(r.ast_quality_score) for r in runs) / cnt, 2) if runs else 0.0,
        "avg_test_integrity": round(sum(float(r.test_integrity_score) for r in runs) / cnt, 2) if runs else 0.0,
        "avg_scope_discipline": round(sum(float(r.scope_discipline_score) for r in runs) / cnt, 2) if runs else 0.0,
        "avg_security": round(sum(float(r.security_score) for r in runs) / cnt, 2) if runs else 0.0,
        "duration_ms_p50": p50,
        "duration_ms_p95": p95,
    }


@router.get("/summary")
def eval_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    runs = list(db.execute(select(TrailEvalRun)).scalars().all())
    if not runs:
        return {"total_runs": 0, "pass_rate_pct": 0.0, "waive_rate_pct": 0.0, "weakest_dimension": None}
    passes = sum(1 for r in runs if r.verdict == "pass")
    waived = sum(1 for r in runs if r.verdict == "waived")
    dims = {
        "ast_quality": sum(float(r.ast_quality_score) for r in runs) / len(runs),
        "test_integrity": sum(float(r.test_integrity_score) for r in runs) / len(runs),
        "scope_discipline": sum(float(r.scope_discipline_score) for r in runs) / len(runs),
        "security": sum(float(r.security_score) for r in runs) / len(runs),
    }
    weakest = min(dims.items(), key=lambda kv: kv[1])
    return {
        "total_runs": len(runs),
        "pass_rate_pct": round((passes / len(runs)) * 100.0, 2),
        "waive_rate_pct": round((waived / len(runs)) * 100.0, 2),
        "weakest_dimension": weakest[0],
        "weakest_dimension_avg": round(weakest[1], 2),
    }


@router.get("/histogram")
def eval_score_histogram(trail_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(TrailEvalRun)
    if trail_id:
        stmt = stmt.where(TrailEvalRun.trail_id == trail_id)
    runs = list(db.execute(stmt).scalars().all())
    ranges = (("0-19", 0.0, 20.0), ("20-39", 20.0, 40.0), ("40-59", 40.0, 60.0), ("60-79", 60.0, 80.0), ("80-100", 80.0, 100.01))
    buckets: list[dict[str, Any]] = []
    for label, lo, hi in ranges:
        members = [r for r in runs if lo <= float(r.overall_score) < hi]
        passed = sum(1 for r in members if r.verdict in ("pass", "waived"))
        buckets.append(
            {
                "bucket": label,
                "count": len(members),
                "pass_count": passed,
                "pass_rate_pct": round((passed / len(members)) * 100.0, 2) if members else 0.0,
            }
        )
    return {"total_runs": len(runs), "buckets": buckets}


@router.get("/compare")
def compare_eval_runs(
    base_id: str = Query(...),
    candidate_id: str = Query(...),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    base = db.get(TrailEvalRun, base_id)
    cand = db.get(TrailEvalRun, candidate_id)
    if base is None:
        raise HTTPException(status_code=404, detail=f"Base eval run '{base_id}' not found")
    if cand is None:
        raise HTTPException(status_code=404, detail=f"Candidate eval run '{candidate_id}' not found")
    deltas = {
        "overall_score": round(float(cand.overall_score) - float(base.overall_score), 2),
        "ast_quality_score": round(float(cand.ast_quality_score) - float(base.ast_quality_score), 2),
        "test_integrity_score": round(float(cand.test_integrity_score) - float(base.test_integrity_score), 2),
        "scope_discipline_score": round(float(cand.scope_discipline_score) - float(base.scope_discipline_score), 2),
        "security_score": round(float(cand.security_score) - float(base.security_score), 2),
        "duration_ms": cand.duration_ms - base.duration_ms,
    }
    regressions = [k for k, v in deltas.items() if k.endswith("_score") and v < -5.0]
    return {
        "base_id": base.id,
        "candidate_id": cand.id,
        "verdict_shift": f"{base.verdict} -> {cand.verdict}",
        "deltas": deltas,
        "regressions": regressions,
        "has_regression": len(regressions) > 0,
    }


@router.post("/score-preview")
def preview_rubric_score(body: ScorePreviewRequest) -> dict[str, Any]:
    result = _score_diff_rubric(
        body.diff_text,
        body.declared_globs,
        body.weights,
        body.pass_threshold,
        body.warn_threshold,
    )
    result["preview"] = True
    return result


@router.post("/bulk-trigger")
def bulk_trigger_evals(body: BulkTriggerBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    targets = body.trail_ids
    if not targets:
        targets = list(db.execute(select(AgentTrail.id).limit(25)).scalars().all())
    created: list[dict[str, Any]] = []
    missing: list[str] = []
    for tid in targets:
        trail = db.get(AgentTrail, tid)
        if trail is None:
            missing.append(tid)
            continue
        scored = _score_diff_rubric(trail.diff_text or "", list(trail.declared_globs_json or []))
        if body.dry_run:
            created.append({"trail_id": tid, "trail_code": trail.trail_code, "predicted_score": scored["overall_score"], "verdict": scored["verdict"]})
            continue
        run = TrailEvalRun(
            trail_id=trail.id,
            evaluator_version=body.evaluator_version,
            overall_score=scored["overall_score"],
            ast_quality_score=scored["ast_quality_score"],
            test_integrity_score=scored["test_integrity_score"],
            scope_discipline_score=scored["scope_discipline_score"],
            security_score=scored["security_score"],
            verdict=scored["verdict"],
            rubric_json=scored["rubric_json"],
            duration_ms=scored["duration_ms"],
        )
        db.add(run)
        db.flush()
        if body.sync_trail_scores:
            trail.eval_score = scored["overall_score"]
            trail.gate_decision = scored["verdict"]
        created.append({"eval_run_id": run.id, "trail_id": tid, "overall_score": run.overall_score, "verdict": run.verdict})
    if not body.dry_run and created:
        db.commit()
    return {"dry_run": body.dry_run, "triggered": len(created), "missing": missing, "results": created}


@router.post("/validate")
def validate_rubric_config(body: RubricValidateBody) -> dict[str, Any]:
    issues: list[str] = []
    for key in DEFAULT_RUBRIC_WEIGHTS:
        val = body.weights.get(key)
        if val is None or val < 0:
            issues.append(f"weight '{key}' missing or negative")
    total_w = round(sum(body.weights.values()), 4)
    if total_w <= 0:
        issues.append("sum of weights must be positive")
    if body.warn_threshold > body.pass_threshold:
        issues.append("warn_threshold cannot exceed pass_threshold")
    return {
        "valid": len(issues) == 0,
        "raw_weight_sum": total_w,
        "normalized_weights": _normalize_weights(body.weights),
        "issues": issues,
    }


@router.get("/export/csv")
def export_eval_runs_csv(trail_id: str | None = None, db: Session = Depends(get_db)) -> Response:
    stmt = select(TrailEvalRun).order_by(TrailEvalRun.executed_at.desc())
    if trail_id:
        stmt = stmt.where(TrailEvalRun.trail_id == trail_id)
    rows = [_present_eval_run(r) for r in db.execute(stmt).scalars().all()]
    cols = (
        "id", "trail_id", "evaluator_version", "overall_score", "ast_quality_score",
        "test_integrity_score", "scope_discipline_score", "security_score", "verdict", "duration_ms", "executed_at",
    )
    fname = sanitize_export_filename("trail_eval_runs", default_ext=".csv")
    return Response(
        content=rows_to_csv_bytes(rows, fieldnames=cols),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.get("/export/json")
def export_eval_runs_json(trail_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(TrailEvalRun).order_by(TrailEvalRun.executed_at.desc())
    if trail_id:
        stmt = stmt.where(TrailEvalRun.trail_id == trail_id)
    rows = [_present_eval_run(r) for r in db.execute(stmt).scalars().all()]
    return {"format": "json", "count": len(rows), "items": rows}


@router.get("/export", response_model=None)
def export_eval_runs(
    fmt: Literal["csv", "json", "jsonl"] = Query(default="csv", alias="format"),
    trail_id: str | None = None,
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    if fmt == "json":
        return export_eval_runs_json(trail_id=trail_id, db=db)
    if fmt == "jsonl":
        data = export_eval_runs_json(trail_id=trail_id, db=db)["items"]
        fname = sanitize_export_filename("trail_eval_runs", default_ext=".jsonl")
        return Response(
            content=rows_to_jsonl_bytes(data),
            media_type="application/x-ndjson; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{fname}"'},
        )
    return export_eval_runs_csv(trail_id=trail_id, db=db)


@router.get("")
def list_eval_runs(
    trail_id: str | None = None,
    evaluator_version: str | None = None,
    verdict: str | None = None,
    min_score: float | None = Query(default=None, ge=0.0, le=100.0),
    max_score: float | None = Query(default=None, ge=0.0, le=100.0),
    max_duration_ms: int | None = Query(default=None, ge=0),
    sort_by: Literal["executed_at", "overall_score", "duration_ms", "verdict"] = "executed_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(TrailEvalRun)
    if trail_id:
        stmt = stmt.where(TrailEvalRun.trail_id == trail_id)
    if evaluator_version:
        stmt = stmt.where(TrailEvalRun.evaluator_version == evaluator_version)
    if verdict:
        stmt = stmt.where(TrailEvalRun.verdict == verdict)
    if min_score is not None:
        stmt = stmt.where(TrailEvalRun.overall_score >= min_score)
    if max_score is not None:
        stmt = stmt.where(TrailEvalRun.overall_score <= max_score)
    if max_duration_ms is not None:
        stmt = stmt.where(TrailEvalRun.duration_ms <= max_duration_ms)
    order_col = {
        "executed_at": TrailEvalRun.executed_at,
        "overall_score": TrailEvalRun.overall_score,
        "duration_ms": TrailEvalRun.duration_ms,
        "verdict": TrailEvalRun.verdict,
    }[sort_by]
    stmt = stmt.order_by(asc(order_col) if sort_dir == "asc" else desc(order_col))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(serializer=_present_eval_run)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_eval_run(body: EvalRunCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    if body.trail_id:
        trail = db.get(AgentTrail, body.trail_id)
        if trail is None:
            raise HTTPException(status_code=404, detail=f"AgentTrail '{body.trail_id}' not found")
    else:
        trail = db.execute(select(AgentTrail).order_by(AgentTrail.created_at.asc())).scalars().first()
        if trail is None:
            raise HTTPException(status_code=404, detail="No AgentTrail exists for evaluation run")
    scored = _score_diff_rubric(trail.diff_text or "", list(trail.declared_globs_json or [])) if body.auto_score else None
    ast_s = body.ast_quality_score if body.ast_quality_score is not None else (scored["ast_quality_score"] if scored else 0.0)
    tst_s = body.test_integrity_score if body.test_integrity_score is not None else (scored["test_integrity_score"] if scored else 0.0)
    scp_s = body.scope_discipline_score if body.scope_discipline_score is not None else (scored["scope_discipline_score"] if scored else 0.0)
    sec_s = body.security_score if body.security_score is not None else (scored["security_score"] if scored else 100.0)
    overall = body.overall_score
    if overall is None:
        overall = round(
            ast_s * DEFAULT_RUBRIC_WEIGHTS["ast_quality"]
            + tst_s * DEFAULT_RUBRIC_WEIGHTS["test_integrity"]
            + scp_s * DEFAULT_RUBRIC_WEIGHTS["scope_discipline"]
            + sec_s * DEFAULT_RUBRIC_WEIGHTS["security"],
            2,
        )
    verdict = body.verdict or (scored["verdict"] if scored else ("pass" if overall >= 80 else ("warn" if overall >= 60 else "fail")))
    rubric_payload = body.rubric_json if "rubric_json" in body.model_fields_set else (scored["rubric_json"] if scored else {})
    duration = body.duration_ms if "duration_ms" in body.model_fields_set else (scored["duration_ms"] if scored else 0)
    run = TrailEvalRun(
        trail_id=trail.id,
        evaluator_version=body.evaluator_version,
        overall_score=overall,
        ast_quality_score=ast_s,
        test_integrity_score=tst_s,
        scope_discipline_score=scp_s,
        security_score=sec_s,
        verdict=verdict,
        rubric_json=dict(rubric_payload),
        duration_ms=duration,
    )
    db.add(run)
    try:
        db.flush()
        _log_eval_audit(db, trail.id, "trail_eval_run.create", run.id, {"overall_score": run.overall_score, "verdict": run.verdict})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(exc.orig)) from exc
    db.refresh(run)
    return _present_eval_run(run)


@router.get("/{eval_run_id}")
def get_eval_run(eval_run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TrailEvalRun, eval_run_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"TrailEvalRun '{eval_run_id}' not found")
    data = _present_eval_run(row)
    data["linked_findings_count"] = int(
        db.execute(select(func.count()).select_from(TamperFinding).where(TamperFinding.eval_run_id == row.id)).scalar_one() or 0
    )
    return data


@router.patch("/{eval_run_id}")
def update_eval_run(eval_run_id: str, body: EvalRunUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TrailEvalRun, eval_run_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"TrailEvalRun '{eval_run_id}' not found")
    fset = body.model_fields_set
    dim_changed = False
    for dim in ("ast_quality_score", "test_integrity_score", "scope_discipline_score", "security_score"):
        if dim in fset and getattr(body, dim) is not None:
            setattr(row, dim, getattr(body, dim))
            dim_changed = True
    if "evaluator_version" in fset and body.evaluator_version is not None:
        row.evaluator_version = body.evaluator_version
    if "duration_ms" in fset and body.duration_ms is not None:
        row.duration_ms = body.duration_ms
    if "rubric_json" in fset and body.rubric_json is not None:
        row.rubric_json = dict(body.rubric_json)
    if "overall_score" in fset and body.overall_score is not None:
        row.overall_score = body.overall_score
    elif dim_changed:
        row.overall_score = round(
            float(row.ast_quality_score) * DEFAULT_RUBRIC_WEIGHTS["ast_quality"]
            + float(row.test_integrity_score) * DEFAULT_RUBRIC_WEIGHTS["test_integrity"]
            + float(row.scope_discipline_score) * DEFAULT_RUBRIC_WEIGHTS["scope_discipline"]
            + float(row.security_score) * DEFAULT_RUBRIC_WEIGHTS["security"],
            2,
        )
    if "verdict" in fset and body.verdict is not None and body.verdict != row.verdict:
        allowed = VERDICT_FSM.get(row.verdict, frozenset())
        if body.verdict not in allowed:
            raise HTTPException(status_code=409, detail=f"Cannot transition verdict {row.verdict} -> {body.verdict}")
        row.verdict = body.verdict
    _log_eval_audit(db, row.trail_id, "trail_eval_run.update", row.id, {"overall_score": row.overall_score, "verdict": row.verdict})
    db.commit()
    db.refresh(row)
    return _present_eval_run(row)


@router.delete("/{eval_run_id}")
def delete_eval_run(eval_run_id: str, sync_trail: bool = True, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TrailEvalRun, eval_run_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"TrailEvalRun '{eval_run_id}' not found")
    tid, old_score = row.trail_id, float(row.overall_score)
    db.delete(row)
    db.flush()
    remaining = list(db.execute(select(TrailEvalRun).where(TrailEvalRun.trail_id == tid).order_by(TrailEvalRun.executed_at.desc())).scalars().all())
    synced_score: float | None = None
    if sync_trail:
        trail = db.get(AgentTrail, tid)
        if trail is not None:
            trail.eval_score = float(remaining[0].overall_score) if remaining else 0.0
            synced_score = trail.eval_score
    _log_eval_audit(db, tid, "trail_eval_run.delete", eval_run_id, {"old_score": old_score, "remaining": len(remaining)})
    db.commit()
    return {"deleted": True, "id": eval_run_id, "trail_id": tid, "remaining_eval_runs": len(remaining), "trail_score_synced_to": synced_score}


@router.post("/{eval_run_id}/rescore")
def rescore_eval_run(eval_run_id: str, body: RescoreRequest | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TrailEvalRun, eval_run_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"TrailEvalRun '{eval_run_id}' not found")
    trail = db.get(AgentTrail, row.trail_id)
    if trail is None:
        raise HTTPException(status_code=404, detail=f"Parent AgentTrail '{row.trail_id}' missing")
    opts = body or RescoreRequest()
    scored = _score_diff_rubric(
        trail.diff_text or "",
        list(trail.declared_globs_json or []),
        opts.weights,
        opts.pass_threshold,
        opts.warn_threshold,
    )
    prev_score = float(row.overall_score)
    row.overall_score = scored["overall_score"]
    row.ast_quality_score = scored["ast_quality_score"]
    row.test_integrity_score = scored["test_integrity_score"]
    row.scope_discipline_score = scored["scope_discipline_score"]
    row.security_score = scored["security_score"]
    row.verdict = scored["verdict"]
    row.rubric_json = scored["rubric_json"]
    row.duration_ms = scored["duration_ms"]
    if opts.sync_trail:
        trail.eval_score = row.overall_score
        trail.gate_decision = row.verdict
    _log_eval_audit(db, trail.id, "trail_eval_run.rescore", row.id, {"prev_score": prev_score, "new_score": row.overall_score})
    db.commit()
    db.refresh(row)
    return {"previous_score": prev_score, "delta": round(float(row.overall_score) - prev_score, 2), "eval_run": _present_eval_run(row)}


@router.post("/{eval_run_id}/verdict")
def transition_eval_verdict(eval_run_id: str, body: VerdictTransitionBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TrailEvalRun, eval_run_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"TrailEvalRun '{eval_run_id}' not found")
    if body.verdict not in VERDICT_VALUES:
        raise HTTPException(status_code=400, detail=f"Invalid verdict '{body.verdict}'")
    prev = row.verdict
    if prev != body.verdict and body.verdict not in VERDICT_FSM.get(prev, frozenset()):
        raise HTTPException(status_code=409, detail=f"Verdict transition {prev} -> {body.verdict} blocked")
    row.verdict = body.verdict
    rubric = dict(row.rubric_json or {})
    rubric["verdict_rationale"] = body.rationale
    row.rubric_json = rubric
    if body.sync_trail:
        trail = db.get(AgentTrail, row.trail_id)
        if trail is not None:
            trail.gate_decision = body.verdict
    _log_eval_audit(db, row.trail_id, "trail_eval_run.verdict", row.id, {"from": prev, "to": body.verdict, "rationale": body.rationale})
    db.commit()
    db.refresh(row)
    return {"previous_verdict": prev, "eval_run": _present_eval_run(row)}


@router.get("/{eval_run_id}/breakdown")
def get_eval_breakdown(eval_run_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(TrailEvalRun, eval_run_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"TrailEvalRun '{eval_run_id}' not found")
    weights = _normalize_weights((row.rubric_json or {}).get("weights"))
    contributions = {
        "ast_quality": round(float(row.ast_quality_score) * weights["ast_quality"], 2),
        "test_integrity": round(float(row.test_integrity_score) * weights["test_integrity"], 2),
        "scope_discipline": round(float(row.scope_discipline_score) * weights["scope_discipline"], 2),
        "security": round(float(row.security_score) * weights["security"], 2),
    }
    return {
        "eval_run_id": row.id,
        "verdict": row.verdict,
        "overall_score": round(float(row.overall_score), 2),
        "weights": weights,
        "contributions": contributions,
        "weighted_sum": round(sum(contributions.values()), 2),
        "passing_dimensions": [k for k in contributions if getattr(row, f"{k}_score") >= 80.0],
        "failing_dimensions": [k for k in contributions if getattr(row, f"{k}_score") < 60.0],
    }
