"""Selective DAG CI planning, tier escalation, CPM critical path, and runner scheduling pipeline."""

from __future__ import annotations

import fnmatch
import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

from anvilgit_stepflow.dag.engine import topological_layers
from anvilgit_stepflow.evaluators.flaky_score import EvaluatorsFlakyScore
from anvilgit_stepflow.evaluators.policy_gate import EvaluatorsPolicyGate
from anvilgit_stepflow.evaluators.radius_budget import EvaluatorsRadiusBudget
from anvilgit_stepflow.pipelines.base import (
    CheckpointStore,
    ErrorPolicy,
    PipelineContext,
    PipelineResult,
    PipelineSpec,
    StepFlowPipeline,
    StepNode,
    build_hash_chain_digest,
    utc_iso_now,
)
from anvilgit_stepflow.steps.audit_append import StepsAuditAppend
from anvilgit_stepflow.steps.ci_job import StepsCiJob
from anvilgit_stepflow.steps.git_diff import StepsGitDiff
from anvilgit_stepflow.steps.registry_push import StepsRegistryPush
from anvilgit_stepflow.steps.stack_guard import StepsStackGuard

_ESCALATION_PATTERNS = (
    ".github/workflows/**",
    "alembic/**",
    "**/migrations/**",
    "**/auth/**",
    "**/security/**",
    "pyproject.toml",
    "package-lock.json",
    "uv.lock",
)


@dataclass(frozen=True, slots=True)
class CiJobSpec:
    """Declarative CI job specification used for selective DAG planning."""

    job_id: str
    path_globs: tuple[str, ...]
    depends_on: tuple[str, ...] = ()
    estimated_seconds: int = 30
    tier_min: str = "stack-fast"
    cpu_units: int = 2
    memory_mb: int = 2048
    required_tags: tuple[str, ...] = ()
    flake_rate: float = 0.0
    produces_artifact: bool = False
    always_run: bool = False


@dataclass(frozen=True, slots=True)
class RunnerNode:
    """Worker runner capacity profile for DAG job placement."""

    runner_id: str
    cpu_capacity: int = 8
    memory_mb: int = 16384
    tags: tuple[str, ...] = field(default_factory=tuple)


DEFAULT_RUNNER_POOL: tuple[RunnerNode, ...] = (
    RunnerNode("runner-linux-01", cpu_capacity=8, memory_mb=16384, tags=("linux", "python", "node")),
    RunnerNode("runner-linux-02", cpu_capacity=8, memory_mb=16384, tags=("linux", "python", "docker")),
    RunnerNode("runner-gpu-01", cpu_capacity=4, memory_mb=32768, tags=("linux", "gpu", "eval")),
)


def _classify_ci_tier(changed_files: list[str], *, stack_depth: int, radius_score: float) -> dict[str, Any]:
    escalation_reasons: list[str] = []
    if stack_depth > 5:
        escalation_reasons.append(f"stack_depth_exceeds_5:{stack_depth}")
    if radius_score >= 55.0:
        escalation_reasons.append(f"radius_score_high:{radius_score}")
    sensitive = sorted(fp for fp in changed_files if any(fnmatch.fnmatch(fp, pat) for pat in _ESCALATION_PATTERNS))
    if sensitive:
        escalation_reasons.append(f"sensitive_paths:{len(sensitive)}")
    top_areas = {fp.split("/", 2)[1] if fp.startswith("src/") and fp.count("/") >= 2 else fp.split("/", 1)[0] for fp in changed_files}
    if len(top_areas) >= 3:
        escalation_reasons.append(f"cross_surface_change:{len(top_areas)}")
    tier = "merge-queue" if escalation_reasons else "stack-fast"
    return {
        "tier": tier,
        "escalated": tier == "merge-queue",
        "reasons": escalation_reasons,
        "sensitive_files": sensitive,
        "touched_surfaces": sorted(top_areas),
    }


def _select_affected_jobs(catalog: list[CiJobSpec], changed_files: list[str], *, tier: str) -> dict[str, Any]:
    by_id = {job.job_id: job for job in catalog}
    if len(by_id) != len(catalog):
        raise ValueError("Duplicate job_id found in CI catalog")
    tier_rank = {"stack-fast": 0, "merge-queue": 1}
    active_rank = tier_rank.get(tier, 0)
    direct: set[str] = set()
    for job in catalog:
        if tier_rank.get(job.tier_min, 0) > active_rank:
            continue
        if job.always_run:
            direct.add(job.job_id)
            continue
        if any(fnmatch.fnmatch(fp, pat) for fp in changed_files for pat in job.path_globs):
            direct.add(job.job_id)
    selected: set[str] = set(direct)
    stack = list(direct)
    while stack:
        cur = stack.pop()
        for dep in by_id[cur].depends_on:
            if dep not in by_id:
                raise ValueError(f"CI job {cur!r} depends on unknown job {dep!r}")
            if dep not in selected:
                selected.add(dep)
                stack.append(dep)
    pruned = sorted(set(by_id) - selected)
    return {"selected_ids": sorted(selected), "direct_ids": sorted(direct), "pruned_ids": pruned, "by_id": by_id}


def _compute_cpm_schedule(selected_ids: list[str], by_id: dict[str, CiJobSpec], layers: list[list[str]]) -> dict[str, Any]:
    if not selected_ids:
        return {"makespan_seconds": 0, "critical_path": [], "node_timings": {}}
    children: dict[str, list[str]] = defaultdict(list)
    for jid in selected_ids:
        for dep in by_id[jid].depends_on:
            if dep in selected_ids:
                children[dep].append(jid)
    es: dict[str, int] = {}
    ef: dict[str, int] = {}
    for layer in layers:
        for jid in layer:
            deps = [d for d in by_id[jid].depends_on if d in selected_ids]
            start = max((ef[d] for d in deps), default=0)
            es[jid] = start
            ef[jid] = start + by_id[jid].estimated_seconds
    makespan = max(ef.values(), default=0)
    ls: dict[str, int] = {}
    lf: dict[str, int] = {}
    for layer in reversed(layers):
        for jid in layer:
            kids = children.get(jid, [])
            finish = min((ls[k] for k in kids), default=makespan)
            lf[jid] = finish
            ls[jid] = finish - by_id[jid].estimated_seconds
    timings: dict[str, dict[str, Any]] = {}
    critical_nodes: list[str] = []
    for layer in layers:
        for jid in layer:
            slack = ls[jid] - es[jid]
            is_crit = slack == 0
            if is_crit:
                critical_nodes.append(jid)
            timings[jid] = {"es": es[jid], "ef": ef[jid], "ls": ls[jid], "lf": lf[jid], "slack": slack, "critical": is_crit, "duration": by_id[jid].estimated_seconds}
    return {"makespan_seconds": makespan, "critical_path": critical_nodes, "node_timings": timings}


def _place_jobs_on_runners(layers: list[list[str]], by_id: dict[str, CiJobSpec], runners: tuple[RunnerNode, ...]) -> dict[str, Any]:
    placements: list[dict[str, Any]] = []
    unschedulable: list[str] = []
    for layer_idx, layer in enumerate(layers):
        used_cpu: dict[str, int] = {r.runner_id: 0 for r in runners}
        used_mem: dict[str, int] = {r.runner_id: 0 for r in runners}
        for jid in sorted(layer, key=lambda x: (-by_id[x].cpu_units, -by_id[x].estimated_seconds, x)):
            job = by_id[jid]
            chosen: RunnerNode | None = None
            for runner in runners:
                if not set(job.required_tags).issubset(set(runner.tags)):
                    continue
                if used_cpu[runner.runner_id] + job.cpu_units <= runner.cpu_capacity and used_mem[runner.runner_id] + job.memory_mb <= runner.memory_mb:
                    chosen = runner
                    break
            if chosen is None:
                unschedulable.append(jid)
            else:
                used_cpu[chosen.runner_id] += job.cpu_units
                used_mem[chosen.runner_id] += job.memory_mb
                placements.append({"layer": layer_idx, "job_id": jid, "runner_id": chosen.runner_id, "cpu": job.cpu_units, "memory_mb": job.memory_mb})
    return {"placements": placements, "unschedulable": unschedulable, "scheduled_count": len(placements)}


def _plan_flake_retries(selected_ids: list[str], by_id: dict[str, CiJobSpec], *, base_budget: int = 3) -> dict[str, Any]:
    retries: dict[str, int] = {}
    weighted_risk = 0.0
    for jid in selected_ids:
        rate = by_id[jid].flake_rate
        weighted_risk += rate
        if rate >= 0.15:
            retries[jid] = min(base_budget, 2)
        elif rate >= 0.05:
            retries[jid] = 1
        else:
            retries[jid] = 0
    avg_rate = round(weighted_risk / len(selected_ids), 4) if selected_ids else 0.0
    expected_extra_runs = sum(math.ceil(by_id[jid].flake_rate * retries[jid]) for jid in selected_ids if retries[jid] > 0)
    return {"per_job_retries": retries, "average_flake_rate": avg_rate, "expected_extra_runs": expected_extra_runs}


def build_selective_ci_pipeline(
    *,
    catalog: list[CiJobSpec],
    runners: tuple[RunnerNode, ...] = DEFAULT_RUNNER_POOL,
    checkpoint_store: CheckpointStore | None = None,
) -> StepFlowPipeline:
    """Construct selective DAG CI planner with tier escalation, CPM, and runner placement."""
    ev_radius = EvaluatorsRadiusBudget()
    ev_flaky = EvaluatorsFlakyScore()
    ev_gate = EvaluatorsPolicyGate()

    def _step_diff_classify(ctx: PipelineContext) -> dict[str, Any]:
        changed = sorted({str(p).strip().lstrip("./") for p in (ctx.get_input("changed_files", []) or []) if str(p).strip()})
        radius_score = float(ctx.get_input("radius_score", min(100.0, len(changed) * 6.5)))
        stack_depth = int(ctx.get_input("stack_depth", 1))
        classification = _classify_ci_tier(changed, stack_depth=stack_depth, radius_score=radius_score)
        classification["changed_files"] = changed
        classification["radius_score"] = round(radius_score, 2)
        ctx.record_receipt(ev_radius.run({"radius_score": radius_score, "tier": classification["tier"]}))
        ctx.put_artifact("ci_classification", classification)
        return {"changed_count": len(changed), "tier": classification["tier"], "escalated": classification["escalated"]}

    def _step_stack_guard(ctx: PipelineContext) -> dict[str, Any]:
        depth = int(ctx.get_input("stack_depth", 1))
        allowed = 1 <= depth <= 5
        report = {"stack_depth": depth, "max_allowed": 5, "allowed": allowed, "note": "ok" if allowed else "escalate_or_split_stack"}
        ctx.put_artifact("stack_check", report)
        return report

    def _step_select_and_layer(ctx: PipelineContext) -> dict[str, Any]:
        cls = ctx.get_artifact("ci_classification", {})
        sel = _select_affected_jobs(catalog, cls.get("changed_files", []), tier=cls.get("tier", "stack-fast"))
        selected_ids = sel["selected_ids"]
        by_id = sel["by_id"]
        edges = [(dep, jid) for jid in selected_ids for dep in by_id[jid].depends_on if dep in selected_ids]
        layers = topological_layers(selected_ids, edges) if selected_ids else []
        cpm = _compute_cpm_schedule(selected_ids, by_id, layers)
        total_serial = sum(by_id[jid].estimated_seconds for jid in selected_ids)
        full_serial = sum(job.estimated_seconds for job in catalog)
        plan = {
            "selected_ids": selected_ids,
            "direct_ids": sel["direct_ids"],
            "pruned_ids": sel["pruned_ids"],
            "layers": layers,
            "cpm": cpm,
            "serial_seconds": total_serial,
            "catalog_seconds": full_serial,
            "time_saved_seconds": max(0, full_serial - cpm["makespan_seconds"]),
        }
        ctx.put_artifact("dag_plan", plan)
        ctx.put_artifact("_job_map", {jid: by_id[jid] for jid in selected_ids})
        return {"selected": len(selected_ids), "pruned": len(sel["pruned_ids"]), "makespan_s": cpm["makespan_seconds"]}

    def _step_schedule_and_retries(ctx: PipelineContext) -> dict[str, Any]:
        plan = ctx.get_artifact("dag_plan", {})
        by_id: dict[str, CiJobSpec] = ctx.get_artifact("_job_map", {})
        placement = _place_jobs_on_runners(plan.get("layers", []), by_id, runners)
        retries = _plan_flake_retries(plan.get("selected_ids", []), by_id)
        ctx.record_receipt(ev_flaky.run({"average_flake_rate": retries["average_flake_rate"], "extra_runs": retries["expected_extra_runs"]}))
        ctx.put_artifact("runner_schedule", placement)
        ctx.put_artifact("retry_plan", retries)
        return {"scheduled": placement["scheduled_count"], "unschedulable": len(placement["unschedulable"]), "avg_flake": retries["average_flake_rate"]}

    def _step_artifact_promotion(ctx: PipelineContext) -> dict[str, Any]:
        cls = ctx.get_artifact("ci_classification", {})
        plan = ctx.get_artifact("dag_plan", {})
        placement = ctx.get_artifact("runner_schedule", {})
        stack_ok = bool(ctx.get_artifact("stack_check", {}).get("allowed", True))
        by_id: dict[str, CiJobSpec] = ctx.get_artifact("_job_map", {})
        produces = sorted(jid for jid in plan.get("selected_ids", []) if by_id[jid].produces_artifact)
        if not stack_ok or placement.get("unschedulable"):
            promo = "skip"
        elif cls.get("tier") == "merge-queue" and produces:
            promo = "promote"
        elif produces:
            promo = "stage"
        else:
            promo = "skip"
        decision = {"promotion": promo, "artifact_jobs": produces, "tier": cls.get("tier"), "unschedulable": placement.get("unschedulable", [])}
        ctx.record_receipt(ev_gate.run({"promotion": promo, "tier": cls.get("tier")}))
        ctx.put_artifact("artifact_decision", decision)
        return decision

    def _step_audit(ctx: PipelineContext) -> dict[str, Any]:
        decision = ctx.get_artifact("artifact_decision", {})
        plan = ctx.get_artifact("dag_plan", {})
        entry = {
            "ts": utc_iso_now(),
            "repo_slug": ctx.get_input("repo_slug", "anvil-labs/core"),
            "tier": decision.get("tier"),
            "selected_jobs": plan.get("selected_ids", []),
            "makespan_seconds": plan.get("cpm", {}).get("makespan_seconds", 0),
            "promotion": decision.get("promotion"),
        }
        chain = build_hash_chain_digest([entry])
        ctx.put_artifact("ci_audit", {"entry": entry, "audit_digest": chain["head_hash"]})
        return {"audit_digest": chain["head_hash"], "promotion": decision.get("promotion")}

    spec = PipelineSpec(
        name="selective_ci_pipeline",
        version="1.0.0",
        error_policy=ErrorPolicy.FAIL_FAST,
        description="Selective DAG CI planner computing escalation tier, CPM critical path, runner packing, and artifact promotion.",
        nodes=(
            StepNode("diff_classify", _step_diff_classify, component_ref=StepsGitDiff(), description="Classify stack-fast vs merge-queue tier"),
            StepNode("stack_guard", _step_stack_guard, depends_on=("diff_classify",), component_ref=StepsStackGuard(), description="Validate stack depth bound"),
            StepNode("dag_select", _step_select_and_layer, depends_on=("stack_guard",), component_ref=StepsCiJob(), description="Select affected jobs, build topological layers, compute CPM"),
            StepNode("schedule_retries", _step_schedule_and_retries, depends_on=("dag_select",), component_ref=EvaluatorsFlakyScore(), description="Bin-pack runners and assign flake retries"),
            StepNode("artifact_promote", _step_artifact_promotion, depends_on=("schedule_retries",), component_ref=StepsRegistryPush(), description="Decide skip/stage/promote artifact release"),
            StepNode("audit_append", _step_audit, depends_on=("artifact_promote",), component_ref=StepsAuditAppend(), description="Emit signed selective CI audit entry"),
        ),
    )
    return StepFlowPipeline(spec, checkpoint_store=checkpoint_store)


def run_selective_ci(
    *,
    catalog: list[CiJobSpec],
    changed_files: list[str],
    stack_depth: int = 1,
    radius_score: float | None = None,
    repo_slug: str = "anvil-labs/core",
    runners: tuple[RunnerNode, ...] = DEFAULT_RUNNER_POOL,
) -> PipelineResult:
    """Execute selective_ci_pipeline returning selective DAG plan, CPM, and runner assignments."""
    pipeline = build_selective_ci_pipeline(catalog=catalog, runners=runners)
    payload: dict[str, Any] = {"repo_slug": repo_slug, "changed_files": changed_files, "stack_depth": stack_depth}
    if radius_score is not None:
        payload["radius_score"] = radius_score
    return pipeline.run(payload)


def default_anvilgit_ci_catalog() -> list[CiJobSpec]:
    """Return canonical multi-surface AnvilGit CI job catalog."""
    return [
        CiJobSpec("lint-python", ("src/**/*.py",), (), 25, "stack-fast", 2, 1024, ("linux", "python"), 0.01, False, True),
        CiJobSpec("unit-lfx", ("src/lfx/**",), ("lint-python",), 40, "stack-fast", 2, 2048, ("linux", "python"), 0.02, False, False),
        CiJobSpec("unit-stepflow", ("src/anvilgit-stepflow/**",), ("lint-python",), 45, "stack-fast", 2, 2048, ("linux", "python"), 0.03, False, False),
        CiJobSpec("unit-sdk", ("src/sdk/**",), ("lint-python",), 35, "stack-fast", 2, 2048, ("linux", "python"), 0.01, False, False),
        CiJobSpec("unit-backend", ("src/backend/**", "alembic/**"), ("lint-python", "unit-lfx"), 90, "stack-fast", 4, 4096, ("linux", "python"), 0.04, False, False),
        CiJobSpec("frontend-typecheck", ("src/frontend/**",), (), 35, "stack-fast", 2, 3072, ("linux", "node"), 0.01, False, False),
        CiJobSpec("frontend-build", ("src/frontend/**",), ("frontend-typecheck",), 65, "stack-fast", 4, 4096, ("linux", "node"), 0.02, True, False),
        CiJobSpec("security-sast", (".github/workflows/**", "**/auth/**", "**/security/**", "src/backend/**"), (), 75, "merge-queue", 2, 2048, ("linux", "python"), 0.01, False, False),
        CiJobSpec("migration-dry-run", ("alembic/**", "**/migrations/**"), ("unit-backend",), 60, "merge-queue", 2, 4096, ("linux", "docker"), 0.06, False, False),
        CiJobSpec("e2e-integration", ("src/backend/**", "src/frontend/**", "src/anvilgit-stepflow/**"), ("unit-backend", "frontend-build"), 180, "merge-queue", 4, 8192, ("linux", "docker"), 0.16, True, False),
        CiJobSpec("release-bundle", ("pyproject.toml", "uv.lock", "src/backend/**", "src/frontend/**"), ("unit-backend", "unit-stepflow", "security-sast"), 110, "merge-queue", 4, 4096, ("linux", "docker"), 0.02, True, False),
    ]


def analyze_runner_utilization(result: PipelineResult, runners: tuple[RunnerNode, ...] = DEFAULT_RUNNER_POOL) -> dict[str, Any]:
    """Compute per-layer and per-runner CPU/memory peak utilization ratios."""
    placements = result.artifacts.get("runner_schedule", {}).get("placements", [])
    runner_caps = {r.runner_id: r for r in runners}
    per_layer: dict[int, dict[str, dict[str, int]]] = {}
    for item in placements:
        layer = int(item["layer"])
        rid = str(item["runner_id"])
        bucket = per_layer.setdefault(layer, {}).setdefault(rid, {"cpu": 0, "memory_mb": 0})
        bucket["cpu"] += int(item["cpu"])
        bucket["memory_mb"] += int(item["memory_mb"])
    summary: dict[str, dict[str, Any]] = {}
    for r in runners:
        peak_cpu = max((per_layer[ly].get(r.runner_id, {}).get("cpu", 0) for ly in per_layer), default=0)
        peak_mem = max((per_layer[ly].get(r.runner_id, {}).get("memory_mb", 0) for ly in per_layer), default=0)
        summary[r.runner_id] = {
            "peak_cpu_used": peak_cpu,
            "cpu_capacity": r.cpu_capacity,
            "cpu_utilization": round(peak_cpu / max(1, r.cpu_capacity), 4),
            "peak_memory_mb": peak_mem,
            "memory_capacity_mb": r.memory_mb,
            "memory_utilization": round(peak_mem / max(1, r.memory_mb), 4),
        }
    active = sum(1 for r in summary.values() if r["peak_cpu_used"] > 0)
    bottleneck = max(summary.items(), key=lambda pair: pair[1]["cpu_utilization"])[0] if summary else None
    return {
        "active_runners": active,
        "total_runners": len(runner_caps),
        "bottleneck_runner": bottleneck,
        "per_runner": summary,
    }


def evaluate_ci_flake_budget(
    result: PipelineResult,
    catalog: list[CiJobSpec],
    *,
    max_avg_flake: float = 0.08,
    max_job_flake: float = 0.15,
) -> dict[str, Any]:
    """Check whether selected CI jobs stay within repository flake error budget."""
    selected = set(result.artifacts.get("dag_plan", {}).get("selected_ids", []))
    offenders: list[dict[str, Any]] = []
    rates: list[float] = []
    for job in catalog:
        if job.job_id not in selected:
            continue
        rates.append(job.flake_rate)
        if job.flake_rate > max_job_flake:
            offenders.append({"job_id": job.job_id, "flake_rate": job.flake_rate, "recommended_action": "quarantine_or_retry"})
    avg_rate = round(sum(rates) / len(rates), 4) if rates else 0.0
    within_budget = avg_rate <= max_avg_flake and len(offenders) == 0
    return {
        "within_budget": within_budget,
        "average_flake_rate": avg_rate,
        "max_avg_flake": max_avg_flake,
        "offenders": offenders,
    }


def compute_job_cache_keys(
    result: PipelineResult,
    catalog: list[CiJobSpec],
    *,
    git_tree_sha: str,
) -> dict[str, str]:
    """Compute deterministic cache keys per selected CI job using git tree SHA and spec deps."""
    import hashlib

    selected = set(result.artifacts.get("dag_plan", {}).get("selected_ids", []))
    by_id = {j.job_id: j for j in catalog}
    keys: dict[str, str] = {}
    for layer in result.artifacts.get("dag_plan", {}).get("layers", []):
        for jid in layer:
            if jid not in selected:
                continue
            job = by_id[jid]
            dep_keys = "|".join(f"{d}:{keys.get(d, '')}" for d in sorted(job.depends_on) if d in selected)
            raw = f"{jid}|{git_tree_sha}|{','.join(sorted(job.path_globs))}|{dep_keys}"
            keys[jid] = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return keys


def render_ci_dag_mermaid(result: PipelineResult, catalog: list[CiJobSpec]) -> str:
    """Render selected CI DAG as Mermaid flowchart highlighting critical path jobs."""
    plan = result.artifacts.get("dag_plan", {})
    selected = set(plan.get("selected_ids", []))
    crit = set(plan.get("cpm", {}).get("critical_path", []))
    lines = ["flowchart LR"]
    for job in sorted(catalog, key=lambda j: j.job_id):
        if job.job_id not in selected:
            continue
        safe_id = job.job_id.replace("-", "_")
        label = f"{job.job_id} ({job.estimated_seconds}s)"
        lines.append(f'    {safe_id}["{label}"]' + (":::critical" if job.job_id in crit else ""))
        for dep in sorted(job.depends_on):
            if dep in selected:
                lines.append(f"    {dep.replace('-', '_')} --> {safe_id}")
    lines.append("    classDef critical stroke:#e11d48,stroke-width:2px;")
    return "\n".join(lines) + "\n"


def compare_ci_plans(stack_fast_result: PipelineResult, merge_queue_result: PipelineResult) -> dict[str, Any]:
    """Compare selected jobs and makespan between stack-fast and merge-queue CI runs."""
    fast_plan = stack_fast_result.artifacts.get("dag_plan", {})
    mq_plan = merge_queue_result.artifacts.get("dag_plan", {})
    fast_jobs = set(fast_plan.get("selected_ids", []))
    mq_jobs = set(mq_plan.get("selected_ids", []))
    fast_ms = int(fast_plan.get("cpm", {}).get("makespan_seconds", 0))
    mq_ms = int(mq_plan.get("cpm", {}).get("makespan_seconds", 0))
    return {
        "added_in_merge_queue": sorted(mq_jobs - fast_jobs),
        "shared_jobs": sorted(fast_jobs & mq_jobs),
        "fast_only_jobs": sorted(fast_jobs - mq_jobs),
        "stack_fast_makespan_s": fast_ms,
        "merge_queue_makespan_s": mq_ms,
        "escalation_overhead_s": mq_ms - fast_ms,
    }


def validate_ci_catalog(catalog: list[CiJobSpec]) -> dict[str, Any]:
    """Validate CI job catalog for duplicates, unknown dependencies, invalid resources, and cycles."""
    issues: list[str] = []
    by_id: dict[str, CiJobSpec] = {}
    for job in catalog:
        if not job.job_id.strip():
            issues.append("empty_job_id")
            continue
        if job.job_id in by_id:
            issues.append(f"duplicate_job_id:{job.job_id}")
        by_id[job.job_id] = job
        if job.estimated_seconds < 1:
            issues.append(f"invalid_duration:{job.job_id}")
        if job.cpu_units < 1 or job.memory_mb < 128:
            issues.append(f"invalid_resources:{job.job_id}")
        if not 0.0 <= job.flake_rate <= 1.0:
            issues.append(f"invalid_flake_rate:{job.job_id}")
    edges: list[tuple[str, str]] = []
    for jid, job in sorted(by_id.items()):
        for dep in job.depends_on:
            if dep == jid:
                issues.append(f"self_dependency:{jid}")
            elif dep not in by_id:
                issues.append(f"missing_dependency:{jid}->{dep}")
            else:
                edges.append((dep, jid))
    layers: list[list[str]] = []
    if not any(i.startswith(("self_dependency:", "missing_dependency:", "duplicate_job_id:")) for i in issues):
        try:
            layers = topological_layers(sorted(by_id.keys()), edges)
        except ValueError as exc:
            issues.append(f"cycle_detected:{exc}")
    return {"valid": len(issues) == 0, "job_count": len(by_id), "layer_count": len(layers), "layers": layers, "issues": issues}


def simulate_ci_failure_impact(result: PipelineResult, catalog: list[CiJobSpec], failing_job_id: str) -> dict[str, Any]:
    """Determine blocked downstream jobs and unaffected jobs when failing_job_id fails."""
    selected = set(result.artifacts.get("dag_plan", {}).get("selected_ids", []))
    if failing_job_id not in selected:
        raise KeyError(f"Job {failing_job_id!r} is not part of the selected CI plan")
    children: dict[str, list[str]] = defaultdict(list)
    for job in catalog:
        if job.job_id not in selected:
            continue
        for dep in job.depends_on:
            if dep in selected:
                children[dep].append(job.job_id)
    blocked: set[str] = set()
    frontier = list(children.get(failing_job_id, []))
    while frontier:
        cur = frontier.pop()
        if cur in blocked:
            continue
        blocked.add(cur)
        frontier.extend(children.get(cur, []))
    unaffected = sorted(selected - blocked - {failing_job_id})
    lost_artifacts = sorted(
        job.job_id for job in catalog if job.job_id in (blocked | {failing_job_id}) and job.produces_artifact
    )
    return {
        "failing_job_id": failing_job_id,
        "blocked_downstream": sorted(blocked),
        "unaffected_jobs": unaffected,
        "lost_artifact_jobs": lost_artifacts,
        "blast_ratio": round((len(blocked) + 1) / max(1, len(selected)), 4),
    }


def render_ci_plan_summary(result: PipelineResult) -> str:
    """Render concise markdown summary of selective DAG CI execution plan."""
    cls = result.artifacts.get("ci_classification", {})
    plan = result.artifacts.get("dag_plan", {})
    promo = result.artifacts.get("artifact_decision", {})
    cpm = plan.get("cpm", {})
    lines = [
        f"## Selective CI Plan — `{cls.get('tier', 'stack-fast')}`",
        "",
        f"- **Selected Jobs:** `{len(plan.get('selected_ids', []))}` | **Pruned:** `{len(plan.get('pruned_ids', []))}`",
        f"- **Makespan (CPM):** `{cpm.get('makespan_seconds', 0)}s` (saved `{plan.get('time_saved_seconds', 0)}s` vs full catalog)",
        f"- **Critical Path:** `{' -> '.join(cpm.get('critical_path', [])) or 'none'}`",
        f"- **Artifact Promotion:** `{promo.get('promotion', 'skip')}`",
    ]
    reasons = cls.get("reasons", [])
    if reasons:
        lines.extend(["", "### Escalation Reasons"])
        for reason in reasons:
            lines.append(f"- `{reason}`")
    return "\n".join(lines) + "\n"
