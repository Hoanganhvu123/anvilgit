"""Typed synchronous SDK resource for AnvilGit /api/v1/agent-flows Duo runner endpoints."""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, Literal

from ..pagination import Page
from .base import (
    BaseSyncResource,
    ExportArtifact,
    FilterBuilder,
    ValidationReport,
    coerce_float,
    coerce_int,
    compact_dict,
)

AgentFlowStage = Literal["issue", "plan", "worktree", "patch", "trail_gate", "merge_train", "completed"]
AgentFlowStatus = Literal["queued", "running", "paused", "completed", "failed", "rolled_back", "cancelled"]

FLOW_STAGE_ORDER: tuple[str, ...] = ("issue", "plan", "worktree", "patch", "trail_gate", "merge_train", "completed")
TERMINAL_FLOW_STATUSES: frozenset[str] = frozenset({"completed", "failed", "rolled_back", "cancelled"})

FLOW_STAGE_TRANSITIONS: dict[str, frozenset[str]] = {
    "issue": frozenset({"plan"}),
    "plan": frozenset({"worktree", "issue"}),
    "worktree": frozenset({"patch", "plan"}),
    "patch": frozenset({"trail_gate", "worktree"}),
    "trail_gate": frozenset({"merge_train", "patch"}),
    "merge_train": frozenset({"completed", "trail_gate"}),
    "completed": frozenset(),
}

FLOW_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelled", "failed"}),
    "running": frozenset({"paused", "completed", "failed", "rolled_back", "cancelled"}),
    "paused": frozenset({"running", "rolled_back", "cancelled", "failed"}),
    "completed": frozenset(),
    "failed": frozenset({"rolled_back", "queued"}),
    "rolled_back": frozenset({"queued"}),
    "cancelled": frozenset(),
}


@dataclass(slots=True)
class AgentFlowRunRecord:
    """Typed Duo-style autonomous flow execution matching map_agent_flow_run DTO."""

    id: str
    flow_code: str = ""
    repo_id: str = ""
    issue_id: str = ""
    trail_id: str = ""
    worktree_id: str = ""
    merge_train_car_id: str = ""
    flow_kind: str = "issue_to_merge_train"
    current_stage: str = "issue"
    status: str = "queued"
    branch_name: str = ""
    patch_diff: str = ""
    stage_history: list[dict[str, Any]] = field(default_factory=list)
    checkpoints: list[dict[str, Any]] = field(default_factory=list)
    max_budget_usd: float = 5.0
    spent_budget_usd: float = 0.0
    max_tokens: int = 200000
    tokens_used: int = 0
    max_steps: int = 24
    steps_executed: int = 0
    rollback_ref: str = ""
    error_summary: str = ""
    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_FLOW_STATUSES

    @property
    def stage_index(self) -> int:
        try:
            return FLOW_STAGE_ORDER.index(self.current_stage)
        except ValueError:
            return 0

    @property
    def stage_progress_pct(self) -> float:
        total = max(1, len(FLOW_STAGE_ORDER) - 1)
        return round((self.stage_index / total) * 100.0, 1)

    @property
    def budget_exhausted(self) -> bool:
        return (
            (self.max_budget_usd > 0 and self.spent_budget_usd >= self.max_budget_usd)
            or (self.max_tokens > 0 and self.tokens_used >= self.max_tokens)
            or self.steps_executed >= self.max_steps
        )

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> AgentFlowRunRecord:
        history_raw = data.get("stage_history_json")
        cp_raw = data.get("checkpoints_json")
        return cls(
            id=str(data.get("id") or ""),
            flow_code=str(data.get("flow_code") or ""),
            repo_id=str(data.get("repo_id") or ""),
            issue_id=str(data.get("issue_id") or ""),
            trail_id=str(data.get("trail_id") or ""),
            worktree_id=str(data.get("worktree_id") or ""),
            merge_train_car_id=str(data.get("merge_train_car_id") or ""),
            flow_kind=str(data.get("flow_kind") or "issue_to_merge_train"),
            current_stage=str(data.get("current_stage") or "issue"),
            status=str(data.get("status") or "queued"),
            branch_name=str(data.get("branch_name") or ""),
            patch_diff=str(data.get("patch_diff") or ""),
            stage_history=[dict(h) for h in history_raw if isinstance(h, Mapping)] if isinstance(history_raw, list) else [],
            checkpoints=[dict(c) for c in cp_raw if isinstance(c, Mapping)] if isinstance(cp_raw, list) else [],
            max_budget_usd=coerce_float(data.get("max_budget_usd"), 5.0),
            spent_budget_usd=coerce_float(data.get("spent_budget_usd"), 0.0),
            max_tokens=coerce_int(data.get("max_tokens"), 200000),
            tokens_used=coerce_int(data.get("tokens_used"), 0),
            max_steps=coerce_int(data.get("max_steps"), 24),
            steps_executed=coerce_int(data.get("steps_executed"), 0),
            rollback_ref=str(data.get("rollback_ref") or ""),
            error_summary=str(data.get("error_summary") or ""),
            raw=dict(data),
        )


@dataclass(slots=True)
class FlowBudgetEvaluation:
    """Decimal-accurate circuit-breaker status for flow USD, token, and step budgets."""

    within_limits: bool
    budget_pct: float
    token_pct: float
    step_pct: float
    remaining_usd: Decimal
    remaining_tokens: int
    remaining_steps: int
    breached_caps: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class FlowCheckpointEntry:
    """Serializable rollback checkpoint captured at a Duo flow stage boundary."""

    checkpoint_id: str
    stage: str
    status: str
    spent_budget_usd: float = 0.0
    tokens_used: int = 0
    steps_executed: int = 0
    rollback_ref: str = ""

    @classmethod
    def from_payload(cls, data: Mapping[str, Any]) -> FlowCheckpointEntry:
        return cls(
            checkpoint_id=str(data.get("checkpoint_id") or data.get("id") or ""),
            stage=str(data.get("stage") or "issue"),
            status=str(data.get("status") or "running"),
            spent_budget_usd=coerce_float(data.get("spent_budget_usd"), 0.0),
            tokens_used=coerce_int(data.get("tokens_used"), 0),
            steps_executed=coerce_int(data.get("steps_executed"), 0),
            rollback_ref=str(data.get("rollback_ref") or ""),
        )


def _pct_decimal(used: Decimal, limit: Decimal) -> float:
    if limit <= Decimal(0):
        return 0.0
    raw = (used * Decimal(100)) / limit
    return float(raw.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def can_advance_flow_stage(current_stage: str, target_stage: str) -> bool:
    """Validate whether Duo Agent Flow stage graph permits current -> target."""
    return current_stage == target_stage or target_stage in FLOW_STAGE_TRANSITIONS.get(current_stage, frozenset())


def evaluate_flow_budget_guard(
    flow: AgentFlowRunRecord,
    *,
    delta_usd: float = 0.0,
    delta_tokens: int = 0,
    delta_steps: int = 1,
    warn_ratio: float = 0.8,
) -> FlowBudgetEvaluation:
    """Evaluate projected budget, token, and step consumption using exact Decimal USD math."""
    spent = Decimal(str(max(0.0, flow.spent_budget_usd))) + Decimal(str(max(0.0, delta_usd)))
    cap_usd = Decimal(str(max(0.0, flow.max_budget_usd)))
    proj_tokens = max(0, flow.tokens_used) + max(0, int(delta_tokens))
    proj_steps = max(0, flow.steps_executed) + max(0, int(delta_steps))
    breached: list[str] = []
    warnings: list[str] = []
    if cap_usd > Decimal(0) and spent > cap_usd:
        breached.append("max_budget_usd")
    elif cap_usd > Decimal(0) and spent >= cap_usd * Decimal(str(warn_ratio)):
        warnings.append("budget_near_cap")
    if flow.max_tokens > 0 and proj_tokens > flow.max_tokens:
        breached.append("max_tokens")
    elif flow.max_tokens > 0 and proj_tokens >= int(flow.max_tokens * warn_ratio):
        warnings.append("tokens_near_cap")
    if proj_steps > flow.max_steps:
        breached.append("max_steps")
    elif proj_steps >= int(flow.max_steps * warn_ratio):
        warnings.append("steps_near_cap")
    rem_usd = max(Decimal("0.0000"), (cap_usd - spent).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP))
    return FlowBudgetEvaluation(
        within_limits=not breached,
        budget_pct=_pct_decimal(spent, cap_usd),
        token_pct=_pct_decimal(Decimal(proj_tokens), Decimal(flow.max_tokens)),
        step_pct=_pct_decimal(Decimal(proj_steps), Decimal(flow.max_steps)),
        remaining_usd=rem_usd,
        remaining_tokens=max(0, flow.max_tokens - proj_tokens),
        remaining_steps=max(0, flow.max_steps - proj_steps),
        breached_caps=breached,
        warnings=warnings,
    )


def summarize_patch_diff_stats(patch_diff: str) -> dict[str, int]:
    """Count added lines, removed lines, hunks, and touched files from a unified diff."""
    added = removed = hunks = files = 0
    for line in (patch_diff or "").splitlines():
        if line.startswith("+++ "):
            files += 1
        elif line.startswith("@@"):
            hunks += 1
        elif line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    return {"files_touched": files, "hunks": hunks, "lines_added": added, "lines_removed": removed, "total_churn": added + removed}


def compute_checkpoint_delta(older: FlowCheckpointEntry, newer: FlowCheckpointEntry) -> dict[str, Any]:
    """Compute incremental spend and step usage between two flow checkpoints."""
    usd_delta = Decimal(str(newer.spent_budget_usd)) - Decimal(str(older.spent_budget_usd))
    return {
        "from_stage": older.stage,
        "to_stage": newer.stage,
        "usd_delta": float(usd_delta.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
        "token_delta": newer.tokens_used - older.tokens_used,
        "step_delta": newer.steps_executed - older.steps_executed,
    }


def estimate_remaining_flow_capacity(flow: AgentFlowRunRecord) -> dict[str, Any]:
    """Estimate remaining stage hops and average per-stage budget envelope."""
    remaining_stages = max(0, (len(FLOW_STAGE_ORDER) - 1) - flow.stage_index)
    remaining_usd = max(Decimal(0), Decimal(str(flow.max_budget_usd)) - Decimal(str(flow.spent_budget_usd)))
    per_stage = (remaining_usd / Decimal(remaining_stages)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP) if remaining_stages > 0 else Decimal("0.0000")
    return {
        "remaining_stages": remaining_stages,
        "remaining_usd": float(remaining_usd.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
        "per_stage_allowance_usd": float(per_stage),
    }


def classify_flow_risk_level(flow: AgentFlowRunRecord) -> str:
    """Assign risk band based on budget pressure, patch churn, and error state."""
    diff_stats = summarize_patch_diff_stats(flow.patch_diff)
    if flow.status in {"failed", "rolled_back"} or flow.budget_exhausted:
        return "critical"
    eval_res = evaluate_flow_budget_guard(flow, delta_steps=0)
    if eval_res.warnings or diff_stats["total_churn"] > 400:
        return "high"
    if flow.current_stage in {"patch", "trail_gate", "merge_train"}:
        return "medium"
    return "low"


def aggregate_flow_telemetry_local(flows: Sequence[AgentFlowRunRecord]) -> dict[str, Any]:
    """Aggregate spend, token consumption, and completion ratios across flow runs."""
    by_status: Counter[str] = Counter()
    by_stage: Counter[str] = Counter()
    total_usd = Decimal("0.0000")
    total_tokens = total_steps = 0
    for flow in flows:
        by_status[flow.status] += 1
        by_stage[flow.current_stage] += 1
        total_usd += Decimal(str(max(0.0, flow.spent_budget_usd)))
        total_tokens += max(0, flow.tokens_used)
        total_steps += max(0, flow.steps_executed)
    total = len(flows)
    completed = by_status.get("completed", 0)
    rolled_back = by_status.get("rolled_back", 0)
    return {
        "total_runs": total,
        "completion_rate": round(completed / total, 4) if total else 0.0,
        "rollback_rate": round(rolled_back / total, 4) if total else 0.0,
        "total_spent_usd": float(total_usd.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
        "total_tokens": total_tokens,
        "total_steps": total_steps,
        "by_status": dict(by_status),
        "by_stage": dict(by_stage),
    }


def validate_flow_create_bounds(payload: Mapping[str, Any]) -> list[str]:
    """Validate Duo flow budget/token/step bounds against server constraints."""
    problems: list[str] = []
    if "max_budget_usd" in payload:
        budget = coerce_float(payload["max_budget_usd"], -1.0)
        if budget < 0.0 or budget > 500.0:
            problems.append("max_budget_usd must be within [0, 500]")
    if "max_tokens" in payload:
        tokens = coerce_int(payload["max_tokens"], -1)
        if tokens < 0 or tokens > 10_000_000:
            problems.append("max_tokens must be within [0, 10000000]")
    if "max_steps" in payload:
        steps = coerce_int(payload["max_steps"], 0)
        if steps < 1 or steps > 200:
            problems.append("max_steps must be within [1, 200]")
    if "current_stage" in payload and str(payload["current_stage"]) not in FLOW_STAGE_TRANSITIONS:
        problems.append(f"Unsupported current_stage: {payload['current_stage']!r}")
    return problems


def format_flow_timeline_markdown(flow: AgentFlowRunRecord) -> str:
    """Format a Markdown stage progression summary for operator reviews."""
    lines = [f"### {flow.flow_code or flow.id[:8]} ({flow.status})", f"- Stage: `{flow.current_stage}` ({flow.stage_progress_pct:.1f}%)"]
    lines.append(f"- Spend: `${flow.spent_budget_usd:.4f} / ${flow.max_budget_usd:.2f}` | Tokens: `{flow.tokens_used}/{flow.max_tokens}` | Steps: `{flow.steps_executed}/{flow.max_steps}`")
    for idx, entry in enumerate(flow.stage_history, start=1):
        lines.append(f"  {idx}. `{entry.get('stage', '?')}` — {entry.get('note', 'recorded')}")
    return "\n".join(lines)


class AgentFlowsResource(BaseSyncResource[AgentFlowRunRecord]):
    """Synchronous client for /api/v1/agent-flows lifecycle, budget guards, and rollbacks."""

    resource_path = "/api/v1/agent-flows"
    resource_name = "agent_flow_run"
    model_factory = staticmethod(AgentFlowRunRecord.from_payload)

    def list(
        self,
        *,
        page: int = 1,
        page_size: int = 50,
        repo_id: str | None = None,
        issue_id: str | None = None,
        trail_id: str | None = None,
        status: str | None = None,
        current_stage: str | None = None,
        query: str | None = None,
    ) -> Page[dict[str, Any]]:
        """List Duo agent flow runs filtered by repo, linked issue/trail, status, or stage."""
        safe_limit = max(1, min(200, int(page_size)))
        safe_page = max(1, int(page))
        params = (
            FilterBuilder()
            .eq("repo_id", repo_id)
            .eq("issue_id", issue_id)
            .eq("trail_id", trail_id)
            .eq("status", status)
            .eq("current_stage", current_stage)
            .eq("limit", safe_limit)
            .eq("offset", (safe_page - 1) * safe_limit)
            .search(query)
            .build()
        )
        return self._list_raw_page(page=page, page_size=page_size, params=params)

    def iter_all(self, *, page_size: int = 100, repo_id: str | None = None, status: str | None = None) -> list[AgentFlowRunRecord]:
        """Collect all matching Duo agent flows as typed AgentFlowRunRecord objects."""
        filters = compact_dict({"repo_id": repo_id, "status": status})
        return [AgentFlowRunRecord.from_payload(item) for item in self._iter_raw_all(page_size=page_size, params=filters)]

    def get(self, flow_id: str) -> dict[str, Any]:
        """Fetch raw agent flow run payload by UUID."""
        return self._expect_dict(self._get_item(flow_id))

    def get_typed(self, flow_id: str) -> AgentFlowRunRecord:
        """Fetch an agent flow decoded as AgentFlowRunRecord."""
        return AgentFlowRunRecord.from_payload(self.get(flow_id))

    def create(self, payload: Mapping[str, Any] | None = None, *, prevalidate: bool = True) -> dict[str, Any]:
        """Launch or enqueue a new Duo agent flow run (minimal {} allowed)."""
        body = dict(payload or {})
        if prevalidate:
            errors = validate_flow_create_bounds(body)
            if errors:
                raise ValueError("; ".join(errors))
        return self._expect_dict(self._post("", body=body))

    def update(self, flow_id: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        """Patch mutable flow parameters such as budgets, patch_diff, or rollback_ref."""
        return self._expect_dict(self._patch_item(flow_id, "", body=dict(changes)))

    def delete(self, flow_id: str) -> dict[str, Any]:
        """Delete an agent flow record by UUID."""
        return self._expect_dict(self._delete_item(flow_id))

    def stats(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Fetch aggregate flow execution KPIs."""
        return self._expect_dict(self._get("stats", params=compact_dict({"repo_id": repo_id})))

    def export(self, *, fmt: Literal["csv", "json", "jsonl"] = "csv", repo_id: str | None = None) -> ExportArtifact:
        """Download OWASP-safe CSV or JSON flow execution export."""
        return self._export_artifact("export", fmt=fmt, params=compact_dict({"format": fmt, "repo_id": repo_id}))

    def telemetry(self, *, repo_id: str | None = None) -> dict[str, Any]:
        """Retrieve server-side budget, token, and stage throughput telemetry."""
        return self._expect_dict(self._get("telemetry", params=compact_dict({"repo_id": repo_id})))

    def plan_preview(
        self,
        *,
        issue_id: str | None = None,
        repo_id: str | None = None,
        max_budget_usd: float = 5.0,
    ) -> dict[str, Any]:
        """Preview execution stages and projected budget plan without persisting a run."""
        params = compact_dict({"issue_id": issue_id, "repo_id": repo_id, "max_budget_usd": max_budget_usd})
        return self._expect_dict(self._get("plan-preview", params=params))

    def advance(
        self,
        flow_id: str,
        target_stage: AgentFlowStage,
        *,
        note: str = "",
        delta_usd: float = 0.0,
        delta_tokens: int = 0,
        patch_diff: str | None = None,
        worktree_id: str | None = None,
        trail_id: str | None = None,
        merge_train_car_id: str | None = None,
        min_gate_score: float = 70.0,
    ) -> dict[str, Any]:
        """Advance a Duo agent flow to the next stage with optional usage deltas and gate threshold."""
        body = compact_dict(
            {
                "target_stage": target_stage,
                "note": note,
                "delta_usd": delta_usd,
                "delta_tokens": delta_tokens,
                "patch_diff": patch_diff,
                "worktree_id": worktree_id,
                "trail_id": trail_id,
                "merge_train_car_id": merge_train_car_id,
                "min_gate_score": min_gate_score,
            }
        )
        return self._expect_dict(self._post_item(flow_id, "advance", body=body))

    def rollback(
        self,
        flow_id: str,
        *,
        reason: str = "Manual operator rollback",
        target_checkpoint_id: str | None = None,
    ) -> dict[str, Any]:
        """Roll back an agent flow to a prior checkpoint and release held resources."""
        body = compact_dict({"reason": reason, "target_checkpoint_id": target_checkpoint_id})
        return self._expect_dict(self._post_item(flow_id, "rollback", body=body))

    def record_usage(
        self,
        flow_id: str,
        *,
        delta_usd: float = 0.0,
        delta_tokens: int = 0,
        delta_steps: int = 1,
        auto_rollback_on_exceed: bool = False,
    ) -> dict[str, Any]:
        """Record incremental cost/token/step consumption on an active flow."""
        body = {
            "delta_usd": max(0.0, delta_usd),
            "delta_tokens": max(0, int(delta_tokens)),
            "delta_steps": max(0, int(delta_steps)),
            "auto_rollback_on_exceed": auto_rollback_on_exceed,
        }
        return self._expect_dict(self._post_item(flow_id, "usage", body=body))

    def budget(self, flow_id: str) -> dict[str, Any]:
        """Inspect live USD, token, and step utilization for a flow run."""
        return self._expect_dict(self._get_item(flow_id, "budget"))

    def checkpoints(self, flow_id: str) -> list[FlowCheckpointEntry]:
        """Fetch ordered rollback checkpoints captured during flow execution."""
        raw = self._get_item(flow_id, "checkpoints")
        rows = raw.get("checkpoints") or raw.get("items") or [] if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
        return [FlowCheckpointEntry.from_payload(entry) for entry in rows if isinstance(entry, Mapping)]

    def cancel(self, flow_id: str, *, reason: str = "Cancelled by operator") -> dict[str, Any]:
        """Cancel an active or queued agent flow run."""
        return self._expect_dict(self._post_item(flow_id, "cancel", body={"reason": reason}))

    def advance_with_budget_guard(
        self,
        flow_id: str,
        target_stage: AgentFlowStage,
        *,
        delta_usd: float = 0.0,
        delta_tokens: int = 0,
        note: str = "",
    ) -> ValidationReport:
        """Fetch current flow state, guard stage/budget invariants locally, and advance only when safe."""
        current = self.get_typed(flow_id)
        if not can_advance_flow_stage(current.current_stage, target_stage):
            return ValidationReport(valid=False, subject="agent_flow_advance", reasons=[f"illegal_stage:{current.current_stage}->{target_stage}"], raw=current.raw)
        guard = evaluate_flow_budget_guard(current, delta_usd=delta_usd, delta_tokens=delta_tokens, delta_steps=1)
        if not guard.within_limits:
            return ValidationReport(valid=False, subject="agent_flow_budget", reasons=guard.breached_caps, warnings=guard.warnings, raw=current.raw)
        updated = self.advance(flow_id, target_stage, note=note, delta_usd=delta_usd, delta_tokens=delta_tokens)
        return ValidationReport(valid=True, subject="agent_flow_advance", warnings=guard.warnings, raw=updated)


__all__ = [
    "FLOW_STAGE_ORDER",
    "FLOW_STAGE_TRANSITIONS",
    "FLOW_STATUS_TRANSITIONS",
    "TERMINAL_FLOW_STATUSES",
    "AgentFlowRunRecord",
    "AgentFlowStage",
    "AgentFlowStatus",
    "AgentFlowsResource",
    "FlowBudgetEvaluation",
    "FlowCheckpointEntry",
    "aggregate_flow_telemetry_local",
    "can_advance_flow_stage",
    "classify_flow_risk_level",
    "compute_checkpoint_delta",
    "estimate_remaining_flow_capacity",
    "evaluate_flow_budget_guard",
    "format_flow_timeline_markdown",
    "summarize_patch_diff_stats",
    "validate_flow_create_bounds",
]
