"""API v2 Trails Hub: deterministic gate evaluation, tamper scanning, AST assertion diffing, waivers, and trend analytics."""

from __future__ import annotations

from collections import Counter
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines import tamper_detector_engine as tamper_eng
from anvilgit_base.api.utils.engines import trail_gate_engine as gate_eng
from anvilgit_base.api.v2.schemas import (
    AstTamperCompareRequest,
    DiffInspectRequest,
    TamperScanRequest,
    TrailBatchEvaluateRequest,
    TrailCompareRunsRequest,
    TrailEvaluateRequest,
    TrailThresholdSweepRequest,
    WaiverEligibilityRequest,
)
from anvilgit_base.db.models import (
    AgentTrail,
    BranchProtectionRule,
    EditRadiusReport,
    Repository,
    ReviewWaiver,
    TamperFinding,
    TrailEvalRun,
)
from anvilgit_base.db.session import get_db
from anvilgit_base.git_core.diff_blame import (
    calculate_edit_radius,
    compute_diff_fingerprint,
    extract_touched_symbols,
    render_unified_diff,
    summarize_diff_stats,
)

router = APIRouter(prefix="/trails-hub", tags=["v2-trails-hub"])


def _fetch_repo_or_404(db: Session, repo_id: str | None) -> Repository | None:
    if not repo_id:
        return db.execute(select(Repository).order_by(Repository.created_at.asc())).scalars().first()
    repo = db.get(Repository, repo_id)
    if repo is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Repository '{repo_id}' not found")
    return repo


def _fetch_trail_or_404(db: Session, trail_id: str) -> AgentTrail:
    trail = db.get(AgentTrail, trail_id)
    if trail is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AgentTrail '{trail_id}' not found")
    return trail


@router.get("/overview")
def trails_hub_overview(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Aggregate trail counts, verdicts, average scores, tamper risk, and pending waivers."""
    stmt = select(AgentTrail)
    if repo_id:
        _fetch_repo_or_404(db, repo_id)
        stmt = stmt.where(AgentTrail.repo_id == repo_id)
    trails = list(db.execute(stmt).scalars().all())
    by_status = Counter(t.status for t in trails)
    by_gate = Counter(t.gate_decision for t in trails)
    by_radius = Counter(t.radius_tier for t in trails)
    avg_eval = round(sum(t.eval_score for t in trails) / len(trails), 2) if trails else 0.0
    avg_slop = round(sum(t.slop_score for t in trails) / len(trails), 2) if trails else 0.0
    open_waivers = len(
        list(db.execute(select(ReviewWaiver).where(ReviewWaiver.status == "pending")).scalars().all())
    )
    trail_ids = [t.id for t in trails]
    open_tampers = (
        len(
            list(
                db.execute(
                    select(TamperFinding).where(TamperFinding.trail_id.in_(trail_ids), TamperFinding.status == "open")
                ).scalars().all()
            )
        )
        if trail_ids
        else 0
    )
    return {
        "engine_version": gate_eng.ENGINE_VERSION,
        "repo_id": repo_id,
        "trail_count": len(trails),
        "average_eval_score": avg_eval,
        "average_slop_score": avg_slop,
        "open_tamper_findings": open_tampers,
        "pending_waivers": open_waivers,
        "by_status": dict(by_status),
        "by_gate_decision": dict(by_gate),
        "by_radius_tier": dict(by_radius),
        "pass_rate_pct": round(
            ((by_gate.get("pass", 0) + by_gate.get("waived", 0)) / len(trails)) * 100.0, 2
        )
        if trails
        else 0.0,
    }


@router.get("/policy-tiers")
def list_policy_tiers() -> dict[str, Any]:
    """Return active rubric weights, FSM transitions, and default branch gate policies."""
    branches = ("main", "stack/feat-demo", "feature/sandbox")
    tiers = []
    for br in branches:
        pol = gate_eng.select_policy_for_branch(br)
        tiers.append(
            {
                "sample_branch": br,
                "tier_name": pol.tier_name,
                "min_overall_score": pol.min_overall_score,
                "warn_floor_score": pol.warn_floor_score,
                "max_slop_score": pol.max_slop_score,
                "block_assertion_tamper": pol.block_assertion_tamper,
                "block_critical_secrets": pol.block_critical_secrets,
                "max_collateral_ratio": pol.max_collateral_ratio,
                "require_change_id": pol.require_change_id,
            }
        )
    return {
        "engine_version": gate_eng.ENGINE_VERSION,
        "rubric_weights": {k: float(v) for k, v in gate_eng.RUBRIC_WEIGHTS.items()},
        "lifecycle_transitions": {k: sorted(v) for k, v in gate_eng.TRAIL_LIFECYCLE_TRANSITIONS.items()},
        "tiers": tiers,
    }


@router.get("/tamper-rules")
def list_tamper_rules(severity: str | None = Query(default=None)) -> dict[str, Any]:
    """List assertion-tamper detection rules and remediation descriptions."""
    catalog = tamper_eng.list_rule_catalog(severity_filter=severity)
    return {"count": len(catalog), "severity_filter": severity, "rules": catalog}


@router.get("/leaderboard")
def trail_quality_leaderboard(
    repo_id: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Rank trails by deterministic eval score descending with tamper/radius flags."""
    stmt = select(AgentTrail)
    if repo_id:
        _fetch_repo_or_404(db, repo_id)
        stmt = stmt.where(AgentTrail.repo_id == repo_id)
    trails = list(db.execute(stmt.order_by(desc(AgentTrail.eval_score), AgentTrail.slop_score.asc()).limit(limit)).scalars().all())
    ranked = [
        {
            "rank": idx,
            "trail_id": tr.id,
            "trail_code": tr.trail_code,
            "title": tr.title,
            "status": tr.status,
            "gate_decision": tr.gate_decision,
            "eval_score": tr.eval_score,
            "slop_score": tr.slop_score,
            "tamper_count": tr.tamper_count,
            "radius_tier": tr.radius_tier,
        }
        for idx, tr in enumerate(trails, start=1)
    ]
    return {"count": len(ranked), "items": ranked}


@router.get("/waivers/queue")
def list_waiver_queue(
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return enriched waiver review queue joined with trail score and gate status."""
    stmt = select(ReviewWaiver)
    if status_filter:
        stmt = stmt.where(ReviewWaiver.status == status_filter)
    waivers = list(db.execute(stmt.order_by(desc(ReviewWaiver.created_at)).limit(100)).scalars().all())
    trail_ids = list({w.trail_id for w in waivers})
    trail_map = (
        {t.id: t for t in db.execute(select(AgentTrail).where(AgentTrail.id.in_(trail_ids))).scalars().all()}
        if trail_ids
        else {}
    )
    items = []
    for w in waivers:
        tr = trail_map.get(w.trail_id)
        items.append(
            {
                "waiver_id": w.id,
                "trail_id": w.trail_id,
                "trail_code": tr.trail_code if tr else None,
                "trail_title": tr.title if tr else None,
                "trail_eval_score": tr.eval_score if tr else None,
                "trail_tamper_count": tr.tamper_count if tr else 0,
                "waiver_type": w.waiver_type,
                "status": w.status,
                "justification": w.justification,
                "created_at": w.created_at.isoformat() if w.created_at else None,
            }
        )
    return {"count": len(items), "items": items}


@router.get("/trends")
def repo_tamper_trends(
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize tamper hotspots and rule frequencies for a repository."""
    repo = _fetch_repo_or_404(db, repo_id)
    if repo is None:
        return {"repo_id": None, "trails_scanned": 0, "total_findings": 0, "hotspot_files": []}
    return tamper_eng.summarize_repo_tamper_trends(db, repo.id)


@router.get("/radius-outliers")
def list_radius_outliers(
    min_score: int = Query(default=30, ge=0, le=100),
    repo_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return EditRadiusReport records exceeding collateral risk threshold."""
    stmt = select(EditRadiusReport).where(EditRadiusReport.radius_score >= min_score).order_by(desc(EditRadiusReport.radius_score)).limit(50)
    reports = list(db.execute(stmt).scalars().all())
    if repo_id:
        _fetch_repo_or_404(db, repo_id)
        repo_trail_ids = {t.id for t in db.execute(select(AgentTrail).where(AgentTrail.repo_id == repo_id)).scalars().all()}
        reports = [r for r in reports if r.trail_id in repo_trail_ids]
    return {
        "min_score": min_score,
        "count": len(reports),
        "items": [
            {
                "id": r.id,
                "trail_id": r.trail_id,
                "radius_score": r.radius_score,
                "risk_tier": r.risk_tier,
                "collateral_ratio": r.collateral_ratio,
                "collateral_files": list(r.collateral_files_json or []),
                "high_risk_files": list(r.high_risk_files_json or []),
            }
            for r in reports
        ],
    }


@router.post("/evaluate")
def evaluate_trail_endpoint(payload: TrailEvaluateRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Evaluate a unified diff or persisted AgentTrail and optionally record eval run."""
    if payload.repo_id:
        _fetch_repo_or_404(db, payload.repo_id)
    if payload.trail_id:
        trail = _fetch_trail_or_404(db, payload.trail_id)
        result, eval_run = gate_eng.evaluate_and_persist_trail(
            db,
            trail,
            persist=payload.persist,
            override_globs=payload.declared_globs or None,
            min_score_override=payload.min_score_override,
        )
        out = result.to_dict()
        out["trail_id"] = trail.id
        out["trail_code"] = trail.trail_code
        out["eval_run_id"] = eval_run.id if eval_run else None
        return out

    pol = gate_eng.select_policy_for_branch(payload.target_branch)
    if payload.min_score_override is not None:
        pol = gate_eng.GatePolicyConfig(
            tier_name="custom_override",
            min_overall_score=float(payload.min_score_override),
            warn_floor_score=max(0.0, float(payload.min_score_override) - 12.0),
            max_slop_score=pol.max_slop_score,
            block_assertion_tamper=pol.block_assertion_tamper,
            block_critical_secrets=True,
            max_collateral_ratio=pol.max_collateral_ratio,
        )
    res = gate_eng.evaluate_trail_diff(
        payload.diff_text,
        declared_globs=payload.declared_globs,
        target_branch=payload.target_branch,
        title=payload.title,
        description=payload.description,
        change_id=payload.change_id,
        active_waivers=payload.active_waivers,
        policy_override=pol,
    )
    out = res.to_dict()
    out["eval_run_id"] = None
    return out


@router.post("/evaluate/batch")
def batch_evaluate_endpoint(payload: TrailBatchEvaluateRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Batch-evaluate multiple AgentTrail rows and return pass rate distribution."""
    if payload.trail_ids:
        trails = list(db.execute(select(AgentTrail).where(AgentTrail.id.in_(payload.trail_ids))).scalars().all())
        if len(trails) != len(set(payload.trail_ids)):
            found = {t.id for t in trails}
            missing = sorted(set(payload.trail_ids) - found)
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Trail(s) not found: {missing[:5]}")
    else:
        stmt = select(AgentTrail)
        if payload.repo_id:
            _fetch_repo_or_404(db, payload.repo_id)
            stmt = stmt.where(AgentTrail.repo_id == payload.repo_id)
        if payload.status_filter:
            stmt = stmt.where(AgentTrail.status.in_(payload.status_filter))
        trails = list(db.execute(stmt.order_by(desc(AgentTrail.updated_at)).limit(payload.limit)).scalars().all())
    return gate_eng.batch_evaluate_trails(db, trails, persist=payload.persist)


@router.post("/simulate-thresholds")
def simulate_thresholds_endpoint(payload: TrailThresholdSweepRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Sweep candidate min_eval_score thresholds against a diff or stored trail."""
    diff_text = payload.diff_text
    globs = list(payload.declared_globs)
    branch = payload.target_branch
    if payload.trail_id:
        trail = _fetch_trail_or_404(db, payload.trail_id)
        diff_text = diff_text or trail.diff_text
        globs = globs or list(trail.declared_globs_json or [])
        branch = trail.target_branch
    outcomes = gate_eng.simulate_threshold_sweep(
        diff_text,
        payload.thresholds,
        declared_globs=globs,
        target_branch=branch,
        block_assertion_tamper=payload.block_assertion_tamper,
    )
    return {"trail_id": payload.trail_id, "target_branch": branch, "sweep": outcomes}


@router.post("/tamper-scan")
def tamper_scan_endpoint(payload: TamperScanRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Run deep verification-weakening scan and optionally emit SARIF 2.1.0 output."""
    trail: AgentTrail | None = None
    diff_text = payload.diff_text
    if payload.trail_id:
        trail = _fetch_trail_or_404(db, payload.trail_id)
        diff_text = diff_text or trail.diff_text
    report = tamper_eng.scan_diff_for_tampers(
        diff_text,
        suppressed_fingerprints=payload.suppressed_fingerprints,
        ignored_rules=payload.ignored_rules,
        include_extended=payload.include_extended,
    )
    created_ids: list[str] = []
    if payload.persist and trail is not None:
        rows = tamper_eng.persist_tamper_findings(db, trail)
        created_ids = [r.id for r in rows]
    response = report.to_dict()
    response["trail_id"] = trail.id if trail else None
    response["persisted_finding_ids"] = created_ids
    if payload.emit_sarif:
        response["sarif"] = tamper_eng.export_findings_sarif(report)
    return response


@router.post("/tamper-scan/ast-compare")
def tamper_ast_compare_endpoint(payload: AstTamperCompareRequest) -> dict[str, Any]:
    """Compare two Python test sources by AST to catch deleted assertions or skips."""
    return tamper_eng.compare_python_test_ast(payload.old_source, payload.new_source, file_path=payload.file_path)


@router.post("/waivers/check-eligibility")
def waiver_eligibility_endpoint(payload: WaiverEligibilityRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Evaluate whether policy permits waiving blocking findings on a trail."""
    diff_text = payload.diff_text
    branch = payload.target_branch
    if payload.trail_id:
        trail = _fetch_trail_or_404(db, payload.trail_id)
        diff_text = diff_text or trail.diff_text
        branch = trail.target_branch
    policy = gate_eng.select_policy_for_branch(branch)
    eval_res = gate_eng.evaluate_trail_diff(diff_text, target_branch=branch, policy_override=policy)
    eligible, reason = gate_eng.can_apply_waiver(
        eval_res,
        waiver_type=payload.waiver_type,
        justification=payload.justification,
        approver_role=payload.approver_role,
        policy=policy,
    )
    return {
        "eligible": eligible,
        "reason": reason,
        "waiver_type": payload.waiver_type,
        "approver_role": payload.approver_role,
        "verdict": eval_res.verdict,
        "overall_score": eval_res.axes.overall_score,
        "tamper_count": eval_res.tamper_count,
        "secret_count": eval_res.secret_count,
    }


@router.post("/compare-runs")
def compare_eval_runs_endpoint(payload: TrailCompareRunsRequest, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compute regression delta between two persisted TrailEvalRun records."""
    prev_run = db.get(TrailEvalRun, payload.previous_run_id)
    if prev_run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"TrailEvalRun '{payload.previous_run_id}' not found")
    cur_run = db.get(TrailEvalRun, payload.current_run_id)
    if cur_run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"TrailEvalRun '{payload.current_run_id}' not found")
    return gate_eng.compare_eval_runs(prev_run, cur_run)


@router.post("/diff/inspect")
def inspect_diff_endpoint(payload: DiffInspectRequest) -> dict[str, Any]:
    """Render unified diff (if old/new provided), compute stats, symbols, fingerprint, and edit radius."""
    diff_text = payload.diff_text
    if not diff_text and (payload.old_text or payload.new_text):
        diff_text = render_unified_diff(payload.old_text, payload.new_text, old_path="before.py", new_path="after.py")
    stats = summarize_diff_stats(diff_text)
    symbols = extract_touched_symbols(diff_text)
    radius = calculate_edit_radius(diff_text, payload.declared_globs)
    return {
        "diff_fingerprint": compute_diff_fingerprint(diff_text),
        "stats": stats,
        "touched_symbols": symbols,
        "edit_radius": {
            "in_scope_files": list(radius.in_scope_files),
            "collateral_files": list(radius.collateral_files),
            "high_risk_touched": list(radius.high_risk_touched),
            "collateral_ratio": radius.collateral_ratio,
            "radius_score": radius.radius_score,
            "risk_tier": radius.risk_tier,
        },
        "rendered_diff": diff_text[:12000],
    }


@router.get("/trails/{trail_id}/dossier")
def get_trail_dossier(trail_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Assemble full trail review dossier including eval runs, tamper findings, radius, and waivers."""
    trail = _fetch_trail_or_404(db, trail_id)
    eval_runs = list(
        db.execute(select(TrailEvalRun).where(TrailEvalRun.trail_id == trail.id).order_by(desc(TrailEvalRun.executed_at)).limit(10)).scalars().all()
    )
    tampers = list(db.execute(select(TamperFinding).where(TamperFinding.trail_id == trail.id)).scalars().all())
    radius_reports = list(
        db.execute(select(EditRadiusReport).where(EditRadiusReport.trail_id == trail.id).order_by(desc(EditRadiusReport.created_at)).limit(5)).scalars().all()
    )
    waivers = list(db.execute(select(ReviewWaiver).where(ReviewWaiver.trail_id == trail.id)).scalars().all())
    rule = db.execute(
        select(BranchProtectionRule).where(BranchProtectionRule.repo_id == trail.repo_id, BranchProtectionRule.is_enabled.is_(True))
    ).scalars().first()
    policy = gate_eng.select_policy_for_branch(trail.target_branch, rule)
    return {
        "trail": {
            "id": trail.id,
            "trail_code": trail.trail_code,
            "title": trail.title,
            "source_branch": trail.source_branch,
            "target_branch": trail.target_branch,
            "head_sha": trail.head_sha,
            "change_id": trail.change_id,
            "status": trail.status,
            "gate_decision": trail.gate_decision,
            "eval_score": trail.eval_score,
            "slop_score": trail.slop_score,
            "tamper_count": trail.tamper_count,
            "radius_tier": trail.radius_tier,
        },
        "active_policy_tier": policy.tier_name,
        "min_eval_score": policy.min_overall_score,
        "eval_runs": [
            {
                "id": er.id,
                "verdict": er.verdict,
                "overall_score": er.overall_score,
                "duration_ms": er.duration_ms,
                "executed_at": er.executed_at.isoformat() if er.executed_at else None,
            }
            for er in eval_runs
        ],
        "tamper_findings": [
            {
                "id": tf.id,
                "rule_id": tf.rule_id,
                "severity": tf.severity,
                "file_path": tf.file_path,
                "lineno": tf.lineno,
                "status": tf.status,
                "snippet": tf.snippet,
            }
            for tf in tampers
        ],
        "latest_radius": (
            {
                "radius_score": radius_reports[0].radius_score,
                "risk_tier": radius_reports[0].risk_tier,
                "collateral_ratio": radius_reports[0].collateral_ratio,
                "collateral_files": list(radius_reports[0].collateral_files_json or []),
            }
            if radius_reports
            else None
        ),
        "waivers": [
            {
                "id": w.id,
                "waiver_type": w.waiver_type,
                "status": w.status,
                "justification": w.justification,
            }
            for w in waivers
        ],
    }


@router.get("/trails/{trail_id}/sarif")
def get_trail_sarif(trail_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Generate live SARIF 2.1.0 scan report for one persisted AgentTrail."""
    trail = _fetch_trail_or_404(db, trail_id)
    report = tamper_eng.scan_diff_for_tampers(trail.diff_text or "")
    return tamper_eng.export_findings_sarif(report, tool_name=f"AnvilGit ({trail.trail_code})")


@router.get("/trails/{trail_id}/gate-preview")
def preview_trail_gate(trail_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Re-evaluate a trail non-destructively against current branch protection rules."""
    trail = _fetch_trail_or_404(db, trail_id)
    result, _ = gate_eng.evaluate_and_persist_trail(db, trail, persist=False)
    payload = result.to_dict()
    payload["trail_id"] = trail.id
    payload["trail_code"] = trail.trail_code
    payload["persisted"] = False
    return payload
