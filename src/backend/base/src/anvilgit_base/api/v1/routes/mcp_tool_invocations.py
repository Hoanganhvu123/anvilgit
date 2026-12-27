"""Telemetry, anomaly detection, latency percentiles, and replay ledger for MCP tool invocations."""

from __future__ import annotations

import math
from datetime import timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_query
from anvilgit_base.db.models import AgentSession, AuditLog, McpToolInvocation, Organization, compute_audit_log_hash
from anvilgit_base.db.session import get_db
from anvilgit_base.security import utc_now

router = APIRouter(prefix="/mcp-tool-invocations", tags=["mcp-tool-invocations"])

INVOCATION_STATUSES: tuple[str, ...] = ("ok", "error", "blocked_ssrf", "blocked_policy", "timeout")


class InvocationCreateBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    org_id: str | None = None
    session_id: str | None = None
    tool_name: str = "repo_status_summary"
    arguments_json: dict[str, Any] = Field(default_factory=dict)
    result_summary_json: dict[str, Any] = Field(default_factory=dict)
    status: str = "ok"
    duration_ms: int = Field(default=42, ge=0, le=600_000)
    error_message: str = ""


class InvocationPatchBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: str | None = None
    result_summary_json: dict[str, Any] | None = None
    duration_ms: int | None = Field(default=None, ge=0, le=600_000)
    error_message: str | None = None


class InvocationBulkRecordBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    items: list[InvocationCreateBody] = Field(default_factory=list)


class PrunePreviewBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    older_than_days: int = Field(default=30, ge=1, le=3650)
    org_id: str | None = None
    apply: bool = False


class AnomalyQueryBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    org_id: str | None = None
    slow_threshold_ms: int = Field(default=1500, ge=50, le=120_000)
    error_rate_threshold: float = Field(default=0.25, ge=0.0, le=1.0)


def _serialize_invocation(inv: McpToolInvocation) -> dict[str, Any]:
    return {
        "id": inv.id,
        "org_id": inv.org_id,
        "session_id": inv.session_id,
        "tool_name": inv.tool_name,
        "arguments_json": inv.arguments_json or {},
        "result_summary_json": inv.result_summary_json or {},
        "status": inv.status,
        "duration_ms": inv.duration_ms,
        "error_message": inv.error_message,
        "invoked_at": inv.invoked_at.isoformat() if inv.invoked_at else None,
    }


def _percentile(sorted_vals: list[int], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = (len(sorted_vals) - 1) * pct
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return float(sorted_vals[low])
    weight = pos - low
    return round(sorted_vals[low] * (1.0 - weight) + sorted_vals[high] * weight, 2)


def _resolve_invocation_parents(db: Session, org_id: str | None, session_id: str | None) -> tuple[Organization, AgentSession | None]:
    sess: AgentSession | None = None
    if session_id is not None:
        sess = db.get(AgentSession, session_id)
        if sess is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AgentSession not found: {session_id}")
    if org_id is not None:
        org = db.get(Organization, org_id)
        if org is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Organization not found: {org_id}")
        return org, sess
    if sess is not None:
        org = db.get(Organization, sess.org_id)
        if org is not None:
            return org, sess
    fallback_org = db.execute(select(Organization).order_by(Organization.created_at.asc())).scalars().first()
    if fallback_org is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No organization exists for MCP telemetry")
    return fallback_org, sess


def _log_mcp_audit(db: Session, org_id: str, action: str, inv_id: str, payload: dict[str, Any]) -> None:
    prev = (
        db.execute(select(AuditLog).where(AuditLog.org_id == org_id).order_by(AuditLog.sequence.desc()))
        .scalars()
        .first()
    )
    duration = int(payload.get("duration_ms") or 0)
    bucket = "fast" if duration < 200 else ("normal" if duration < 1000 else "slow")
    event_body = {**payload, "latency_bucket": bucket}
    seq = (prev.sequence + 1) if prev else 1
    prev_h = prev.entry_hash if prev else "0" * 64
    h = compute_audit_log_hash(prev_h, seq, "mcp-telemetry", action, "mcp_tool_invocation", inv_id, event_body)
    db.add(
        AuditLog(
            org_id=org_id,
            sequence=seq,
            actor_label="mcp-telemetry",
            action=action,
            resource_type="mcp_tool_invocation",
            resource_id=inv_id,
            payload_json=event_body,
            prev_hash=prev_h,
            entry_hash=h,
        )
    )


def _compute_tool_rollups(rows: list[McpToolInvocation]) -> list[dict[str, Any]]:
    buckets: dict[str, dict[str, Any]] = {}
    for item in rows:
        slot = buckets.setdefault(
            item.tool_name,
            {"tool_name": item.tool_name, "calls": 0, "errors": 0, "blocked": 0, "durations": []},
        )
        slot["calls"] += 1
        if item.status in ("error", "timeout"):
            slot["errors"] += 1
        if item.status in ("blocked_ssrf", "blocked_policy"):
            slot["blocked"] += 1
        slot["durations"].append(item.duration_ms)
    summary: list[dict[str, Any]] = []
    for data in buckets.values():
        ds = sorted(data["durations"])
        avg_ms = round(sum(ds) / len(ds), 2) if ds else 0.0
        err_rate = round((data["errors"] + data["blocked"]) / max(1, data["calls"]), 4)
        summary.append(
            {
                "tool_name": data["tool_name"],
                "calls": data["calls"],
                "errors": data["errors"],
                "blocked": data["blocked"],
                "error_rate": err_rate,
                "avg_ms": avg_ms,
                "p50_ms": _percentile(ds, 0.50),
                "p95_ms": _percentile(ds, 0.95),
                "p99_ms": _percentile(ds, 0.99),
            }
        )
    summary.sort(key=lambda r: r["calls"], reverse=True)
    return summary


@router.get("/enums", summary="List MCP invocation statuses")
def get_mcp_invocation_enums() -> dict[str, Any]:
    return {"statuses": list(INVOCATION_STATUSES), "expected_tool_catalog_size": 64}


@router.get("/stats", summary="Aggregate invocation counts, error rate, and latency percentiles")
def get_mcp_invocation_stats(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(McpToolInvocation)
    if org_id:
        stmt = stmt.where(McpToolInvocation.org_id == org_id)
    rows = list(db.execute(stmt).scalars().all())
    durations = sorted(r.duration_ms for r in rows)
    by_status: dict[str, int] = {}
    distinct_tools: set[str] = set()
    for r in rows:
        by_status[r.status] = by_status.get(r.status, 0) + 1
        distinct_tools.add(r.tool_name)
    fail_n = sum(by_status.get(s, 0) for s in ("error", "timeout", "blocked_ssrf", "blocked_policy"))
    return {
        "total_invocations": len(rows),
        "distinct_tools_called": len(distinct_tools),
        "failure_count": fail_n,
        "error_rate": round(fail_n / max(1, len(rows)), 4) if rows else 0.0,
        "p50_ms": _percentile(durations, 0.50),
        "p95_ms": _percentile(durations, 0.95),
        "p99_ms": _percentile(durations, 0.99),
        "max_ms": durations[-1] if durations else 0,
        "by_status": by_status,
    }


@router.get("/leaderboard", summary="Rank MCP tools by invocation volume and latency percentiles")
def get_tool_leaderboard(
    limit: int = Query(default=25, ge=1, le=100),
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(McpToolInvocation)
    if org_id:
        stmt = stmt.where(McpToolInvocation.org_id == org_id)
    rows = list(db.execute(stmt).scalars().all())
    ranked = _compute_tool_rollups(rows)[:limit]
    return {"count": len(ranked), "tools": ranked}


@router.get("/failures", summary="List recent failed, timed-out, or policy-blocked MCP calls")
def list_failed_invocations(
    limit: int = Query(default=50, ge=1, le=200),
    org_id: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = (
        select(McpToolInvocation)
        .where(McpToolInvocation.status.in_(["error", "timeout", "blocked_ssrf", "blocked_policy"]))
        .order_by(McpToolInvocation.invoked_at.desc())
    )
    if org_id:
        stmt = stmt.where(McpToolInvocation.org_id == org_id)
    rows = db.execute(stmt.limit(limit)).scalars().all()
    return {"count": len(rows), "items": [_serialize_invocation(r) for r in rows]}


@router.get("/by-session/{session_id}", summary="Chronological MCP tool trace for an agent session")
def trace_session_invocations(session_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    sess = db.get(AgentSession, session_id)
    if sess is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"AgentSession not found: {session_id}")
    rows = list(
        db.execute(
            select(McpToolInvocation)
            .where(McpToolInvocation.session_id == session_id)
            .order_by(McpToolInvocation.invoked_at.asc())
        )
        .scalars()
        .all()
    )
    total_ms = sum(r.duration_ms for r in rows)
    return {
        "session_id": session_id,
        "agent_name": sess.agent_name,
        "call_count": len(rows),
        "total_duration_ms": total_ms,
        "items": [_serialize_invocation(r) for r in rows],
    }


@router.get("/by-tool/{tool_name}", summary="Inspect recent calls and latency metrics for one tool")
def get_tool_history(
    tool_name: str,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = list(
        db.execute(
            select(McpToolInvocation)
            .where(McpToolInvocation.tool_name == tool_name)
            .order_by(McpToolInvocation.invoked_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    ds = sorted(r.duration_ms for r in rows)
    return {
        "tool_name": tool_name,
        "sample_size": len(rows),
        "p50_ms": _percentile(ds, 0.50),
        "p95_ms": _percentile(ds, 0.95),
        "items": [_serialize_invocation(r) for r in rows],
    }


@router.get("/latency-histogram", summary="Bucket MCP invocation durations into latency SLO bands")
def get_latency_histogram(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(McpToolInvocation.duration_ms)
    if org_id:
        stmt = stmt.where(McpToolInvocation.org_id == org_id)
    values = list(db.execute(stmt).scalars().all())
    bands = {"lt_50ms": 0, "50_to_200ms": 0, "200_to_1000ms": 0, "1000_to_5000ms": 0, "gte_5000ms": 0}
    for ms in values:
        if ms < 50:
            bands["lt_50ms"] += 1
        elif ms < 200:
            bands["50_to_200ms"] += 1
        elif ms < 1000:
            bands["200_to_1000ms"] += 1
        elif ms < 5000:
            bands["1000_to_5000ms"] += 1
        else:
            bands["gte_5000ms"] += 1
    within_slo = bands["lt_50ms"] + bands["50_to_200ms"] + bands["200_to_1000ms"]
    return {
        "sample_count": len(values),
        "slo_target_ms": 1000,
        "within_slo_pct": round((within_slo / max(1, len(values))) * 100, 2) if values else 100.0,
        "buckets": bands,
    }


@router.get("/security-blocks", summary="Summarize SSRF and policy-blocked MCP tool calls")
def get_security_block_summary(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(McpToolInvocation).where(McpToolInvocation.status.in_(["blocked_ssrf", "blocked_policy"]))
    if org_id:
        stmt = stmt.where(McpToolInvocation.org_id == org_id)
    blocked = list(db.execute(stmt.order_by(McpToolInvocation.invoked_at.desc())).scalars().all())
    by_tool: dict[str, int] = {}
    ssrf_n = 0
    policy_n = 0
    for row in blocked:
        by_tool[row.tool_name] = by_tool.get(row.tool_name, 0) + 1
        if row.status == "blocked_ssrf":
            ssrf_n += 1
        else:
            policy_n += 1
    return {
        "total_blocked": len(blocked),
        "ssrf_blocked": ssrf_n,
        "policy_blocked": policy_n,
        "by_tool": dict(sorted(by_tool.items(), key=lambda kv: kv[1], reverse=True)),
        "recent": [_serialize_invocation(r) for r in blocked[:20]],
    }


@router.get("/catalog-coverage", summary="Report ratio of known tool names exercised in telemetry")
def get_catalog_coverage(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(McpToolInvocation.tool_name).distinct()
    if org_id:
        stmt = stmt.where(McpToolInvocation.org_id == org_id)
    seen = sorted(set(db.execute(stmt).scalars().all()))
    ratio = round(len(seen) / 64.0, 4)
    return {"observed_distinct_tools": len(seen), "target_catalog_tools": 64, "coverage_ratio": min(1.0, ratio), "tools": seen}


@router.get("/export/csv", summary="Export MCP invocation log as OWASP-neutralized CSV")
def export_invocations_csv(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> Response:
    stmt = select(McpToolInvocation).order_by(McpToolInvocation.invoked_at.desc())
    if org_id:
        stmt = stmt.where(McpToolInvocation.org_id == org_id)
    records = [
        {
            "id": r.id,
            "org_id": r.org_id,
            "session_id": r.session_id or "",
            "tool_name": r.tool_name,
            "status": r.status,
            "duration_ms": r.duration_ms,
            "error_message": r.error_message,
            "invoked_at": r.invoked_at.isoformat() if r.invoked_at else "",
        }
        for r in db.execute(stmt).scalars().all()
    ]
    fname = sanitize_export_filename("anvilgit_mcp_invocations.csv")
    return Response(content=rows_to_csv_bytes(records), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/export/json", summary="Export MCP invocation log as JSONL")
def export_invocations_jsonl(org_id: str | None = Query(default=None), db: Session = Depends(get_db)) -> Response:
    stmt = select(McpToolInvocation).order_by(McpToolInvocation.invoked_at.desc())
    if org_id:
        stmt = stmt.where(McpToolInvocation.org_id == org_id)
    payload = rows_to_jsonl_bytes([_serialize_invocation(r) for r in db.execute(stmt).scalars().all()])
    fname = sanitize_export_filename("anvilgit_mcp_invocations.jsonl", default_ext=".jsonl")
    return Response(content=payload, media_type="application/x-ndjson", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("", summary="List MCP tool invocations with filtering and pagination")
def list_mcp_invocations(
    org_id: str | None = Query(default=None),
    session_id: str | None = Query(default=None),
    tool_name: str | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    min_duration_ms: int | None = Query(default=None, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(McpToolInvocation).order_by(McpToolInvocation.invoked_at.desc())
    if org_id:
        stmt = stmt.where(McpToolInvocation.org_id == org_id)
    if session_id:
        stmt = stmt.where(McpToolInvocation.session_id == session_id)
    if tool_name:
        stmt = stmt.where(McpToolInvocation.tool_name.ilike(f"%{tool_name.strip()}%"))
    if status_filter:
        stmt = stmt.where(McpToolInvocation.status == status_filter.strip().lower())
    if min_duration_ms is not None:
        stmt = stmt.where(McpToolInvocation.duration_ms >= min_duration_ms)
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(_serialize_invocation)


@router.post("", status_code=status.HTTP_201_CREATED, summary="Record a new MCP tool invocation")
def record_mcp_invocation(payload: InvocationCreateBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    org, sess = _resolve_invocation_parents(db, payload.org_id, payload.session_id)
    clean_status = payload.status.strip().lower()
    if clean_status not in INVOCATION_STATUSES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid invocation status: {clean_status}")
    row = McpToolInvocation(
        org_id=org.id,
        session_id=sess.id if sess else None,
        tool_name=payload.tool_name.strip() or "repo_status_summary",
        arguments_json=dict(payload.arguments_json),
        result_summary_json=dict(payload.result_summary_json),
        status=clean_status,
        duration_ms=payload.duration_ms,
        error_message=payload.error_message,
    )
    db.add(row)
    db.flush()
    _log_mcp_audit(db, org.id, "mcp.invoked", row.id, {"tool_name": row.tool_name, "status": row.status, "duration_ms": row.duration_ms})
    db.commit()
    db.refresh(row)
    return _serialize_invocation(row)


@router.post("/bulk-record", status_code=status.HTTP_201_CREATED, summary="Batch ingest MCP invocation telemetry")
def bulk_record_invocations(payload: InvocationBulkRecordBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    inserted: list[dict[str, Any]] = []
    for entry in payload.items[:200]:
        org, sess = _resolve_invocation_parents(db, entry.org_id, entry.session_id)
        st = entry.status.strip().lower() if entry.status.strip().lower() in INVOCATION_STATUSES else "ok"
        row = McpToolInvocation(
            org_id=org.id,
            session_id=sess.id if sess else None,
            tool_name=entry.tool_name.strip() or "repo_status_summary",
            arguments_json=dict(entry.arguments_json),
            result_summary_json=dict(entry.result_summary_json),
            status=st,
            duration_ms=entry.duration_ms,
            error_message=entry.error_message,
        )
        db.add(row)
        db.flush()
        inserted.append(_serialize_invocation(row))
    db.commit()
    return {"inserted_count": len(inserted), "items": inserted}


@router.post("/anomalies", summary="Detect slow calls, SSRF blocks, and elevated tool error rates")
def detect_invocation_anomalies(payload: AnomalyQueryBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(McpToolInvocation)
    if payload.org_id:
        stmt = stmt.where(McpToolInvocation.org_id == payload.org_id)
    rows = list(db.execute(stmt).scalars().all())
    rollups = _compute_tool_rollups(rows)
    high_error_tools = [t for t in rollups if t["error_rate"] >= payload.error_rate_threshold and t["calls"] >= 1]
    slow_calls = [_serialize_invocation(r) for r in rows if r.duration_ms >= payload.slow_threshold_ms]
    ssrf_blocks = [_serialize_invocation(r) for r in rows if r.status == "blocked_ssrf"]
    return {
        "inspected_count": len(rows),
        "high_error_tools": high_error_tools,
        "slow_calls": slow_calls[:50],
        "ssrf_blocked_calls": ssrf_blocks[:50],
        "anomaly_detected": bool(high_error_tools or slow_calls or ssrf_blocks),
    }


@router.post("/prune-preview", summary="Preview or execute retention pruning of old MCP invocations")
def prune_old_invocations(payload: PrunePreviewBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    cutoff = utc_now() - timedelta(days=payload.older_than_days)
    stmt = select(McpToolInvocation).where(McpToolInvocation.invoked_at < cutoff)
    if payload.org_id:
        stmt = stmt.where(McpToolInvocation.org_id == payload.org_id)
    targets = list(db.execute(stmt).scalars().all())
    count = len(targets)
    if payload.apply and targets:
        for row in targets:
            db.delete(row)
        db.commit()
    return {"applied": payload.apply, "older_than_days": payload.older_than_days, "cutoff": cutoff.isoformat(), "candidate_count": count}


@router.get("/{invocation_id}", summary="Retrieve single MCP tool invocation record")
def get_mcp_invocation(invocation_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(McpToolInvocation, invocation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"McpToolInvocation not found: {invocation_id}")
    return _serialize_invocation(row)


@router.get("/{invocation_id}/replay-preview", summary="Build deterministic replay envelope for debugging a past MCP call")
def replay_invocation_preview(invocation_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(McpToolInvocation, invocation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"McpToolInvocation not found: {invocation_id}")
    return {
        "source_invocation_id": row.id,
        "endpoint": "/api/v2/mcp/invoke",
        "method": "POST",
        "body": {"tool_name": row.tool_name, "arguments": row.arguments_json or {}, "session_id": row.session_id},
        "previous_status": row.status,
        "previous_duration_ms": row.duration_ms,
        "safe_to_retry": row.status in ("error", "timeout") and not row.tool_name.endswith("_delete"),
    }


@router.patch("/{invocation_id}", summary="Annotate status or duration on an MCP invocation record")
def patch_mcp_invocation(invocation_id: str, payload: InvocationPatchBody, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(McpToolInvocation, invocation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"McpToolInvocation not found: {invocation_id}")
    if payload.status is not None:
        clean = payload.status.strip().lower()
        if clean not in INVOCATION_STATUSES:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid status: {clean}")
        row.status = clean
    if payload.result_summary_json is not None:
        row.result_summary_json = dict(payload.result_summary_json)
    if payload.duration_ms is not None:
        row.duration_ms = payload.duration_ms
    if payload.error_message is not None:
        row.error_message = payload.error_message
    db.commit()
    db.refresh(row)
    return _serialize_invocation(row)


@router.delete("/{invocation_id}", summary="Delete an MCP invocation record")
def delete_mcp_invocation(invocation_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(McpToolInvocation, invocation_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"McpToolInvocation not found: {invocation_id}")
    org_id = row.org_id
    tool_name = row.tool_name
    db.delete(row)
    _log_mcp_audit(db, org_id, "mcp.invocation_deleted", invocation_id, {"tool_name": tool_name})
    db.commit()
    return {"deleted": True, "id": invocation_id, "tool_name": tool_name}
