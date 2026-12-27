"""Domain mappers, graph traversal, blast-radius simulation, and CSV projectors for trails & memory entities."""

from __future__ import annotations

import secrets
from collections import deque
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_trail_code
from anvilgit_base.api.v1.mappers.git_mappers import ensure_repo_or_404
from anvilgit_base.api.v1.schemas.trails import (
    classify_radius_tier,
    compute_weighted_eval_score,
    summarize_severity_counts,
)
from anvilgit_base.db.models import (
    AgentSession,
    AgentTrail,
    EditRadiusReport,
    MemoryEdge,
    ReviewWaiver,
    TamperFinding,
    TrailComment,
    TrailEvalRun,
)

HIGH_RISK_PATH_HINTS: tuple[str, ...] = (
    "auth",
    "security",
    "migration",
    "alembic",
    "payment",
    "billing",
    "secret",
    "webhook",
    "iam",
    "rbac",
    "crypto",
    ".github/workflows",
)


def _format_ts(value: datetime | None) -> str | None:
    if value is None:
        return None
    normalized = value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    return normalized.isoformat()


def ensure_trail_or_404(db: Session, trail_id: str | None) -> AgentTrail:
    """Resolve explicit trail_id (404 when absent) or bootstrap a fallback trail for minimal POST {}."""
    if trail_id:
        found = db.execute(select(AgentTrail).where(AgentTrail.id == trail_id)).scalars().first()
        if found is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AgentTrail '{trail_id}' not found")
        return found
    existing = db.execute(select(AgentTrail).order_by(AgentTrail.created_at.asc())).scalars().first()
    if existing is not None:
        return existing
    repo = ensure_repo_or_404(db, None)
    token = secrets.token_hex(4)
    fallback = AgentTrail(
        repo_id=repo.id,
        trail_code=generate_trail_code(seed=token),
        title=f"Bootstrap Trail {token}",
        description="Auto-initialized trail for minimal API smoke payload",
        source_branch=f"agent/{token}",
        target_branch=repo.default_branch,
        head_sha=f"{token}{'0' * 32}",
        base_sha="",
        status="open",
        gate_decision="pending",
    )
    db.add(fallback)
    db.flush()
    return fallback


def ensure_session_or_none(
    db: Session,
    session_id: str | None,
    *,
    expected_repo_id: str | None = None,
) -> AgentSession | None:
    """Verify explicit AgentSession FK reference (and optional repo ownership) or raise 404/400."""
    if not session_id:
        return None
    clean_id = session_id.strip()
    row = db.execute(select(AgentSession).where(AgentSession.id == clean_id)).scalars().first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AgentSession '{clean_id}' not found")
    if expected_repo_id and row.repo_id != expected_repo_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"AgentSession '{clean_id}' belongs to repo '{row.repo_id}', not '{expected_repo_id}'",
        )
    return row


def map_agent_session(row: AgentSession) -> dict[str, Any]:
    """Serialize AgentSession with derived token efficiency ratios."""
    per_1k = round((row.cost_usd / (row.token_count / 1000.0)), 4) if row.token_count > 0 else 0.0
    per_tool = round((row.cost_usd / row.tool_calls_count), 4) if row.tool_calls_count > 0 else 0.0
    return {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "agent_name": row.agent_name,
        "agent_kind": row.agent_kind,
        "model_name": row.model_name,
        "prompt_summary": row.prompt_summary,
        "status": row.status,
        "token_count": row.token_count,
        "cost_usd": round(row.cost_usd, 4),
        "tool_calls_count": row.tool_calls_count,
        "cost_per_1k_tokens": per_1k,
        "cost_per_tool_call": per_tool,
        "trace_ref": row.trace_ref,
        "metadata_json": dict(row.metadata_json or {}),
        "started_at": _format_ts(row.started_at),
        "ended_at": _format_ts(row.ended_at),
    }


def map_memory_edge(row: MemoryEdge) -> dict[str, Any]:
    """Serialize MemoryEdge ORM object with canonical node keys."""
    return {
        "id": row.id,
        "repo_id": row.repo_id,
        "session_id": row.session_id,
        "source_type": row.source_type,
        "source_id": row.source_id,
        "source_key": f"{row.source_type}:{row.source_id}",
        "relation": row.relation,
        "target_type": row.target_type,
        "target_id": row.target_id,
        "target_key": f"{row.target_type}:{row.target_id}",
        "weight": row.weight,
        "evidence_json": dict(row.evidence_json or {}),
        "created_at": _format_ts(row.created_at),
    }


def map_agent_trail(row: AgentTrail) -> dict[str, Any]:
    """Serialize AgentTrail including diff line count and merge-readiness flag."""
    diff_lines = len(row.diff_text.splitlines()) if row.diff_text else 0
    merge_ready = (
        row.gate_decision in {"pass", "waived"}
        and row.tamper_count == 0
        and row.status in {"approved", "queued"}
    )
    return {
        "id": row.id,
        "repo_id": row.repo_id,
        "session_id": row.session_id,
        "trail_code": row.trail_code,
        "title": row.title,
        "description": row.description,
        "source_branch": row.source_branch,
        "target_branch": row.target_branch,
        "head_sha": row.head_sha,
        "base_sha": row.base_sha,
        "change_id": row.change_id,
        "status": row.status,
        "gate_decision": row.gate_decision,
        "eval_score": row.eval_score,
        "slop_score": row.slop_score,
        "tamper_count": row.tamper_count,
        "radius_tier": row.radius_tier,
        "declared_globs_json": list(row.declared_globs_json or []),
        "diff_text": row.diff_text,
        "diff_line_count": diff_lines,
        "merge_ready": merge_ready,
        "created_by": row.created_by,
        "created_at": _format_ts(row.created_at),
        "updated_at": _format_ts(row.updated_at),
    }


def map_trail_eval_run(row: TrailEvalRun) -> dict[str, Any]:
    """Serialize TrailEvalRun including recomputed composite benchmark delta."""
    weighted = compute_weighted_eval_score(
        row.ast_quality_score,
        row.test_integrity_score,
        row.scope_discipline_score,
        row.security_score,
    )
    return {
        "id": row.id,
        "trail_id": row.trail_id,
        "evaluator_version": row.evaluator_version,
        "overall_score": row.overall_score,
        "weighted_score": weighted,
        "score_delta": round(row.overall_score - weighted, 2),
        "ast_quality_score": row.ast_quality_score,
        "test_integrity_score": row.test_integrity_score,
        "scope_discipline_score": row.scope_discipline_score,
        "security_score": row.security_score,
        "verdict": row.verdict,
        "rubric_json": dict(row.rubric_json or {}),
        "duration_ms": row.duration_ms,
        "executed_at": _format_ts(row.executed_at),
    }


def map_tamper_finding(row: TamperFinding) -> dict[str, Any]:
    """Serialize TamperFinding ORM entity."""
    return {
        "id": row.id,
        "trail_id": row.trail_id,
        "eval_run_id": row.eval_run_id,
        "rule_id": row.rule_id,
        "severity": row.severity,
        "file_path": row.file_path,
        "hunk_header": row.hunk_header,
        "lineno": row.lineno,
        "line_kind": row.line_kind,
        "snippet": row.snippet,
        "rationale": row.rationale,
        "status": row.status,
        "created_at": _format_ts(row.created_at),
    }


def map_edit_radius_report(row: EditRadiusReport) -> dict[str, Any]:
    """Serialize EditRadiusReport with scope coverage ratio."""
    in_scope = list(row.in_scope_files_json or [])
    collateral = list(row.collateral_files_json or [])
    total = len(in_scope) + len(collateral)
    in_scope_ratio = round(len(in_scope) / total, 3) if total else 1.0
    return {
        "id": row.id,
        "trail_id": row.trail_id,
        "declared_globs_json": list(row.declared_globs_json or []),
        "in_scope_files_json": in_scope,
        "collateral_files_json": collateral,
        "high_risk_files_json": list(row.high_risk_files_json or []),
        "collateral_ratio": row.collateral_ratio,
        "in_scope_ratio": in_scope_ratio,
        "radius_score": row.radius_score,
        "risk_tier": row.risk_tier,
        "total_additions": row.total_additions,
        "total_deletions": row.total_deletions,
        "created_at": _format_ts(row.created_at),
    }


def map_review_waiver(row: ReviewWaiver) -> dict[str, Any]:
    """Serialize ReviewWaiver with expiration assessment."""
    expired = False
    if row.expires_at is not None:
        exp = row.expires_at if row.expires_at.tzinfo else row.expires_at.replace(tzinfo=timezone.utc)
        expired = exp < datetime.now(timezone.utc)
    return {
        "id": row.id,
        "trail_id": row.trail_id,
        "requested_by": row.requested_by,
        "approved_by": row.approved_by,
        "waiver_type": row.waiver_type,
        "justification": row.justification,
        "status": row.status,
        "is_expired": expired,
        "expires_at": _format_ts(row.expires_at),
        "created_at": _format_ts(row.created_at),
        "decided_at": _format_ts(row.decided_at),
    }


def map_trail_comment(row: TrailComment) -> dict[str, Any]:
    """Serialize TrailComment with anchor flag."""
    anchored = bool(row.file_path)
    return {
        "id": row.id,
        "trail_id": row.trail_id,
        "author_id": row.author_id,
        "author_label": row.author_label,
        "file_path": row.file_path,
        "lineno": row.lineno,
        "anchor_key": f"{row.file_path}:{row.lineno or 0}" if anchored else "general",
        "is_inline": anchored,
        "body": row.body,
        "is_resolved": row.is_resolved,
        "created_at": _format_ts(row.created_at),
    }


def group_comments_into_threads(comments: list[TrailComment]) -> list[dict[str, Any]]:
    """Aggregate TrailComment items into file-grouped review threads."""
    buckets: dict[str, list[TrailComment]] = {}
    for item in comments:
        key = item.file_path or "__general__"
        buckets.setdefault(key, []).append(item)
    threads: list[dict[str, Any]] = []
    for file_key in sorted(buckets.keys()):
        group = sorted(buckets[file_key], key=lambda c: ((c.lineno or 0), c.created_at))
        unresolved = sum(1 for c in group if not c.is_resolved)
        threads.append(
            {
                "file_path": file_key,
                "total_comments": len(group),
                "unresolved_count": unresolved,
                "all_resolved": unresolved == 0,
                "comments": [map_trail_comment(c) for c in group],
            }
        )
    return threads


def analyze_comment_sentiment_signals(comments: list[TrailComment]) -> dict[str, Any]:
    """Scan comment bodies for actionable blocker/question/nit signals."""
    blocker_terms = ("blocker", "must fix", "tamper", "security", "regression", "broken")
    question_count = 0
    blocker_count = 0
    mention_count = 0
    for c in comments:
        low = (c.body or "").lower()
        if "?" in low:
            question_count += 1
        if any(term in low for term in blocker_terms):
            blocker_count += 1
        mention_count += low.count("@")
    return {
        "total": len(comments),
        "open_questions": question_count,
        "blocker_mentions": blocker_count,
        "at_mentions": mention_count,
        "unresolved": sum(1 for c in comments if not c.is_resolved),
    }


def traverse_memory_subgraph(
    edges: list[MemoryEdge],
    *,
    root_type: str,
    root_id: str,
    max_depth: int = 2,
    min_weight: float = 0.0,
) -> dict[str, Any]:
    """Perform bounded breadth-first traversal across MemoryEdge rows."""
    adjacency: dict[str, list[MemoryEdge]] = {}
    for edge in edges:
        if edge.weight < min_weight:
            continue
        s_key = f"{edge.source_type}:{edge.source_id}"
        t_key = f"{edge.target_type}:{edge.target_id}"
        adjacency.setdefault(s_key, []).append(edge)
        adjacency.setdefault(t_key, []).append(edge)
    root_key = f"{root_type}:{root_id}"
    visited: dict[str, int] = {root_key: 0}
    queue: deque[tuple[str, int]] = deque([(root_key, 0)])
    picked_edge_ids: set[str] = set()
    picked_edges: list[dict[str, Any]] = []
    while queue:
        current, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for edge in adjacency.get(current, []):
            if edge.id not in picked_edge_ids:
                picked_edge_ids.add(edge.id)
                picked_edges.append(map_memory_edge(edge))
            s_key = f"{edge.source_type}:{edge.source_id}"
            t_key = f"{edge.target_type}:{edge.target_id}"
            neighbor = t_key if s_key == current else s_key
            if neighbor not in visited:
                visited[neighbor] = depth + 1
                queue.append((neighbor, depth + 1))
    nodes = [
        {
            "node_key": k,
            "node_type": k.split(":", 1)[0],
            "node_id": k.split(":", 1)[1],
            "depth": d,
        }
        for k, d in sorted(visited.items(), key=lambda pair: (pair[1], pair[0]))
    ]
    return {"root_key": root_key, "nodes": nodes, "edges": picked_edges}


def evaluate_radius_simulation(declared_globs: list[str], touched_files: list[str]) -> dict[str, Any]:
    """Classify touched files into in-scope, collateral, and high-risk buckets."""
    clean_globs = [g.strip().replace("\\", "/") for g in declared_globs if g.strip()]
    in_scope: list[str] = []
    collateral: list[str] = []
    high_risk: list[str] = []
    for raw_file in touched_files:
        norm = raw_file.strip().replace("\\", "/")
        if not norm:
            continue
        matched = any(fnmatchcase(norm, g) for g in clean_globs) if clean_globs else True
        if matched:
            in_scope.append(norm)
        else:
            collateral.append(norm)
        lower = norm.lower()
        if any(hint in lower for hint in HIGH_RISK_PATH_HINTS):
            high_risk.append(norm)
    total = len(in_scope) + len(collateral)
    ratio = round(len(collateral) / total, 3) if total else 0.0
    score = min(100, int(ratio * 65) + len(high_risk) * 12 + max(0, total - 10) * 2)
    tier = classify_radius_tier(score, ratio)
    return {
        "declared_globs": clean_globs,
        "in_scope_files": in_scope,
        "collateral_files": collateral,
        "high_risk_files": high_risk,
        "collateral_ratio": ratio,
        "radius_score": score,
        "risk_tier": tier.value,
    }


def summarize_tamper_by_rule(findings: list[TamperFinding]) -> dict[str, Any]:
    """Aggregate tamper findings by rule ID and severity weights."""
    rule_counts: dict[str, int] = {}
    for item in findings:
        rule_counts[item.rule_id] = rule_counts.get(item.rule_id, 0) + 1
    severity_info = summarize_severity_counts([f.severity for f in findings])
    return {
        "by_rule": dict(sorted(rule_counts.items(), key=lambda kv: (-kv[1], kv[0]))),
        "severity": severity_info,
        "open_count": sum(1 for f in findings if f.status == "open"),
    }


def compare_two_eval_runs(baseline: TrailEvalRun, candidate: TrailEvalRun) -> dict[str, Any]:
    """Compute score deltas between baseline and candidate evaluation runs."""
    d_overall = round(candidate.overall_score - baseline.overall_score, 2)
    d_test = round(candidate.test_integrity_score - baseline.test_integrity_score, 2)
    d_sec = round(candidate.security_score - baseline.security_score, 2)
    return {
        "baseline_id": baseline.id,
        "candidate_id": candidate.id,
        "delta_overall": d_overall,
        "delta_test_integrity": d_test,
        "delta_security": d_sec,
        "regressed": d_overall < -2.0 or d_test < -5.0 or d_sec < -5.0,
    }


def project_trail_comments_csv(rows: list[TrailComment]) -> list[dict[str, Any]]:
    """Flatten TrailComment rows for OWASP-safe CSV export."""
    return [
        {
            "id": r.id,
            "trail_id": r.trail_id,
            "author_label": r.author_label,
            "file_path": r.file_path or "",
            "lineno": r.lineno or "",
            "body": r.body,
            "is_resolved": r.is_resolved,
            "created_at": _format_ts(r.created_at) or "",
        }
        for r in rows
    ]


def project_trails_csv(rows: list[AgentTrail]) -> list[dict[str, Any]]:
    """Flatten AgentTrail rows for CSV export."""
    return [
        {
            "id": r.id,
            "trail_code": r.trail_code,
            "title": r.title,
            "source_branch": r.source_branch,
            "target_branch": r.target_branch,
            "status": r.status,
            "gate_decision": r.gate_decision,
            "eval_score": r.eval_score,
            "tamper_count": r.tamper_count,
            "radius_tier": r.radius_tier,
        }
        for r in rows
    ]


def compute_trail_readiness_checklist(
    trail: AgentTrail,
    *,
    open_tamper_count: int = 0,
    unresolved_comments: int = 0,
    approved_waiver_count: int = 0,
    min_eval_score: float = 80.0,
) -> dict[str, Any]:
    """Evaluate structured merge-gate checklist for an AgentTrail."""
    blockers: list[str] = []
    if trail.eval_score < min_eval_score and approved_waiver_count == 0:
        blockers.append(f"eval_score {trail.eval_score:.1f} < {min_eval_score:.1f}")
    if open_tamper_count > 0:
        blockers.append(f"{open_tamper_count} open tamper finding(s)")
    if unresolved_comments > 0:
        blockers.append(f"{unresolved_comments} unresolved review comment(s)")
    if trail.gate_decision == "fail" and approved_waiver_count == 0:
        blockers.append("gate_decision is 'fail' without active waiver")
    if trail.radius_tier == "critical" and approved_waiver_count == 0:
        blockers.append("critical edit radius requires approved waiver")
    return {
        "trail_id": trail.id,
        "trail_code": trail.trail_code,
        "ready_to_queue": len(blockers) == 0,
        "checks": {
            "eval_passed": trail.eval_score >= min_eval_score or approved_waiver_count > 0,
            "tamper_clean": open_tamper_count == 0,
            "comments_resolved": unresolved_comments == 0,
            "waiver_applied": approved_waiver_count > 0,
        },
        "blockers": blockers,
    }


def build_session_telemetry_rollup(sessions: list[AgentSession]) -> dict[str, Any]:
    """Aggregate token consumption, USD cost, and status distribution across agent sessions."""
    by_status: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    total_tokens = 0
    total_cost = 0.0
    total_tools = 0
    for item in sessions:
        by_status[item.status] = by_status.get(item.status, 0) + 1
        by_kind[item.agent_kind] = by_kind.get(item.agent_kind, 0) + 1
        total_tokens += item.token_count
        total_cost += item.cost_usd
        total_tools += item.tool_calls_count
    avg_cost = round(total_cost / len(sessions), 4) if sessions else 0.0
    return {
        "session_count": len(sessions),
        "total_tokens": total_tokens,
        "total_cost_usd": round(total_cost, 4),
        "avg_cost_usd": avg_cost,
        "total_tool_calls": total_tools,
        "by_status": by_status,
        "by_kind": by_kind,
    }


def project_eval_runs_csv(rows: list[TrailEvalRun]) -> list[dict[str, Any]]:
    """Flatten TrailEvalRun rows for OWASP-safe CSV export."""
    return [
        {
            "id": r.id,
            "trail_id": r.trail_id,
            "evaluator_version": r.evaluator_version,
            "overall_score": r.overall_score,
            "ast_quality_score": r.ast_quality_score,
            "test_integrity_score": r.test_integrity_score,
            "scope_discipline_score": r.scope_discipline_score,
            "security_score": r.security_score,
            "verdict": r.verdict,
            "duration_ms": r.duration_ms,
        }
        for r in rows
    ]


def project_tamper_findings_csv(rows: list[TamperFinding]) -> list[dict[str, Any]]:
    """Flatten TamperFinding rows for OWASP-safe CSV export."""
    return [
        {
            "id": r.id,
            "trail_id": r.trail_id,
            "rule_id": r.rule_id,
            "severity": r.severity,
            "file_path": r.file_path,
            "lineno": r.lineno,
            "line_kind": r.line_kind,
            "status": r.status,
            "rationale": r.rationale,
        }
        for r in rows
    ]


def project_waivers_csv(rows: list[ReviewWaiver]) -> list[dict[str, Any]]:
    """Flatten ReviewWaiver rows for OWASP-safe CSV export."""
    return [
        {
            "id": r.id,
            "trail_id": r.trail_id,
            "waiver_type": r.waiver_type,
            "status": r.status,
            "requested_by": r.requested_by or "",
            "approved_by": r.approved_by or "",
            "justification": r.justification,
        }
        for r in rows
    ]


__all__ = [
    "HIGH_RISK_PATH_HINTS",
    "analyze_comment_sentiment_signals",
    "build_session_telemetry_rollup",
    "compare_two_eval_runs",
    "compute_trail_readiness_checklist",
    "ensure_session_or_none",
    "ensure_trail_or_404",
    "evaluate_radius_simulation",
    "group_comments_into_threads",
    "map_agent_session",
    "map_agent_trail",
    "map_edit_radius_report",
    "map_memory_edge",
    "map_review_waiver",
    "map_tamper_finding",
    "map_trail_comment",
    "map_trail_eval_run",
    "project_eval_runs_csv",
    "project_tamper_findings_csv",
    "project_trail_comments_csv",
    "project_trails_csv",
    "project_waivers_csv",
    "summarize_tamper_by_rule",
    "traverse_memory_subgraph",
]
