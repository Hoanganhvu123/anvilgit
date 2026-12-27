"""GitLab Duo-style Agent Flow runner (issue -> plan -> worktree -> patch -> trail_gate -> merge_train) with budget caps & rollback."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy.orm import Session

from anvilgit_base.api.utils.engines.trail_gate_engine import evaluate_trail_diff
from anvilgit_base.db.models import AgentFlowRun, AgentTrail, IssueItem, MergeTrainCar, Worktree

FLOW_STAGE_ORDER: tuple[str, ...] = (
    "issue",
    "plan",
    "worktree",
    "patch",
    "trail_gate",
    "merge_train",
    "completed",
)

STAGE_TRANSITIONS: dict[str, frozenset[str]] = {
    "issue": frozenset({"plan"}),
    "plan": frozenset({"worktree"}),
    "worktree": frozenset({"patch"}),
    "patch": frozenset({"trail_gate"}),
    "trail_gate": frozenset({"merge_train", "patch"}),
    "merge_train": frozenset({"completed"}),
    "completed": frozenset(),
}

FLOW_STATUS_FSM: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "cancelled", "failed"}),
    "running": frozenset({"paused", "completed", "failed", "rolled_back", "cancelled"}),
    "paused": frozenset({"running", "rolled_back", "cancelled", "failed"}),
    "completed": frozenset(),
    "failed": frozenset({"rolled_back", "queued"}),
    "rolled_back": frozenset({"queued"}),
    "cancelled": frozenset({"queued"}),
}

BUDGET_WARN_RATIO = Decimal("0.80")
PATH_GLOB_HINT_RE = re.compile(r"(?:src|tests|docs|migrations)/[A-Za-z0-9_./-]+")


class AgentFlowStateError(ValueError):
    """Raised when an AgentFlowRun transition or precondition is violated."""


class AgentFlowBudgetExceededError(RuntimeError):
    """Raised when an AgentFlowRun breaches max_budget_usd, max_tokens, or max_steps."""


@dataclass(frozen=True)
class BudgetSnapshot:
    """Exact Decimal consumption snapshot and circuit-breaker verdict."""

    max_budget_usd: float
    spent_budget_usd: float
    budget_utilization_pct: float
    max_tokens: int
    tokens_used: int
    token_utilization_pct: float
    max_steps: int
    steps_executed: int
    step_utilization_pct: float
    warning: bool
    exceeded: bool
    breached_caps: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FlowStagePlan:
    """Deterministic multi-stage plan derived from an IssueItem specification."""

    issue_code: str
    branch_name: str
    declared_globs: list[str]
    steps: list[dict[str, Any]]
    estimated_tokens: int
    estimated_cost_usd: float
    risk_tier: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class FlowExecutionOutcome:
    """Result envelope emitted after advancing, pausing, or rolling back a flow."""

    flow_code: str
    previous_stage: str
    current_stage: str
    status: str
    budget: BudgetSnapshot
    checkpoint_id: str | None
    gate_verdict: str | None
    message: str
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "flow_code": self.flow_code,
            "previous_stage": self.previous_stage,
            "current_stage": self.current_stage,
            "status": self.status,
            "budget": self.budget.to_dict(),
            "checkpoint_id": self.checkpoint_id,
            "gate_verdict": self.gate_verdict,
            "message": self.message,
            "warnings": self.warnings,
        }


def _d2(value: Decimal | float | int) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _d4(value: Decimal | float | int) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _pct(used: Decimal, cap: Decimal) -> float:
    if cap <= Decimal("0"):
        return 100.0 if used > Decimal("0") else 0.0
    return float(((used * Decimal("100")) / cap).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def evaluate_budget_caps(
    *,
    max_budget_usd: float,
    spent_budget_usd: float,
    max_tokens: int,
    tokens_used: int,
    max_steps: int,
    steps_executed: int,
) -> BudgetSnapshot:
    """Compute exact Decimal utilization and trip flags across USD, token, and step caps."""
    max_b = _d4(max_budget_usd)
    spent_b = _d4(spent_budget_usd)
    max_t = Decimal(max(0, int(max_tokens)))
    used_t = Decimal(max(0, int(tokens_used)))
    max_s = Decimal(max(1, int(max_steps)))
    used_s = Decimal(max(0, int(steps_executed)))

    breached: list[str] = []
    if max_b > Decimal("0") and spent_b > max_b:
        breached.append(f"budget_usd ({spent_b} > {max_b})")
    if max_t > Decimal("0") and used_t > max_t:
        breached.append(f"tokens ({used_t} > {max_t})")
    if used_s > max_s:
        breached.append(f"steps ({used_s} > {max_s})")

    b_ratio = (spent_b / max_b) if max_b > Decimal("0") else Decimal("0")
    t_ratio = (used_t / max_t) if max_t > Decimal("0") else Decimal("0")
    s_ratio = used_s / max_s
    warn = (not breached) and (b_ratio >= BUDGET_WARN_RATIO or t_ratio >= BUDGET_WARN_RATIO or s_ratio >= BUDGET_WARN_RATIO)

    return BudgetSnapshot(
        max_budget_usd=float(max_b),
        spent_budget_usd=float(spent_b),
        budget_utilization_pct=_pct(spent_b, max_b),
        max_tokens=int(max_t),
        tokens_used=int(used_t),
        token_utilization_pct=_pct(used_t, max_t),
        max_steps=int(max_s),
        steps_executed=int(used_s),
        step_utilization_pct=_pct(used_s, max_s),
        warning=warn,
        exceeded=bool(breached),
        breached_caps=breached,
    )


def assert_stage_transition(current_stage: str, next_stage: str) -> None:
    """Enforce sequential GitLab Duo agent flow stage transitions."""
    allowed = STAGE_TRANSITIONS.get(current_stage)
    if allowed is None:
        raise AgentFlowStateError(f"Unknown agent flow stage: {current_stage!r}")
    if next_stage not in allowed:
        raise AgentFlowStateError(f"Illegal agent flow stage transition: {current_stage!r} -> {next_stage!r}")


def build_flow_plan(
    *,
    issue_code: str,
    title: str,
    description: str = "",
    weight: int = 2,
    priority: str = "medium",
) -> FlowStagePlan:
    """Derive a deterministic execution plan, scope globs, and budget estimate from an issue."""
    slug = re.sub(r"[^a-z0-9]+", "-", (title or "task").lower()).strip("-")[:36] or "work"
    branch_name = f"duo/{issue_code.lower()}-{slug}"
    discovered_paths = sorted(set(PATH_GLOB_HINT_RE.findall(f"{title}\n{description}")))
    globs = [f"{p.rsplit('/', 1)[0]}/**" if "." in p.rsplit("/", 1)[-1] else f"{p.rstrip('/')}/**" for p in discovered_paths[:6]]
    if not globs:
        globs = ["src/backend/**", "src/backend/tests/**"]

    safe_weight = max(1, min(13, int(weight or 2)))
    est_tokens = 12_000 + safe_weight * 9_500
    est_cost = float(_d2(Decimal(est_tokens) * Decimal("0.000015")))
    risk_tier = "high" if priority == "critical" or safe_weight >= 8 else ("medium" if safe_weight >= 4 else "low")
    steps = [
        {"stage": "issue", "action": "parse_acceptance_criteria", "est_tokens": 1800},
        {"stage": "plan", "action": "generate_scoped_edit_plan", "est_tokens": 3600, "globs": globs},
        {"stage": "worktree", "action": "acquire_isolated_worktree_lease", "est_tokens": 1200, "branch": branch_name},
        {"stage": "patch", "action": "implement_code_and_tests", "est_tokens": max(4000, est_tokens - 10_600)},
        {"stage": "trail_gate", "action": "run_deterministic_tamper_and_eval_gate", "est_tokens": 2400},
        {"stage": "merge_train", "action": "enqueue_speculative_merge_train_car", "est_tokens": 1600},
    ]
    return FlowStagePlan(
        issue_code=issue_code,
        branch_name=branch_name,
        declared_globs=globs,
        steps=steps,
        estimated_tokens=est_tokens,
        estimated_cost_usd=est_cost,
        risk_tier=risk_tier,
    )


def _make_checkpoint(flow: AgentFlowRun, stage: str, note: str, ref_sha: str = "") -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    digest = hashlib.sha256(f"{flow.flow_code}:{stage}:{flow.steps_executed}:{now}:{note}".encode("utf-8")).hexdigest()[:12]
    return {
        "checkpoint_id": f"chk-{digest}",
        "stage": stage,
        "rollback_ref": ref_sha or flow.rollback_ref or f"refs/heads/{flow.branch_name or 'main'}",
        "spent_budget_usd": float(_d4(flow.spent_budget_usd)),
        "tokens_used": int(flow.tokens_used),
        "steps_executed": int(flow.steps_executed),
        "note": note,
        "created_at": now,
    }


def _record_history(flow: AgentFlowRun, from_stage: str, to_stage: str, status_val: str, note: str) -> None:
    history = list(flow.stage_history_json or [])
    history.append(
        {
            "from_stage": from_stage,
            "to_stage": to_stage,
            "status": status_val,
            "steps_executed": int(flow.steps_executed),
            "note": note,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )
    flow.stage_history_json = history


def start_agent_flow(
    session: Session,
    *,
    org_id: str,
    repo_id: str,
    flow_code: str,
    issue: IssueItem | None = None,
    flow_kind: str = "issue_to_merge_train",
    max_budget_usd: float = 5.0,
    max_tokens: int = 200_000,
    max_steps: int = 24,
    rollback_ref: str = "refs/heads/main",
    triggered_by: str | None = None,
) -> AgentFlowRun:
    """Create and initialize a new Duo-style AgentFlowRun bound to an optional IssueItem."""
    if max_budget_usd < 0 or max_tokens < 0 or max_steps < 1:
        raise AgentFlowStateError("Budget caps must be non-negative and max_steps >= 1")
    plan = build_flow_plan(
        issue_code=issue.issue_code if issue is not None else flow_code,
        title=issue.title if issue is not None else f"Autonomous Flow {flow_code}",
        description=issue.description if issue is not None else "",
        weight=issue.weight if issue is not None else 3,
        priority=issue.priority if issue is not None else "medium",
    )
    now = datetime.now(timezone.utc)
    flow = AgentFlowRun(
        org_id=org_id,
        repo_id=repo_id,
        issue_id=issue.id if issue is not None else None,
        triggered_by=triggered_by,
        flow_code=flow_code,
        flow_kind=flow_kind,
        current_stage="issue",
        status="running",
        branch_name=plan.branch_name,
        plan_json=plan.to_dict(),
        patch_diff="",
        stage_history_json=[],
        checkpoints_json=[],
        max_budget_usd=float(_d4(max_budget_usd)),
        spent_budget_usd=0.0,
        max_tokens=int(max_tokens),
        tokens_used=0,
        max_steps=int(max_steps),
        steps_executed=0,
        rollback_ref=rollback_ref,
        started_at=now,
    )
    checkpoint = _make_checkpoint(flow, "issue", "Flow initialized from issue context", rollback_ref)
    flow.checkpoints_json = [checkpoint]
    _record_history(flow, "none", "issue", "running", f"Initialized flow for {plan.issue_code}")
    session.add(flow)
    session.flush()
    return flow


def rollback_agent_flow(
    session: Session,
    flow: AgentFlowRun,
    *,
    reason: str,
    target_checkpoint_id: str | None = None,
) -> FlowExecutionOutcome:
    """Roll back an AgentFlowRun to its prior checkpoint and release any locked worktree."""
    prev_stage = flow.current_stage
    checkpoints = list(flow.checkpoints_json or [])
    chosen: dict[str, Any] | None = None
    if target_checkpoint_id:
        chosen = next((cp for cp in checkpoints if cp.get("checkpoint_id") == target_checkpoint_id), None)
    if chosen is None and checkpoints:
        chosen = checkpoints[0]
    if chosen is not None:
        flow.rollback_ref = str(chosen.get("rollback_ref", flow.rollback_ref))
    if flow.worktree_id:
        wt = session.get(Worktree, flow.worktree_id)
        if wt is not None and wt.is_locked:
            wt.is_locked = False
            wt.lock_reason = ""
            wt.status = "stale"
    flow.status = "rolled_back"
    flow.error_summary = reason
    flow.completed_at = datetime.now(timezone.utc)
    _record_history(flow, prev_stage, flow.current_stage, "rolled_back", reason)
    session.flush()
    snap = evaluate_budget_caps(
        max_budget_usd=flow.max_budget_usd,
        spent_budget_usd=flow.spent_budget_usd,
        max_tokens=flow.max_tokens,
        tokens_used=flow.tokens_used,
        max_steps=flow.max_steps,
        steps_executed=flow.steps_executed,
    )
    return FlowExecutionOutcome(
        flow_code=flow.flow_code,
        previous_stage=prev_stage,
        current_stage=flow.current_stage,
        status=flow.status,
        budget=snap,
        checkpoint_id=str(chosen.get("checkpoint_id")) if chosen else None,
        gate_verdict=None,
        message=f"Rolled back flow {flow.flow_code} to {flow.rollback_ref}: {reason}",
    )


def record_flow_usage(
    session: Session,
    flow: AgentFlowRun,
    *,
    delta_usd: float = 0.0,
    delta_tokens: int = 0,
    delta_steps: int = 1,
    auto_rollback_on_exceed: bool = True,
) -> BudgetSnapshot:
    """Increment flow budget counters with exact Decimal math and trigger breaker if exceeded."""
    if delta_usd < 0 or delta_tokens < 0 or delta_steps < 0:
        raise AgentFlowStateError("Usage deltas must be non-negative")
    flow.spent_budget_usd = float(_d4(Decimal(str(flow.spent_budget_usd)) + Decimal(str(delta_usd))))
    flow.tokens_used = int(flow.tokens_used) + int(delta_tokens)
    flow.steps_executed = int(flow.steps_executed) + int(delta_steps)
    snap = evaluate_budget_caps(
        max_budget_usd=flow.max_budget_usd,
        spent_budget_usd=flow.spent_budget_usd,
        max_tokens=flow.max_tokens,
        tokens_used=flow.tokens_used,
        max_steps=flow.max_steps,
        steps_executed=flow.steps_executed,
    )
    if snap.exceeded:
        reason = f"Budget circuit breaker tripped: {', '.join(snap.breached_caps)}"
        if auto_rollback_on_exceed:
            rollback_agent_flow(session, flow, reason=reason)
        else:
            flow.status = "failed"
            flow.error_summary = reason
            session.flush()
        raise AgentFlowBudgetExceededError(reason)
    session.flush()
    return snap


def advance_agent_flow_stage(
    session: Session,
    flow: AgentFlowRun,
    *,
    target_stage: str,
    note: str = "",
    delta_usd: float = 0.05,
    delta_tokens: int = 2500,
    patch_diff: str | None = None,
    worktree: Worktree | None = None,
    trail: AgentTrail | None = None,
    merge_train_car: MergeTrainCar | None = None,
    min_gate_score: float = 75.0,
) -> FlowExecutionOutcome:
    """Advance an AgentFlowRun one stage enforcing preconditions, Trail Gate, and budget caps."""
    if flow.status in ("completed", "rolled_back", "cancelled"):
        raise AgentFlowStateError(f"Cannot advance flow '{flow.flow_code}' in terminal status '{flow.status}'")
    prev_stage = flow.current_stage
    assert_stage_transition(prev_stage, target_stage)
    snap = record_flow_usage(session, flow, delta_usd=delta_usd, delta_tokens=delta_tokens, delta_steps=1, auto_rollback_on_exceed=True)
    warnings: list[str] = []
    if snap.warning:
        warnings.append("Flow consumption crossed 80% warning threshold.")

    gate_verdict: str | None = None
    if target_stage == "worktree" and worktree is not None:
        flow.worktree_id = worktree.id
        if worktree.head_sha:
            flow.rollback_ref = worktree.head_sha
    elif target_stage == "patch":
        if patch_diff is not None:
            flow.patch_diff = patch_diff
    elif target_stage == "trail_gate":
        diff_to_eval = patch_diff if patch_diff is not None else flow.patch_diff
        if not diff_to_eval.strip():
            raise AgentFlowStateError("Cannot enter trail_gate stage without patch_diff content")
        flow.patch_diff = diff_to_eval
        globs = list((flow.plan_json or {}).get("declared_globs") or [])
        gate_res = evaluate_trail_diff(
            diff_to_eval,
            declared_globs=globs,
            target_branch="main",
            title=str((flow.plan_json or {}).get("issue_code", flow.flow_code)),
        )
        gate_verdict = gate_res.verdict
        if trail is not None:
            flow.trail_id = trail.id
        if gate_res.tamper_count > 0 or gate_res.axes.overall_score < min_gate_score or gate_res.verdict == "fail":
            return rollback_agent_flow(
                session,
                flow,
                reason=f"Trail Gate rejected patch (verdict={gate_res.verdict}, score={gate_res.axes.overall_score:.1f}, tamper={gate_res.tamper_count})",
            )
    elif target_stage == "merge_train":
        if merge_train_car is not None:
            flow.merge_train_car_id = merge_train_car.id
    elif target_stage == "completed":
        flow.status = "completed"
        flow.completed_at = datetime.now(timezone.utc)

    flow.current_stage = target_stage
    if target_stage != "completed":
        flow.status = "running"
    checkpoint = _make_checkpoint(flow, target_stage, note or f"Advanced to {target_stage}")
    checkpoints = list(flow.checkpoints_json or [])
    checkpoints.append(checkpoint)
    flow.checkpoints_json = checkpoints
    _record_history(flow, prev_stage, target_stage, flow.status, note or f"Reached {target_stage}")
    session.flush()

    return FlowExecutionOutcome(
        flow_code=flow.flow_code,
        previous_stage=prev_stage,
        current_stage=flow.current_stage,
        status=flow.status,
        budget=snap,
        checkpoint_id=checkpoint["checkpoint_id"],
        gate_verdict=gate_verdict,
        message=f"Advanced flow {flow.flow_code}: {prev_stage} -> {target_stage}",
        warnings=warnings,
    )


def summarize_flow_telemetry(flows: Sequence[AgentFlowRun]) -> dict[str, Any]:
    """Aggregate completion rate, rollback ratio, spend totals, and stage distribution."""
    if not flows:
        return {
            "total_flows": 0,
            "completed_count": 0,
            "rolled_back_count": 0,
            "running_count": 0,
            "completion_rate_pct": 100.0,
            "total_spent_usd": 0.0,
            "total_tokens_used": 0,
            "by_stage": {},
            "by_status": {},
        }
    by_stage: dict[str, int] = {}
    by_status: dict[str, int] = {}
    total_spend = Decimal("0.0000")
    total_tokens = 0
    for f in flows:
        by_stage[f.current_stage] = by_stage.get(f.current_stage, 0) + 1
        by_status[f.status] = by_status.get(f.status, 0) + 1
        total_spend += _d4(f.spent_budget_usd)
        total_tokens += int(f.tokens_used or 0)
    completed = by_status.get("completed", 0)
    rolled_back = by_status.get("rolled_back", 0)
    terminal = completed + rolled_back + by_status.get("failed", 0)
    comp_pct = float(((Decimal(completed) * Decimal("100")) / Decimal(terminal)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)) if terminal else 100.0
    return {
        "total_flows": len(flows),
        "completed_count": completed,
        "rolled_back_count": rolled_back,
        "running_count": by_status.get("running", 0),
        "completion_rate_pct": comp_pct,
        "total_spent_usd": float(total_spend),
        "total_tokens_used": total_tokens,
        "by_stage": by_stage,
        "by_status": by_status,
    }
