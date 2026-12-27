"""Stacked diff depth/rebase engine, Change-Id lineage, optimistic lock tokens, speculative merge batches, and binary bisection."""

from __future__ import annotations

import hashlib
import hmac
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.api.utils.auto_codes import generate_batch_code, generate_bisect_code, generate_change_id
from anvilgit_base.db.models import BisectRun, ChangeIdRecord, DiffStack, MergeBatch, MergeQueueItem, StackLayer

MAX_STACK_DEPTH = 5

BATCH_FSM: dict[str, frozenset[str]] = {
    "queued": frozenset({"running", "failed"}),
    "running": frozenset({"merged", "bisecting", "failed", "partial"}),
    "bisecting": frozenset({"merged", "partial", "failed"}),
    "merged": frozenset(),
    "failed": frozenset({"queued", "running"}),
    "partial": frozenset({"queued", "merged", "failed"}),
}

QUEUE_ITEM_FSM: dict[str, frozenset[str]] = {
    "waiting": frozenset({"batched", "cancelled", "ejected"}),
    "batched": frozenset({"bisecting", "merged", "ejected", "waiting"}),
    "bisecting": frozenset({"merged", "ejected", "waiting"}),
    "merged": frozenset(),
    "ejected": frozenset({"waiting", "cancelled"}),
    "cancelled": frozenset({"waiting"}),
}


@dataclass(frozen=True)
class RebaseStep:
    """Single deterministic rebase operation inside a stacked diff cascade."""

    layer_order: int
    layer_id: str
    branch_name: str
    change_id: str
    old_parent_sha: str
    new_parent_sha: str
    predicted_sha: str
    action: str
    conflict_risk: str


@dataclass(frozen=True)
class SpeculativeBatchPlan:
    """Simulated bors-ng speculative merge batch plan with rollback checkpoints."""

    batch_code: str
    target_branch: str
    base_sha: str
    speculative_sha: str
    ordered_items: list[dict[str, Any]]
    predicted_bisect_max_steps: int
    ci_mode: str
    conflict_warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class BisectStepTrace:
    """Recorded binary bisection decision at one recursion interval [left, right]."""

    step: int
    left_index: int
    right_index: int
    mid_index: int
    left_item_ids: list[str]
    right_item_ids: list[str]
    left_passed: bool
    right_passed: bool
    action: str


@dataclass(frozen=True)
class BisectionOutcome:
    """Final result of deterministic binary bisection over a failing merge batch."""

    bisect_code: str
    status: str
    iterations: int
    culprit_item_id: str | None
    safe_item_ids: list[str]
    ejected_item_ids: list[str]
    left_branch_passed: bool | None
    right_branch_passed: bool | None
    steps: list[BisectStepTrace]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "bisect_code": self.bisect_code,
            "status": self.status,
            "iterations": self.iterations,
            "culprit_item_id": self.culprit_item_id,
            "safe_item_ids": self.safe_item_ids,
            "ejected_item_ids": self.ejected_item_ids,
            "left_branch_passed": self.left_branch_passed,
            "right_branch_passed": self.right_branch_passed,
            "steps": [asdict(s) for s in self.steps],
            "summary": self.summary,
        }


def validate_stack_depth(current_layers: int, *, adding: int = 1, max_depth: int = MAX_STACK_DEPTH) -> tuple[bool, str]:
    """Enforce hard stack depth cap (default MAX_STACK_DEPTH=5)."""
    effective_cap = min(max(1, max_depth), MAX_STACK_DEPTH)
    projected = current_layers + adding
    if current_layers < 0 or adding < 0:
        return False, "Layer counts must be non-negative"
    if projected > effective_cap:
        return False, f"Projected stack depth {projected} exceeds MAX_STACK_DEPTH={effective_cap}; split into a chained stack"
    return True, "ok"


def derive_speculative_sha(base_sha: str, item_shas: Sequence[str]) -> str:
    """Compute deterministic synthetic SHA-1 representing a stacked speculative merge commit."""
    material = "|".join([base_sha or "0" * 40, *item_shas])
    return hashlib.sha1(f"anvilgit-spec:{material}".encode("utf-8"), usedforsecurity=False).hexdigest()


def compute_queue_lock_token(item: MergeQueueItem) -> str:
    """Compute optimistic concurrency lock token bound to mutable queue item fields."""
    payload = f"{item.id}:{item.status}:{item.position}:{item.priority}:{item.batch_id or ''}:{item.is_culprit}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def verify_queue_lock_token(item: MergeQueueItem, supplied_token: str) -> bool:
    """Constant-time compare supplied concurrency token against current DB state."""
    if not supplied_token:
        return False
    expected = compute_queue_lock_token(item)
    return hmac.compare_digest(expected, supplied_token.strip())


def transition_batch_allowed(current_status: str, next_status: str) -> bool:
    """Check whether a MergeBatch FSM transition is permitted."""
    return next_status in BATCH_FSM.get(current_status, frozenset())


def transition_queue_item_allowed(current_status: str, next_status: str) -> bool:
    """Check whether a MergeQueueItem FSM transition is permitted."""
    return next_status in QUEUE_ITEM_FSM.get(current_status, frozenset())


def plan_stack_rebase_cascade(
    layers: Sequence[StackLayer],
    *,
    new_base_sha: str,
    modified_layer_order: int = 1,
) -> dict[str, Any]:
    """Generate deterministic top-down rebase instructions preserving Jujutsu Change-Ids."""
    ordered = sorted(layers, key=lambda lyr: lyr.layer_order)
    steps: list[RebaseStep] = []
    parent_sha = new_base_sha or "0" * 40
    dirty = False
    for idx, layer in enumerate(ordered):
        if layer.layer_order >= modified_layer_order:
            dirty = True
        old_parent = ordered[idx - 1].commit_sha if idx > 0 else "origin/main"
        if dirty:
            predicted = derive_speculative_sha(parent_sha, [layer.change_id, layer.commit_sha or layer.branch_name])
            risk = "high" if layer.ci_status == "failed" else ("medium" if layer.gate_status in ("warn", "fail") else "low")
            action = "restack" if layer.layer_order > modified_layer_order else "rebase_root"
            steps.append(
                RebaseStep(
                    layer_order=layer.layer_order,
                    layer_id=layer.id,
                    branch_name=layer.branch_name,
                    change_id=layer.change_id or generate_change_id(layer.id),
                    old_parent_sha=old_parent or "0" * 40,
                    new_parent_sha=parent_sha,
                    predicted_sha=predicted,
                    action=action,
                    conflict_risk=risk,
                )
            )
            parent_sha = predicted
        else:
            parent_sha = layer.commit_sha or parent_sha
    return {
        "base_sha": new_base_sha,
        "layer_count": len(ordered),
        "restack_count": len(steps),
        "max_depth_ok": len(ordered) <= MAX_STACK_DEPTH,
        "steps": [asdict(s) for s in steps],
        "final_tip_sha": parent_sha,
    }


def detect_change_id_divergences(records: Sequence[ChangeIdRecord]) -> list[dict[str, Any]]:
    """Inspect Change-Id lineage records for divergence, cycles, or excessive rewrites."""
    by_cid = {rec.change_id: rec for rec in records}
    anomalies: list[dict[str, Any]] = []
    for rec in records:
        if rec.is_divergent:
            anomalies.append(
                {
                    "change_id": rec.change_id,
                    "kind": "divergent_heads",
                    "severity": "high",
                    "current_sha": rec.current_sha,
                    "rewrite_count": rec.rewrite_count,
                    "resolution": "Rebase or abandon duplicate revision sharing this Change-Id",
                }
            )
        if rec.rewrite_count >= 10:
            anomalies.append(
                {
                    "change_id": rec.change_id,
                    "kind": "rewrite_churn",
                    "severity": "medium",
                    "current_sha": rec.current_sha,
                    "rewrite_count": rec.rewrite_count,
                    "resolution": "Consider splitting scope or locking base stack layer",
                }
            )
        seen: set[str] = {rec.change_id}
        cursor = rec.parent_change_id
        while cursor:
            if cursor in seen:
                anomalies.append(
                    {
                        "change_id": rec.change_id,
                        "kind": "parent_cycle",
                        "severity": "critical",
                        "current_sha": rec.current_sha,
                        "cycle_at": cursor,
                        "resolution": "Break cyclic parent_change_id linkage immediately",
                    }
                )
                break
            seen.add(cursor)
            parent = by_cid.get(cursor)
            cursor = parent.parent_change_id if parent else None
    return anomalies


def recommend_stack_splits(layers: Sequence[StackLayer], *, max_depth: int = MAX_STACK_DEPTH) -> list[list[dict[str, Any]]]:
    """Partition an oversized list of layers into compliant chunks of at most MAX_STACK_DEPTH."""
    cap = min(max(1, max_depth), MAX_STACK_DEPTH)
    ordered = sorted(layers, key=lambda lyr: lyr.layer_order)
    chunks: list[list[dict[str, Any]]] = []
    for start in range(0, len(ordered), cap):
        chunk = [
            {
                "layer_order": lyr.layer_order,
                "branch_name": lyr.branch_name,
                "change_id": lyr.change_id,
                "title": lyr.title,
            }
            for lyr in ordered[start : start + cap]
        ]
        chunks.append(chunk)
    return chunks


def plan_speculative_batch(
    items: Sequence[MergeQueueItem],
    *,
    target_branch: str = "main",
    base_sha: str = "",
    max_batch_size: int = 8,
    batch_code: str | None = None,
) -> SpeculativeBatchPlan:
    """Order waiting queue items by priority/position and synthesize speculative merge plan."""
    candidates = [item for item in items if item.status in ("waiting", "batched") and item.target_branch == target_branch]
    candidates.sort(key=lambda it: (it.priority, it.position, it.enqueued_at.isoformat() if it.enqueued_at else ""))
    selected = candidates[: max(1, min(max_batch_size, 32))]
    item_shas = [it.trail_id or it.stack_id or it.id for it in selected]
    eff_base = base_sha or hashlib.sha1(f"base:{target_branch}".encode("utf-8"), usedforsecurity=False).hexdigest()
    spec_sha = derive_speculative_sha(eff_base, item_shas)
    conflict_warnings: list[str] = []
    seen_stacks: set[str] = set()
    ordered_payload: list[dict[str, Any]] = []
    for idx, it in enumerate(selected, start=1):
        if it.stack_id:
            if it.stack_id in seen_stacks:
                conflict_warnings.append(f"Multiple items reference stack {it.stack_id}; keep ascending layer order")
            seen_stacks.add(it.stack_id)
        ordered_payload.append(
            {
                "batch_slot": idx,
                "item_id": it.id,
                "trail_id": it.trail_id,
                "stack_id": it.stack_id,
                "priority": it.priority,
                "position": it.position,
                "lock_token": compute_queue_lock_token(it),
            }
        )
    max_bisect_steps = max(0, math.ceil(math.log2(len(selected)))) if len(selected) > 1 else (1 if selected else 0)
    return SpeculativeBatchPlan(
        batch_code=batch_code or generate_batch_code(),
        target_branch=target_branch,
        base_sha=eff_base,
        speculative_sha=spec_sha,
        ordered_items=ordered_payload,
        predicted_bisect_max_steps=max_bisect_steps,
        ci_mode="merge-queue" if len(selected) > 1 else "stack-fast",
        conflict_warnings=conflict_warnings,
    )


def run_binary_bisection(
    item_ids: Sequence[str],
    *,
    failing_item_ids: Sequence[str] = (),
    bisect_code: str | None = None,
    max_iterations: int = 12,
) -> BisectionOutcome:
    """Execute deterministic binary bisection over [left, right] queue slices to isolate culprit."""
    code = bisect_code or generate_bisect_code()
    ordered = list(item_ids)
    bad_set = set(failing_item_ids)
    if not ordered:
        return BisectionOutcome(
            bisect_code=code,
            status="inconclusive",
            iterations=0,
            culprit_item_id=None,
            safe_item_ids=[],
            ejected_item_ids=[],
            left_branch_passed=None,
            right_branch_passed=None,
            steps=[],
            summary="Cannot bisect an empty merge batch",
        )

    def slice_passes(sub: Sequence[str]) -> bool:
        return not any(item_id in bad_set for item_id in sub)

    if slice_passes(ordered):
        return BisectionOutcome(
            bisect_code=code,
            status="inconclusive",
            iterations=1,
            culprit_item_id=None,
            safe_item_ids=ordered,
            ejected_item_ids=[],
            left_branch_passed=True,
            right_branch_passed=True,
            steps=[],
            summary="Full speculative batch passed; no culprit detected (possible flake)",
        )

    left = 0
    right = len(ordered) - 1
    steps: list[BisectStepTrace] = []
    first_left_ok: bool | None = None
    first_right_ok: bool | None = None
    iteration = 0

    while left < right and iteration < max_iterations:
        iteration += 1
        mid = (left + right) // 2
        left_slice = ordered[left : mid + 1]
        right_slice = ordered[mid + 1 : right + 1]
        left_ok = slice_passes(left_slice)
        right_ok = slice_passes(right_slice)
        if first_left_ok is None:
            first_left_ok = left_ok
            first_right_ok = right_ok
        if not left_ok and right_ok:
            action = "recurse_left"
            steps.append(BisectStepTrace(iteration, left, right, mid, left_slice, right_slice, left_ok, right_ok, action))
            right = mid
        elif left_ok and not right_ok:
            action = "recurse_right"
            steps.append(BisectStepTrace(iteration, left, right, mid, left_slice, right_slice, left_ok, right_ok, action))
            left = mid + 1
        else:
            action = "multi_culprit_narrow_left"
            steps.append(BisectStepTrace(iteration, left, right, mid, left_slice, right_slice, left_ok, right_ok, action))
            right = mid

    culprit = ordered[left]
    ejected = [item_id for item_id in ordered if item_id in bad_set] or [culprit]
    safe = [item_id for item_id in ordered if item_id not in ejected]
    summary = f"Isolated culprit {culprit} in {max(1, iteration)} step(s); {len(safe)} item(s) eligible for re-batch"
    return BisectionOutcome(
        bisect_code=code,
        status="culprit_found",
        iterations=max(1, iteration),
        culprit_item_id=culprit,
        safe_item_ids=safe,
        ejected_item_ids=ejected,
        left_branch_passed=first_left_ok if first_left_ok is not None else False,
        right_branch_passed=first_right_ok if first_right_ok is not None else True,
        steps=steps,
        summary=summary,
    )


def simulate_queue_throughput(
    db: Session,
    repo_id: str,
    *,
    target_branch: str = "main",
    batch_size: int = 4,
    failure_probability: float = 0.15,
    avg_ci_minutes: float = 6.5,
) -> dict[str, Any]:
    """Simulate batching efficiency, CI minutes saved, and expected bisection overhead."""
    items = list(
        db.execute(
            select(MergeQueueItem).where(
                MergeQueueItem.repo_id == repo_id,
                MergeQueueItem.target_branch == target_branch,
            )
        ).scalars().all()
    )
    active = [it for it in items if it.status in ("waiting", "batched", "bisecting")]
    queue_len = len(active)
    eff_batch = max(1, min(batch_size, 16))
    p_fail = min(0.95, max(0.0, failure_probability))
    naive_ci_mins = round(queue_len * avg_ci_minutes, 2)
    batches_needed = math.ceil(queue_len / eff_batch) if queue_len else 0
    batch_fail_prob = 1.0 - ((1.0 - p_fail) ** eff_batch)
    bisect_runs_expected = batches_needed * batch_fail_prob
    bisect_overhead_mins = bisect_runs_expected * max(1, math.ceil(math.log2(eff_batch))) * (avg_ci_minutes * 0.65)
    speculative_ci_mins = round((batches_needed * avg_ci_minutes) + bisect_overhead_mins, 2)
    savings_pct = round(((naive_ci_mins - speculative_ci_mins) / naive_ci_mins) * 100.0, 2) if naive_ci_mins > 0 else 0.0
    plan = plan_speculative_batch(active, target_branch=target_branch, max_batch_size=eff_batch)
    return {
        "repo_id": repo_id,
        "target_branch": target_branch,
        "total_queue_items": len(items),
        "active_items": queue_len,
        "batch_size": eff_batch,
        "estimated_batches": batches_needed,
        "naive_ci_minutes": naive_ci_mins,
        "speculative_ci_minutes": speculative_ci_mins,
        "estimated_savings_pct": savings_pct,
        "expected_bisections": round(bisect_runs_expected, 2),
        "next_batch_preview": asdict(plan),
    }


def persist_bisect_simulation(
    db: Session,
    batch: MergeBatch,
    *,
    failing_item_ids: Sequence[str] = (),
    apply_ejection: bool = False,
) -> tuple[BisectionOutcome, BisectRun]:
    """Run binary bisection against real MergeQueueItems in a batch and persist BisectRun."""
    items = list(
        db.execute(
            select(MergeQueueItem)
            .where(MergeQueueItem.batch_id == batch.id)
            .order_by(MergeQueueItem.position.asc())
        ).scalars().all()
    )
    ordered_ids = [it.id for it in items]
    chosen_bad = list(failing_item_ids)
    if not chosen_bad and items:
        culprit_rows = [it.id for it in items if it.is_culprit]
        chosen_bad = culprit_rows or [items[len(items) // 2].id]

    outcome = run_binary_bisection(ordered_ids, failing_item_ids=chosen_bad)
    bisect_row = BisectRun(
        batch_id=batch.id,
        bisect_code=outcome.bisect_code,
        status=outcome.status,
        steps_json=[asdict(s) for s in outcome.steps],
        culprit_item_id=outcome.culprit_item_id,
        left_branch_passed=outcome.left_branch_passed,
        right_branch_passed=outcome.right_branch_passed,
        iterations=outcome.iterations,
        summary=outcome.summary,
        completed_at=datetime.now(timezone.utc),
    )
    db.add(bisect_row)
    batch.bisect_depth = max(batch.bisect_depth, outcome.iterations)
    batch.failure_summary = outcome.summary
    if apply_ejection and outcome.culprit_item_id:
        for it in items:
            if it.id in outcome.ejected_item_ids:
                it.status = "ejected"
                it.is_culprit = (it.id == outcome.culprit_item_id)
                it.resolved_at = datetime.now(timezone.utc)
            elif it.status in ("batched", "bisecting"):
                it.status = "waiting"
        batch.status = "partial" if outcome.safe_item_ids else "failed"
    db.commit()
    db.refresh(bisect_row)
    return outcome, bisect_row


def build_stack_health_report(db: Session, stack: DiffStack) -> dict[str, Any]:
    """Assemble full diagnostic health view for a DiffStack and its ordered StackLayers."""
    layers = list(
        db.execute(
            select(StackLayer).where(StackLayer.stack_id == stack.id).order_by(StackLayer.layer_order.asc())
        ).scalars().all()
    )
    depth_ok, depth_msg = validate_stack_depth(len(layers), adding=0, max_depth=stack.max_depth)
    failing_ci = [lyr.layer_order for lyr in layers if lyr.ci_status == "failed"]
    blocked_gates = [lyr.layer_order for lyr in layers if lyr.gate_status == "fail"]
    ready_to_queue = depth_ok and not failing_ci and not blocked_gates and bool(layers)
    rebase_plan = plan_stack_rebase_cascade(layers, new_base_sha=layers[0].commit_sha if layers else "0" * 40)
    return {
        "stack_id": stack.id,
        "stack_code": stack.stack_code,
        "title": stack.title,
        "status": stack.status,
        "layer_count": len(layers),
        "max_depth": min(stack.max_depth, MAX_STACK_DEPTH),
        "depth_compliant": depth_ok,
        "depth_message": depth_msg,
        "failing_ci_layers": failing_ci,
        "blocked_gate_layers": blocked_gates,
        "ready_to_queue": ready_to_queue,
        "split_recommendation": recommend_stack_splits(layers) if not depth_ok else [],
        "rebase_preview": rebase_plan,
    }
