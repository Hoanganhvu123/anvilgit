"""Speculative merge-queue batching and recursive binary bisection pipeline for AnvilGit StepFlow."""

from __future__ import annotations

import math
from typing import Any, Callable

from anvilgit_stepflow.evaluators.bisect_confidence import EvaluatorsBisectConfidence
from anvilgit_stepflow.evaluators.flaky_score import EvaluatorsFlakyScore
from anvilgit_stepflow.evaluators.policy_gate import EvaluatorsPolicyGate
from anvilgit_stepflow.pipelines.base import (
    CheckpointStore,
    ErrorPolicy,
    PipelineContext,
    PipelineResult,
    PipelineSpec,
    StepFlowPipeline,
    StepNode,
    build_hash_chain_digest,
    compute_digest,
    utc_iso_now,
)
from anvilgit_stepflow.steps.audit_append import StepsAuditAppend
from anvilgit_stepflow.steps.bisect_split import StepsBisectSplit
from anvilgit_stepflow.steps.ci_job import StepsCiJob
from anvilgit_stepflow.steps.merge_batch import StepsMergeBatch
from anvilgit_stepflow.steps.stack_guard import StepsStackGuard

MAX_STACK_DEPTH = 5


def _default_oracle(subset: list[str]) -> bool:
    """Default no-op passing oracle when caller omits a test runner callback."""
    return len(subset) >= 0


def _validate_batch_stacks(items: list[dict[str, Any]], max_depth: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for raw in items:
        cid = str(raw.get("change_id", "")).strip()
        if not cid:
            rejected.append({"change_id": "<empty>", "reason": "missing_change_id"})
            continue
        if cid in seen_ids:
            rejected.append({"change_id": cid, "reason": "duplicate_change_id"})
            continue
        seen_ids.add(cid)
        depth = int(raw.get("stack_depth", 1))
        if depth < 1 or depth > max_depth:
            rejected.append({"change_id": cid, "reason": f"stack_depth_violation:{depth}>{max_depth}"})
            continue
        if raw.get("gate_passed") is False:
            rejected.append({"change_id": cid, "reason": "trail_gate_not_passed"})
            continue
        accepted.append({
            "change_id": cid,
            "stack_id": str(raw.get("stack_id", cid)),
            "stack_depth": depth,
            "author": str(raw.get("author", "unknown")),
            "priority": int(raw.get("priority", 0)),
        })
    accepted.sort(key=lambda item: (-item["priority"], item["change_id"]))
    return accepted, rejected


class _BisectRunner:
    """Executes deterministic recursive [left, right] binary bisection with flake disambiguation."""

    def __init__(
        self,
        oracle: Callable[[list[str]], bool | dict[str, Any]],
        *,
        flake_retries: int = 2,
        bisect_step: StepsBisectSplit,
        ci_step: StepsCiJob,
        ctx: PipelineContext,
    ) -> None:
        self.oracle = oracle
        self.flake_retries = max(0, flake_retries)
        self.bisect_step = bisect_step
        self.ci_step = ci_step
        self.ctx = ctx
        self.probes: list[dict[str, Any]] = []
        self.cache: dict[tuple[str, ...], dict[str, Any]] = {}
        self.flake_observations = 0
        self.total_runs = 0

    def _run_raw_oracle(self, subset: list[str]) -> bool:
        self.total_runs += 1
        outcome = self.oracle(list(subset))
        if isinstance(outcome, dict):
            return bool(outcome.get("passed", False))
        return bool(outcome)

    def probe(self, subset: list[str], *, label: str) -> dict[str, Any]:
        """Run oracle on cumulative subset with flake re-run verification."""
        key = tuple(subset)
        if key in self.cache:
            cached = dict(self.cache[key])
            cached["cached"] = True
            return cached
        first_pass = self._run_raw_oracle(subset)
        attempts = [first_pass]
        if not first_pass:
            for _ in range(self.flake_retries):
                rerun = self._run_raw_oracle(subset)
                attempts.append(rerun)
                if rerun:
                    self.flake_observations += 1
        passed_count = sum(1 for x in attempts if x)
        if first_pass:
            verdict = "green"
            flaky = False
        elif passed_count > 0:
            verdict = "flaky"
            flaky = True
        else:
            verdict = "red"
            flaky = False
        record = {
            "label": label,
            "subset": list(subset),
            "size": len(subset),
            "verdict": verdict,
            "flaky": flaky,
            "attempts": attempts,
            "cached": False,
        }
        self.probes.append(record)
        self.ctx.record_receipt(self.ci_step.run({"label": label, "subset_size": len(subset), "verdict": verdict}))
        self.cache[key] = record
        return record

    def locate_first_culprit(self, changes: list[str], *, prefix_base: list[str]) -> tuple[str | None, bool]:
        """Recursively bisect [left, right] cumulative prefixes to isolate earliest failing change."""
        if not changes:
            return None, False
        left = 0
        right = len(changes) - 1
        saw_flake = False
        while left < right:
            mid = (left + right) // 2
            self.ctx.record_receipt(self.bisect_step.run({"left": left, "mid": mid, "right": right, "prefix_len": len(prefix_base) + mid + 1}))
            candidate_slice = [*prefix_base, *changes[: mid + 1]]
            res = self.probe(candidate_slice, label=f"bisect[{left}:{mid}:{right}]")
            if res["verdict"] == "flaky":
                saw_flake = True
                right = mid
            elif res["verdict"] == "red":
                right = mid
            else:
                left = mid + 1
        confirm_slice = [*prefix_base, *changes[: left + 1]]
        confirm = self.probe(confirm_slice, label=f"confirm[{left}]")
        if confirm["verdict"] == "flaky":
            saw_flake = True
            return changes[left], saw_flake
        if confirm["verdict"] == "red":
            return changes[left], saw_flake
        return None, saw_flake


def _isolate_all_culprits(
    batch_ids: list[str],
    oracle: Callable[[list[str]], bool | dict[str, Any]],
    *,
    flake_retries: int,
    max_culprits: int,
    bisect_step: StepsBisectSplit,
    ci_step: StepsCiJob,
    ctx: PipelineContext,
) -> dict[str, Any]:
    runner = _BisectRunner(oracle, flake_retries=flake_retries, bisect_step=bisect_step, ci_step=ci_step, ctx=ctx)
    remaining = list(batch_ids)
    culprits: list[dict[str, Any]] = []
    flaky_suspects: list[str] = []

    for round_idx in range(1, max_culprits + 2):
        if not remaining:
            break
        full_check = runner.probe(remaining, label=f"batch_round_{round_idx}")
        if full_check["verdict"] == "green":
            break
        if full_check["verdict"] == "flaky":
            flaky_suspects.extend(remaining)
        if round_idx > max_culprits:
            break
        suspect, saw_flake = runner.locate_first_culprit(remaining, prefix_base=[])
        if suspect is None:
            break
        isolation_check = runner.probe([suspect], label=f"solo[{suspect}]")
        remaining_after = [cid for cid in remaining if cid != suspect]
        culprits.append({
            "change_id": suspect,
            "round": round_idx,
            "solo_verdict": isolation_check["verdict"],
            "flaky_observed": saw_flake or isolation_check["flaky"],
            "interaction_failure": isolation_check["verdict"] == "green",
        })
        remaining = remaining_after

    linear_cost = max(1, len(batch_ids))
    unique_probes = len(runner.probes)
    theoretical_bisect = int(math.ceil(math.log2(len(batch_ids) + 1))) if batch_ids else 0
    savings_pct = round(max(0.0, (1.0 - unique_probes / max(1, linear_cost)) * 100.0), 2) if not culprits else round(max(0.0, (1.0 - unique_probes / max(1, linear_cost * len(culprits))) * 100.0), 2)
    return {
        "original_batch": batch_ids,
        "clean_requeue": remaining,
        "culprits": culprits,
        "flaky_suspects": sorted(set(flaky_suspects)),
        "probe_count": unique_probes,
        "total_oracle_invocations": runner.total_runs,
        "flake_observations": runner.flake_observations,
        "theoretical_single_bisect_probes": theoretical_bisect,
        "savings_percent": savings_pct,
        "probes": runner.probes,
    }


def _score_bisect_confidence(bisect_report: dict[str, Any]) -> dict[str, Any]:
    culprits = bisect_report.get("culprits", [])
    if not culprits:
        return {"confidence": 1.0, "tier": "high", "flake_penalty": 0.0, "reason": "batch_green_no_culprits"}
    solo_confirmed = sum(1 for c in culprits if c["solo_verdict"] == "red")
    flaky_count = sum(1 for c in culprits if c["flaky_observed"])
    interaction_count = sum(1 for c in culprits if c["interaction_failure"])
    base = 0.55 + 0.45 * (solo_confirmed / len(culprits))
    flake_penalty = min(0.45, flaky_count * 0.2 + bisect_report.get("flake_observations", 0) * 0.05)
    interaction_penalty = min(0.2, interaction_count * 0.1)
    confidence = round(max(0.05, min(1.0, base - flake_penalty - interaction_penalty)), 4)
    tier = "high" if confidence >= 0.85 else "medium" if confidence >= 0.6 else "low"
    return {
        "confidence": confidence,
        "tier": tier,
        "solo_confirmed": solo_confirmed,
        "flaky_culprits": flaky_count,
        "interaction_culprits": interaction_count,
        "flake_penalty": round(flake_penalty, 4),
    }


def build_speculative_bisect_pipeline(
    *,
    max_stack_depth: int = MAX_STACK_DEPTH,
    flake_retries: int = 2,
    max_culprits: int = 5,
    checkpoint_store: CheckpointStore | None = None,
) -> StepFlowPipeline:
    """Build StepFlow speculative merge-queue batch and recursive binary bisection pipeline."""
    bisect_step = StepsBisectSplit()
    ci_step = StepsCiJob()
    ev_conf = EvaluatorsBisectConfidence()
    ev_flaky = EvaluatorsFlakyScore()
    ev_gate = EvaluatorsPolicyGate()

    def _step_stack_guard(ctx: PipelineContext) -> dict[str, Any]:
        candidates = list(ctx.get_input("candidates", []) or [])
        accepted, rejected = _validate_batch_stacks(candidates, max_stack_depth)
        guard_report = {"accepted": accepted, "rejected": rejected, "accepted_count": len(accepted), "rejected_count": len(rejected), "max_stack_depth": max_stack_depth}
        ctx.put_artifact("stack_guard", guard_report)
        return {"accepted_count": len(accepted), "rejected_count": len(rejected)}

    def _step_merge_batch(ctx: PipelineContext) -> dict[str, Any]:
        accepted = ctx.get_artifact("stack_guard", {}).get("accepted", [])
        batch_size = int(ctx.get_input("max_batch_size", 16))
        selected = accepted[: max(1, batch_size)]
        deferred = accepted[max(1, batch_size) :]
        batch_ids = [item["change_id"] for item in selected]
        batch_id = str(ctx.get_input("batch_id", f"batch-{ctx.run_id[:8]}"))
        batch = {"batch_id": batch_id, "change_ids": batch_ids, "deferred_ids": [d["change_id"] for d in deferred], "metadata": selected}
        ctx.put_artifact("merge_batch", batch)
        return {"batch_id": batch_id, "size": len(batch_ids), "deferred": len(deferred)}

    def _step_bisect(ctx: PipelineContext) -> dict[str, Any]:
        batch_ids = list(ctx.get_artifact("merge_batch", {}).get("change_ids", []))
        oracle = ctx.get_input("test_oracle", _default_oracle)
        if not callable(oracle):
            raise TypeError("test_oracle must be callable")
        report = _isolate_all_culprits(
            batch_ids,
            oracle,
            flake_retries=flake_retries,
            max_culprits=max_culprits,
            bisect_step=bisect_step,
            ci_step=ci_step,
            ctx=ctx,
        )
        ctx.put_artifact("bisect_report", report)
        return {"culprit_count": len(report["culprits"]), "clean_count": len(report["clean_requeue"]), "probes": report["probe_count"]}

    def _step_confidence(ctx: PipelineContext) -> dict[str, Any]:
        report = ctx.get_artifact("bisect_report", {})
        conf = _score_bisect_confidence(report)
        flake_score = round(min(1.0, report.get("flake_observations", 0) / max(1, report.get("total_oracle_invocations", 1))), 4)
        ctx.record_receipt(ev_conf.run({"confidence": conf["confidence"], "tier": conf["tier"]}))
        ctx.record_receipt(ev_flaky.run({"flake_score": flake_score, "observations": report.get("flake_observations", 0)}))
        conf["flake_ratio"] = flake_score
        ctx.put_artifact("bisect_confidence", conf)
        return conf

    def _step_requeue_gate(ctx: PipelineContext) -> dict[str, Any]:
        batch = ctx.get_artifact("merge_batch", {})
        report = ctx.get_artifact("bisect_report", {})
        conf = ctx.get_artifact("bisect_confidence", {})
        culprits = [c["change_id"] for c in report.get("culprits", [])]
        clean = list(report.get("clean_requeue", []))
        deferred = list(batch.get("deferred_ids", []))
        if not culprits and clean:
            decision = "merge_batch"
        elif clean and conf.get("confidence", 0.0) >= 0.6:
            decision = "eject_and_requeue"
        elif culprits:
            decision = "hold_for_manual_triage"
        else:
            decision = "empty_batch"
        plan = {
            "decision": decision,
            "merge_ready": clean if decision in ("merge_batch", "eject_and_requeue") else [],
            "ejected_culprits": culprits,
            "requeue_next_batch": deferred + ([] if decision != "hold_for_manual_triage" else clean),
            "confidence": conf.get("confidence", 0.0),
        }
        ctx.record_receipt(ev_gate.run({"decision": decision, "ejected_count": len(culprits)}))
        ctx.put_artifact("requeue_plan", plan)
        return plan

    def _step_audit(ctx: PipelineContext) -> dict[str, Any]:
        plan = ctx.get_artifact("requeue_plan", {})
        report = ctx.get_artifact("bisect_report", {})
        entry = {
            "ts": utc_iso_now(),
            "batch_id": ctx.get_artifact("merge_batch", {}).get("batch_id"),
            "decision": plan.get("decision"),
            "culprits": plan.get("ejected_culprits", []),
            "probe_count": report.get("probe_count", 0),
        }
        chain = build_hash_chain_digest([entry])
        audit = {"entry": entry, "audit_digest": chain["head_hash"], "report_sha256": compute_digest(plan)}
        ctx.put_artifact("bisect_audit", audit)
        return audit

    spec = PipelineSpec(
        name="speculative_bisect_pipeline",
        version="1.0.0",
        error_policy=ErrorPolicy.FAIL_FAST,
        description="Speculative merge-queue batch builder with recursive binary bisection and flake disambiguation.",
        nodes=(
            StepNode("stack_guard", _step_stack_guard, component_ref=StepsStackGuard(), description="Validate stack depth <= 5 and gate status"),
            StepNode("merge_batch", _step_merge_batch, depends_on=("stack_guard",), component_ref=StepsMergeBatch(), description="Assemble speculative merge batch"),
            StepNode("bisect_split", _step_bisect, depends_on=("merge_batch",), component_ref=bisect_step, description="Run recursive [left, right] binary bisection"),
            StepNode("ci_telemetry", lambda ctx: {"invocations": ctx.get_artifact("bisect_report", {}).get("total_oracle_invocations", 0)}, depends_on=("bisect_split",), component_ref=ci_step, description="Summarize probe CI invocations"),
            StepNode("confidence_eval", _step_confidence, depends_on=("ci_telemetry",), component_ref=ev_conf, description="Compute bisection and flake confidence scores"),
            StepNode("requeue_gate", _step_requeue_gate, depends_on=("confidence_eval",), component_ref=ev_gate, description="Generate culprit ejection and requeue plan"),
            StepNode("audit_append", _step_audit, depends_on=("requeue_gate",), component_ref=StepsAuditAppend(), description="Persist signed bisect audit record"),
        ),
    )
    return StepFlowPipeline(spec, checkpoint_store=checkpoint_store)


def run_speculative_bisect(
    *,
    candidates: list[dict[str, Any]],
    test_oracle: Callable[[list[str]], bool | dict[str, Any]],
    batch_id: str | None = None,
    max_batch_size: int = 16,
    max_stack_depth: int = MAX_STACK_DEPTH,
    flake_retries: int = 2,
    max_culprits: int = 5,
) -> PipelineResult:
    """Execute speculative_bisect_pipeline returning culprits, clean requeue, and confidence."""
    pipeline = build_speculative_bisect_pipeline(max_stack_depth=max_stack_depth, flake_retries=flake_retries, max_culprits=max_culprits)
    return pipeline.run(
        {
            "batch_id": batch_id or "batch-spec-1",
            "candidates": candidates,
            "test_oracle": test_oracle,
            "max_batch_size": max_batch_size,
        }
    )


def make_fault_oracle(
    failing_changes: set[str] | frozenset[str] = frozenset(),
    *,
    interaction_pairs: tuple[tuple[str, str], ...] = (),
    flaky_sequences: dict[str, list[bool]] | None = None,
) -> Callable[[list[str]], bool]:
    """Build deterministic simulation oracle supporting solo faults, pairwise interactions, and scripted flakes."""
    call_counts: dict[str, int] = {}
    flake_map = flaky_sequences or {}

    def _oracle(subset: list[str]) -> bool:
        sset = set(subset)
        if sset & set(failing_changes):
            return False
        for left, right in interaction_pairs:
            if left in sset and right in sset:
                return False
        for cid, seq in flake_map.items():
            if cid in sset and seq:
                idx = call_counts.get(cid, 0)
                call_counts[cid] = idx + 1
                if not seq[min(idx, len(seq) - 1)]:
                    return False
        return True

    return _oracle


def detect_interaction_pair(
    subset: list[str],
    oracle: Callable[[list[str]], bool],
) -> tuple[str, str] | None:
    """Isolate a minimal conflicting pair (a, b) when both changes pass independently."""
    if len(subset) < 2 or oracle(subset):
        return None
    for idx in range(len(subset)):
        left = subset[idx]
        if not oracle([left]):
            continue
        for jdx in range(idx + 1, len(subset)):
            right = subset[jdx]
            if not oracle([right]):
                continue
            if not oracle([left, right]):
                return (left, right)
    return None


def partition_candidates_into_waves(
    candidates: list[dict[str, Any]],
    *,
    wave_size: int = 8,
    max_stack_depth: int = MAX_STACK_DEPTH,
) -> dict[str, Any]:
    """Partition eligible changes into priority-ordered speculative merge waves respecting stack depth."""
    accepted, rejected = _validate_batch_stacks(candidates, max_stack_depth)
    if wave_size < 1:
        raise ValueError("wave_size must be >= 1")
    by_author: dict[str, int] = {}
    waves: list[list[dict[str, Any]]] = []
    current_wave: list[dict[str, Any]] = []
    for item in accepted:
        current_wave.append(item)
        by_author[item["author"]] = by_author.get(item["author"], 0) + 1
        if len(current_wave) >= wave_size:
            waves.append(current_wave)
            current_wave = []
    if current_wave:
        waves.append(current_wave)
    return {
        "wave_count": len(waves),
        "waves": [[entry["change_id"] for entry in w] for w in waves],
        "rejected": rejected,
        "author_distribution": dict(sorted(by_author.items())),
        "total_accepted": len(accepted),
    }


def estimate_queue_throughput(
    batch_size: int,
    *,
    culprit_count: int = 1,
    avg_ci_minutes: float = 8.0,
    actual_probes: int | None = None,
) -> dict[str, Any]:
    """Compare serial merge vs speculative batch + binary bisect wall-clock throughput."""
    if batch_size < 1:
        return {"batch_size": 0, "serial_minutes": 0.0, "speculative_minutes": 0.0, "speedup": 1.0, "estimated_probes": 0}
    serial_runs = batch_size
    if actual_probes is not None:
        bisect_runs = max(1, actual_probes)
    elif culprit_count <= 0:
        bisect_runs = 1
    else:
        bisect_runs = min(batch_size * 2, 1 + culprit_count * max(1, int(math.ceil(math.log2(batch_size + 1)))))
    serial_min = round(serial_runs * avg_ci_minutes, 2)
    spec_min = round(bisect_runs * avg_ci_minutes, 2)
    speedup = round(serial_runs / max(1, bisect_runs), 2)
    return {
        "batch_size": batch_size,
        "culprit_count": culprit_count,
        "serial_runs": serial_runs,
        "estimated_probes": bisect_runs,
        "serial_minutes": serial_min,
        "speculative_minutes": spec_min,
        "minutes_saved": round(max(0.0, serial_min - spec_min), 2),
        "speedup": speedup,
    }


def summarize_bisect_result(result: PipelineResult) -> dict[str, Any]:
    """Return compact operator-ready summary of a speculative_bisect_pipeline run."""
    plan = result.artifacts.get("requeue_plan", {})
    report = result.artifacts.get("bisect_report", {})
    conf = result.artifacts.get("bisect_confidence", {})
    throughput = estimate_queue_throughput(
        len(report.get("original_batch", [])),
        culprit_count=len(plan.get("ejected_culprits", [])),
        actual_probes=report.get("probe_count", 0),
    )
    return {
        "decision": plan.get("decision"),
        "merge_ready": list(plan.get("merge_ready", [])),
        "ejected_culprits": list(plan.get("ejected_culprits", [])),
        "probe_count": report.get("probe_count", 0),
        "savings_percent": report.get("savings_percent", 0.0),
        "confidence": conf.get("confidence", 0.0),
        "confidence_tier": conf.get("tier", "low"),
        "throughput": throughput,
    }


def validate_bisect_trace(result: PipelineResult) -> dict[str, Any]:
    """Verify structural invariants of a speculative bisection execution report."""
    report = result.artifacts.get("bisect_report", {})
    plan = result.artifacts.get("requeue_plan", {})
    original = list(report.get("original_batch", []))
    clean = list(report.get("clean_requeue", []))
    ejected = [c["change_id"] for c in report.get("culprits", [])]
    violations: list[str] = []
    if set(clean) & set(ejected):
        violations.append("culprit_leaked_into_clean_requeue")
    if set(clean) | set(ejected) != set(original):
        violations.append("batch_partition_incomplete")
    if len(clean) != len(set(clean)):
        violations.append("duplicate_in_clean_requeue")
    if len(ejected) != len(set(ejected)):
        violations.append("duplicate_in_ejected_culprits")
    for probe in report.get("probes", []):
        if probe.get("verdict") not in ("green", "red", "flaky"):
            violations.append(f"invalid_probe_verdict:{probe.get('label')}")
        if not set(probe.get("subset", [])).issubset(set(original)):
            violations.append(f"unknown_change_in_probe:{probe.get('label')}")
    if plan.get("decision") == "merge_batch" and ejected:
        violations.append("merge_batch_decision_with_culprits")
    return {
        "valid": len(violations) == 0,
        "violations": violations,
        "original_count": len(original),
        "clean_count": len(clean),
        "ejected_count": len(ejected),
        "probe_count": len(report.get("probes", [])),
    }


def render_bisect_report_markdown(result: PipelineResult) -> str:
    """Render concise markdown operator summary for speculative merge-queue bisection."""
    summary = summarize_bisect_result(result)
    trace = validate_bisect_trace(result)
    lines = [
        f"## Speculative Bisect Report — `{summary['decision']}`",
        "",
        f"- **Merge Ready:** `{', '.join(summary['merge_ready']) or 'none'}`",
        f"- **Ejected Culprits:** `{', '.join(summary['ejected_culprits']) or 'none'}`",
        f"- **Probes:** `{summary['probe_count']}` (savings `{summary['savings_percent']}%`)",
        f"- **Confidence:** `{summary['confidence']}` (`{summary['confidence_tier']}`)",
        f"- **Trace Valid:** `{trace['valid']}`",
    ]
    tp = summary["throughput"]
    lines.append(f"- **Speedup vs Serial:** `{tp['speedup']}x` ({tp['speculative_minutes']}m vs {tp['serial_minutes']}m)")
    return "\n".join(lines) + "\n"
