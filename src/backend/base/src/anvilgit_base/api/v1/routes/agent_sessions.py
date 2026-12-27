"""Agent session tracking, lifecycle FSM, cost analytics, and bulk operations router."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.exports import rows_to_csv_bytes, rows_to_jsonl_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import DEFAULT_PAGE_LIMIT, MAX_PAGE_LIMIT, paginate_query
from anvilgit_base.api.v1.mappers import record_chain_audit_entry
from anvilgit_base.db.models import AgentSession, AgentTrail, McpToolInvocation, MemoryEdge, Organization, Repository
from anvilgit_base.db.session import get_db

router = APIRouter(prefix="/agent-sessions", tags=["agent-sessions"])

SESSION_STATUSES: tuple[str, ...] = ("active", "completed", "failed", "aborted")
TERMINAL_STATUSES: frozenset[str] = frozenset({"completed", "aborted"})
SESSION_TRANSITIONS: dict[str, frozenset[str]] = {
    "active": frozenset({"completed", "failed", "aborted"}),
    "failed": frozenset({"active", "aborted"}),
    "completed": frozenset(),
    "aborted": frozenset(),
}
AGENT_KINDS: tuple[str, ...] = ("claude_code", "antigravity", "codex", "cursor", "custom_mcp", "ci_bot")
MODEL_PRICING_PER_1K: dict[str, float] = {
    "claude-opus-4-6": 0.0225,
    "claude-sonnet-4-6": 0.0085,
    "claude-haiku-4-5": 0.0024,
    "gemini-2.5-pro": 0.0070,
    "gemini-2.5-flash": 0.0012,
    "gpt-4o": 0.0065,
    "gpt-4.1": 0.0055,
    "o3": 0.0150,
}
DEFAULT_MODEL_RATE = 0.0060
TOOL_CALL_OVERHEAD_USD = 0.0015


class SessionCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = None
    repo_id: str | None = None
    agent_name: str = "agent-worker"
    agent_kind: str = "claude_code"
    model_name: str = "claude-sonnet-4-6"
    prompt_summary: str = ""
    status: Literal["active", "completed", "failed", "aborted"] = "active"
    token_count: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    tool_calls_count: int = Field(default=0, ge=0)
    trace_ref: str = ""
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime | None = None
    ended_at: datetime | None = None

    @model_validator(mode="after")
    def verify_explicit_bounds(self) -> SessionCreate:
        if "started_at" in self.model_fields_set and "ended_at" in self.model_fields_set:
            if self.started_at and self.ended_at and self.ended_at < self.started_at:
                raise ValueError("ended_at cannot precede started_at")
        if "cost_usd" in self.model_fields_set and self.cost_usd > 100_000:
            raise ValueError("cost_usd exceeds single-session guardrail of 100000 USD")
        return self


class SessionUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    agent_name: str | None = None
    agent_kind: str | None = None
    model_name: str | None = None
    prompt_summary: str | None = None
    status: Literal["active", "completed", "failed", "aborted"] | None = None
    token_count: int | None = Field(default=None, ge=0)
    cost_usd: float | None = Field(default=None, ge=0.0)
    tool_calls_count: int | None = Field(default=None, ge=0)
    trace_ref: str | None = None
    metadata_json: dict[str, Any] | None = None
    ended_at: datetime | None = None
    force_transition: bool = False

    @model_validator(mode="after")
    def check_update_cost(self) -> SessionUpdate:
        if "cost_usd" in self.model_fields_set and self.cost_usd is not None and self.cost_usd > 100_000:
            raise ValueError("cost_usd exceeds safety threshold")
        return self


class SessionTransitionPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    target_status: Literal["active", "completed", "failed", "aborted"]
    reason: str = ""
    final_token_count: int | None = Field(default=None, ge=0)
    final_cost_usd: float | None = Field(default=None, ge=0.0)
    force: bool = False


class SessionClosePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    summary: str = ""
    final_cost_usd: float | None = Field(default=None, ge=0.0)
    final_token_count: int | None = Field(default=None, ge=0)


class SessionUsageDelta(BaseModel):
    model_config = ConfigDict(extra="ignore")
    tokens_added: int = Field(default=0, ge=0)
    tool_calls_added: int = Field(default=0, ge=0)
    cost_added_usd: float | None = Field(default=None, ge=0.0)
    auto_price: bool = True
    trace_note: str = ""


class SessionBulkClosePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    session_ids: list[str] = Field(default_factory=list)
    target_status: Literal["completed", "failed", "aborted"] = "completed"
    reason: str = "bulk lifecycle closure"
    dry_run: bool = False
    force: bool = False


class BudgetEstimatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    model_name: str = "claude-sonnet-4-6"
    avg_tokens_per_session: int = Field(default=42_000, ge=0)
    avg_tool_calls_per_session: int = Field(default=16, ge=0)
    sessions_per_day: int = Field(default=25, ge=1)
    monthly_budget_usd: float = Field(default=2500.0, gt=0.0)
    days_in_period: int = Field(default=30, ge=1, le=366)


class SessionValidatePayload(BaseModel):
    model_config = ConfigDict(extra="ignore")
    current_status: str = "active"
    next_status: str = "completed"
    model_name: str = ""
    token_count: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0.0)
    tool_calls_count: int = Field(default=0, ge=0)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _coerce_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _compute_model_rate(model_name: str) -> float:
    lowered = (model_name or "").strip().lower()
    if lowered in MODEL_PRICING_PER_1K:
        return MODEL_PRICING_PER_1K[lowered]
    for prefix, rate in MODEL_PRICING_PER_1K.items():
        if lowered.startswith(prefix) or prefix in lowered:
            return rate
    return DEFAULT_MODEL_RATE


def _estimate_burn_cost(model_name: str, tokens: int, tool_calls: int) -> float:
    rate = _compute_model_rate(model_name)
    return round((max(0, tokens) / 1000.0) * rate + max(0, tool_calls) * TOOL_CALL_OVERHEAD_USD, 6)


def _session_duration_sec(row: AgentSession) -> float:
    start = _coerce_utc(row.started_at)
    if start is None:
        return 0.0
    end = _coerce_utc(row.ended_at) or _utc_now()
    return round(max(0.0, (end - start).total_seconds()), 2)


def _format_session_dto(row: AgentSession, *, include_metrics: bool = False) -> dict[str, Any]:
    duration_s = _session_duration_sec(row)
    payload: dict[str, Any] = {
        "id": row.id,
        "org_id": row.org_id,
        "repo_id": row.repo_id,
        "agent_name": row.agent_name,
        "agent_kind": row.agent_kind,
        "model_name": row.model_name,
        "prompt_summary": row.prompt_summary,
        "status": row.status,
        "token_count": row.token_count,
        "cost_usd": round(float(row.cost_usd), 6),
        "tool_calls_count": row.tool_calls_count,
        "trace_ref": row.trace_ref,
        "metadata_json": row.metadata_json or {},
        "started_at": row.started_at.isoformat() if row.started_at else None,
        "ended_at": row.ended_at.isoformat() if row.ended_at else None,
        "duration_seconds": duration_s,
    }
    if include_metrics:
        est = _estimate_burn_cost(row.model_name, row.token_count, row.tool_calls_count)
        mins = max(duration_s / 60.0, 1.0 / 60.0)
        payload.update({
            "estimated_cost_usd": est,
            "cost_variance_usd": round(float(row.cost_usd) - est, 6),
            "tokens_per_minute": round(row.token_count / mins, 2),
            "tokens_per_tool_call": round(row.token_count / max(1, row.tool_calls_count), 2),
        })
    return payload


def _lookup_session_parents(db: Session, org_id: str | None, repo_id: str | None) -> tuple[Organization, Repository]:
    repo = db.get(Repository, repo_id) if repo_id else None
    if repo_id and repo is None:
        raise HTTPException(status_code=404, detail=f"Repository '{repo_id}' not found")
    org = db.get(Organization, org_id) if org_id else None
    if org_id and org is None:
        raise HTTPException(status_code=404, detail=f"Organization '{org_id}' not found")
    if repo is None:
        stmt = select(Repository).order_by(Repository.created_at.asc())
        repo = db.execute(stmt.where(Repository.org_id == org.id) if org else stmt).scalars().first()
    if repo is None:
        raise HTTPException(status_code=404, detail="No repository available to attach agent session")
    if org is None:
        org = db.get(Organization, repo.org_id) or db.execute(select(Organization)).scalars().first()
    if org is None:
        raise HTTPException(status_code=404, detail="No organization available for agent session")
    if org_id and repo_id and repo.org_id != org.id:
        raise HTTPException(status_code=409, detail="Repository does not belong to the supplied organization")
    return org, repo


def _apply_session_transition(row: AgentSession, target_status: str, *, force: bool = False) -> tuple[str, bool]:
    current = row.status
    if current == target_status:
        return current, False
    allowed = SESSION_TRANSITIONS.get(current, frozenset())
    if target_status not in allowed and not force:
        raise HTTPException(
            status_code=409,
            detail={"error": "invalid_session_transition", "from_status": current, "to_status": target_status, "allowed_targets": sorted(allowed)},
        )
    row.status = target_status
    if target_status in TERMINAL_STATUSES:
        row.ended_at = _utc_now()
    elif target_status == "active" and current == "failed":
        row.ended_at = None
    return current, True


@router.get("/enums")
def get_session_enums() -> dict[str, Any]:
    return {
        "statuses": list(SESSION_STATUSES),
        "terminal_statuses": sorted(TERMINAL_STATUSES),
        "transitions": {k: sorted(v) for k, v in SESSION_TRANSITIONS.items()},
        "agent_kinds": list(AGENT_KINDS),
        "model_rates_per_1k_usd": MODEL_PRICING_PER_1K,
        "default_rate_per_1k_usd": DEFAULT_MODEL_RATE,
        "tool_call_overhead_usd": TOOL_CALL_OVERHEAD_USD,
    }


@router.get("/stats")
def get_session_stats(org_id: str | None = None, repo_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(AgentSession)
    if org_id:
        stmt = stmt.where(AgentSession.org_id == org_id)
    if repo_id:
        stmt = stmt.where(AgentSession.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    by_status = {st: 0 for st in SESSION_STATUSES}
    by_kind: dict[str, int] = defaultdict(int)
    total_tokens, total_cost, total_tools = 0, 0.0, 0
    durations: list[float] = []
    for item in rows:
        by_status[item.status] = by_status.get(item.status, 0) + 1
        by_kind[item.agent_kind] += 1
        total_tokens += item.token_count
        total_cost += float(item.cost_usd)
        total_tools += item.tool_calls_count
        durations.append(_session_duration_sec(item))
    return {
        "total_sessions": len(rows),
        "by_status": by_status,
        "by_agent_kind": dict(sorted(by_kind.items())),
        "total_tokens": total_tokens,
        "total_cost_usd": round(total_cost, 6),
        "total_tool_calls": total_tools,
        "avg_tokens_per_session": round(total_tokens / len(rows), 2) if rows else 0.0,
        "avg_cost_usd": round(total_cost / len(rows), 6) if rows else 0.0,
        "avg_duration_seconds": round(sum(durations) / len(durations), 2) if durations else 0.0,
    }


@router.get("/summary")
def get_session_summary(org_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(AgentSession).where(AgentSession.org_id == org_id) if org_id else select(AgentSession)
    rows = list(db.execute(stmt).scalars().all())
    active_c = sum(1 for r in rows if r.status == "active")
    done_c = sum(1 for r in rows if r.status == "completed")
    fail_c = sum(1 for r in rows if r.status == "failed")
    abort_c = sum(1 for r in rows if r.status == "aborted")
    model_spend: dict[str, float] = defaultdict(float)
    for r in rows:
        model_spend[r.model_name or "unknown"] += float(r.cost_usd)
    top_model = max(model_spend.items(), key=lambda kv: kv[1])[0] if model_spend else None
    denom = max(1, done_c + fail_c + abort_c)
    return {
        "total": len(rows),
        "active": active_c,
        "completed": done_c,
        "failed": fail_c,
        "aborted": abort_c,
        "completion_rate_pct": round((done_c / denom) * 100.0, 2) if rows else 0.0,
        "top_spend_model": top_model,
        "top_model_spend_usd": round(model_spend[top_model], 6) if top_model else 0.0,
        "tokens_per_tool_call": round(sum(r.token_count for r in rows) / max(1, sum(r.tool_calls_count for r in rows)), 2) if rows else 0.0,
    }


@router.get("/analytics/tokens")
def get_token_analytics(org_id: str | None = None, repo_id: str | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    stmt = select(AgentSession)
    if org_id:
        stmt = stmt.where(AgentSession.org_id == org_id)
    if repo_id:
        stmt = stmt.where(AgentSession.repo_id == repo_id)
    rows = list(db.execute(stmt).scalars().all())
    by_model: dict[str, dict[str, Any]] = {}
    by_agent: dict[str, dict[str, Any]] = {}
    by_repo: dict[str, dict[str, Any]] = {}
    for s in rows:
        mb = by_model.setdefault(s.model_name or "unspecified", {"sessions": 0, "tokens": 0, "cost_usd": 0.0, "tool_calls": 0, "estimated_usd": 0.0})
        mb["sessions"] += 1
        mb["tokens"] += s.token_count
        mb["cost_usd"] = round(mb["cost_usd"] + float(s.cost_usd), 6)
        mb["tool_calls"] += s.tool_calls_count
        mb["estimated_usd"] = round(mb["estimated_usd"] + _estimate_burn_cost(s.model_name, s.token_count, s.tool_calls_count), 6)
        ab = by_agent.setdefault(s.agent_name, {"sessions": 0, "tokens": 0, "cost_usd": 0.0, "tool_calls": 0})
        ab["sessions"] += 1
        ab["tokens"] += s.token_count
        ab["cost_usd"] = round(ab["cost_usd"] + float(s.cost_usd), 6)
        ab["tool_calls"] += s.tool_calls_count
        rb = by_repo.setdefault(s.repo_id, {"sessions": 0, "tokens": 0, "cost_usd": 0.0})
        rb["sessions"] += 1
        rb["tokens"] += s.token_count
        rb["cost_usd"] = round(rb["cost_usd"] + float(s.cost_usd), 6)
    return {"sample_size": len(rows), "by_model": by_model, "by_agent": by_agent, "by_repo": by_repo}


@router.post("/budget-estimate")
def estimate_budget_burn(body: BudgetEstimatePayload) -> dict[str, Any]:
    per_session = _estimate_burn_cost(body.model_name, body.avg_tokens_per_session, body.avg_tool_calls_per_session)
    daily_burn = round(per_session * body.sessions_per_day, 4)
    period_burn = round(daily_burn * body.days_in_period, 2)
    runway_days = round(body.monthly_budget_usd / daily_burn, 2) if daily_burn > 0 else 9999.0
    return {
        "model_name": body.model_name,
        "effective_rate_per_1k_usd": _compute_model_rate(body.model_name),
        "estimated_cost_per_session_usd": per_session,
        "daily_burn_usd": daily_burn,
        "projected_period_burn_usd": period_burn,
        "monthly_budget_usd": body.monthly_budget_usd,
        "budget_headroom_usd": round(body.monthly_budget_usd - period_burn, 2),
        "utilization_pct": round((period_burn / body.monthly_budget_usd) * 100.0, 2),
        "runway_days": runway_days,
        "over_budget": period_burn > body.monthly_budget_usd,
    }


@router.get("/by-trace/{trace_ref:path}")
def lookup_by_trace_ref(trace_ref: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    cleaned = trace_ref.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="trace_ref must not be empty")
    matches = list(db.execute(select(AgentSession).where(AgentSession.trace_ref == cleaned)).scalars().all())
    if not matches:
        matches = list(db.execute(select(AgentSession).where(AgentSession.trace_ref.ilike(f"%{cleaned}%"))).scalars().all())
    if not matches:
        raise HTTPException(status_code=404, detail=f"No agent session found for trace_ref '{cleaned}'")
    enriched: list[dict[str, Any]] = []
    for item in matches:
        dto = _format_session_dto(item, include_metrics=True)
        dto["linked_trails_count"] = int(db.execute(select(func.count()).select_from(AgentTrail).where(AgentTrail.session_id == item.id)).scalar_one() or 0)
        dto["linked_edges_count"] = int(db.execute(select(func.count()).select_from(MemoryEdge).where(MemoryEdge.session_id == item.id)).scalar_one() or 0)
        enriched.append(dto)
    return {"trace_ref": cleaned, "count": len(enriched), "items": enriched}


@router.post("/validate")
def validate_session_payload(body: SessionValidatePayload) -> dict[str, Any]:
    issues: list[str] = []
    if body.current_status not in SESSION_STATUSES:
        issues.append(f"unknown current_status '{body.current_status}'")
    if body.next_status not in SESSION_STATUSES:
        issues.append(f"unknown next_status '{body.next_status}'")
    allowed = SESSION_TRANSITIONS.get(body.current_status, frozenset())
    can_move = body.current_status == body.next_status or body.next_status in allowed
    if not can_move:
        issues.append(f"transition {body.current_status} -> {body.next_status} is disallowed")
    estimated = _estimate_burn_cost(body.model_name, body.token_count, body.tool_calls_count)
    drift_ratio = abs(body.cost_usd - estimated) / max(estimated, 0.01) if (body.token_count > 0 or body.cost_usd > 0) else 0.0
    warnings: list[str] = []
    if drift_ratio > 0.75 and body.token_count > 1000:
        warnings.append(f"reported cost ({body.cost_usd}) diverges from model estimate ({estimated})")
    if body.model_name and body.model_name.lower() not in MODEL_PRICING_PER_1K:
        warnings.append(f"model '{body.model_name}' uses default fallback pricing")
    return {
        "valid": not issues,
        "can_transition": can_move,
        "allowed_next_statuses": sorted(allowed),
        "estimated_cost_usd": estimated,
        "cost_drift_ratio": round(drift_ratio, 3),
        "issues": issues,
        "warnings": warnings,
    }


@router.post("/bulk-close")
def bulk_close_sessions(body: SessionBulkClosePayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    if not body.session_ids:
        return {"dry_run": body.dry_run, "requested": 0, "updated": 0, "skipped": 0, "results": []}
    results: list[dict[str, Any]] = []
    updated, skipped = 0, 0
    audit_orgs: dict[str, list[str]] = defaultdict(list)
    for sid in body.session_ids:
        row = db.get(AgentSession, sid)
        if row is None:
            results.append({"id": sid, "outcome": "not_found"})
            skipped += 1
            continue
        prev = row.status
        allowed = SESSION_TRANSITIONS.get(prev, frozenset())
        if prev == body.target_status:
            results.append({"id": sid, "outcome": "already_in_status", "status": prev})
            skipped += 1
            continue
        if body.target_status not in allowed and not body.force:
            results.append({"id": sid, "outcome": "blocked_by_fsm", "from_status": prev, "to_status": body.target_status})
            skipped += 1
            continue
        if not body.dry_run:
            _apply_session_transition(row, body.target_status, force=body.force)
            meta = dict(row.metadata_json or {})
            meta["bulk_close_reason"] = body.reason
            row.metadata_json = meta
            audit_orgs[row.org_id].append(row.id)
        updated += 1
        results.append({"id": sid, "outcome": "would_update" if body.dry_run else "updated", "from_status": prev, "to_status": body.target_status})
    if not body.dry_run and updated > 0:
        for oid, sids in audit_orgs.items():
            record_chain_audit_entry(db, org_id=oid, action="agent_session.bulk_close", resource_type="agent_session", resource_id=sids[0], actor_label="agent-sessions-api", payload={"session_ids": sids, "target_status": body.target_status})
        db.commit()
    return {"dry_run": body.dry_run, "requested": len(body.session_ids), "updated": updated, "skipped": skipped, "results": results}


def _collect_export_rows(db: Session, org_id: str | None, repo_id: str | None, status_filter: str | None) -> list[dict[str, Any]]:
    stmt = select(AgentSession).order_by(AgentSession.started_at.desc())
    if org_id:
        stmt = stmt.where(AgentSession.org_id == org_id)
    if repo_id:
        stmt = stmt.where(AgentSession.repo_id == repo_id)
    if status_filter:
        stmt = stmt.where(AgentSession.status == status_filter)
    return [_format_session_dto(row, include_metrics=True) for row in db.execute(stmt).scalars().all()]


@router.get("/export/csv")
def export_sessions_csv(
    org_id: str | None = None,
    repo_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> Response:
    export_rows = _collect_export_rows(db, org_id, repo_id, status_filter)
    cols = ("id", "org_id", "repo_id", "agent_name", "agent_kind", "model_name", "status", "token_count", "cost_usd", "estimated_cost_usd", "tool_calls_count", "duration_seconds", "trace_ref", "started_at", "ended_at")
    fname = sanitize_export_filename("agent_sessions_export", default_ext=".csv")
    return Response(content=rows_to_csv_bytes(export_rows, fieldnames=cols), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})


@router.get("/export/json")
def export_sessions_json(
    org_id: str | None = None,
    repo_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    rows = _collect_export_rows(db, org_id, repo_id, status_filter)
    return {"format": "json", "count": len(rows), "items": rows}


@router.get("/export", response_model=None)
def export_sessions(
    fmt: Literal["csv", "json", "jsonl"] = Query(default="csv", alias="format"),
    org_id: str | None = None,
    repo_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> Response | dict[str, Any]:
    if fmt == "csv":
        return export_sessions_csv(org_id=org_id, repo_id=repo_id, status_filter=status_filter, db=db)
    if fmt == "jsonl":
        rows = _collect_export_rows(db, org_id, repo_id, status_filter)
        fname = sanitize_export_filename("agent_sessions_export", default_ext=".jsonl")
        return Response(content=rows_to_jsonl_bytes(rows), media_type="application/x-ndjson; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{fname}"'})
    return export_sessions_json(org_id=org_id, repo_id=repo_id, status_filter=status_filter, db=db)


@router.get("")
def list_sessions(
    org_id: str | None = None,
    repo_id: str | None = None,
    agent_name: str | None = None,
    agent_kind: str | None = None,
    model_name: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    min_cost: float | None = Query(default=None, ge=0.0),
    max_tokens: int | None = Query(default=None, ge=0),
    q: str | None = None,
    sort_by: Literal["started_at", "cost_usd", "token_count", "tool_calls_count", "status"] = "started_at",
    sort_dir: Literal["asc", "desc"] = "desc",
    limit: int = Query(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    stmt = select(AgentSession)
    if org_id:
        stmt = stmt.where(AgentSession.org_id == org_id)
    if repo_id:
        stmt = stmt.where(AgentSession.repo_id == repo_id)
    if agent_name:
        stmt = stmt.where(AgentSession.agent_name == agent_name)
    if agent_kind:
        stmt = stmt.where(AgentSession.agent_kind == agent_kind)
    if model_name:
        stmt = stmt.where(AgentSession.model_name == model_name)
    if status_filter:
        stmt = stmt.where(AgentSession.status == status_filter)
    if min_cost is not None:
        stmt = stmt.where(AgentSession.cost_usd >= min_cost)
    if max_tokens is not None:
        stmt = stmt.where(AgentSession.token_count <= max_tokens)
    if q:
        needle = f"%{q.strip()}%"
        stmt = stmt.where(or_(AgentSession.agent_name.ilike(needle), AgentSession.prompt_summary.ilike(needle), AgentSession.trace_ref.ilike(needle)))
    col_map = {"started_at": AgentSession.started_at, "cost_usd": AgentSession.cost_usd, "token_count": AgentSession.token_count, "tool_calls_count": AgentSession.tool_calls_count, "status": AgentSession.status}
    stmt = stmt.order_by(asc(col_map[sort_by]) if sort_dir == "asc" else desc(col_map[sort_by]))
    return paginate_query(db, stmt, limit=limit, offset=offset).to_dict(serializer=_format_session_dto)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_session(body: SessionCreate, db: Session = Depends(get_db)) -> dict[str, Any]:
    org, repo = _lookup_session_parents(db, body.org_id, body.repo_id)
    started = _coerce_utc(body.started_at) or _utc_now()
    ended = _coerce_utc(body.ended_at) or (_utc_now() if body.status in TERMINAL_STATUSES else None)
    computed_cost = body.cost_usd
    if "cost_usd" not in body.model_fields_set and body.token_count > 0:
        computed_cost = _estimate_burn_cost(body.model_name, body.token_count, body.tool_calls_count)
    entity = AgentSession(
        org_id=org.id,
        repo_id=repo.id,
        agent_name=body.agent_name,
        agent_kind=body.agent_kind,
        model_name=body.model_name,
        prompt_summary=body.prompt_summary,
        status=body.status,
        token_count=body.token_count,
        cost_usd=computed_cost,
        tool_calls_count=body.tool_calls_count,
        trace_ref=body.trace_ref or f"trace://anvil/{uuid.uuid4().hex[:12]}",
        metadata_json=dict(body.metadata_json),
        started_at=started,
        ended_at=ended,
    )
    db.add(entity)
    try:
        db.flush()
        record_chain_audit_entry(db, org_id=org.id, action="agent_session.create", resource_type="agent_session", resource_id=entity.id, actor_label="agent-sessions-api", payload={"repo_id": repo.id, "agent_name": entity.agent_name, "status": entity.status})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"Session conflict: {exc.orig}") from exc
    db.refresh(entity)
    return _format_session_dto(entity, include_metrics=True)


@router.get("/{session_id}")
def get_session(session_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AgentSession, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"AgentSession '{session_id}' not found")
    data = _format_session_dto(row, include_metrics=True)
    data["linked_trails_count"] = int(db.execute(select(func.count()).select_from(AgentTrail).where(AgentTrail.session_id == row.id)).scalar_one() or 0)
    data["linked_edges_count"] = int(db.execute(select(func.count()).select_from(MemoryEdge).where(MemoryEdge.session_id == row.id)).scalar_one() or 0)
    data["mcp_invocations_count"] = int(db.execute(select(func.count()).select_from(McpToolInvocation).where(McpToolInvocation.session_id == row.id)).scalar_one() or 0)
    return data


@router.patch("/{session_id}")
def update_session(session_id: str, body: SessionUpdate, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AgentSession, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"AgentSession '{session_id}' not found")
    fset = body.model_fields_set
    for attr in ("agent_name", "agent_kind", "model_name", "prompt_summary", "token_count", "cost_usd", "tool_calls_count", "trace_ref"):
        if attr in fset and getattr(body, attr) is not None:
            setattr(row, attr, getattr(body, attr))
    if "metadata_json" in fset and body.metadata_json is not None:
        row.metadata_json = dict(body.metadata_json)
    if "ended_at" in fset:
        row.ended_at = _coerce_utc(body.ended_at)
    if "status" in fset and body.status is not None:
        _apply_session_transition(row, body.status, force=body.force_transition)
    try:
        record_chain_audit_entry(db, org_id=row.org_id, action="agent_session.update", resource_type="agent_session", resource_id=row.id, actor_label="agent-sessions-api", payload={"fields": sorted(fset), "status": row.status})
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"Unable to update session: {exc.orig}") from exc
    db.refresh(row)
    return _format_session_dto(row, include_metrics=True)


@router.delete("/{session_id}")
def delete_session(session_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AgentSession, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"AgentSession '{session_id}' not found")
    org_id, agent_name, cost_val = row.org_id, row.agent_name, round(float(row.cost_usd), 6)
    detached_trails = int(db.execute(select(func.count()).select_from(AgentTrail).where(AgentTrail.session_id == session_id)).scalar_one() or 0)
    db.delete(row)
    record_chain_audit_entry(db, org_id=org_id, action="agent_session.delete", resource_type="agent_session", resource_id=session_id, actor_label="agent-sessions-api", payload={"agent_name": agent_name, "cost_usd": cost_val})
    db.commit()
    return {"deleted": True, "id": session_id, "agent_name": agent_name, "detached_trails": detached_trails}


@router.post("/{session_id}/transition")
def transition_session(session_id: str, body: SessionTransitionPayload, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AgentSession, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"AgentSession '{session_id}' not found")
    if body.final_token_count is not None:
        row.token_count = body.final_token_count
    if body.final_cost_usd is not None:
        row.cost_usd = body.final_cost_usd
    previous, changed = _apply_session_transition(row, body.target_status, force=body.force)
    if body.reason:
        meta = dict(row.metadata_json or {})
        meta["last_transition_reason"] = body.reason
        row.metadata_json = meta
    record_chain_audit_entry(db, org_id=row.org_id, action="agent_session.transition", resource_type="agent_session", resource_id=row.id, actor_label="agent-sessions-api", payload={"from": previous, "to": row.status, "changed": changed, "reason": body.reason})
    db.commit()
    db.refresh(row)
    return {"changed": changed, "previous_status": previous, "session": _format_session_dto(row, include_metrics=True)}


@router.post("/{session_id}/close")
def close_session(session_id: str, body: SessionClosePayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    payload = body or SessionClosePayload()
    return transition_session(session_id, SessionTransitionPayload(target_status="completed", reason=payload.summary or "session closed", final_token_count=payload.final_token_count, final_cost_usd=payload.final_cost_usd), db)


@router.post("/{session_id}/abort")
def abort_session(session_id: str, body: SessionClosePayload | None = None, db: Session = Depends(get_db)) -> dict[str, Any]:
    payload = body or SessionClosePayload()
    return transition_session(session_id, SessionTransitionPayload(target_status="aborted", reason=payload.summary or "session aborted by operator", final_token_count=payload.final_token_count, final_cost_usd=payload.final_cost_usd), db)


@router.post("/{session_id}/record-usage")
def record_session_usage(session_id: str, body: SessionUsageDelta, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AgentSession, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"AgentSession '{session_id}' not found")
    if row.status in TERMINAL_STATUSES:
        raise HTTPException(status_code=409, detail=f"Cannot record usage on terminal session in status '{row.status}'")
    delta_cost = body.cost_added_usd if body.cost_added_usd is not None else (_estimate_burn_cost(row.model_name, body.tokens_added, body.tool_calls_added) if body.auto_price else 0.0)
    row.token_count += body.tokens_added
    row.tool_calls_count += body.tool_calls_added
    row.cost_usd = round(float(row.cost_usd) + float(delta_cost), 6)
    if body.trace_note:
        meta = dict(row.metadata_json or {})
        meta["last_usage_note"] = body.trace_note
        row.metadata_json = meta
    record_chain_audit_entry(db, org_id=row.org_id, action="agent_session.usage_recorded", resource_type="agent_session", resource_id=row.id, actor_label="agent-sessions-api", payload={"tokens_added": body.tokens_added, "tool_calls_added": body.tool_calls_added, "cost_added_usd": delta_cost})
    db.commit()
    db.refresh(row)
    return {"cost_added_usd": delta_cost, "session": _format_session_dto(row, include_metrics=True)}


@router.get("/{session_id}/velocity")
def get_session_velocity(session_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AgentSession, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"AgentSession '{session_id}' not found")
    secs = _session_duration_sec(row)
    mins = max(secs / 60.0, 0.05)
    est = _estimate_burn_cost(row.model_name, row.token_count, row.tool_calls_count)
    efficiency = round(min(100.0, (est / max(float(row.cost_usd), 0.0001)) * 100.0), 2) if row.cost_usd > 0 else 100.0
    return {
        "session_id": row.id,
        "status": row.status,
        "duration_seconds": secs,
        "tokens_per_minute": round(row.token_count / mins, 2),
        "tool_calls_per_minute": round(row.tool_calls_count / mins, 3),
        "usd_per_tool_call": round(float(row.cost_usd) / max(1, row.tool_calls_count), 6),
        "usd_per_1k_tokens": round((float(row.cost_usd) / max(1, row.token_count)) * 1000.0, 6),
        "budget_efficiency_score": efficiency,
    }


@router.get("/{session_id}/artifacts")
def get_session_artifacts(session_id: str, db: Session = Depends(get_db)) -> dict[str, Any]:
    row = db.get(AgentSession, session_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"AgentSession '{session_id}' not found")
    trails = list(db.execute(select(AgentTrail).where(AgentTrail.session_id == row.id)).scalars().all())
    edges = list(db.execute(select(MemoryEdge).where(MemoryEdge.session_id == row.id)).scalars().all())
    invocations = int(db.execute(select(func.count()).select_from(McpToolInvocation).where(McpToolInvocation.session_id == row.id)).scalar_one() or 0)
    return {
        "session_id": row.id,
        "trails": [{"id": t.id, "trail_code": t.trail_code, "status": t.status, "gate_decision": t.gate_decision, "eval_score": t.eval_score} for t in trails],
        "memory_edges": [{"id": e.id, "source": f"{e.source_type}:{e.source_id}", "relation": e.relation, "target": f"{e.target_type}:{e.target_id}", "weight": e.weight} for e in edges],
        "mcp_invocations_count": invocations,
    }
