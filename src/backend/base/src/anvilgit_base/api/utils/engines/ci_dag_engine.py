"""Selective CI DAG planner, Kahn cycle validator, critical-path scheduler, runner bin-packer, and cache-key engine."""

from __future__ import annotations

import fnmatch
import hashlib
from collections import defaultdict, deque
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from anvilgit_base.db.models import CiRunner, PipelineJob, PipelineRun, PipelineStage

DEFAULT_PIPELINE_STAGES: tuple[dict[str, Any], ...] = (
    {
        "name": "lint_static",
        "depends_on": [],
        "estimated_seconds": 35.0,
        "cpu_cores": 2,
        "memory_mb": 2048,
        "labels": ["linux", "python"],
        "path_globs": ["**/*.py", "**/*.ts", "**/*.tsx", "pyproject.toml"],
        "stack_fast_keep": True,
    },
    {
        "name": "security_secret_scan",
        "depends_on": [],
        "estimated_seconds": 28.0,
        "cpu_cores": 2,
        "memory_mb": 2048,
        "labels": ["linux", "security"],
        "path_globs": ["**/*"],
        "stack_fast_keep": True,
    },
    {
        "name": "unit_tests",
        "depends_on": ["lint_static"],
        "estimated_seconds": 115.0,
        "cpu_cores": 4,
        "memory_mb": 4096,
        "labels": ["linux", "python"],
        "path_globs": ["src/backend/**", "src/lfx/**", "tests/**"],
        "stack_fast_keep": True,
    },
    {
        "name": "frontend_build",
        "depends_on": ["lint_static"],
        "estimated_seconds": 95.0,
        "cpu_cores": 4,
        "memory_mb": 6144,
        "labels": ["linux", "node"],
        "path_globs": ["src/frontend/**", "wireframe/**"],
        "stack_fast_keep": True,
    },
    {
        "name": "integration_db_git",
        "depends_on": ["unit_tests", "security_secret_scan"],
        "estimated_seconds": 190.0,
        "cpu_cores": 4,
        "memory_mb": 8192,
        "labels": ["linux", "git", "integration"],
        "path_globs": ["src/backend/base/**", "migrations/**", "src/anvilgit-stepflow/**"],
        "stack_fast_keep": False,
    },
    {
        "name": "e2e_browser_smoke",
        "depends_on": ["frontend_build", "integration_db_git"],
        "estimated_seconds": 240.0,
        "cpu_cores": 4,
        "memory_mb": 8192,
        "labels": ["linux", "browser"],
        "path_globs": ["src/frontend/**", "src/backend/base/src/anvilgit_base/api/**"],
        "stack_fast_keep": False,
    },
    {
        "name": "package_artifact_sign",
        "depends_on": ["integration_db_git", "frontend_build"],
        "estimated_seconds": 75.0,
        "cpu_cores": 2,
        "memory_mb": 4096,
        "labels": ["linux", "signing"],
        "path_globs": ["src/**", "pyproject.toml"],
        "stack_fast_keep": False,
    },
)

CRITICAL_ALWAYS_FULL_PREFIXES = (
    "migrations/",
    "src/backend/base/src/anvilgit_base/security.py",
    "src/backend/base/src/anvilgit_base/db/models.py",
    "src/backend/base/src/anvilgit_base/git_core/",
    "pyproject.toml",
)

TRIGGER_MODES = frozenset({"stack-fast", "selective_stack", "merge-queue", "full", "hotfix", "nightly"})


@dataclass(frozen=True)
class DagStageSpec:
    """Declarative specification for one node inside a CI pipeline DAG."""

    name: str
    depends_on: tuple[str, ...] = ()
    estimated_seconds: float = 60.0
    cpu_cores: int = 2
    memory_mb: int = 2048
    labels: tuple[str, ...] = ("linux",)
    path_globs: tuple[str, ...] = ("**/*",)
    stack_fast_keep: bool = True


@dataclass(frozen=True)
class StageScheduleEntry:
    """Computed scheduling window, skip decision, cache key, and runner assignment."""

    name: str
    layer: int
    depends_on: list[str]
    is_skipped: bool
    skip_reason: str
    earliest_start_s: float
    earliest_finish_s: float
    latest_start_s: float
    latest_finish_s: float
    slack_s: float
    on_critical_path: bool
    cache_key: str
    assigned_runner_id: str | None = None
    assigned_runner_name: str | None = None


@dataclass(frozen=True)
class DagPlanReport:
    """Complete validated execution plan emitted by the CI DAG engine."""

    trigger_mode: str
    valid: bool
    cycle_nodes: list[str]
    missing_dependencies: list[str]
    topological_order: list[str]
    layers: list[list[str]]
    critical_path: list[str]
    active_stage_count: int
    skipped_stage_count: int
    estimated_serial_seconds: float
    estimated_parallel_seconds: float
    speedup_factor: float
    escalated_to_full: bool
    stages: list[StageScheduleEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        return payload


def normalize_stage_specs(raw_stages: Sequence[Mapping[str, Any] | DagStageSpec] | None = None) -> list[DagStageSpec]:
    """Convert raw dict or dataclass definitions into validated DagStageSpec instances."""
    source = raw_stages if raw_stages else DEFAULT_PIPELINE_STAGES
    normalized: list[DagStageSpec] = []
    seen_names: set[str] = set()
    for item in source:
        if isinstance(item, DagStageSpec):
            spec = item
        else:
            name = str(item.get("name", "")).strip()
            if not name:
                continue
            deps = tuple(str(d).strip() for d in (item.get("depends_on") or ()) if str(d).strip())
            labels = tuple(str(lbl).strip().lower() for lbl in (item.get("labels") or ("linux",)) if str(lbl).strip())
            globs = tuple(str(g).strip() for g in (item.get("path_globs") or ("**/*",)) if str(g).strip())
            spec = DagStageSpec(
                name=name,
                depends_on=deps,
                estimated_seconds=max(1.0, float(item.get("estimated_seconds", 60.0))),
                cpu_cores=max(1, int(item.get("cpu_cores", 2))),
                memory_mb=max(256, int(item.get("memory_mb", 2048))),
                labels=labels or ("linux",),
                path_globs=globs or ("**/*",),
                stack_fast_keep=bool(item.get("stack_fast_keep", True)),
            )
        if spec.name in seen_names:
            continue
        seen_names.add(spec.name)
        normalized.append(spec)
    return normalized


def validate_dag_topology(specs: Sequence[DagStageSpec]) -> dict[str, Any]:
    """Detect missing dependencies, self-edges, cycles via Kahn's sort, and execution layers."""
    by_name = {s.name: s for s in specs}
    missing: list[str] = []
    in_degree: dict[str, int] = {s.name: 0 for s in specs}
    adj: dict[str, list[str]] = defaultdict(list)

    for spec in specs:
        for dep in spec.depends_on:
            if dep == spec.name:
                return {
                    "valid": False,
                    "missing_dependencies": [],
                    "cycle_nodes": [spec.name],
                    "topological_order": [],
                    "layers": [],
                }
            if dep not in by_name:
                missing.append(f"{spec.name}->{dep}")
                continue
            adj[dep].append(spec.name)
            in_degree[spec.name] += 1

    if missing:
        return {
            "valid": False,
            "missing_dependencies": sorted(missing),
            "cycle_nodes": [],
            "topological_order": [],
            "layers": [],
        }

    current_layer = sorted(name for name, deg in in_degree.items() if deg == 0)
    topo_order: list[str] = []
    layers: list[list[str]] = []
    while current_layer:
        layers.append(current_layer)
        next_layer_set: set[str] = set()
        for node in current_layer:
            topo_order.append(node)
            for nxt in adj.get(node, ()):
                in_degree[nxt] -= 1
                if in_degree[nxt] == 0:
                    next_layer_set.add(nxt)
        current_layer = sorted(next_layer_set)

    cycle_nodes = sorted(name for name, deg in in_degree.items() if deg > 0)
    return {
        "valid": len(cycle_nodes) == 0,
        "missing_dependencies": [],
        "cycle_nodes": cycle_nodes,
        "topological_order": topo_order,
        "layers": layers,
    }


def _path_matches_globs(changed_paths: Sequence[str], globs: Sequence[str]) -> bool:
    if not changed_paths:
        return True
    if "**/*" in globs or "*" in globs:
        return True
    for raw_path in changed_paths:
        norm = raw_path.replace("\\", "/").lstrip("/")
        for pat in globs:
            clean = pat.replace("\\", "/").lstrip("/")
            if fnmatch.fnmatch(norm, clean):
                return True
            if clean.endswith("/**") and norm.startswith(clean[:-3]):
                return True
    return False


def _touches_critical_surface(changed_paths: Sequence[str]) -> bool:
    for raw_path in changed_paths:
        norm = raw_path.replace("\\", "/").lstrip("/")
        for prefix in CRITICAL_ALWAYS_FULL_PREFIXES:
            if norm == prefix.rstrip("/") or norm.startswith(prefix):
                return True
    return False


def derive_stage_cache_key(
    stage_name: str,
    *,
    commit_sha: str = "",
    changed_paths: Sequence[str] = (),
    lock_salt: str = "v1",
) -> str:
    """Compute deterministic cache digest for CI stage artifact/layer reuse."""
    sorted_paths = ",".join(sorted(p.replace("\\", "/") for p in changed_paths))
    raw = f"anvil-ci-cache:{lock_salt}:{stage_name}:{commit_sha[:16]}:{sorted_paths}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def _select_best_runner(
    spec: DagStageSpec,
    runners: Sequence[dict[str, Any]],
) -> dict[str, Any] | None:
    required_labels = set(spec.labels)
    candidates = []
    for r in runners:
        if r.get("status") not in ("online", "busy"):
            continue
        if int(r.get("cpu_cores", 0)) < spec.cpu_cores:
            continue
        if int(r.get("memory_mb", 0)) < spec.memory_mb:
            continue
        r_labels = {str(lbl).lower() for lbl in (r.get("labels") or ())}
        if required_labels and not required_labels.issubset(r_labels):
            continue
        candidates.append(r)
    if not candidates:
        return None
    candidates.sort(key=lambda row: (int(row.get("active_jobs", 0)), -int(row.get("cpu_cores", 0)), -int(row.get("memory_mb", 0))))
    chosen = candidates[0]
    chosen["active_jobs"] = int(chosen.get("active_jobs", 0)) + 1
    return chosen


def compute_critical_path(
    specs: Sequence[DagStageSpec],
    topo_order: Sequence[str],
    durations: Mapping[str, float],
) -> tuple[dict[str, float], dict[str, float], dict[str, float], dict[str, float], list[str]]:
    """Run Critical Path Method forward/backward pass over validated DAG stages."""
    by_name = {s.name: s for s in specs}
    children: dict[str, list[str]] = defaultdict(list)
    for spec in specs:
        for dep in spec.depends_on:
            children[dep].append(spec.name)

    es: dict[str, float] = {}
    ef: dict[str, float] = {}
    for name in topo_order:
        deps = by_name[name].depends_on
        start = max((ef[d] for d in deps), default=0.0)
        es[name] = round(start, 2)
        ef[name] = round(start + float(durations.get(name, 0.0)), 2)

    makespan = max(ef.values(), default=0.0)
    ls: dict[str, float] = {}
    lf: dict[str, float] = {}
    for name in reversed(topo_order):
        kids = children.get(name, ())
        finish = min((ls[k] for k in kids), default=makespan)
        lf[name] = round(finish, 2)
        ls[name] = round(finish - float(durations.get(name, 0.0)), 2)

    critical_nodes = [
        name
        for name in topo_order
        if abs(ls[name] - es[name]) <= 0.05 and float(durations.get(name, 0.0)) > 0.0
    ]
    return es, ef, ls, lf, critical_nodes


def plan_pipeline_dag(
    *,
    stages: Sequence[Mapping[str, Any] | DagStageSpec] | None = None,
    changed_paths: Sequence[str] = (),
    trigger_mode: str = "selective_stack",
    commit_sha: str = "",
    runners: Sequence[Mapping[str, Any]] = (),
    force_full_on_critical: bool = True,
) -> DagPlanReport:
    """Build selective, cycle-checked, critical-path CI execution plan."""
    mode = trigger_mode.strip().lower() if trigger_mode else "selective_stack"
    if mode not in TRIGGER_MODES:
        mode = "selective_stack"
    specs = normalize_stage_specs(stages)
    topo = validate_dag_topology(specs)
    if not topo["valid"]:
        return DagPlanReport(
            trigger_mode=mode,
            valid=False,
            cycle_nodes=topo["cycle_nodes"],
            missing_dependencies=topo["missing_dependencies"],
            topological_order=[],
            layers=[],
            critical_path=[],
            active_stage_count=0,
            skipped_stage_count=0,
            estimated_serial_seconds=0.0,
            estimated_parallel_seconds=0.0,
            speedup_factor=1.0,
            escalated_to_full=False,
            stages=[],
        )

    escalated = False
    eff_mode = mode
    if force_full_on_critical and mode in ("stack-fast", "selective_stack") and _touches_critical_surface(changed_paths):
        eff_mode = "merge-queue"
        escalated = True

    layer_index: dict[str, int] = {}
    for idx, layer in enumerate(topo["layers"]):
        for name in layer:
            layer_index[name] = idx

    skip_map: dict[str, tuple[bool, str]] = {}
    durations: dict[str, float] = {}
    by_name = {s.name: s for s in specs}

    for name in topo["topological_order"]:
        spec = by_name[name]
        if eff_mode in ("merge-queue", "full", "nightly"):
            skip_map[name] = (False, "")
        elif eff_mode == "hotfix":
            keep = name in ("lint_static", "security_secret_scan", "unit_tests") or spec.stack_fast_keep
            skip_map[name] = (not keep, "deferred_in_hotfix_mode" if not keep else "")
        else:
            if not spec.stack_fast_keep:
                skip_map[name] = (True, "stack_fast_defers_heavy_stage")
            elif not _path_matches_globs(changed_paths, spec.path_globs):
                skip_map[name] = (True, "no_matching_changed_paths")
            else:
                skip_map[name] = (False, "")
        durations[name] = 0.0 if skip_map[name][0] else spec.estimated_seconds

    es, ef, ls, lf, critical = compute_critical_path(specs, topo["topological_order"], durations)
    crit_set = set(critical)
    runner_pool = [dict(r) for r in runners]

    scheduled: list[StageScheduleEntry] = []
    for name in topo["topological_order"]:
        spec = by_name[name]
        is_skipped, reason = skip_map[name]
        chosen = None if is_skipped else _select_best_runner(spec, runner_pool)
        scheduled.append(
            StageScheduleEntry(
                name=name,
                layer=layer_index[name],
                depends_on=list(spec.depends_on),
                is_skipped=is_skipped,
                skip_reason=reason,
                earliest_start_s=es[name],
                earliest_finish_s=ef[name],
                latest_start_s=ls[name],
                latest_finish_s=lf[name],
                slack_s=round(max(0.0, ls[name] - es[name]), 2),
                on_critical_path=(name in crit_set),
                cache_key=derive_stage_cache_key(name, commit_sha=commit_sha, changed_paths=changed_paths),
                assigned_runner_id=str(chosen["id"]) if chosen and chosen.get("id") else None,
                assigned_runner_name=str(chosen["name"]) if chosen and chosen.get("name") else None,
            )
        )

    serial_s = round(sum(durations.values()), 2)
    parallel_s = round(max(ef.values(), default=0.0), 2)
    speedup = round(serial_s / parallel_s, 2) if parallel_s > 0 else 1.0
    active_cnt = sum(1 for item in scheduled if not item.is_skipped)
    return DagPlanReport(
        trigger_mode=eff_mode,
        valid=True,
        cycle_nodes=[],
        missing_dependencies=[],
        topological_order=topo["topological_order"],
        layers=topo["layers"],
        critical_path=critical,
        active_stage_count=active_cnt,
        skipped_stage_count=len(scheduled) - active_cnt,
        estimated_serial_seconds=serial_s,
        estimated_parallel_seconds=parallel_s,
        speedup_factor=speedup,
        escalated_to_full=escalated,
        stages=scheduled,
    )


def compute_retry_backoff(attempt: int, *, base_seconds: float = 10.0, cap_seconds: float = 300.0, flake_rate: float = 0.0) -> dict[str, Any]:
    """Compute exponential CI job retry backoff delay and recommended retry ceiling."""
    safe_attempt = max(1, min(attempt, 10))
    delay = min(cap_seconds, base_seconds * (2 ** (safe_attempt - 1)))
    max_retries = 3 if flake_rate >= 0.15 else (2 if flake_rate >= 0.05 else 1)
    return {
        "attempt": safe_attempt,
        "backoff_seconds": round(delay, 2),
        "should_retry": safe_attempt <= max_retries,
        "recommended_max_retries": max_retries,
        "quarantine_candidate": flake_rate >= 0.35,
    }


def compute_runner_fleet_capacity(runners: Sequence[CiRunner]) -> dict[str, Any]:
    """Aggregate CPU, memory, job load, and draining ratios across CI runners."""
    total_cpu = 0
    total_mem = 0
    active_jobs = 0
    status_counts: dict[str, int] = defaultdict(int)
    for runner in runners:
        status_counts[runner.status] += 1
        if runner.status in ("online", "busy"):
            total_cpu += runner.cpu_cores
            total_mem += runner.memory_mb
        active_jobs += runner.active_jobs
    usable_slots = max(1, total_cpu // 2)
    utilization = round(min(100.0, (active_jobs / usable_slots) * 100.0), 2) if runners else 0.0
    return {
        "runner_count": len(runners),
        "status_counts": dict(status_counts),
        "total_online_cpu_cores": total_cpu,
        "total_online_memory_mb": total_mem,
        "active_jobs": active_jobs,
        "estimated_slot_capacity": total_cpu // 2,
        "utilization_pct": utilization,
    }


def build_pipeline_telemetry(db: Session, run: PipelineRun) -> dict[str, Any]:
    """Assemble live DAG execution metrics from persisted PipelineStage and PipelineJob rows."""
    stages = list(
        db.execute(
            select(PipelineStage).where(PipelineStage.pipeline_run_id == run.id).order_by(PipelineStage.stage_order.asc())
        ).scalars().all()
    )
    stage_ids = [s.id for s in stages]
    jobs = (
        list(db.execute(select(PipelineJob).where(PipelineJob.stage_id.in_(stage_ids))).scalars().all())
        if stage_ids
        else []
    )
    jobs_by_stage: dict[str, list[PipelineJob]] = defaultdict(list)
    for job in jobs:
        jobs_by_stage[job.stage_id].append(job)

    specs = [
        DagStageSpec(
            name=s.name,
            depends_on=tuple(s.depends_on_json or ()),
            estimated_seconds=max(1.0, float(s.duration_seconds or 30.0)),
        )
        for s in stages
    ]
    topo = validate_dag_topology(specs) if specs else {"valid": True, "layers": [], "topological_order": [], "cycle_nodes": [], "missing_dependencies": []}
    return {
        "pipeline_run_id": run.id,
        "run_code": run.run_code,
        "trigger_mode": run.trigger_mode,
        "status": run.status,
        "branch_name": run.branch_name,
        "dag_valid": topo["valid"],
        "layers": topo["layers"],
        "stage_count": len(stages),
        "skipped_stages": sum(1 for s in stages if s.is_skipped),
        "job_count": len(jobs),
        "failed_jobs": sum(1 for j in jobs if j.status == "failed"),
        "stages": [
            {
                "id": s.id,
                "name": s.name,
                "order": s.stage_order,
                "status": s.status,
                "is_skipped": s.is_skipped,
                "depends_on": list(s.depends_on_json or []),
                "duration_seconds": s.duration_seconds,
                "job_count": len(jobs_by_stage[s.id]),
            }
            for s in stages
        ],
    }


def persist_planned_pipeline(
    db: Session,
    run: PipelineRun,
    plan: DagPlanReport,
) -> list[PipelineStage]:
    """Materialize PipelineStage rows from a validated DagPlanReport."""
    created: list[PipelineStage] = []
    run.dag_spec_json = plan.to_dict()
    for order, entry in enumerate(plan.stages, start=1):
        stage = PipelineStage(
            pipeline_run_id=run.id,
            name=entry.name,
            stage_order=order,
            depends_on_json=entry.depends_on,
            status="skipped" if entry.is_skipped else "pending",
            is_skipped=entry.is_skipped,
            duration_seconds=0.0 if entry.is_skipped else max(0.0, round(entry.earliest_finish_s - entry.earliest_start_s, 2)),
        )
        db.add(stage)
        created.append(stage)
    db.commit()
    for st in created:
        db.refresh(st)
    return created


def estimate_ci_cost_usd(
    plan: DagPlanReport,
    *,
    specs: Sequence[DagStageSpec] | None = None,
    cpu_hour_rate: float = 0.048,
    mem_gb_hour_rate: float = 0.006,
) -> dict[str, Any]:
    """Estimate compute cost in USD for a DAG plan comparing serial vs selective execution."""
    by_name = {s.name: s for s in (specs or normalize_stage_specs(None))}
    active_cost = 0.0
    full_cost = 0.0
    for st in plan.stages:
        spec = by_name.get(st.name)
        if spec is None:
            continue
        hours = spec.estimated_seconds / 3600.0
        stage_cost = hours * ((spec.cpu_cores * cpu_hour_rate) + ((spec.memory_mb / 1024.0) * mem_gb_hour_rate))
        full_cost += stage_cost
        if not st.is_skipped:
            active_cost += stage_cost
    saved = max(0.0, full_cost - active_cost)
    return {
        "full_pipeline_usd": round(full_cost, 6),
        "selective_pipeline_usd": round(active_cost, 6),
        "saved_usd": round(saved, 6),
        "savings_pct": round((saved / full_cost) * 100.0, 2) if full_cost > 0 else 0.0,
    }


def detect_redundant_dependencies(specs: Sequence[DagStageSpec]) -> list[dict[str, str]]:
    """Find transitive edges A -> C where A -> B -> C already exists in the DAG."""
    graph: dict[str, set[str]] = {s.name: set(s.depends_on) for s in specs}

    def reachable(start: str) -> set[str]:
        seen: set[str] = set()
        queue = deque(graph.get(start, ()))
        while queue:
            cur = queue.popleft()
            if cur in seen:
                continue
            seen.add(cur)
            queue.extend(graph.get(cur, ()))
        return seen

    redundant: list[dict[str, str]] = []
    for spec in specs:
        for dep in spec.depends_on:
            others = [o for o in spec.depends_on if o != dep]
            for other in others:
                if dep in reachable(other):
                    redundant.append({"stage": spec.name, "redundant_dep": dep, "covered_by": other})
                    break
    return redundant
