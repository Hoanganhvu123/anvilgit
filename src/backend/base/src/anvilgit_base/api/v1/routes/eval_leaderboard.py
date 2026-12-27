"""API v1 router for Eval Leaderboard submissions, Wilson CI ranking, Pareto frontier, anomaly detection, and comparisons."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Response, status
from sqlalchemy import asc, desc, select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.agent_card_leaderboard_engine import (
    compare_leaderboard_submissions,
    detect_leaderboard_anomalies,
    export_leaderboard_markdown,
    rank_leaderboard_entries,
    recompute_db_leaderboard_ranks,
)
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.api.v1.mappers.github_ai_mappers import (
    build_gh_export_response,
    delete_gh_row_with_audit,
    make_gh_code,
    map_eval_leaderboard,
    resolve_gh_record_404,
    resolve_scope_pair,
    validate_leaderboard_fk_bundle,
)
from anvilgit_base.api.v1.schemas.github_ai import (
    EvalLeaderboardCreate,
    EvalLeaderboardUpdate,
    LeaderboardCompareRequest,
)
from anvilgit_base.db.models import EvalLeaderboardEntry
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/eval-leaderboard", tags=["eval-leaderboard"])

_LB_EXPORT_COLS: tuple[str, ...] = (
    "id",
    "repo_id",
    "entry_code",
    "benchmark_suite",
    "model_name",
    "agent_harness",
    "version_tag",
    "rank_position",
    "rank_delta",
    "overall_score",
    "pass_rate_pct",
    "tamper_block_rate_pct",
    "avg_latency_sec",
    "avg_cost_usd",
    "cost_efficiency",
    "tasks_passed",
    "tasks_total",
    "verification_status",
)


def _lb_filter_stmt(
    *,
    org_id: str | None = None,
    repo_id: str | None = None,
    benchmark_suite: str | None = None,
    model_name: str | None = None,
    agent_harness: str | None = None,
    verification_status: str | None = None,
) -> Any:
    stmt = select(EvalLeaderboardEntry)
    if org_id:
        stmt = stmt.where(EvalLeaderboardEntry.org_id == org_id)
    if repo_id:
        stmt = stmt.where(EvalLeaderboardEntry.repo_id == repo_id)
    if benchmark_suite:
        stmt = stmt.where(EvalLeaderboardEntry.benchmark_suite == benchmark_suite.strip())
    if model_name:
        stmt = stmt.where(EvalLeaderboardEntry.model_name.ilike(f"%{model_name.strip()}%"))
    if agent_harness:
        stmt = stmt.where(EvalLeaderboardEntry.agent_harness == agent_harness.strip())
    if verification_status:
        stmt = stmt.where(EvalLeaderboardEntry.verification_status == verification_status.strip().lower())
    return stmt


def _row_to_rank_input(row: EvalLeaderboardEntry) -> dict[str, Any]:
    return {
        "id": row.id,
        "entry_code": row.entry_code,
        "benchmark_suite": row.benchmark_suite,
        "model_name": row.model_name,
        "agent_harness": row.agent_harness,
        "version_tag": row.version_tag,
        "overall_score": row.overall_score,
        "tamper_block_rate_pct": row.tamper_block_rate_pct,
        "pass_rate_pct": row.pass_rate_pct,
        "avg_cost_usd": row.avg_cost_usd,
        "avg_latency_sec": row.avg_latency_sec,
        "tokens_per_task": row.tokens_per_task,
        "tasks_total": row.tasks_total,
        "tasks_passed": row.tasks_passed,
        "previous_rank": row.previous_rank,
        "verification_status": row.verification_status,
    }


@router.get("")
def list_leaderboard_entries(
    org_id: str | None = Query(default=None),
    repo_id: str | None = Query(default=None),
    benchmark_suite: str | None = Query(default=None),
    model_name: str | None = Query(default=None),
    agent_harness: str | None = Query(default=None),
    verification_status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """List eval leaderboard submissions ordered by rank position and score."""
    stmt = _lb_filter_stmt(
        org_id=org_id,
        repo_id=repo_id,
        benchmark_suite=benchmark_suite,
        model_name=model_name,
        agent_harness=agent_harness,
        verification_status=verification_status,
    ).order_by(asc(EvalLeaderboardEntry.rank_position), desc(EvalLeaderboardEntry.overall_score))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(map_eval_leaderboard)


@router.post("", status_code=status.HTTP_201_CREATED)
def submit_leaderboard_entry(
    payload: EvalLeaderboardCreate = Body(default_factory=EvalLeaderboardCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Submit a benchmark evaluation entry and recompute canonical suite rankings."""
    org, repo = resolve_scope_pair(db, payload.org_id, payload.repo_id)
    fks = validate_leaderboard_fk_bundle(
        db,
        agent_card_id=payload.agent_card_id,
        trail_eval_run_id=payload.trail_eval_run_id,
        submitted_by_id=payload.submitted_by_id,
    )
    code = (payload.entry_code or make_gh_code("ELB")).strip().upper()
    dup = db.execute(
        select(EvalLeaderboardEntry).where(
            EvalLeaderboardEntry.org_id == org.id,
            EvalLeaderboardEntry.entry_code == code,
        )
    ).scalars().first()
    if dup is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Entry code '{code}' already exists")
    row = EvalLeaderboardEntry(
        org_id=org.id,
        repo_id=repo.id,
        agent_card_id=fks["agent_card_id"],
        trail_eval_run_id=fks["trail_eval_run_id"],
        submitted_by_id=fks["submitted_by_id"],
        entry_code=code,
        benchmark_suite=payload.benchmark_suite.strip() or "anvil-swe-v3",
        model_name=payload.model_name.strip() or "anvil-coder-7b",
        agent_harness=payload.agent_harness.strip() or "anvil-agent",
        version_tag=payload.version_tag.strip() or "v3.0.0",
        overall_score=payload.overall_score,
        pass_rate_pct=payload.pass_rate_pct,
        tamper_block_rate_pct=payload.tamper_block_rate_pct,
        avg_latency_sec=payload.avg_latency_sec,
        avg_cost_usd=payload.avg_cost_usd,
        tokens_per_task=payload.tokens_per_task,
        tasks_total=payload.tasks_total,
        tasks_passed=min(payload.tasks_passed, payload.tasks_total),
        rank_position=1,
        verification_status=payload.verification_status,
        evidence_uri=payload.evidence_uri,
        metadata_json=dict(payload.metadata_json or {}),
        evaluated_at=datetime.now(timezone.utc),
    )
    db.add(row)
    db.flush()
    recompute_db_leaderboard_ranks(db, benchmark_suite=row.benchmark_suite)
    record_chain_audit_entry(
        db,
        org_id=org.id,
        action="eval_leaderboard.submit",
        resource_type="eval_leaderboard",
        resource_id=row.id,
        payload={"entry_code": row.entry_code, "suite": row.benchmark_suite, "score": row.overall_score},
    )
    db.commit()
    db.refresh(row)
    return map_eval_leaderboard(row)


@router.get("/stats")
def get_leaderboard_stats(
    org_id: str | None = Query(default=None),
    benchmark_suite: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Summarize leaderboard submissions, average scores, tamper rates, cost, and verification mix."""
    rows = list(db.execute(_lb_filter_stmt(org_id=org_id, benchmark_suite=benchmark_suite)).scalars().all())
    by_ver = Counter(r.verification_status for r in rows)
    by_suite = Counter(r.benchmark_suite for r in rows)
    by_harness = Counter(r.agent_harness for r in rows)
    avg_score = round(sum(float(r.overall_score or 0.0) for r in rows) / len(rows), 2) if rows else 0.0
    avg_tamper = round(sum(float(r.tamper_block_rate_pct or 0.0) for r in rows) / len(rows), 2) if rows else 0.0
    avg_cost = round(sum(float(r.avg_cost_usd or 0.0) for r in rows) / len(rows), 4) if rows else 0.0
    top_score = max((float(r.overall_score or 0.0) for r in rows), default=0.0)
    return {
        "total_entries": len(rows),
        "verified_count": by_ver.get("verified", 0),
        "flagged_count": by_ver.get("flagged", 0),
        "disqualified_count": by_ver.get("disqualified", 0),
        "avg_overall_score": avg_score,
        "top_overall_score": top_score,
        "avg_tamper_block_rate_pct": avg_tamper,
        "avg_cost_usd": avg_cost,
        "by_verification_status": dict(by_ver),
        "by_suite": dict(by_suite),
        "by_harness": dict(by_harness),
    }


@router.get("/export", response_model=None)
def export_leaderboard(
    fmt: str = Query(default="json", alias="format"),
    benchmark_suite: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    """Export leaderboard entries as OWASP formula-neutralized CSV, JSONL, or JSON."""
    stmt = _lb_filter_stmt(benchmark_suite=benchmark_suite).order_by(asc(EvalLeaderboardEntry.rank_position))
    rows = list(db.execute(stmt).scalars().all())
    return build_gh_export_response(rows, map_eval_leaderboard, _LB_EXPORT_COLS, fmt=fmt, basename="eval_leaderboard_export")


@router.get("/ranked")
def get_ranked_leaderboard(
    benchmark_suite: str | None = Query(default=None),
    verified_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compute canonical Wilson 95% CI, rank deltas, anomalies, and Pareto frontier live."""
    rows = list(db.execute(_lb_filter_stmt(benchmark_suite=benchmark_suite)).scalars().all())
    payloads = [_row_to_rank_input(r) for r in rows]
    return rank_leaderboard_entries(payloads, benchmark_suite=benchmark_suite, verified_only=verified_only)


@router.get("/pareto")
def get_leaderboard_pareto_frontier(
    benchmark_suite: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Return non-dominated quality-vs-cost-vs-latency Pareto optimal leaderboard submissions."""
    rows = list(db.execute(_lb_filter_stmt(benchmark_suite=benchmark_suite)).scalars().all())
    ranking = rank_leaderboard_entries([_row_to_rank_input(r) for r in rows], benchmark_suite=benchmark_suite)
    pareto_items = [item for item in ranking["entries"] if item.get("is_pareto_optimal")]
    return {"benchmark_suite": benchmark_suite or "all", "pareto_count": len(pareto_items), "items": pareto_items}


@router.get("/suites")
def list_benchmark_suites(db: Session = Depends(get_db)) -> dict[str, Any]:
    """List distinct benchmark suites with entry counts and top scores."""
    rows = list(db.execute(select(EvalLeaderboardEntry)).scalars().all())
    grouped: dict[str, list[EvalLeaderboardEntry]] = {}
    for row in rows:
        grouped.setdefault(row.benchmark_suite, []).append(row)
    suites = [
        {
            "benchmark_suite": name,
            "entry_count": len(items),
            "verified_count": sum(1 for x in items if x.verification_status == "verified"),
            "top_score": max(float(x.overall_score or 0.0) for x in items),
        }
        for name, items in sorted(grouped.items())
    ]
    return {"suite_count": len(suites), "suites": suites}


@router.get("/export-markdown")
def export_leaderboard_gfm(
    benchmark_suite: str | None = Query(default=None),
    verified_only: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Response:
    """Emit GitHub Flavored Markdown table snapshot of the ranked leaderboard."""
    rows = list(db.execute(_lb_filter_stmt(benchmark_suite=benchmark_suite)).scalars().all())
    ranking = rank_leaderboard_entries([_row_to_rank_input(r) for r in rows], benchmark_suite=benchmark_suite, verified_only=verified_only)
    md = export_leaderboard_markdown(ranking)
    return Response(content=md.encode("utf-8"), media_type="text/markdown; charset=utf-8")


@router.post("/compare")
def compare_two_submissions(
    payload: LeaderboardCompareRequest = Body(default_factory=LeaderboardCompareRequest),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Compare two benchmark submissions side-by-side by UUID or inline metrics."""
    if payload.left_id and payload.right_id:
        left_row = resolve_gh_record_404(db, EvalLeaderboardEntry, payload.left_id, "EvalLeaderboardEntry")
        right_row = resolve_gh_record_404(db, EvalLeaderboardEntry, payload.right_id, "EvalLeaderboardEntry")
        return compare_leaderboard_submissions(_row_to_rank_input(left_row), _row_to_rank_input(right_row))
    left_data = payload.left or {"entry_code": "A", "overall_score": 88.0, "pass_rate_pct": 85.0, "avg_cost_usd": 0.14}
    right_data = payload.right or {"entry_code": "B", "overall_score": 86.0, "pass_rate_pct": 82.0, "avg_cost_usd": 0.09}
    return compare_leaderboard_submissions(left_data, right_data)


@router.post("/recompute-ranks")
def recompute_suite_ranks(
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Recompute and persist canonical rank positions and deltas for one or all suites."""
    target_suite = str(body.get("benchmark_suite") or "").strip()
    if target_suite:
        suites = [target_suite]
    else:
        suites = sorted(set(db.execute(select(EvalLeaderboardEntry.benchmark_suite)).scalars().all()))
    updated_total = 0
    for suite in suites:
        ordered = recompute_db_leaderboard_ranks(db, benchmark_suite=suite)
        updated_total += len(ordered)
    db.commit()
    return {"suites_recomputed": suites, "entries_updated": updated_total}


@router.get("/anomalies/audit")
def audit_leaderboard_anomalies(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Scan all persisted leaderboard entries for statistical or reporting anomalies."""
    rows = list(db.execute(select(EvalLeaderboardEntry)).scalars().all())
    flagged: list[dict[str, Any]] = []
    for row in rows:
        anoms = detect_leaderboard_anomalies(_row_to_rank_input(row))
        if anoms:
            flagged.append({"id": row.id, "entry_code": row.entry_code, "suite": row.benchmark_suite, "anomalies": anoms})
    return {"evaluated_count": len(rows), "flagged_count": len(flagged), "flagged": flagged}


@router.get("/top-models")
def list_top_leaderboard_models(limit: int = Query(default=10, ge=1, le=50), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return top distinct models ordered by their highest verified score."""
    rows = list(db.execute(select(EvalLeaderboardEntry).where(EvalLeaderboardEntry.verification_status == "verified").order_by(desc(EvalLeaderboardEntry.overall_score))).scalars().all())
    best: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.model_name not in best:
            best[row.model_name] = {"model_name": row.model_name, "score": row.overall_score, "suite": row.benchmark_suite, "harness": row.agent_harness}
    items = list(best.values())[:limit]
    return {"count": len(items), "models": items}


@router.get("/verification/pending")
def list_pending_leaderboard_entries(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Return benchmark submissions awaiting reproducibility verification."""
    rows = list(db.execute(select(EvalLeaderboardEntry).where(EvalLeaderboardEntry.verification_status.in_(("pending", "flagged")))).scalars().all())
    return {"count": len(rows), "items": [map_eval_leaderboard(r) for r in rows]}


@router.get("/cost/bounds")
def get_leaderboard_cost_bounds(benchmark_suite: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Compute min, median, and max per-task USD cost bounds across submissions."""
    costs = sorted(float(r.avg_cost_usd or 0.0) for r in db.execute(_lb_filter_stmt(benchmark_suite=benchmark_suite)).scalars().all())
    if not costs:
        return {"count": 0, "min_usd": 0.0, "median_usd": 0.0, "max_usd": 0.0}
    return {"count": len(costs), "min_usd": round(costs[0], 4), "median_usd": round(costs[len(costs) // 2], 4), "max_usd": round(costs[-1], 4)}


@router.get("/{entry_id}")
def get_leaderboard_entry(entry_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Fetch one EvalLeaderboardEntry with Wilson 95% confidence interval and anomaly flags."""
    row = resolve_gh_record_404(db, EvalLeaderboardEntry, entry_id, "EvalLeaderboardEntry")
    return map_eval_leaderboard(row)


@router.patch("/{entry_id}")
def update_leaderboard_entry(
    entry_id: str,
    payload: EvalLeaderboardUpdate = Body(default_factory=EvalLeaderboardUpdate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Update submission metrics or verification state and refresh suite rankings."""
    row = resolve_gh_record_404(db, EvalLeaderboardEntry, entry_id, "EvalLeaderboardEntry")
    fields = payload.model_fields_set
    for attr in (
        "overall_score",
        "pass_rate_pct",
        "tamper_block_rate_pct",
        "avg_latency_sec",
        "avg_cost_usd",
        "tokens_per_task",
        "tasks_total",
        "tasks_passed",
        "verification_status",
        "evidence_uri",
    ):
        if attr in fields and getattr(payload, attr) is not None:
            setattr(row, attr, getattr(payload, attr))
    if row.tasks_passed > row.tasks_total:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="tasks_passed cannot exceed tasks_total")
    if "metadata_json" in fields and payload.metadata_json is not None:
        row.metadata_json = dict(payload.metadata_json)
    recompute_db_leaderboard_ranks(db, benchmark_suite=row.benchmark_suite)
    db.commit()
    db.refresh(row)
    return map_eval_leaderboard(row)


@router.delete("/{entry_id}")
def delete_leaderboard_entry(entry_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Delete a leaderboard entry and record an immutable audit trail entry."""
    return delete_gh_row_with_audit(
        db,
        model=EvalLeaderboardEntry,
        obj_id=entry_id,
        label="EvalLeaderboardEntry",
        action="eval_leaderboard.delete",
        resource_type="eval_leaderboard",
        code_attr="entry_code",
    )


@router.post("/{entry_id}/verify")
def verify_leaderboard_entry(entry_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Mark a benchmark submission as verified after audit review."""
    row = resolve_gh_record_404(db, EvalLeaderboardEntry, entry_id, "EvalLeaderboardEntry")
    row.verification_status = "verified"
    recompute_db_leaderboard_ranks(db, benchmark_suite=row.benchmark_suite)
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="eval_leaderboard.verify",
        resource_type="eval_leaderboard",
        resource_id=row.id,
        payload={"entry_code": row.entry_code, "suite": row.benchmark_suite},
    )
    db.commit()
    db.refresh(row)
    return {"verified": True, "entry": map_eval_leaderboard(row)}


@router.post("/{entry_id}/disqualify")
def disqualify_leaderboard_entry(
    entry_id: str,
    body: dict[str, Any] = Body(default_factory=dict),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Disqualify a fraudulent or unverifiable benchmark entry."""
    row = resolve_gh_record_404(db, EvalLeaderboardEntry, entry_id, "EvalLeaderboardEntry")
    reason = str(body.get("reason") or "Failed reproducibility audit").strip()[:240]
    row.verification_status = "disqualified"
    meta = dict(row.metadata_json or {})
    meta["disqualify_reason"] = reason
    row.metadata_json = meta
    recompute_db_leaderboard_ranks(db, benchmark_suite=row.benchmark_suite)
    record_chain_audit_entry(
        db,
        org_id=row.org_id,
        action="eval_leaderboard.disqualify",
        resource_type="eval_leaderboard",
        resource_id=row.id,
        payload={"entry_code": row.entry_code, "reason": reason},
    )
    db.commit()
    db.refresh(row)
    return {"disqualified": True, "reason": reason, "entry": map_eval_leaderboard(row)}


@router.post("/{entry_id}/anomalies")
def inspect_entry_anomalies(entry_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Run anomaly checks on a single leaderboard entry."""
    row = resolve_gh_record_404(db, EvalLeaderboardEntry, entry_id, "EvalLeaderboardEntry")
    anoms = detect_leaderboard_anomalies(_row_to_rank_input(row))
    return {"entry_code": row.entry_code, "anomaly_count": len(anoms), "anomalies": anoms}


@router.get("/models/matrix")
def get_model_benchmark_matrix(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Pivot benchmark scores across model_name x benchmark_suite for comparison heatmaps."""
    rows = list(db.execute(select(EvalLeaderboardEntry)).scalars().all())
    matrix: dict[str, dict[str, float]] = {}
    counts: Counter[str] = Counter()
    for row in rows:
        counts[row.model_name] += 1
        bucket = matrix.setdefault(row.model_name, {})
        prev = bucket.get(row.benchmark_suite, 0.0)
        bucket[row.benchmark_suite] = max(prev, round(float(row.overall_score or 0.0), 2))
    return {"model_count": len(matrix), "submission_counts": dict(counts), "matrix": matrix}


@router.get("/harnesses/summary")
def get_harness_efficiency_summary(db: Session = Depends(get_db)) -> dict[str, Any]:
    """Aggregate mean overall score, tamper block rate, latency, and cost by agent harness."""
    rows = list(db.execute(select(EvalLeaderboardEntry)).scalars().all())
    grouped: dict[str, list[EvalLeaderboardEntry]] = {}
    for row in rows:
        grouped.setdefault(row.agent_harness, []).append(row)
    summaries: list[dict[str, Any]] = []
    for harness, items in sorted(grouped.items()):
        n = len(items)
        avg_score = round(sum(float(x.overall_score or 0.0) for x in items) / n, 2)
        avg_cost = round(sum(float(x.avg_cost_usd or 0.0) for x in items) / n, 4)
        summaries.append(
            {
                "agent_harness": harness,
                "submissions": n,
                "avg_overall_score": avg_score,
                "avg_tamper_block_rate_pct": round(sum(float(x.tamper_block_rate_pct or 0.0) for x in items) / n, 2),
                "avg_latency_sec": round(sum(float(x.avg_latency_sec or 0.0) for x in items) / n, 2),
                "avg_cost_usd": avg_cost,
                "efficiency_index": round(avg_score / max(0.001, avg_cost), 2),
            }
        )
    summaries.sort(key=lambda item: -item["avg_overall_score"])
    return {"harness_count": len(summaries), "harnesses": summaries}


@router.post("/simulate-submission")
def simulate_submission_rank_preview(
    payload: EvalLeaderboardCreate = Body(default_factory=EvalLeaderboardCreate),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Preview where a candidate benchmark score would rank without inserting a database row."""
    rows = list(db.execute(_lb_filter_stmt(benchmark_suite=payload.benchmark_suite)).scalars().all())
    inputs = [_row_to_rank_input(r) for r in rows]
    candidate = {
        "entry_code": "SIM-PREVIEW",
        "benchmark_suite": payload.benchmark_suite,
        "model_name": payload.model_name,
        "agent_harness": payload.agent_harness,
        "overall_score": payload.overall_score,
        "tamper_block_rate_pct": payload.tamper_block_rate_pct,
        "pass_rate_pct": payload.pass_rate_pct,
        "avg_cost_usd": payload.avg_cost_usd,
        "avg_latency_sec": payload.avg_latency_sec,
        "tasks_total": payload.tasks_total,
        "tasks_passed": min(payload.tasks_passed, payload.tasks_total),
        "verification_status": "verified",
    }
    inputs.append(candidate)
    ranking = rank_leaderboard_entries(inputs, benchmark_suite=payload.benchmark_suite)
    hit = next((e for e in ranking["entries"] if e["entry_code"] == "SIM-PREVIEW"), None)
    return {
        "benchmark_suite": payload.benchmark_suite,
        "total_including_preview": ranking["total_entries"],
        "projected_rank": hit["rank_position"] if hit else None,
        "is_pareto_optimal": hit["is_pareto_optimal"] if hit else False,
        "anomalies": hit["anomalies"] if hit else [],
    }

