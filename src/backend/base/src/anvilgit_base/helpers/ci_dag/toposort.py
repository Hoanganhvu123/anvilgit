"""Selective CI DAG planner: Kahn layers, DFS cycles, impact closure, CPM, bin-packing, and renderers."""

from __future__ import annotations

import fnmatch
import heapq
import itertools
import json
from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence


class DagCycleError(ValueError):
    """Raised when topological planning or CPM is invoked on a cyclic DAG."""


class DagValidationError(ValueError):
    """Raised when DAG nodes contain invalid IDs, durations, or missing dependencies."""


@dataclass(frozen=True)
class DagNode:
    """Single CI pipeline job node with resource demands and path triggers."""

    job_id: str
    depends_on: tuple[str, ...] = ()
    duration_s: float = 30.0
    cpu: float = 1.0
    memory_mb: int = 1024
    runner_label: str = "ubuntu-latest"
    triggers: tuple[str, ...] = ()
    tier_hint: str = "stack-fast"
    matrix: dict[str, tuple[str, ...]] = field(default_factory=dict)
    fail_fast: bool = True
    allow_failure: bool = False


@dataclass(frozen=True)
class RunnerPoolSpec:
    """Capacity envelope for one labeled CI runner pool."""

    label: str
    max_concurrency: int = 2
    cpu_per_runner: float = 4.0
    memory_mb_per_runner: int = 8192


@dataclass(frozen=True)
class ScheduleSlot:
    """Concrete runner assignment and execution window for one job."""

    job_id: str
    runner_label: str
    runner_index: int
    start_s: float
    end_s: float
    cpu: float
    memory_mb: int


@dataclass(frozen=True)
class CriticalPathNode:
    """CPM timing attributes for a single DAG node."""

    job_id: str
    earliest_start: float
    earliest_finish: float
    latest_start: float
    latest_finish: float
    slack: float
    is_critical: bool


@dataclass(frozen=True)
class CriticalPathResult:
    """Aggregate Critical Path Method output for the entire DAG."""

    total_duration_s: float
    critical_path: tuple[str, ...]
    timings: dict[str, CriticalPathNode]


@dataclass(frozen=True)
class ImpactClosureResult:
    """Transitive selective-CI impact set and tier classification for changed paths."""

    changed_files: tuple[str, ...]
    directly_matched: tuple[str, ...]
    required_ancestors: tuple[str, ...]
    impacted_descendants: tuple[str, ...]
    selected_jobs: tuple[str, ...]
    skipped_jobs: tuple[str, ...]
    ci_tier: str


@dataclass(frozen=True)
class GraphAnomalyReport:
    """Structural diagnostics identifying diamonds, orphans, missing deps, and redundant edges."""

    has_cycles: bool
    cycles: tuple[tuple[str, ...], ...]
    missing_dependencies: tuple[tuple[str, str], ...]
    self_loops: tuple[str, ...]
    orphan_nodes: tuple[str, ...]
    redundant_edges: tuple[tuple[str, str], ...]
    diamond_joins: tuple[str, ...]


@dataclass(frozen=True)
class MatrixExpansionResult:
    """Expanded matrix jobs with fail-fast cancellation budget accounting."""

    expanded_nodes: tuple[DagNode, ...]
    expansion_map: dict[str, tuple[str, ...]]
    total_matrix_jobs: int
    fail_fast_budget: int


@dataclass(frozen=True)
class CiExecutionPlan:
    """End-to-end execution plan combining layers, impact tier, CPM, schedule, and anomalies."""

    layers: tuple[tuple[str, ...], ...]
    impact: ImpactClosureResult
    critical_path: CriticalPathResult
    schedule: tuple[ScheduleSlot, ...]
    makespan_s: float
    anomalies: GraphAnomalyReport


def _validate_node_map(nodes: Sequence[DagNode]) -> dict[str, DagNode]:
    """Index nodes by job_id while rejecting duplicates or negative resource values."""
    mapping: dict[str, DagNode] = {}
    for node in nodes:
        if not node.job_id or not node.job_id.strip():
            raise DagValidationError("DagNode.job_id must not be empty")
        if node.job_id in mapping:
            raise DagValidationError(f"Duplicate job_id in DAG: {node.job_id!r}")
        if node.duration_s < 0:
            raise DagValidationError(f"Job {node.job_id!r} duration_s must be non-negative")
        if node.cpu <= 0 or node.memory_mb <= 0:
            raise DagValidationError(f"Job {node.job_id!r} cpu and memory_mb must be positive")
        mapping[node.job_id] = node
    return mapping


def _build_adjacency(node_map: Mapping[str, DagNode]) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Construct outgoing (dep -> dependent) and incoming (job -> deps) sets for known nodes."""
    outgoing: dict[str, set[str]] = {jid: set() for jid in node_map}
    incoming: dict[str, set[str]] = {jid: set() for jid in node_map}
    for jid, node in node_map.items():
        for dep in node.depends_on:
            if dep in node_map:
                outgoing[dep].add(jid)
                incoming[jid].add(dep)
    return outgoing, incoming


def find_cycle_paths(nodes: Sequence[DagNode]) -> list[tuple[str, ...]]:
    """Extract exact cycle paths using deterministic 3-color DFS."""
    node_map = _validate_node_map(nodes)
    outgoing, _ = _build_adjacency(node_map)
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = {jid: WHITE for jid in node_map}
    stack: list[str] = []
    pos_in_stack: dict[str, int] = {}
    cycles: set[tuple[str, ...]] = set()

    def _dfs(curr: str) -> None:
        color[curr] = GRAY
        pos_in_stack[curr] = len(stack)
        stack.append(curr)
        for nxt in sorted(outgoing[curr]):
            if color[nxt] == GRAY:
                ring = tuple(stack[pos_in_stack[nxt] :])
                min_idx = ring.index(min(ring))
                rotated = ring[min_idx:] + ring[:min_idx] + (ring[min_idx],)
                cycles.add(rotated)
            elif color[nxt] == WHITE:
                _dfs(nxt)
        stack.pop()
        pos_in_stack.pop(curr, None)
        color[curr] = BLACK

    for jid in sorted(node_map):
        if color[jid] == WHITE:
            _dfs(jid)
    return sorted(cycles)


def topological_layers(nodes: Sequence[DagNode]) -> list[tuple[str, ...]]:
    """Compute deterministic parallel execution waves via Kahn's algorithm."""
    node_map = _validate_node_map(nodes)
    outgoing, incoming = _build_adjacency(node_map)
    in_degree = {jid: len(deps) for jid, deps in incoming.items()}
    ready = sorted(jid for jid, deg in in_degree.items() if deg == 0)
    layers: list[tuple[str, ...]] = []
    visited = 0
    while ready:
        wave = tuple(ready)
        layers.append(wave)
        visited += len(wave)
        next_ready: list[str] = []
        for jid in wave:
            for child in sorted(outgoing[jid]):
                in_degree[child] -= 1
                if in_degree[child] == 0:
                    next_ready.append(child)
        ready = sorted(next_ready)
    if visited != len(node_map):
        cycles = find_cycle_paths(nodes)
        desc = " -> ".join(cycles[0]) if cycles else "unknown cycle"
        raise DagCycleError(f"DAG contains cycle(s): {desc}")
    return layers


def _matches_any_trigger(path: str, patterns: Sequence[str]) -> bool:
    """Match repository-relative changed path against glob patterns."""
    norm_path = path.replace("\\", "/").lstrip("./")
    for raw_pat in patterns:
        pat = raw_pat.replace("\\", "/").lstrip("./")
        if not pat:
            continue
        if pat.endswith("/**"):
            prefix = pat[:-3]
            if norm_path == prefix or norm_path.startswith(prefix + "/"):
                return True
        if fnmatch.fnmatchcase(norm_path, pat):
            return True
    return False


def classify_ci_tier(selected_nodes: Sequence[DagNode], changed_files: Sequence[str]) -> str:
    """Classify CI execution tier based on impacted jobs and changed file sensitivity."""
    if not changed_files:
        return "stack-fast"
    if all(f.lower().endswith((".md", ".txt", ".rst")) or f.startswith("docs/") for f in changed_files):
        return "docs-only"
    hints = {n.tier_hint for n in selected_nodes}
    if "release-full" in hints:
        return "release-full"
    if "merge-queue" in hints or len(selected_nodes) >= 6:
        return "merge-queue"
    return "stack-fast"


def compute_impact_closure(
    nodes: Sequence[DagNode],
    changed_files: Sequence[str],
    *,
    include_descendants: bool = True,
    fallback_all_when_untriggered: bool = True,
) -> ImpactClosureResult:
    """Compute transitive ancestors and descendants impacted by changed repository paths."""
    node_map = _validate_node_map(nodes)
    outgoing, incoming = _build_adjacency(node_map)
    direct: set[str] = set()
    for jid, node in node_map.items():
        if not node.triggers:
            continue
        if any(_matches_any_trigger(f, node.triggers) for f in changed_files):
            direct.add(jid)
    if not direct and fallback_all_when_untriggered and changed_files:
        direct = set(node_map.keys())

    descendants: set[str] = set()
    if include_descendants:
        q = deque(sorted(direct))
        while q:
            curr = q.popleft()
            for child in outgoing[curr]:
                if child not in direct and child not in descendants:
                    descendants.add(child)
                    q.append(child)

    ancestors: set[str] = set()
    aq = deque(sorted(direct | descendants))
    while aq:
        curr = aq.popleft()
        for dep in incoming[curr]:
            if dep not in direct and dep not in descendants and dep not in ancestors:
                ancestors.add(dep)
                aq.append(dep)

    selected = sorted(direct | ancestors | descendants)
    skipped = sorted(set(node_map.keys()) - set(selected))
    tier = classify_ci_tier([node_map[j] for j in selected], changed_files)
    return ImpactClosureResult(
        changed_files=tuple(changed_files),
        directly_matched=tuple(sorted(direct)),
        required_ancestors=tuple(sorted(ancestors)),
        impacted_descendants=tuple(sorted(descendants)),
        selected_jobs=tuple(selected),
        skipped_jobs=tuple(skipped),
        ci_tier=tier,
    )


def compute_critical_path(nodes: Sequence[DagNode]) -> CriticalPathResult:
    """Compute CPM earliest/latest start-finish windows, slack, and bottleneck path."""
    if not nodes:
        return CriticalPathResult(0.0, (), {})
    node_map = _validate_node_map(nodes)
    outgoing, incoming = _build_adjacency(node_map)
    layers = topological_layers(nodes)
    ordered = [jid for layer in layers for jid in layer]

    es: dict[str, float] = {}
    ef: dict[str, float] = {}
    pred_on_max: dict[str, str | None] = {}
    for jid in ordered:
        best_pred: str | None = None
        best_start = 0.0
        for dep in sorted(incoming[jid]):
            if ef[dep] > best_start or (ef[dep] == best_start and best_pred is None):
                best_start = ef[dep]
                best_pred = dep
        es[jid] = best_start
        ef[jid] = best_start + node_map[jid].duration_s
        pred_on_max[jid] = best_pred

    total_duration = max(ef.values(), default=0.0)
    ls: dict[str, float] = {}
    lf: dict[str, float] = {}
    for jid in reversed(ordered):
        if not outgoing[jid]:
            lf[jid] = total_duration
        else:
            lf[jid] = min(ls[child] for child in outgoing[jid])
        ls[jid] = lf[jid] - node_map[jid].duration_s

    timings: dict[str, CriticalPathNode] = {}
    for jid in ordered:
        slack = round(ls[jid] - es[jid], 6)
        timings[jid] = CriticalPathNode(
            job_id=jid,
            earliest_start=round(es[jid], 6),
            earliest_finish=round(ef[jid], 6),
            latest_start=round(ls[jid], 6),
            latest_finish=round(lf[jid], 6),
            slack=slack,
            is_critical=abs(slack) <= 1e-6,
        )

    end_node = max(ordered, key=lambda j: (ef[j], node_map[j].duration_s, j))
    path: list[str] = []
    cur: str | None = end_node
    while cur is not None:
        path.append(cur)
        cur = pred_on_max[cur]
    path.reverse()
    return CriticalPathResult(round(total_duration, 6), tuple(path), timings)


def schedule_on_runners(
    nodes: Sequence[DagNode],
    pools: Sequence[RunnerPoolSpec] | None = None,
) -> tuple[list[ScheduleSlot], float]:
    """Bin-pack DAG jobs onto labeled runner pools respecting concurrency, CPU, RAM, and deps."""
    if not nodes:
        return [], 0.0
    node_map = _validate_node_map(nodes)
    cpm = compute_critical_path(nodes)
    _, incoming = _build_adjacency(node_map)
    pool_map: dict[str, RunnerPoolSpec] = {p.label: p for p in (pools or ())}
    runner_heap: dict[str, list[tuple[float, int]]] = {}

    for node in nodes:
        if node.runner_label not in pool_map:
            pool_map[node.runner_label] = RunnerPoolSpec(label=node.runner_label, max_concurrency=2, cpu_per_runner=max(4.0, node.cpu), memory_mb_per_runner=max(8192, node.memory_mb))
        spec = pool_map[node.runner_label]
        if node.cpu > spec.cpu_per_runner or node.memory_mb > spec.memory_mb_per_runner:
            raise DagValidationError(f"Job {node.job_id!r} exceeds runner pool {spec.label!r} capacity")
        if node.runner_label not in runner_heap:
            runner_heap[node.runner_label] = [(0.0, idx) for idx in range(max(1, spec.max_concurrency))]
            heapq.heapify(runner_heap[node.runner_label])

    in_degree = {jid: len(incoming[jid]) for jid in node_map}
    outgoing, _ = _build_adjacency(node_map)
    finish_times: dict[str, float] = {}
    slots: list[ScheduleSlot] = []
    ready = [jid for jid, deg in in_degree.items() if deg == 0]

    while ready:
        ready.sort(key=lambda j: (cpm.timings[j].slack, -node_map[j].duration_s, j))
        jid = ready.pop(0)
        node = node_map[jid]
        dep_ready = max((finish_times[d] for d in incoming[jid]), default=0.0)
        heap = runner_heap[node.runner_label]
        free_at, r_idx = heapq.heappop(heap)
        start_s = max(dep_ready, free_at)
        end_s = start_s + node.duration_s
        heapq.heappush(heap, (end_s, r_idx))
        finish_times[jid] = end_s
        slots.append(
            ScheduleSlot(
                job_id=jid,
                runner_label=node.runner_label,
                runner_index=r_idx,
                start_s=round(start_s, 3),
                end_s=round(end_s, 3),
                cpu=node.cpu,
                memory_mb=node.memory_mb,
            )
        )
        for child in outgoing[jid]:
            in_degree[child] -= 1
            if in_degree[child] == 0:
                ready.append(child)

    makespan = max((s.end_s for s in slots), default=0.0)
    slots.sort(key=lambda s: (s.start_s, s.runner_label, s.runner_index, s.job_id))
    return slots, round(makespan, 3)


def analyze_graph_anomalies(nodes: Sequence[DagNode]) -> GraphAnomalyReport:
    """Detect cycles, self-loops, missing deps, orphans, diamond joins, and redundant edges."""
    node_map = _validate_node_map(nodes)
    missing: list[tuple[str, str]] = []
    self_loops: list[str] = []
    for jid, node in sorted(node_map.items()):
        for dep in node.depends_on:
            if dep == jid:
                self_loops.append(jid)
            elif dep not in node_map:
                missing.append((jid, dep))
    cycles = find_cycle_paths(nodes)
    outgoing, incoming = _build_adjacency(node_map)
    orphans = sorted(jid for jid in node_map if not incoming[jid] and not outgoing[jid])

    reach: dict[str, set[str]] = {}
    if not cycles:
        for layer in reversed(topological_layers(nodes)):
            for jid in layer:
                r: set[str] = set()
                for child in outgoing[jid]:
                    r.add(child)
                    r.update(reach[child])
                reach[jid] = r

    redundant: list[tuple[str, str]] = []
    if reach:
        for src in sorted(node_map):
            children = sorted(outgoing[src])
            for dst in children:
                if any(dst in reach[other] for other in children if other != dst):
                    redundant.append((src, dst))

    diamonds: list[str] = []
    if reach:
        ancestors_of: dict[str, set[str]] = defaultdict(set)
        for src, dsts in reach.items():
            for d in dsts:
                ancestors_of[d].add(src)
        for jid in sorted(node_map):
            deps = sorted(incoming[jid])
            if len(deps) >= 2:
                found_diamond = False
                for i in range(len(deps)):
                    left_closure = ancestors_of[deps[i]] | {deps[i]}
                    for j in range(i + 1, len(deps)):
                        right_closure = ancestors_of[deps[j]] | {deps[j]}
                        if left_closure & right_closure:
                            found_diamond = True
                            break
                    if found_diamond:
                        diamonds.append(jid)
                        break

    return GraphAnomalyReport(
        has_cycles=bool(cycles),
        cycles=tuple(cycles),
        missing_dependencies=tuple(missing),
        self_loops=tuple(sorted(set(self_loops))),
        orphan_nodes=tuple(orphans),
        redundant_edges=tuple(redundant),
        diamond_joins=tuple(diamonds),
    )


def expand_matrix_jobs(
    nodes: Sequence[DagNode],
    *,
    max_matrix_per_job: int = 32,
    default_fail_fast_budget: int = 2,
) -> MatrixExpansionResult:
    """Expand matrix job specs into concrete DAG nodes while rewriting downstream dependencies."""
    node_map = _validate_node_map(nodes)
    expansion_map: dict[str, tuple[str, ...]] = {}
    for node in nodes:
        if not node.matrix:
            expansion_map[node.job_id] = (node.job_id,)
            continue
        keys = sorted(node.matrix.keys())
        value_lists = [node.matrix[k] for k in keys]
        combos = list(itertools.product(*value_lists))
        if len(combos) > max_matrix_per_job:
            raise DagValidationError(f"Job {node.job_id!r} matrix size {len(combos)} exceeds cap {max_matrix_per_job}")
        expanded_ids = tuple(f"{node.job_id}[{','.join(f'{k}={v}' for k, v in zip(keys, combo))}]" for combo in combos)
        expansion_map[node.job_id] = expanded_ids

    expanded_nodes: list[DagNode] = []
    total_matrix = 0
    for node in nodes:
        rewritten_deps: list[str] = []
        for dep in node.depends_on:
            rewritten_deps.extend(expansion_map[dep] if dep in node_map else (dep,))
        if not node.matrix:
            expanded_nodes.append(
                DagNode(
                    job_id=node.job_id,
                    depends_on=tuple(rewritten_deps),
                    duration_s=node.duration_s,
                    cpu=node.cpu,
                    memory_mb=node.memory_mb,
                    runner_label=node.runner_label,
                    triggers=node.triggers,
                    tier_hint=node.tier_hint,
                    fail_fast=node.fail_fast,
                    allow_failure=node.allow_failure,
                )
            )
        else:
            for exp_id in expansion_map[node.job_id]:
                total_matrix += 1
                expanded_nodes.append(
                    DagNode(
                        job_id=exp_id,
                        depends_on=tuple(rewritten_deps),
                        duration_s=node.duration_s,
                        cpu=node.cpu,
                        memory_mb=node.memory_mb,
                        runner_label=node.runner_label,
                        triggers=node.triggers,
                        tier_hint=node.tier_hint,
                        fail_fast=node.fail_fast,
                        allow_failure=node.allow_failure,
                    )
                )
    ff_jobs = sum(1 for n in expanded_nodes if n.fail_fast)
    budget = min(default_fail_fast_budget, ff_jobs) if ff_jobs else 0
    return MatrixExpansionResult(tuple(expanded_nodes), expansion_map, total_matrix, budget)


def build_ci_execution_plan(
    nodes: Sequence[DagNode],
    changed_files: Sequence[str],
    *,
    pools: Sequence[RunnerPoolSpec] | None = None,
) -> CiExecutionPlan:
    """Compile impact selection, topological waves, CPM, runner schedule, and anomaly checks."""
    anomalies = analyze_graph_anomalies(nodes)
    if anomalies.has_cycles:
        raise DagCycleError(f"Cannot build CI plan for cyclic DAG: {anomalies.cycles[0]}")
    impact = compute_impact_closure(nodes, changed_files)
    selected_set = set(impact.selected_jobs)
    sub_nodes = [n for n in nodes if n.job_id in selected_set]
    layers = tuple(topological_layers(sub_nodes))
    cpm = compute_critical_path(sub_nodes)
    schedule, makespan = schedule_on_runners(sub_nodes, pools=pools)
    return CiExecutionPlan(
        layers=layers,
        impact=impact,
        critical_path=cpm,
        schedule=tuple(schedule),
        makespan_s=makespan,
        anomalies=anomalies,
    )


def _safe_id(job_id: str) -> str:
    return "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in job_id)


def render_plan_mermaid(nodes: Sequence[DagNode], plan: CiExecutionPlan | None = None) -> str:
    """Render CI DAG plan as a Mermaid flowchart highlighting critical path nodes."""
    crit_set = set(plan.critical_path.critical_path) if plan else set()
    lines = ["flowchart LR"]
    for node in nodes:
        nid = _safe_id(node.job_id)
        label = f"{node.job_id} ({node.duration_s:.0f}s)"
        lines.append(f'    {nid}["{label}"]')
        for dep in node.depends_on:
            lines.append(f"    {_safe_id(dep)} --> {nid}")
    if crit_set:
        crit_ids = ",".join(_safe_id(j) for j in sorted(crit_set))
        lines.append("    classDef critical fill:#fee2e2,stroke:#b91c1c,stroke-width:2px;")
        lines.append(f"    class {crit_ids} critical;")
    return "\n".join(lines)


def render_plan_dot(nodes: Sequence[DagNode], plan: CiExecutionPlan | None = None) -> str:
    """Render CI DAG plan as Graphviz DOT notation."""
    crit_set = set(plan.critical_path.critical_path) if plan else set()
    lines = ["digraph ci_dag {", "    rankdir=LR;"]
    for node in nodes:
        color = "red" if node.job_id in crit_set else "black"
        lines.append(f'    "{node.job_id}" [label="{node.job_id}\\n{node.duration_s:.0f}s", color="{color}"];')
        for dep in node.depends_on:
            lines.append(f'    "{dep}" -> "{node.job_id}";')
    lines.append("}")
    return "\n".join(lines)


def render_plan_json(plan: CiExecutionPlan) -> str:
    """Serialize CiExecutionPlan into deterministic indented JSON."""
    payload: dict[str, Any] = {
        "ci_tier": plan.impact.ci_tier,
        "makespan_s": plan.makespan_s,
        "layers": [list(layer) for layer in plan.layers],
        "selected_jobs": list(plan.impact.selected_jobs),
        "skipped_jobs": list(plan.impact.skipped_jobs),
        "critical_path": list(plan.critical_path.critical_path),
        "critical_duration_s": plan.critical_path.total_duration_s,
        "schedule": [
            {
                "job_id": s.job_id,
                "runner_label": s.runner_label,
                "runner_index": s.runner_index,
                "start_s": s.start_s,
                "end_s": s.end_s,
            }
            for s in plan.schedule
        ],
        "anomalies": {
            "has_cycles": plan.anomalies.has_cycles,
            "orphan_nodes": list(plan.anomalies.orphan_nodes),
            "redundant_edges": [list(edge) for edge in plan.anomalies.redundant_edges],
            "diamond_joins": list(plan.anomalies.diamond_joins),
        },
    }
    return json.dumps(payload, indent=2, sort_keys=True)
